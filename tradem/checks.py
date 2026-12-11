"""Small experiments on the live platform.

tie_order: how the leaderboard orders teams with exactly the same value (idle teams at $1M).
implied_prices: which BTC/ETH price the 10-minute valuations used, worked out from our own
  recorded valuations while we hold a single coin and do not trade. Comparing it with Coinbase
  shows whether valuations catch the platform's +1% price spikes.
"""
from __future__ import annotations

import csv
import os
from collections import defaultdict
from datetime import datetime
from typing import Any

import numpy as np

from .exposure import parse_iso


def tie_order(ranking: list[dict]) -> dict[str, Any]:
    """Look at the biggest group of teams with the same value and test common tie-break rules."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for e in ranking:
        groups[str(e.get("latestBaseCurrencyBalance", e.get("balance")))].append(e)
    value, members = max(groups.items(), key=lambda kv: len(kv[1]))
    if len(members) < 3:
        return {"size": len(members), "value": value, "rule": "not enough tied teams to tell"}
    names = [str(e.get("name") or "") for e in members]
    ids = [str(e.get("id") or "") for e in members]
    rules = {
        "name A-Z": names == sorted(names, key=str.lower),
        "name Z-A": names == sorted(names, key=str.lower, reverse=True),
        "id ascending": ids == sorted(ids),
        "id descending": ids == sorted(ids, reverse=True),
    }
    matched = [r for r, ok in rules.items() if ok]
    return {"size": len(members), "value": value, "rule": ", ".join(matched) if matched else
            "none of name/id order (probably registration time or database order)", "names": names[:8]}


def implied_prices(records: list[dict], team_id: str, usd: float, coin_units: float, *, lag_s: float = 0.0,
                   haircut: float = 0.0) -> list[tuple[float, float]]:
    """(time, coin price used by the valuation) for each recorded snapshot of our team.

    Assumes we held `usd` dollars and `coin_units` of a single coin, unchanged, the whole time.
    lag_s / haircut: the platform values coins at the market price about lag_s after the stamp,
    times (1 - haircut) (measured: 60 s, 0.1%). With them the result is comparable with the market
    price at that moment; without them it shows a steady -0.1% that is not a spike.
    """
    if coin_units <= 0:
        return []
    latest: dict[float, float] = {}     # several records can share a time: the last one is right
    for rec in records:
        for e in rec.get("snapshot") or []:
            if str(e.get("id")) == str(team_id):
                try:
                    value = float(e.get("latestBaseCurrencyBalance"))
                except (TypeError, ValueError):
                    continue
                latest[parse_iso(rec["createdAt"]) + lag_s] = (value - usd) / coin_units / (1.0 - haircut)
    out = sorted(latest.items())
    return out


def compare_with_market(implied: list[tuple[float, float]], market_times: np.ndarray, market_prices: np.ndarray,
                        threshold: float = 0.003) -> dict[str, Any]:
    """How far each implied valuation price was from the market price that minute."""
    rows = []
    for t, p in implied:
        i = np.searchsorted(market_times, t, side="right") - 1
        if i < 0 or t - market_times[i] > 300:
            continue
        rows.append((t, p, float(market_prices[i]), p / float(market_prices[i]) - 1.0))
    devs = [r[3] for r in rows]
    return {
        "rows": rows,
        "snapshots": len(rows),
        "spiked": sum(d > threshold for d in devs),
        "median_dev": float(np.median(devs)) if devs else float("nan"),
    }


def last_live_trade(path: str) -> datetime | None:
    """Time of our most recent live order, loan or repayment in logs/trades.csv."""
    if not os.path.exists(path):
        return None
    last = None
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("mode") == "LIVE" and row.get("status") == "ok":
                last = row.get("time")
    return datetime.fromisoformat(last) if last else None
