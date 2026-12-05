"""Compare the platform's price with the real market (Coinbase) over a few minutes.

No trades: it only reads prices. It tells us how often the platform's price spikes away
from the market, by how much, and for how long, which is what the price guard has to handle.
"""
from __future__ import annotations

import csv
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import median
from typing import Any, Callable


@dataclass
class Sample:
    t: float
    coin: str
    platform: float
    market: float

    @property
    def dev(self) -> float:
        return self.platform / self.market - 1.0


def episodes(samples: list[Sample], threshold: float, above: bool) -> list[tuple[float, float, float]]:
    """Runs of consecutive samples beyond the threshold: (start time, duration in s, worst deviation)."""
    out, start, last, worst = [], None, None, 0.0
    for s in samples:
        hit = s.dev > threshold if above else s.dev < -threshold
        if hit:
            if start is None:
                start, worst = s.t, s.dev
            worst = max(worst, s.dev) if above else min(worst, s.dev)
            last = s.t
        elif start is not None:
            out.append((start, last - start, worst))
            start = None
    if start is not None:
        out.append((start, last - start, worst))
    return out


def summarize(samples: list[Sample], threshold: float = 0.003) -> dict[str, dict]:
    report = {}
    for coin in sorted({s.coin for s in samples}):
        xs = [s for s in samples if s.coin == coin]
        devs = [s.dev for s in xs]
        up, down = episodes(xs, threshold, True), episodes(xs, threshold, False)
        report[coin] = {
            "samples": len(xs),
            "minutes": (xs[-1].t - xs[0].t) / 60.0 if len(xs) > 1 else 0.0,
            "median_dev": median(devs),
            "share_above": sum(d > threshold for d in devs) / len(devs),
            "share_below": sum(d < -threshold for d in devs) / len(devs),
            "episodes_above": len(up),
            "episodes_below": len(down),
            "typical_episode_s": median([e[1] for e in up + down]) if up + down else 0.0,
            "max_dev": max(devs),
            "min_dev": min(devs),
        }
    return report


def describe(report: dict[str, dict], threshold: float = 0.003) -> list[str]:
    lines = []
    for coin, r in report.items():
        lines.append(f"{coin}: {r['samples']} samples over {r['minutes']:.1f} min, platform vs market median {r['median_dev']:+.3%}")
        lines.append(f"   above +{threshold:.1%}: {r['share_above']:.0%} of the time ({r['episodes_above']} spikes); "
                     f"below -{threshold:.1%}: {r['share_below']:.0%} ({r['episodes_below']} dips); "
                     f"a spike lasts about {r['typical_episode_s']:.0f}s; range {r['min_dev']:+.2%} to {r['max_dev']:+.2%}")
    return lines


def run(client: Any, market: Callable[[str], float], minutes: float, interval_s: float = 5.0,
        coins: tuple[str, ...] = ("BTC", "ETH"), threshold: float = 0.003, path: str = "logs/price_check.csv",
        out: Callable[[str], None] = print, clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep) -> list[Sample]:
    samples: list[Sample] = []
    end = clock() + minutes * 60.0
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["time", "coin", "platform", "market", "deviation"])
        while clock() < end:
            for coin in coins:
                try:
                    s = Sample(clock(), coin, float(client.rate(coin)), float(market(coin)))
                except Exception as exc:
                    out(f"  ({coin}: could not read a price: {exc})")
                    continue
                samples.append(s)
                w.writerow([datetime.fromtimestamp(s.t, timezone.utc).isoformat(), coin, s.platform, s.market, f"{s.dev:.6f}"])
                if abs(s.dev) > threshold:
                    out(f"  {datetime.fromtimestamp(s.t):%H:%M:%S} {coin}: platform ${s.platform:,.2f} vs market "
                        f"${s.market:,.2f} ({s.dev:+.2%})")
            fh.flush()
            sleep(interval_s)
    return samples
