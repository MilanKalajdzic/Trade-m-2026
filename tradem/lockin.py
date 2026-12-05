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
