from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from tests.fakes import FakeResponse, FakeSession
from tradem.market import Coinbase, DEFAULT_STATS, price_asof, realized_stats


def test_price_asof_uses_last_known_price_and_drops_stale_ones():
    times = np.array([0.0, 60.0, 120.0])
    prices = np.array([10.0, 11.0, 12.0])
    out = price_asof(times, prices, np.array([-5.0, 0.0, 90.0, 130.0, 1000.0]), max_gap=300)
    assert np.isnan(out[0])
    assert out[1:4].tolist() == [10.0, 11.0, 12.0]
    assert np.isnan(out[4])


def test_realized_stats_recovers_vol_and_corr():
    rng = np.random.default_rng(0)
    cov = np.array([[0.0075 ** 2, 0.85 * 0.0075 * 0.01], [0.85 * 0.0075 * 0.01, 0.01 ** 2]])
    r = rng.multivariate_normal([0, 0], cov, size=5000)
    btc = 52000 * np.exp(np.cumsum(np.r_[0, r[:, 0]]))
    eth = 2450 * np.exp(np.cumsum(np.r_[0, r[:, 1]]))
    s = realized_stats(btc, eth, halflife_h=2000)
    assert s.vol_btc_h == pytest.approx(0.0075, rel=0.08)
    assert s.vol_eth_h == pytest.approx(0.01, rel=0.08)
    assert s.corr == pytest.approx(0.85, abs=0.03)


def test_realized_stats_falls_back_without_data():
    assert realized_stats(np.array([1.0, 2.0]), np.array([1.0, 2.0])) == DEFAULT_STATS


def test_coinbase_closes_pages_through_the_300_candle_limit():
    def handler(method, url, kw):
        start = datetime.fromisoformat(kw["params"]["start"]).timestamp()
        end = datetime.fromisoformat(kw["params"]["end"]).timestamp()
        g = kw["params"]["granularity"]
        rows = [[int(t), 0, 0, 0, 100 + (t - start) / g, 0] for t in np.arange(start, end, g)]
        return FakeResponse(200, rows[::-1])  # Coinbase sends newest first
    session = FakeSession(handler)
    cb = Coinbase(session=session, sleep=lambda s: None)
    start = datetime(2026, 12, 7, tzinfo=timezone.utc)
    times, closes = cb.closes("BTC", start, start + timedelta(hours=10), granularity=60)
    assert len(session.calls) == 2          # 600 minutes = two pages of 300
    assert len(times) == 600
    assert np.all(np.diff(times) == 60)     # sorted oldest first, no gaps or duplicates
    assert session.calls[0][1].endswith("/products/BTC-USD/candles")
