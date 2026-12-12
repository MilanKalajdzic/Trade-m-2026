from datetime import datetime

import numpy as np
import pytest

from tradem.config import CET
from tradem.events import EVENTS, events_between, extra_variance
from tradem.market import MarketStats
from tradem.signals import MAX_Z, ewma_vol, trend_score, view_from_score
from tradem.tournament import simulate_market


def path(drift_per_h, n=900, vol=0.005, seed=0):
    rng = np.random.default_rng(seed)
    return 50_000 * np.exp(np.cumsum(drift_per_h + vol * rng.standard_normal(n)))


def test_trend_score_sign_follows_the_trend():
    assert trend_score(path(+0.001)) > 1.0
    assert trend_score(path(-0.001)) < -1.0
    assert abs(trend_score(path(0.0, seed=3))) < 1.0


def test_ewma_vol_matches_the_true_volatility():
    assert ewma_vol(np.log(path(0.0, n=5000, vol=0.006)), halflife_h=2000) == pytest.approx(0.006, rel=0.05)


def test_views_are_lopsided_and_capped():
    up = view_from_score(+2.0, 0.008, 24)
    down = view_from_score(-2.0, 0.008, 24)
    assert up.expected_return > 0 > down.expected_return
    assert abs(up.expected_return) > abs(down.expected_return)   # uptrends continue more reliably
    huge = view_from_score(+50.0, 0.008, 24)
    assert huge.z == MAX_Z
    assert view_from_score(-2.0, 0.008, 0).expected_return == 0.0


def test_events_inside_the_horizon():
    before_fomc = datetime(2026, 12, 9, 12, 0, tzinfo=CET)
    names = [e.name for e in events_between(before_fomc, 12)]
    assert names == ["FOMC rate decision"]
    assert len(events_between(before_fomc, 48)) == 2
    vb, ve = extra_variance(before_fomc, 12)
    assert vb == pytest.approx(EVENTS[0].move_btc ** 2)
    assert extra_variance(datetime(2026, 12, 12, tzinfo=CET), 24) == (0.0, 0.0)


def test_event_variance_widens_the_simulation():
    stats = MarketStats(0.008, 0.009, 0.85)
    rb0, _ = simulate_market(100_000, 6, stats, rng=np.random.default_rng(1))
    rb1, _ = simulate_market(100_000, 6, stats, extra_var=(0.0166 ** 2, 0.0178 ** 2), rng=np.random.default_rng(1))
    expected = np.sqrt(0.008 ** 2 * 6 + 0.0166 ** 2) / np.sqrt(0.008 ** 2 * 6)
    assert np.std(np.log1p(rb1)) / np.std(np.log1p(rb0)) == pytest.approx(expected, rel=0.03)


def test_finals_week_events():
    finals = datetime(2026, 12, 14, 0, 0, tzinfo=CET)
    names = [e.name for e in events_between(finals, 5 * 24)]
    assert len(names) == 4 and not any("FOMC" in n or "CPI" in n for n in names)
    boj = next(e for e in EVENTS if e.name.startswith("BoJ"))
    assert boj.move_eth > max(e.move_eth for e in EVENTS if e.time > finals and e is not boj)
    vb, ve = extra_variance(finals, 5 * 24)
    assert ve == pytest.approx(3 * 0.0050 ** 2 + 0.0110 ** 2)
