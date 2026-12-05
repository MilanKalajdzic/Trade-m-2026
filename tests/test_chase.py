from datetime import datetime, timedelta, timezone

import pytest

import bot
from tests.test_selftest import FakePlatform
from tests.test_watch import run_cycles
from tradem import chase
from tradem.config import CET


def st(mode="chase"):
    return chase.ChaseState("elimination", "2026-12-11T23:59:59+01:00", mode)


def test_lock_level_never_below_the_selling_cost():
    assert chase.lock_value(0.0, fee=0.002) == pytest.approx(1_002_500)
    assert chase.lock_value(0.05, fee=0.002) == pytest.approx(1_050_000)


@pytest.mark.parametrize("value,exposure,direction,mins,mode,expected", [
    (1_000_000, 0.0, "long", 600, "chase", "enter"),
    (1_000_000, 0.99, "long", 600, "chase", "hold"),
    (1_003_000, 0.99, "long", 600, "chase", "lock"),
    (1_000_000, 0.0, "short", 600, "chase", "enter"),
    (999_000, -0.97, "short", 600, "chase", "hold"),
    (999_000, -0.97, "short", 15, "chase", "roll_close"),        # 15 min to midnight
    (999_000, 0.0, "short", 15, "chase", "wait"),
    (999_000, 0.0, "short", 24 * 60 - 5, "chase", "wait"),       # 5 min after midnight
    (999_000, 0.0, "short", 24 * 60 - 15, "chase", "enter"),     # 15 min after midnight: reopen
    (1_003_000, -0.97, "short", 600, "chase", "lock"),
    (1_003_000, 0.0, "short", 600, "locked", "hold"),
    (1_003_000, -0.5, "short", 600, "locked", "lock"),
])
def test_decide(value, exposure, direction, mins, mode, expected):
    action, _ = chase.decide(st(mode), value, exposure, direction=direction, lock_gain=0.0025,
                             minutes_to_midnight=mins, fee=0.002)
    assert action == expected


def test_state_survives_restarts_but_not_a_new_round(tmp_path):
    path = str(tmp_path / "s.json")
    end = datetime(2026, 12, 11, 23, 59, 59, tzinfo=CET)
    s = chase.load_state(path, "elimination", end, now=end - timedelta(days=1))
    s.mode = "locked"
    chase.save_state(path, s)
    assert chase.load_state(path, "elimination", end, now=end - timedelta(hours=1)).mode == "locked"
    assert chase.load_state(path, "elimination", end, now=end + timedelta(seconds=1)).mode == "chase"
    assert chase.load_state(path, "final", end + timedelta(days=7), now=end - timedelta(hours=1)).mode == "chase"


def test_short_chase_rolls_at_midnight_then_locks_in(monkeypatch, tmp_path):
    p = FakePlatform(fee=0.001, loan_fee=0.0)
    clock = {"mins": 600.0}
    monkeypatch.setattr(bot, "minutes_to_midnight", lambda: clock["mins"])
    monkeypatch.setenv("TRADEM_DIRECTION", "short")
    seen = []

    def to_midnight(pl):          # after cycle 1 (short opened): 15 minutes before midnight
        seen.append(("opened", len([x for x in pl.loans_list if not x["closedAt"]])))
        clock["mins"] = 15.0

    def after_midnight(pl):       # after cycle 2 (rolled): 20 minutes after midnight
        seen.append(("rolled", len([x for x in pl.loans_list if not x["closedAt"]])))
        clock["mins"] = 24 * 60 - 20.0

    def eth_falls(pl):            # after cycle 3 (reopened): ETH drops 1%
        seen.append(("reopened", len([x for x in pl.loans_list if not x["closedAt"]])))
        pl.prices["ETH"] *= 0.99

    run_cycles(monkeypatch, tmp_path, p, [to_midnight, after_midnight, eth_falls, lambda pl: None])
    assert seen == [("opened", 1), ("rolled", 0), ("reopened", 1)]
    assert all(x["closedAt"] for x in p.loans_list)              # short closed at the lock
    value = p.bal["USD"] + p.bal["ETH"] * p.prices["ETH"]
    assert value > 1_000_000                                      # locked in above the wall
    assert '"mode": "locked"' in (tmp_path / "logs" / "chase_state.json").read_text()
