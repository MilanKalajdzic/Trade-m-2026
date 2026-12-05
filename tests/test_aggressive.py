import pytest

from tradem.lockin import aggressive_target, lockin_target


def test_multiplier_zero_matches_the_plain_lock_in():
    for value, cur in [(1_000_000.0, (0, 0)), (998_000.0, (0, 1)), (1_002_600.0, (0, 1)), (1_000_400.0, (0, 0))]:
        a, _ = aggressive_target(value, cur, lock_gain=0.0025, multiplier=0.0)
        b, _ = lockin_target(value, cur, fee=0.002)
        same = a == b or (a is not None and b is not None and sum(a) == sum(b) == 0.0)
        assert same, (value, cur, a, b)


def test_chase_until_the_target_then_protect_the_floor():
    target, why = aggressive_target(1_010_000.0, (0.0, 1.0), lock_gain=0.02, multiplier=10)
    assert target is None and "chasing" in why
    # target reached at +2%: hold 10 x (value - floor), floor at $1,000,500
    target, why = aggressive_target(1_020_500.0, (0.0, 1.0), lock_gain=0.02, multiplier=10)
    assert target[1] == pytest.approx(10 * (1_020_500 - 1_000_500) / 1_020_500)
    # the market falls: exposure shrinks toward zero at the floor
    target, _ = aggressive_target(1_002_000.0, (0.0, 0.19), lock_gain=0.02, multiplier=10)
    assert target[1] == pytest.approx(10 * 1_500 / 1_002_000)
    target, why = aggressive_target(1_000_300.0, (0.0, 0.05), lock_gain=0.02, multiplier=10)
    assert target == (0.0, 0.0) and "sell everything" in why


def test_small_changes_inside_the_band_do_not_trade():
    target, _ = aggressive_target(1_020_500.0, (0.0, 0.18), lock_gain=0.02, multiplier=10, band=0.05)
    assert target is None


def test_start_of_round_and_below_the_wall_chase():
    target, why = aggressive_target(1_000_000.0, (0.0, 0.0), lock_gain=0.03, multiplier=10)
    assert target == (0.0, 1.0) and "chasing" in why
    target, _ = aggressive_target(995_000.0, (0.0, 0.0), lock_gain=0.03, multiplier=10)
    assert target == (0.0, 1.0)
