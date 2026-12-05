"""The lock-in strategy: finish just above $1,000,000 and stay there.

Rule (stateless, so a restart never loses track):
- In cash at or below $1,000,000 (the start of a round): buy the risk asset (ETH).
- Holding ETH: as soon as our value reaches $1,000,000 plus the cost of selling (plus a small
  buffer), sell everything.
- In cash above $1,000,000: we are locked in. Stay in cash for the rest of the round.

Why it works: a price path touches a level slightly above where it starts far more often than it
finishes above it. Many teams never trade and sit at exactly $1,000,000, and the average active
team loses money to fees and bad timing, so the end-of-round cutoff tends to sit near $1M.

Backtest, 285 historical 5-day rounds, ties at $1M counted against us (docs/RESEARCH.md):
  mostly idle field, top 20 of 60: 89.5% (buy ETH and hold: 48.4%, cash: 0%)
  mostly idle field, top 3 of 20:  47.0% (38.6%, 0%)
  more active field, top 20 of 60: 46.3% (37.9%, 32.6%)
  more active field, top 3 of 20:  31.9% (24.2%, 0%)
It matched or beat the Monte Carlo optimizer in every setup we compared. A "dynamic" version
that chased the current K-th best team did much worse (it bought back in too often).
"""
from __future__ import annotations

from .config import FEE, START_VALUE


def lock_level(start_value: float = START_VALUE, fee: float = FEE, buffer: float = 0.0005) -> float:
    """Value at which we sell: after paying the selling fee we are still above start_value."""
    return start_value * (1.0 + fee + buffer)


def lockin_target(my_value: float, current: tuple[float, float], *, start_value: float = START_VALUE,
                  fee: float = FEE, buffer: float = 0.0005,
                  risk: tuple[float, float] = (0.0, 1.0)) -> tuple[tuple[float, float] | None, str]:
    """(target weights, or None for no change; reason)."""
    level = lock_level(start_value, fee, buffer)
    in_cash = abs(current[0]) + abs(current[1]) < 0.02
    if in_cash:
        if my_value > start_value:
            return None, f"locked in at ${my_value:,.2f} (above ${start_value:,.0f}): staying in cash"
        return risk, f"in cash at ${my_value:,.2f}, not above ${start_value:,.0f}: buy and wait to lock in"
    if my_value >= level:
        return (0.0, 0.0), f"value ${my_value:,.2f} reached the lock level ${level:,.2f}: sell everything"
    return None, f"holding until ${level:,.2f} (now ${my_value:,.2f}, {my_value / level - 1:+.2%})"


def aggressive_target(my_value: float, current: tuple[float, float], *, lock_gain: float = 0.0025,
                      multiplier: float = 0.0, floor_gain: float = 0.0005, start_value: float = START_VALUE,
                      cap: float = 1.0, band: float = 0.05,
                      risk: tuple[float, float] = (0.0, 1.0)) -> tuple[tuple[float, float] | None, str]:
    """Chase, then protect (CPPI). Stateless, like lockin_target.

    Chase: below the target start_value * (1 + lock_gain), hold the risk asset fully.
    Protect: once the target is reached, hold multiplier * (value - floor) of the risk asset,
    capped at `cap` of the portfolio, where floor = start_value * (1 + floor_gain) sits just above
    the idle teams' $1M wall. If the market falls, exposure shrinks before we reach the floor; if it
    rises, exposure grows. multiplier 0 is the plain lock-in (all cash once the target is reached).
    """
    level = start_value * (1.0 + lock_gain)
    floor = start_value * (1.0 + floor_gain)
    exposure = abs(current[0]) + abs(current[1])
    protect = my_value >= level or (exposure < 0.9 and my_value > start_value)
    if not protect:
        if exposure >= 0.98:
            return None, f"chasing: holding until ${level:,.2f} (now ${my_value:,.2f}, {my_value / level - 1:+.2%})"
        return risk, f"chasing: below ${level:,.2f}, buy the risk asset"
    target = min(cap, max(0.0, multiplier * (my_value - floor) / my_value)) if my_value > 0 else 0.0
    weights = (risk[0] * target, risk[1] * target)
    label = f"protecting ${floor:,.0f}: target {target:.0%} in the risk asset (now {exposure:.0%})"
    if target == 0.0 and exposure > 0.02:
        return weights, label + ": sell everything"
    if abs(target - exposure) >= band or (target >= cap and exposure < cap - 0.02):
        return weights, label + ": rebalance"
    return None, label
