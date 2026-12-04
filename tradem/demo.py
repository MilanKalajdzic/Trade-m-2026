"""A fake leaderboard driven by real BTC/ETH prices, to try the tools before the round starts.

Teams follow made-up strategies (cash, all BTC, all ETH, mixes; every fifth team switches
strategy for the last hour) on the last few hours of real Coinbase prices. The exposure estimator should recover their
true weights, which the demo prints next to its estimates.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from .client import iso_utc
from .market import Coinbase, price_asof

STRATEGIES = [
    ("Cash", 0.0, 0.0), ("All BTC", 1.0, 0.0), ("All ETH", 0.0, 1.0), ("Half BTC", 0.5, 0.0),
    ("Half ETH", 0.0, 0.5), ("60/40 BTC/ETH", 0.6, 0.4), ("30/70 BTC/ETH", 0.3, 0.7),
]


class DemoPlatform:
    """Answers the same calls as TradeMClient that the engine needs."""

    def __init__(self, cb: Coinbase, hours: float = 6.0, n_teams: int = 30, seed: int = 11, now: datetime | None = None):
        rng = np.random.default_rng(seed)
        end = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
        start = end - timedelta(hours=hours)
        self.times = np.arange(start.timestamp(), end.timestamp() + 1, 600.0)
        px = {}
        for coin in ("BTC", "ETH"):
            t, c = cb.closes(coin, start - timedelta(minutes=10), end, granularity=60)
            px[coin] = price_asof(t, c, self.times, max_gap=900)
        ok = np.isfinite(px["BTC"]) & np.isfinite(px["ETH"])
        self.times, self.btc, self.eth = self.times[ok], px["BTC"][ok], px["ETH"][ok]
        rb = self.btc[1:] / self.btc[:-1] - 1
        re = self.eth[1:] / self.eth[:-1] - 1
        self.truth: dict[str, tuple[float, float]] = {}
        values: dict[str, np.ndarray] = {}
        names: dict[str, str] = {}
        for i in range(n_teams):
            name, wb, we = STRATEGIES[i % len(STRATEGIES)]
            switch = i % 5 == 4   # every fifth team changes strategy for the last hour
            name2, wb2, we2 = STRATEGIES[(i + 3) % len(STRATEGIES)]
            v = np.empty(len(self.times))
            v[0] = 1_000_000 * (1 + rng.normal(0, 0.03))   # gains or losses before the window
            for k in range(len(rb)):
                a, b = (wb2, we2) if switch and k >= len(rb) - 6 else (wb, we)
                v[k + 1] = v[k] * (1 + a * rb[k] + b * re[k] + rng.normal(0, 1e-5))
            team_id = f"team-{i:02d}"
            names[team_id] = f"Demo {i:02d} {name}" + (f" then {name2}" if switch else "")
            values[team_id] = v
            self.truth[team_id] = (wb2, we2) if switch else (wb, we)
        self.me = "team-00"   # a cash team plays "us"
        names[self.me] = "Monte Carlo Casino (demo)"
        self.names, self.values = names, values

    def ranking_timeline(self, start, end):
        return [{"createdAt": iso_utc(datetime.fromtimestamp(t, tz=timezone.utc)),
                 "snapshot": [{"id": tid, "name": self.names[tid], "latestBaseCurrencyBalance": f"{v[k]:.2f}"}
                              for tid, v in self.values.items()]}
                for k, t in enumerate(self.times)]

    def ranking(self):
        latest = sorted(self.values.items(), key=lambda kv: -kv[1][-1])
        return [{"id": tid, "name": self.names[tid], "latestBaseCurrencyBalance": f"{v[-1]:.2f}"} for tid, v in latest]

    def prices_now(self) -> dict[str, float]:
        return {"BTC": float(self.btc[-1]), "ETH": float(self.eth[-1])}
