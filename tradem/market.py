"""Public market data from Coinbase, plus volatility and correlation estimates.

Coinbase needs no account. Prices differ from the platform's feed by a few dollars,
which does not matter for estimating exposures or volatility. For trade sizing, use the
platform's own price (TradeMClient.rate).
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import numpy as np
import requests

COINBASE = "https://api.exchange.coinbase.com"
PRODUCTS = {"BTC": "BTC-USD", "ETH": "ETH-USD"}
MAX_CANDLES = 300  # Coinbase limit per request


class Coinbase:
    def __init__(self, session: Any = None, timeout: float = 15.0, sleep: Callable[[float], None] = time.sleep):
        self.session = session if session is not None else requests.Session()
        headers = getattr(self.session, "headers", None)
        if headers is not None:
            headers.setdefault("User-Agent", "monte-carlo-casino-bot/0.1")
        self.timeout = timeout
        self._sleep = sleep

    def _get(self, path: str, params: dict | None = None) -> Any:
        resp = self.session.get(COINBASE + path, params=params, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def spot(self, coin: str) -> float:
        return float(self._get(f"/products/{PRODUCTS[coin]}/ticker")["price"])

    def closes(self, coin: str, start: datetime, end: datetime, granularity: int = 60) -> tuple[np.ndarray, np.ndarray]:
        """Candle closes between start and end, oldest first.

        Returns (candle start times in epoch seconds, close prices). Minutes with no
        trades have no candle, so use price_asof to line them up with other times.
        """
        rows: dict[int, float] = {}
        step = timedelta(seconds=granularity * MAX_CANDLES)
        t0 = start
        while t0 < end:
            t1 = min(t0 + step, end)
            data = self._get(
                f"/products/{PRODUCTS[coin]}/candles",
                {"granularity": granularity, "start": t0.astimezone(timezone.utc).isoformat(), "end": t1.astimezone(timezone.utc).isoformat()},
            )
            for row in data:  # [time, low, high, open, close, volume]
                rows[int(row[0])] = float(row[4])
            t0 = t1
            if t0 < end:
                self._sleep(0.15)  # stay well under the public rate limit
        times = np.array(sorted(rows), dtype=float)
        prices = np.array([rows[int(t)] for t in times], dtype=float)
        return times, prices


KRAKEN = "https://api.kraken.com/0/public/Ticker"
KRAKEN_PAIRS = {"BTC": "XXBTZUSD", "ETH": "XETHZUSD"}


class MarketReference:
    """Market price for the price checks: Coinbase, or Kraken when Coinbase does not answer.

    The platform's own limit (exchangeRate) does not protect us (a buy filled 1.1% worse than
    it), so without a market price an order would go out unchecked. Kraken trades within about
    0.1% of Coinbase, well inside the guard's 0.3% band. last_source says which one answered.
    """

    def __init__(self, primary: Any = None, session: Any = None, timeout: float = 5.0):
        self.primary = primary if primary is not None else Coinbase(timeout=timeout)
        self.session = session if session is not None else requests.Session()
        headers = getattr(self.session, "headers", None)
        if headers is not None:
            headers.setdefault("User-Agent", "monte-carlo-casino-bot/0.1")
        self.timeout = timeout
        self.last_source: str | None = None

    def kraken(self, coin: str) -> float:
        resp = self.session.get(KRAKEN, params={"pair": KRAKEN_PAIRS[coin]}, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        if data.get("error"):
            raise RuntimeError(f"Kraken: {data['error']}")
        row = next(iter(data["result"].values()))
        return float(row["c"][0])          # last trade price

    def spot(self, coin: str) -> float:
        try:
            price = float(self.primary.spot(coin))
            if price > 0:
                self.last_source = "coinbase"
                return price
        except Exception:
            pass
        price = self.kraken(coin)          # raises when Kraken fails too: the caller sees no price
        if not price > 0:
            raise RuntimeError(f"Kraken: bad {coin} price {price}")
        self.last_source = "kraken"
        return price

    __call__ = spot


def price_asof(times: np.ndarray, prices: np.ndarray, query: np.ndarray, max_gap: float) -> np.ndarray:
    """Last known price at each query time, or nan when the last one is older than max_gap seconds."""
    query = np.asarray(query, dtype=float)
    out = np.full(query.shape, np.nan)
    if len(times) == 0:
        return out
    idx = np.searchsorted(times, query, side="right") - 1
    ok = idx >= 0
    safe = np.clip(idx, 0, None)
    fresh = ok & (query - times[safe] <= max_gap)
    out[fresh] = prices[safe[fresh]]
    return out


@dataclass
class MarketStats:
    vol_btc_h: float   # standard deviation of hourly log returns
    vol_eth_h: float
    corr: float

    def describe(self) -> str:
        to_daily = np.sqrt(24)
        return (f"BTC vol {self.vol_btc_h * to_daily:.2%}/day, ETH vol {self.vol_eth_h * to_daily:.2%}/day, "
                f"correlation {self.corr:.2f}")


# Used when there is no data: roughly typical 2025-2026 levels.
DEFAULT_STATS = MarketStats(vol_btc_h=0.0075, vol_eth_h=0.0100, corr=0.85)


def realized_stats(btc: np.ndarray, eth: np.ndarray, halflife_h: float = 48.0, floor_h: float = 0.002) -> MarketStats:
    """EWMA volatility and correlation from two aligned hourly close series."""
    btc = np.asarray(btc, dtype=float)
    eth = np.asarray(eth, dtype=float)
    if len(btc) != len(eth):
        raise ValueError("btc and eth must be aligned (same length)")
    ok = np.isfinite(btc) & np.isfinite(eth) & (btc > 0) & (eth > 0)
    btc, eth = btc[ok], eth[ok]
    if len(btc) < 12:
        return DEFAULT_STATS
    rb = np.diff(np.log(btc))
    re = np.diff(np.log(eth))
    n = len(rb)
    w = 0.5 ** ((n - 1 - np.arange(n)) / halflife_h)
    w /= w.sum()
    vb = float(np.sqrt(np.sum(w * rb ** 2)))
    ve = float(np.sqrt(np.sum(w * re ** 2)))
    cov = float(np.sum(w * rb * re))
    corr = cov / (vb * ve) if vb > 0 and ve > 0 else DEFAULT_STATS.corr
    return MarketStats(max(vb, floor_h), max(ve, floor_h), float(np.clip(corr, -0.99, 0.99)))


def fetch_hourly(cb: Coinbase, days: int, now: datetime | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Aligned hourly closes: (times, btc, eth)."""
    end = now or datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    tb, pb = cb.closes("BTC", start, end, granularity=3600)
    te, pe = cb.closes("ETH", start, end, granularity=3600)
    common = np.intersect1d(tb, te)
    return common, pb[np.searchsorted(tb, common)], pe[np.searchsorted(te, common)]


def fetch_stats(cb: Coinbase, days: int = 7, now: datetime | None = None) -> MarketStats:
    """Hourly realized stats over the last few days from Coinbase."""
    _, btc, eth = fetch_hourly(cb, days, now)
    return realized_stats(btc, eth)
