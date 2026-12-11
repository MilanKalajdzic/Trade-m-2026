"""Protection against the platform's price spikes.

Live tests (Dec 5) showed two things:
- The platform ignores the exchangeRate limit we send: a trade fills at whatever its price is.
- Its price sometimes jumps about 1% above the real market for a few seconds (BTC buys filled
  at $45,242 and $45,312 while Coinbase traded between $44,715 and $44,835 that minute).
  Normal fills cost about 0.04% to 0.10% against Coinbase.

So before every trade (and every chunk of a big one) we compare the platform's price with
Coinbase and only buy when the platform is not spiked above the market (only sell when it is
not below it). Big orders are split, so a spike that starts mid-order hits only one chunk.
After each fill we compare the fill price with Coinbase and warn about bad fills.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Callable

from .config import FEE, ORDER_FEE, MIN_TRADE_USD, floor_coin

# Widening tolerances for the price limit when the platform answers "Invalid exchange rate".
RATE_TOLERANCES = (0.005, 0.015, 0.03)


def min_rate(side: str, price: float, fee: float = ORDER_FEE, slippage: float = 0.005) -> float:
    """Worst acceptable rate for the platform's exchangeRate field.

    Buy: coins per USD after the fee, minus slippage. Sell: USD per coin after the fee,
    minus slippage.
    """
    if price <= 0:
        raise ValueError("price must be positive")
    if side == "BUY":
        return (1.0 / (price * (1.0 + fee))) * (1.0 - slippage)
    if side == "SELL":
        return price * (1.0 - fee) * (1.0 - slippage)
    raise ValueError("side must be BUY or SELL")


def conservative_price(client: Any, coin: str, side: str, reference: Callable[[str], float] | None = None) -> float:
    """Price to build the limit from: the lower of platform and market for a sell, the higher for
    a buy. A limit built from a spiked platform price can be impossible to fill (seen live: a sell
    rejected with "Invalid exchange rate")."""
    platform = float(client.rate(coin))
    try:
        market = float(reference(coin)) if reference else float("nan")
    except Exception:
        market = float("nan")
    if not math.isfinite(market) or market <= 0:
        return platform
    return min(platform, market) if side == "SELL" else max(platform, market)


def is_rate_rejection(exc: Exception) -> bool:
    text = str(exc)
    return "exchange_rate" in text or "Invalid exchange rate" in text


def send_with_rate_retry(client: Any, source_id: str, dest_id: str, amount: float, side: str, coin: str, *,
                         reference: Callable[[str], float] | None = None, fee: float = ORDER_FEE,
                         tolerances: tuple[float, ...] = RATE_TOLERANCES,
                         sleep: Callable[[float], None] | None = None) -> tuple[Any, float]:
    """Send a trade; if the platform rejects our price limit, retry with a fresh price and a wider
    tolerance. Returns (answer, limit used). Other errors are raised at once (never retried)."""
    last: Exception | None = None
    for tol in tolerances:
        rate = min_rate(side, conservative_price(client, coin, side, reference), fee, tol)
        try:
            return client.create_transaction(source_id, dest_id, amount, rate), rate
        except Exception as exc:
            if not is_rate_rejection(exc):
                raise
            last = exc
            (sleep or time.sleep)(2.0)
    raise last if last else RuntimeError("trade not sent")


def tx_detail(resp: Any) -> dict:
    """The transaction fields in a trade answer ({"transaction": [{...}]} on the live platform)."""
    node = resp
    for key in ("transaction", "data"):
        if isinstance(node, dict) and key in node:
            node = node[key]
    if isinstance(node, list) and node:
        node = node[0]
    if isinstance(node, dict) and "attributes" in node:
        node = node["attributes"]
    return node if isinstance(node, dict) else {}


def fill_price(resp: Any, side: str) -> float | None:
    """USD per coin that a trade actually got, from the platform's exchangeRate."""
    try:
        rate = float(tx_detail(resp).get("exchangeRate"))
    except (TypeError, ValueError):
        return None
    if rate <= 0:
        return None
    return 1.0 / rate if side == "BUY" else rate


def fill_cost(side: str, fill: float, reference: float) -> float:
    """How much worse than the reference price a fill was (positive = worse for us)."""
    return fill / reference - 1.0 if side == "BUY" else 1.0 - fill / reference


# The smallest last-trade age seen in this process: our clock's offset from the platform's (the
# last trade is normally under 3 s old). Ages are measured from it, so a PC clock a few minutes off
# does not make every quote look frozen. The very first quote can therefore not look frozen.
_AGE_FLOOR: dict = {}


@dataclass
class PriceGuard:
    client: Any
    reference: Callable[[str], float] | None     # real market price, e.g. Coinbase spot
    max_dev: float = 0.003                       # platform may differ from the market by 0.3%
    max_spike: float = 0.02                      # beyond this the quote is stale, not a spike: do not block
    max_wait_s: float = 180.0
    poll_s: float = 5.0
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.time
    out: Callable[[str], None] = print
    # No market price at all (Coinbase and the backup both silent): the order would go out with no
    # check. Observation mode (default) only reports it; True holds the order like a spike would.
    block_without_reference: bool = False
    on_blind: Callable[[str], None] | None = None
    last: dict | None = None              # the last check: platform and market price, deviation, source
    # Frozen quote: the platform's last trade is older than this. Observation (default) reports it;
    # block_frozen=True holds the order like a spike (guards in enforce mode).
    stale_age_s: float = 120.0
    block_frozen: bool = False
    # Which exchange printed last decides the price (+0.09% on x=2): wait up to venue_wait_s for a
    # buy to see a print within venue_edge of the market, or a sell to see one above it. 0 = off.
    venue_wait_s: float = 0.0
    venue_edge: float = 0.0005
    venue_poll_s: float = 1.0

    def check(self, coin: str) -> tuple[float, float, float]:
        """(platform price, market price, deviation). Deviation is nan if the market is unknown."""
        snap = None
        if hasattr(self.client, "rate_snapshot"):
            try:
                snap = self.client.rate_snapshot(coin)
            except Exception:
                snap = None
        platform = float(snap["price"]) if snap else float(self.client.rate(coin))
        try:
            market = float(self.reference(coin)) if self.reference else float("nan")
        except Exception:
            market = float("nan")
        dev = platform / market - 1.0 if market and math.isfinite(market) else float("nan")
        source = getattr(getattr(self.reference, "__self__", None), "last_source", None)
        age = float("nan")
        if snap and snap.get("trade_ms"):
            try:
                raw = time.time() - float(snap["trade_ms"]) / 1000.0
                floor = min(raw, _AGE_FLOOR.get("s", raw))
                _AGE_FLOOR["s"] = floor
                age = raw - floor
            except (TypeError, ValueError):
                pass
        self.last = {"coin": coin, "platform": platform, "market": market, "dev": dev, "source": source,
                     "venue": snap.get("venue") if snap else None, "age_s": age}
        return platform, market, dev

    def frozen(self) -> bool:
        age = (self.last or {}).get("age_s", float("nan"))
        return age == age and age > self.stale_age_s

    def _prefer_venue(self, coin: str, side: str, dev: float) -> None:
        """A few seconds for a cheaper print: a buy waits out the dearer exchange, a sell waits for it."""
        def good(d: float) -> bool:
            return d <= self.venue_edge if side == "BUY" else d >= self.venue_edge
        if self.venue_wait_s <= 0 or not math.isfinite(dev) or good(dev) or (self.last or {}).get("venue") is None:
            return                     # off, no market price, already good, or a quote without its exchange
        start = self.clock()
        while self.clock() - start < self.venue_wait_s:
            self.sleep(self.venue_poll_s)
            _, _, d = self.check(coin)
            if math.isfinite(d) and good(d) and self.fair(side, d):
                break
        if self.last is not None:
            self.last["venue_wait_s"] = round(self.clock() - start, 1)

    def fair(self, side: str, dev: float) -> bool:
        if not math.isfinite(dev) or abs(dev) > self.max_spike:
            # No market price, or the quote is far off (seen live: stuck 5% high while trades filled
            # at the market price). Spikes are about 1%; a bigger gap is a stale quote: do not block.
            return True
        return dev <= self.max_dev if side == "BUY" else dev >= -self.max_dev

    def wait(self, coin: str, side: str) -> bool:
        """True once the platform price is fair for this side, False after max_wait_s."""
        start = self.clock()
        warned = blind_told = frozen_told = venue_done = False
        while True:
            platform, market, dev = self.check(coin)
            frozen = self.frozen()
            if frozen and not frozen_told:
                frozen_told = True
                msg = (f"the platform's {coin} quote looks frozen: its last trade is "
                       f"{self.last.get('age_s', 0):.0f}s old" + (" - holding this " + side.lower() if self.block_frozen
                                                                 else f" (observation: this {side.lower()} goes ahead)"))
                self.out("  !! " + msg)
                if self.on_blind:
                    try:
                        self.on_blind(msg)
                    except Exception:
                        pass
            blind = not math.isfinite(dev)
            if blind and not blind_told:
                blind_told = True
                msg = (f"no market price for {coin} (Coinbase and the backup did not answer): this {side.lower()} "
                       f"at the platform's ${platform:,.2f} has no price check"
                       + (" - holding it" if self.block_without_reference else " (observation: sent anyway)"))
                self.out("  !! " + msg)
                if self.on_blind:
                    try:
                        self.on_blind(msg)
                    except Exception:
                        pass
            if self.fair(side, dev) and not (blind and self.block_without_reference) \
                    and not (frozen and self.block_frozen):
                if not venue_done:
                    venue_done = True
                    self._prefer_venue(coin, side, dev)
                    after = (self.last or {}).get("dev", dev)
                    if not self.fair(side, after):
                        continue          # the price jumped while we waited for a cheaper print: check again
                if warned:
                    self.out(f"  {coin} price back to normal ({dev:+.2%} vs market)")
                return True
            if not warned:
                self.out(f"  {coin} platform price ${platform:,.2f} is {dev:+.2%} vs market ${market:,.2f}: "
                         f"waiting before we {side.lower()} (up to {self.max_wait_s:.0f}s)")
                warned = True
            if self.clock() - start >= self.max_wait_s:
                return False
            self.sleep(self.poll_s)


def split_amounts(side: str, coin: str, amount: float, price: float, max_chunk_usd: float) -> list[float]:
    """Split an order (USD for a buy, coins for a sell) into chunks of at most max_chunk_usd."""
    usd = amount if side == "BUY" else amount * price
    n = max(1, math.ceil(usd / max_chunk_usd))
    if n == 1:
        return [amount]
    if side == "BUY":
        chunk = math.floor(amount / n * 100) / 100
        parts = [chunk] * (n - 1) + [round(amount - chunk * (n - 1), 2)]
    else:
        chunk = floor_coin(coin, amount / n)
        parts = [chunk] * (n - 1) + [floor_coin(coin, amount - chunk * (n - 1))]
    return [p for p in parts if (p if side == "BUY" else p * price) >= MIN_TRADE_USD]
