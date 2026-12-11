"""What `watch` should do each cycle. A pure function, so it can be tested without a market."""
from __future__ import annotations

from dataclasses import dataclass

from .tournament import Allocation


@dataclass
class Settings:
    auto: bool = False            # may trade
    auto_cover: bool = False      # may close shorts before midnight even without auto
    allow_short: bool = False     # may open shorts
    min_edge: float = 0.05        # required gain in P(top K) over holding
    cooldown_min: float = 60.0    # minutes between trades
    urgent_edge: float = 0.15     # a gain this big ignores the cooldown (e.g. locking in above the cutoff)
    guard_min: float = 20.0       # close shorts this many minutes before midnight
    no_new_short_min: float = 120.0   # do not open shorts this close to midnight


@dataclass
class Action:
    kind: str          # none, alert, cover, rebalance, cover_then_rebalance, open_short
    target: Allocation | None
    reason: str


def sleep_seconds(interval: float, has_loan: bool, minutes_to_midnight: float, guard_min: float) -> float:
    """How long watch sleeps: its normal interval, but it wakes up in time to close a short."""
    if not has_loan:
        return interval
    until_guard = (minutes_to_midnight - guard_min) * 60.0
    if until_guard <= 0:
        return min(interval, 60.0)   # inside the guard window: retry every minute
    return max(30.0, min(interval, until_guard + 5.0))


def decide(best: Allocation, gain: float, has_loan: bool, minutes_to_midnight: float,
           minutes_since_trade: float, s: Settings, current: Allocation | None = None) -> Action:
    if has_loan and minutes_to_midnight <= s.guard_min:
        why = f"short open {minutes_to_midnight:.0f} min before midnight: 1% loan interest at 01:00 Polish time"
        return Action("cover" if (s.auto or s.auto_cover) else "alert", None, why)
    if current is not None and abs(best.w_btc - current.w_btc) + abs(best.w_eth - current.w_eth) < 0.02:
        plan = f" (plan: {best.name})" if best.lock_at else ""
        return Action("none", None, "already in the best position" + plan)
    if not s.auto:
        return Action("none", None, "advice only (auto-trading off)")
    if gain < s.min_edge:
        return Action("none", None, f"best beats holding by {gain:+.1%}, below the {s.min_edge:.0%} bar")
    if minutes_since_trade < s.cooldown_min and gain < s.urgent_edge:
        return Action("none", None, f"cooldown: last trade {minutes_since_trade:.0f} min ago")
    if best.is_long_only:
        kind = "cover_then_rebalance" if has_loan else "rebalance"
        return Action(kind, best, f"{best.name}: {gain:+.1%} chance vs holding")
    if not s.allow_short:
        return Action("none", None, "best position is a short but shorts are not allowed")
    if has_loan:
        return Action("none", None, "already short (one loan at a time)")
    if minutes_to_midnight < s.no_new_short_min:
        return Action("none", None, "too close to midnight to open a new short")
    return Action("open_short", best, f"{best.name}: {gain:+.1%} chance vs holding")
