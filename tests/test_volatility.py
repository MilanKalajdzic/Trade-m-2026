from datetime import datetime, timezone

import numpy as np
import pytest

from tradem import volatility as V


def history(hours=800, vol=0.01, seed=0):
    rng = np.random.default_rng(seed)
    start = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp())
    t = start + 3600 * np.arange(hours)
    return t, 2000 * np.exp(np.cumsum(rng.normal(0, vol, hours)))


def test_weekend_and_us_session_multipliers():
    sat_14 = int(datetime(2026, 12, 5, 14, tzinfo=timezone.utc).timestamp())    # Saturday
    mon_14 = int(datetime(2026, 12, 7, 14, tzinfo=timezone.utc).timestamp())    # Monday, US open
    mon_04 = int(datetime(2026, 12, 7, 4, tzinfo=timezone.utc).timestamp())
    m = V.multiplier("ETH", [sat_14, mon_14, mon_04])
    assert m[1] > 1.5 and m[2] < 0.8 and m[0] < m[1]


def test_forecast_scales_with_recent_volatility():
    t, calm = history(vol=0.005)
    _, wild = history(vol=0.02)
    f_calm = V.forecast_hourly_vol(t, calm, "ETH", 48)
    f_wild = V.forecast_hourly_vol(t, wild, "ETH", 48)
    assert f_calm.shape == (48,) and np.all(f_calm > 0)
    assert f_wild.mean() > 2.5 * f_calm.mean()


def test_path_beyond_a_week_and_unfinished_candles():
    t, p = history()
    path = V.hourly_vol_path(t, p, "ETH", 200)
    assert path.shape == (200,) and np.all(np.isfinite(path))
    assert V.variance_inflation(0) == 1.0 and V.variance_inflation(120) == pytest.approx(np.sqrt(1.2))
    t2, p2 = V.complete_candles(t, p, now_s=float(t[-1]) + 1800)     # last hour still running
    assert len(t2) == len(t) - 1
    assert len(V.complete_candles(t, p, now_s=float(t[-1]) + 3600)[0]) == len(t)
