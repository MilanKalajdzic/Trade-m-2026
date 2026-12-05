import pytest

from tradem.lockin import lock_level, lockin_target


def test_start_of_round_buys_eth():
    target, why = lockin_target(1_000_000.0, (0.0, 0.0), fee=0.002)
    assert target == (0.0, 1.0) and "buy" in why


def test_holds_until_the_lock_level_then_sells():
    assert lock_level(fee=0.002) == pytest.approx(1_002_500.0)
    target, why = lockin_target(998_000.0, (0.0, 1.0), fee=0.002)
    assert target is None and "holding until $1,002,500" in why
    target, _ = lockin_target(1_002_600.0, (0.0, 1.0), fee=0.002)
    assert target == (0.0, 0.0)


def test_locked_in_cash_stays_and_selling_keeps_us_above_one_million():
    sold_at = 1_002_500.0 * (1 - 0.002)
    assert sold_at > 1_000_000.0
    target, why = lockin_target(sold_at, (0.0, 0.0), fee=0.002)
    assert target is None and "locked in" in why


def test_cash_below_one_million_buys_back():
    target, _ = lockin_target(997_000.0, (0.0, 0.0), fee=0.002)
    assert target == (0.0, 1.0)
