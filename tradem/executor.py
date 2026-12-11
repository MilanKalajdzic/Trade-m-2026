"""Turn target weights into trades, and send them safely.

Safety rules:
- Dry run by default. Nothing is sent unless live=True.
- A file named STOP in the working folder blocks all trading (kill switch).
- A daily trade budget stops a buggy loop from burning fees.
- Every trade waits out platform price spikes (PriceGuard), and big orders are split.
  (The exchangeRate limit we send is ignored by the platform, so it is not a protection.)
- Long only. Shorts need a loan, which you do by hand until you have tested it.
"""
from __future__ import annotations

import csv
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .config import COINS, FEE, ORDER_FEE, MIN_COIN, MIN_TRADE_USD, floor_coin
from .execution import fill_cost, fill_price, min_rate, send_with_rate_retry, split_amounts

log = logging.getLogger(__name__)


@dataclass
class Holdings:
    usd: float
    btc: float
    eth: float
    debt_btc: float = 0.0   # coins still owed on an open loan (a short)
    debt_eth: float = 0.0

    def coin(self, c: str) -> float:
        """Coins in the wallet (what we can sell)."""
        return {"BTC": self.btc, "ETH": self.eth}[c]

    def net(self, c: str) -> float:
        """Coins owned minus coins owed. Negative means we are short."""
        return {"BTC": self.btc - self.debt_btc, "ETH": self.eth - self.debt_eth}[c]

    @property
    def has_debt(self) -> bool:
        return self.debt_btc > 0 or self.debt_eth > 0

    def value(self, prices: dict[str, float]) -> float:
        return self.usd + self.net("BTC") * prices["BTC"] + self.net("ETH") * prices["ETH"]

    def weights(self, prices: dict[str, float]) -> tuple[float, float]:
        v = self.value(prices)
        if v <= 0:
            return 0.0, 0.0
        return self.net("BTC") * prices["BTC"] / v, self.net("ETH") * prices["ETH"] / v


@dataclass
class Order:
    side: str              # "BUY" (USD to coin) or "SELL" (coin to USD)
    coin: str
    amount_from_source: float   # USD for a buy, coins for a sell
    usd_notional: float
    min_rate: float        # destination units per source unit, worst acceptable

    def describe(self) -> str:
        if self.side == "BUY":
            return f"BUY  {self.coin}: spend ${self.amount_from_source:,.2f}"
        return f"SELL {self.coin}: {self.amount_from_source:.8f} {self.coin} (about ${self.usd_notional:,.2f})"


def plan_rebalance(holdings: Holdings, prices: dict[str, float], target_btc: float, target_eth: float, *,
                   fee: float = ORDER_FEE, band: float = 0.02, min_trade_usd: float = MIN_TRADE_USD,
                   slippage: float = 0.005) -> list[Order]:
    """Orders that move holdings to the target weights. Sells come before buys.

    band: skip a coin whose weight is already within this distance of its target, so
    small drifts do not cost fees. A target of 0 always sells the whole coin balance.
    """
    if target_btc < 0 or target_eth < 0 or target_btc + target_eth > 1.0 + 1e-9:
        raise ValueError("targets must be long only: each >= 0 and together <= 1 (for shorts use the short command)")
    if holdings.has_debt:
        raise ValueError("a short (loan) is open: close it first with the cover command")
    value = holdings.value(prices)
    current = dict(zip(COINS, holdings.weights(prices)))
    target = {"BTC": target_btc, "ETH": target_eth}
    sells: list[Order] = []
    buys_wanted: dict[str, float] = {}
    for coin in COINS:
        diff = target[coin] - current[coin]
        if abs(diff) < band and not (target[coin] == 0 and holdings.coin(coin) > 0 and current[coin] > 0):
            continue
        if diff < 0:
            if target[coin] == 0:
                amount = floor_coin(coin, holdings.coin(coin))
            else:
                amount = floor_coin(coin, min(holdings.coin(coin), -diff * value / prices[coin]))
            notional = amount * prices[coin]
            if amount < MIN_COIN[coin]:
                continue
            if notional >= min_trade_usd:
                sells.append(Order("SELL", coin, amount, notional, min_rate("SELL", prices[coin], fee, slippage)))
        elif diff > 0:
            buys_wanted[coin] = diff * value
    cash = holdings.usd + sum(o.usd_notional * (1.0 - fee) for o in sells)
    buys: list[Order] = []
    all_in = target_btc + target_eth >= 1.0 - 1e-9
    for i, coin in enumerate(sorted(buys_wanted, key=lambda c: buys_wanted[c])):
        last = i == len(buys_wanted) - 1
        spend = cash if (all_in and last) else min(buys_wanted[coin], cash)
        spend = float(int(spend * 100) / 100)  # whole cents, never more than we have
        if spend >= min_trade_usd:
            buys.append(Order("BUY", coin, spend, spend, min_rate("BUY", prices[coin], fee, slippage)))
            cash -= spend
    return sells + buys


def _counts_as_trade(row: dict, today: str) -> bool:
    """One live order of ours: not a self-test, not a loan line, and a split order counts once."""
    if not row.get("time", "").startswith(today) or row.get("mode") != "LIVE" or row.get("status") != "ok":
        return False
    if row.get("side") not in ("BUY", "SELL"):
        return False
    detail = row.get("detail", "")
    if detail.startswith("selftest"):
        return False
    return "chunk " not in detail or "chunk 1/" in detail


def append_trade_log(path: str, mode: str, side: str, coin: str, amount: float, usd_notional: float,
                     rate: float, status: str, detail: str = "", extra: dict | None = None) -> None:
    """One row per order, loan or repayment, in logs/trades.csv.

    The same row with the whole platform answer (the CSV keeps 300 characters) and extra facts
    (prices at order time) goes to trades_full.jsonl next to it: what checking fees, interest
    and fills needs afterwards.
    """
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    try:
        row = {"time": datetime.now(timezone.utc).isoformat(), "mode": mode, "side": side, "coin": coin,
               "amount_from_source": amount, "usd_notional": usd_notional, "min_rate": rate, "status": status,
               "detail": detail, **(extra or {})}
        with open(os.path.splitext(path)[0] + "_full.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")
    except Exception as exc:      # the full log must never stop a trade
        log.warning("could not write the full trade log: %s", exc)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as fh:
        writer = csv.writer(fh)
        if new:
            writer.writerow(["time", "mode", "side", "coin", "amount_from_source", "usd_notional", "min_rate", "status", "detail"])
        writer.writerow([datetime.now(timezone.utc).isoformat(), mode, side, coin, f"{amount:.8f}",
                         f"{usd_notional:.2f}", f"{rate:.12g}", status, detail[:300]])


@dataclass
class Executor:
    client: Any
    wallets: dict[str, dict]          # "USD"/"BTC"/"ETH" -> {"id": ...}
    live: bool = False
    kill_switch: str = "STOP"
    max_trades_per_day: int = 12
    log_path: str = "logs/trades.csv"
    usd_balance: Callable[[], float] | None = None   # live USD balance, to cap buys
    guard: Any = None                 # PriceGuard: wait out platform price spikes before each chunk
    max_chunk_usd: float = 100_000.0  # split bigger orders so a spike can only hit one chunk
    on_bad_fill: Callable[[str], None] | None = None
    _today: str = field(default="", init=False)
    _count: int = field(default=0, init=False)

    def trades_today(self) -> int:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._today:
            self._today = today
            self._count = 0
            if os.path.exists(self.log_path):
                with open(self.log_path, newline="") as fh:
                    self._count = sum(1 for row in csv.DictReader(fh) if _counts_as_trade(row, today))
        return self._count

    def _log(self, order: Order, mode: str, status: str, detail: str = "") -> None:
        extra = {"guard": self.guard.last} if self.guard is not None and getattr(self.guard, "last", None) else None
        append_trade_log(self.log_path, mode, order.side, order.coin, order.amount_from_source,
                         order.usd_notional, order.min_rate, status, detail, extra)

    def execute(self, orders: list[Order]) -> list[Any]:
        if os.path.exists(self.kill_switch):
            raise RuntimeError(f"kill switch is on: delete the file '{self.kill_switch}' to allow trading")
        if self.live and self.trades_today() + len(orders) > self.max_trades_per_day:
            raise RuntimeError(f"daily trade budget reached ({self.max_trades_per_day}); raise --max-trades if this is intended")
        results = []
        for order in orders:
            source, dest = ("USD", order.coin) if order.side == "BUY" else (order.coin, "USD")
            if not self.live:
                print(f"  [dry run] {order.describe()}")
                self._log(order, "DRY", "skipped")
                results.append(None)
                continue
            amount = order.amount_from_source
            if order.side == "BUY" and self.usd_balance is not None:
                # Sells just before may have paid a little less than planned.
                amount = min(amount, float(int(self.usd_balance() * 0.999 * 100) / 100))
                if amount < MIN_TRADE_USD:
                    self._log(order, "LIVE", "skipped", "not enough USD")
                    continue
            price = order.usd_notional / order.amount_from_source if order.side == "SELL" else 1.0
            chunks = split_amounts(order.side, order.coin, amount, price, self.max_chunk_usd)
            for k, chunk in enumerate(chunks, 1):
                label = f" (chunk {k}/{len(chunks)})" if len(chunks) > 1 else ""
                if self.guard is not None and not self.guard.wait(order.coin, order.side):
                    self._log(order, "LIVE", "skipped", f"platform price spiked{label}")
                    raise RuntimeError(f"{order.coin} platform price stayed away from the market; stopped{label}")
                try:
                    res, _ = send_with_rate_retry(self.client, self.wallets[source]["id"], self.wallets[dest]["id"],
                                                  chunk, order.side, order.coin,
                                                  reference=self.guard.reference if self.guard is not None else None)
                except Exception as exc:
                    self._log(order, "LIVE", "error", str(exc))
                    log.error("trade failed, stopping the remaining orders: %s", exc)
                    raise
                detail = (label.strip(" ()") + " | " if label else "") + str(res)
                fill = fill_price(res, order.side)
                cost_txt = ""
                if fill and self.guard is not None and self.guard.reference is not None:
                    try:
                        cost = fill_cost(order.side, fill, float(self.guard.reference(order.coin)))
                        cost_txt = f", {cost:+.2%} vs market"
                        detail = (label.strip(" ()") + " | " if label else "") + \
                            f"fill {fill:.2f}, cost vs market {cost:+.3%} | " + str(res)
                        if cost > 0.005:
                            msg = f"bad fill: {order.side} {order.coin} at ${fill:,.2f}, {cost:+.2%} vs market{label}"
                            print("  !! " + msg)
                            if self.on_bad_fill:
                                self.on_bad_fill(msg)
                    except Exception:
                        pass
                self._log(order, "LIVE", "ok", detail)
                size = f"${chunk:,.2f}" if order.side == "BUY" else f"{chunk:.5f} {order.coin}"
                print(f"  [live] {order.side} {order.coin} {size}{label}"
                      + (f" -> filled at ${fill:,.2f}{cost_txt}" if fill else " -> done"))
                results.append(res)
            self._count += 1
        return results
