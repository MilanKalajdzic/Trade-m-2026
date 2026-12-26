"""What the Bellman controller wanted, and why: logs/plans.jsonl, one JSON object per line.

"plan" rows, at every re-plan: the chance of the goal for each position, the bar to beat, and what the
rivals seem to hold. "step" rows, only when the bot changes its mind: switch, hold, wait or close a
short, with the reason. Together with trades.csv this shows what the bot did and why. Rivals appear
only as counts and averages, never by name or id. Writing never raises: a full disk must not stop a trade.
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone

import numpy as np

from .bellman import position_name

log = logging.getLogger(__name__)

FILE = "plans.jsonl"
CASH_BAND = 0.05          # a team whose coins are within 5% of its value counts as in cash


def _num(x, digits: int = 4):
    """A plain number for JSON, or None for a missing one."""
    return round(float(x), digits) if x is not None and math.isfinite(float(x)) else None


def _bar(m, cut) -> dict | None:
    """The value that just makes the goal at the end, over the simulated paths; None if any value does."""
    if cut is None:
        return None
    m, cut = np.asarray(m, float), np.asarray(cut, float)
    low, high = np.quantile(m, [1 / 3, 2 / 3])
    p10, median, p90 = np.quantile(cut, [0.1, 0.5, 0.9])
    return {"p10": _num(p10, 0), "median": _num(median, 0), "p90": _num(p90, 0),
            "if_eth_falls": _num(np.median(cut[m <= low]), 0),            # the worst third of ETH's moves
            "if_eth_flat": _num(np.median(cut[(m >= low) & (m <= high)]), 0),
            "if_eth_rises": _num(np.median(cut[m >= high]), 0)}


def _field(field, value: float) -> dict:
    net = [c.w_btc + c.w_eth for c in field]
    return {"teams": len(field), "cash": sum(abs(x) <= CASH_BAND for x in net), "long": sum(x > CASH_BAND for x in net),
            "short": sum(x < -CASH_BAND for x in net), "above_us": sum(c.value > value for c in field),
            "average_eth": _num(np.mean([c.w_eth for c in field])) if field else None,
            "average_btc": _num(np.mean([c.w_btc for c in field])) if field else None}


def plan_row(plan, value: float, eth_price: float, *, held: int, best: int, goal: int, hours: int, field, m, cut,
             rank, teams, vol_day: float) -> dict:
    """One plan as a JSON-ready dict. held, best: indexes into plan.exposures."""
    names = [position_name(e) for e in plan.exposures]
    return {"goal": goal, "hours_left": hours, "value": _num(value, 2), "rank": rank, "teams": teams,
            "eth_price": _num(eth_price, 2), "eth_vol_day": _num(vol_day), "held": names[held], "best": names[best],
            "chances": {n: _num(c) for n, c in zip(names, plan.chances(value, eth_price))},
            "bar": _bar(m, cut), "field": _field(field, value)}


class PlanLog:
    def __init__(self, log_dir: str, mode: str, round_name: str = ""):
        self.path, self.mode, self.round = os.path.join(log_dir, FILE), mode, round_name
        self._last, self._said = None, set()

    def _write(self, kind: str, row: dict) -> None:
        head = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": kind, "round": self.round,
                "mode": self.mode}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({**head, **row}, allow_nan=False) + "\n")

    def plan(self, *args, **kwargs) -> None:
        """Save a new plan; same arguments as plan_row."""
        try:
            self._write("plan", plan_row(*args, **kwargs))
        except Exception as exc:
            log.warning("could not save the plan: %s", exc)

    def step(self, step, eth_price: float, value: float, reason: str | None = None, held_back: str = "") -> None:
        """Save what the bot decided this minute, if it differs from the last minute.

        held_back: why a wanted switch was not made. Each reason is written once per decision.
        """
        decision = (self.round, step.action, step.target, step.current)
        if decision != self._last:
            self._last, self._said = decision, set()
        if held_back in self._said:
            return
        self._said.add(held_back)
        try:
            row = {"action": step.action, "held": position_name(step.current), "target": position_name(step.target),
                   "value": _num(value, 2), "eth_price": _num(eth_price, 2), "reason": reason or step.reason}
            self._write("step", {**row, "held_back": held_back} if held_back else row)
        except Exception as exc:
            log.warning("could not save the decision: %s", exc)
