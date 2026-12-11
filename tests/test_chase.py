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
    (999_000, 0.0, "short", 24 * 60 - 15, "chase", "wait"),      # 15 min after the charge starts (00:05 UTC)
    (999_000, 0.0, "short", 24 * 60 - 25, "chase", "enter"),     # 25 min after (01:15 Polish time): reopen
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


def test_round_over_closes_shorts_and_opens_nothing():
    action, _ = chase.decide(st(), 990_000, -0.97, direction="short", lock_gain=0.05, minutes_to_midnight=600,
                             fee=0.002, round_over=True)
    assert action == "roll_close"
    action, why = chase.decide(st(), 1_000_000, 0.0, direction="short", lock_gain=0.05, minutes_to_midnight=600,
                               fee=0.002, round_over=True)
    assert action == "wait" and "round over" in why


def test_a_practice_lock_is_forgotten_when_the_round_starts():
    start = datetime(2026, 12, 7, 0, 0, tzinfo=CET)
    s = st("locked")
    s.locked_at = (start - timedelta(days=1)).isoformat()
    assert not chase.refresh_state(s, start - timedelta(minutes=1), start)     # still practice
    assert chase.refresh_state(s, start + timedelta(minutes=1), start) and s.mode == "chase"
    s2 = st("locked")
    s2.locked_at = (start + timedelta(hours=5)).isoformat()                    # a real lock stays
    assert not chase.refresh_state(s2, start + timedelta(hours=6), start) and s2.mode == "locked"


def test_last_night_closes_at_2352_other_nights_at_0030():
    from tradem.shorts import minutes_to_midnight
    end = datetime(2026, 12, 11, 23, 59, 59, tzinfo=CET)
    last = datetime(2026, 12, 11, 23, 30, tzinfo=CET)
    mins = minutes_to_midnight(last)                       # 80: the charge is at 00:50 Polish time
    assert mins == pytest.approx(80)
    roll = chase.roll_before(last, end, mins)
    at_2352 = minutes_to_midnight(datetime(2026, 12, 11, 23, 52, tzinfo=CET))
    at_2351 = minutes_to_midnight(datetime(2026, 12, 11, 23, 51, tzinfo=CET))
    assert at_2352 <= roll < at_2351                        # the last night closes at 23:52
    assert chase.roll_before(last - timedelta(days=1), end, mins) == 20.0          # other nights: 00:30
    assert chase.roll_before(end + timedelta(minutes=5), end, 45.0) == 20.0        # round over: no change
    # 10 minutes to midnight (23:50, the valuation): an ordinary night has closed, the last night still holds.
    for roll, expected in ((20.0, "roll_close"), (8.0, "hold")):
        action, _ = chase.decide(st(), 999_000, -0.97, direction="short", lock_gain=0.0025,
                                 minutes_to_midnight=10, fee=0.002, roll_before_min=roll)
        assert action == expected
    action, _ = chase.decide(st(), 999_000, -0.97, direction="short", lock_gain=0.0025,
                             minutes_to_midnight=8, fee=0.002, roll_before_min=8.0)
    assert action == "roll_close"
