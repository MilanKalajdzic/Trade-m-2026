"""Safety guards for a bot left alone for five days (lessons from RITC, Dec 2026).

Every guard here starts in OBSERVATION mode: it only writes what it would have done to
logs/guards.jsonl and tells us once. Blocking is switched on by a person after reading those
records (`--guards enforce` or TRADEM_GUARDS=enforce). A switched-off bot is close to last place,
so even in enforce mode the reactions are soft: no NEW risk for a while, reducing risk stays allowed.

- ErrorTracker: the same error in three separate attempts within 30 minutes means a broken part, not bad
  luck (one outage over several cycles is one attempt; deliberate refusals such as the STOP file do not count).
- TradeBreaker: a trade that loses far more than its cost (a bug, a stale price, a wrong size),
  or the position flipping back and forth (an oscillating plan), pauses new risk for an hour.
- restart_gate: more than 5 live starts an hour (a crash loop can repeat a bad trade): no new risk for the
  rest of that hour. It never delays the start, so the nightly close of a short still happens.
- SingleInstance: a second live copy of the bot on the same account (both would trade).
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

OBSERVE, ENFORCE = "observe", "enforce"


def guard_mode(value: str | None = None) -> str:
    v = (value or os.environ.get("TRADEM_GUARDS") or OBSERVE).strip().lower()
    return ENFORCE if v == ENFORCE else OBSERVE


def record(log_dir: str, guard: str, decision: str, detail: str, mode: str, **extra: Any) -> None:
    """One line per guard decision in logs/guards.jsonl (never raises)."""
    try:
        os.makedirs(log_dir, exist_ok=True)
        row = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "guard": guard, "decision": decision,
               "mode": mode, "detail": detail, **extra}
        with open(os.path.join(log_dir, "guards.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")
    except Exception:
        pass


# Refusals the bot makes on purpose: they are the guards working, not a broken part.
DELIBERATE = ("kill switch is on", "daily trade budget reached", "price stayed away from the market",
              "price is below the market", "price is spiked above the market")


def deliberate(exc: BaseException) -> bool:
    return any(text in str(exc) for text in DELIBERATE)


def error_key(exc: BaseException) -> str:
    """The same failure gets the same key even when numbers in the message differ."""
    msg = re.sub(r"\d+(\.\d+)?", "#", str(exc))[:120]
    return f"{type(exc).__name__}: {msg}"


@dataclass
class ErrorTracker:
    """Counts attempts, not cycles: errors with no successful cycle between them are one episode
    (an API outage over three one-minute cycles is one failure, not three)."""
    limit: int = 3
    window_s: float = 1800.0
    seen: dict = field(default_factory=dict)
    open: set = field(default_factory=set)      # keys failing since the last successful cycle

    def ok(self) -> None:
        """A cycle got through (the account was read): the next error starts a new episode."""
        self.open.clear()

    def add(self, exc: BaseException, now: float) -> tuple[str, int]:
        """Record an error; returns (its key, in how many separate episodes it happened in the window).
        Deliberate refusals (deliberate()) count 0."""
        key = error_key(exc)
        times = [t for t in self.seen.get(key, []) if now - t <= self.window_s]
        if deliberate(exc):
            return key, 0
        if key not in self.open:
            times.append(now)
            self.open.add(key)
        self.seen[key] = times
        return key, len(times)

    def tripped(self, count: int) -> bool:
        return count >= self.limit


@dataclass
class TradeBreaker:
    """Catastrophes, not noise: a single trade that loses more than `bad_loss` of our value beyond
    its expected cost, two such trades in a day, or `max_switches` changes of position in
    `switch_window_s`. Market moves during a trade are noise and stay below these levels."""
    bad_loss: float = 0.01          # of our value, beyond the expected cost of the trade
    big_loss: float = 0.03          # one trade this bad trips at once
    max_switches: int = 5
    switch_window_s: float = 7200.0
    pause_s: float = 3600.0
    bad: list = field(default_factory=list)
    switches: list = field(default_factory=list)
    until: float = 0.0
    reason: str = ""

    def trade(self, before: float, after: float, notional: float, now: float, cost: float = 0.003) -> str | None:
        """Our value just before and after a trade. Returns why it tripped, or None."""
        if before <= 0 or after <= 0:
            return None
        loss = (before - after - cost * abs(notional)) / before
        if loss <= self.bad_loss:
            return None
        self.bad = [t for t in self.bad if now - t <= 86400.0] + [now]
        if loss >= self.big_loss or len(self.bad) >= 2:
            return self._trip(now, f"a trade lost {loss:.2%} of our value beyond its cost "
                                   f"({len(self.bad)} such trade(s) in 24h)")
        return None

    def switch(self, now: float) -> str | None:
        self.switches = [t for t in self.switches if now - t <= self.switch_window_s] + [now]
        if len(self.switches) >= self.max_switches:
            return self._trip(now, f"{len(self.switches)} changes of position in "
                                   f"{self.switch_window_s / 3600:.0f}h (the plan may be oscillating)")
        return None

    def _trip(self, now: float, why: str) -> str:
        self.until, self.reason = now + self.pause_s, why
        return why

    def blocks_new_risk(self, now: float) -> bool:
        return now < self.until


def restart_gate(log_dir: str, mode: str, *, max_starts: int = 5, window_s: float = 3600.0,
                 now: Callable[[], float] = time.time, out: Callable[[str], None] = print) -> tuple[float, str]:
    """Note this start. With max_starts already in the last window_s, returns (seconds until the window
    clears, message); the caller holds back new risk that long (enforce) or only reports (observe).
    It never delays the start: a bot that sleeps would miss the nightly close of a short."""
    path = os.path.join(log_dir, "starts.jsonl")
    t = now()
    starts: list[float] = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    starts.append(float(json.loads(line)["t"]))
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    recent = sorted(s for s in starts if t - s <= window_s)
    hold, msg = 0.0, ""
    if len(recent) >= max_starts:
        hold = max(0.0, recent[-max_starts] + window_s - t)
        msg = (f"{len(recent) + 1} live starts in the last {window_s / 3600:.0f}h (limit {max_starts}): "
               + (f"no new risk for {hold / 60:.0f} min (closing and reducing still allowed)" if mode == ENFORCE
                  else f"observation only (enforce would hold back new risk for {hold / 60:.0f} min)"))
        out("!! Restart limit: " + msg)
        record(log_dir, "restart", "hold new risk" if mode == ENFORCE else "would hold new risk", msg, mode)
    try:
        os.makedirs(log_dir, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": now()}) + "\n")
    except OSError:
        pass
    return hold, msg


class SingleInstance:
    """An OS lock on a file: released by the system when the process dies, so a crash never leaves
    a stale lock. (No PID checks: on Windows os.kill(pid, 0) would terminate that process.)"""

    def __init__(self, path: str):
        self.path = path
        self.fh = None

    def acquire(self) -> bool:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        fh = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self.fh = fh
        return True

    def release(self) -> None:
        if self.fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        self.fh.close()
        self.fh = None
