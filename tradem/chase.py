"""Chase-and-lock controller that `watch` runs: long or short, with its state saved to disk.

Chase: hold the risk position (long ETH, or short ETH with a loan) until our value reaches
start * (1 + lock_gain). Lock: then go to cash and stay there for the rest of the round.

Shorts pay 1% interest at every 00:00 UTC (01:00 Polish time, after the platform's 23:50 UTC
loan-payment job), so a short is closed shortly before 00:50 Polish time and opened again after
01:00 ("rolling"). "Midnight" below means that nightly charge (shorts.next_loan_charge). Being in cash right after such a roll looks
exactly like being locked in, which is why the mode (chase or locked) is kept in a state file.

Backtest (docs/RESEARCH.md section 7, loan fee 0 as measured in practice): short lock beat long lock
in every field we simulated. Finals, chance of 1st place, worst field / average over four fields:
short +5%: 16.8% / 34.1%; long +5%: 11.2% / 13.9%; long +0.25%: 1.1% / 14.6%.
Elimination, chance of top 20: short +0.25%: 55.1% / 63.7%; long +0.25%: 44.9% / 57.5%.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from .config import FEE, START_VALUE

ROLL_BEFORE_MIN = 20.0     # close a short this many minutes before the nightly charge (00:30 Polish time)
LAST_NIGHT_ROLL_BEFORE_MIN = 8.0    # a round's last night: close at 23:52, after the 23:50 valuation
REOPEN_AFTER_MIN = 20.0    # open it again this long after the charge starts (00:10 UTC, 10 min after the interest)


@dataclass
class ChaseState:
    round_name: str
    round_end: str          # ISO time; a state from an ended round is discarded
    mode: str = "chase"     # chase or locked
    locked_value: float | None = None
    locked_at: str | None = None


def load_state(path: str, round_name: str, round_end: datetime, now: datetime | None = None) -> ChaseState:
    now = now or datetime.now(timezone.utc)
    fresh = ChaseState(round_name, round_end.isoformat())
    if not os.path.exists(path):
        return fresh
    try:
        with open(path) as fh:
            st = ChaseState(**json.load(fh))
    except (ValueError, TypeError):
        return fresh
    if st.round_name != round_name or now > datetime.fromisoformat(st.round_end):
        return fresh
    return st


def save_state(path: str, state: ChaseState) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as fh:
        json.dump(asdict(state), fh, indent=2)


def lock_value(lock_gain: float, start_value: float = START_VALUE, fee: float = FEE, buffer: float = 0.0005) -> float:
    """Where we lock in. Never below the level where selling still leaves us above start_value."""
    return start_value * (1.0 + max(lock_gain, fee + buffer))


def refresh_state(state: ChaseState, now: datetime, round_start: datetime) -> bool:
    """Forget a lock made before the round started (practice trading). Returns True if reset."""
    if state.mode == "locked" and state.locked_at and now >= round_start \
            and datetime.fromisoformat(state.locked_at) < round_start:
        state.mode, state.locked_value, state.locked_at = "chase", None, None
        return True
    return False


def roll_before(now: datetime, round_end: datetime, minutes_to_midnight: float) -> float:
    """Minutes before the nightly loan charge at which a short is closed.

    On a round's last night (the round ends before the next charge) the short is kept through the
    23:50 valuation (the organizers confirmed the final ranking subtracts loans) and closed
    LAST_NIGHT_ROLL_BEFORE_MIN minutes before the round's end, i.e. at 23:52. Since the charge is
    later than the round's end, that is (charge - end) + 8 minutes before the charge.
    """
    to_end = (round_end - now).total_seconds() / 60.0
    if now <= round_end and to_end < minutes_to_midnight + 1.0:
        return max(minutes_to_midnight - to_end, 0.0) + LAST_NIGHT_ROLL_BEFORE_MIN
    return ROLL_BEFORE_MIN


def decide(state: ChaseState, value: float, eth_exposure: float, *, direction: str, lock_gain: float,
           minutes_to_midnight: float, start_value: float = START_VALUE, fee: float = FEE,
           round_over: bool = False, roll_before_min: float = ROLL_BEFORE_MIN) -> tuple[str, str]:
    """(action, reason). Actions: hold, enter, lock, roll_close, wait.

    eth_exposure: net ETH value over portfolio value (negative when short). BTC is not used.
    round_over: the round has ended; close any short (the platform's leaderboard ignores open loans,
    so a loan must never be open at a valuation that counts) and open nothing new.
    """
    level = lock_value(lock_gain, start_value, fee)
    in_position = eth_exposure >= 0.9 if direction == "long" else eth_exposure <= -0.9
    flat = abs(eth_exposure) < 0.02
    if round_over:
        if eth_exposure < -0.02:
            return "roll_close", "round over: close the short"
        return "wait", "round over: no new positions until the next round"
    if state.mode == "locked":
        if not flat:
            return "lock", f"locked in earlier, but a position is open: back to cash"
        return "hold", f"locked in at ${state.locked_value or value:,.2f}: staying in cash"
    if value >= level:
        return "lock", f"value ${value:,.2f} reached the target ${level:,.2f}: lock in (cash)"
    if direction == "short":
        if minutes_to_midnight <= roll_before_min:
            if not flat:
                return "roll_close", f"midnight in {minutes_to_midnight:.0f} min: close the short (1% loan interest at 01:00 Polish time)"
            return "wait", "too close to midnight to open a short"
        if minutes_to_midnight > 24 * 60 - REOPEN_AFTER_MIN:
            return "wait", "just after midnight: waiting a few minutes before opening the short again"
    if in_position:
        return "hold", f"chasing ({direction}): holding until ${level:,.2f} (now ${value:,.2f}, {value / level - 1:+.2%})"
    return "enter", f"chasing ({direction}): open the position, target ${level:,.2f}"
