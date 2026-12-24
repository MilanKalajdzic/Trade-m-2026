"""See the Bellman controller think: the position its plan picks for every account value and hour.

A solved plan (tradem.bellman.Plan) is a lookup table over (hour, our value, ETH's move since the
solve, position held). This cuts a value x hour slice out of it, for `python bot.py demo` (as text)
and for the README's chart (docs/img/make_charts.py).
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from .bellman import Plan, position_name
from .config import START_VALUE

SYMBOLS = {-0.97: "S", -0.5: "s", 0.0: ".", 0.5: "l", 1.0: "L"}
LEGEND = "S short   s half short   . cash   l half long   L long"


def policy_grid(plan: Plan, gains: Sequence[float], hours: Sequence[int], *, eth_move: float = 0.0,
                held: float = 0.0, start_value: float = START_VALUE) -> np.ndarray:
    """ETH weight the plan wants, shape (len(gains), len(hours)).

    gains: our value relative to start_value (0.02 = 2% up); hours: hours after the solve;
    eth_move: ETH's move since the solve; held: the position we come from.
    """
    current = plan.exposures.index(held)
    price = plan.eth0 * (1.0 + eth_move)
    return np.array([[plan.exposures[plan.action(h, start_value * (1.0 + g), price, current)] for h in hours]
                     for g in gains])


def text_map(plan: Plan, gains: Sequence[float], *, columns: int = 60, eth_move: float = 0.0,
             held: float = 0.0, start_value: float = START_VALUE) -> str:
    """The slice as text, best value on top, time running to the right."""
    hours = np.unique(np.linspace(0, plan.hours - 1, min(columns, plan.hours)).astype(int))
    grid = policy_grid(plan, gains, hours, eth_move=eth_move, held=held, start_value=start_value)
    lines = [f"{g:>+7.1%}  " + "".join(SYMBOLS.get(float(e), "?") for e in row) for g, row in zip(gains, grid)]
    end = f"{plan.hours}h left"
    lines.append(" " * 9 + end + "end".rjust(max(len(hours) - len(end), 4)))
    return "\n".join(lines) + f"\n\n{LEGEND}   (coming from {position_name(held)})"
