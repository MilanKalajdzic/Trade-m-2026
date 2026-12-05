import math

import pytest

from tradem.execution import PriceGuard, fill_cost, fill_price, split_amounts

LIVE_BUY = {"transaction": [{"amountFromSourceWallet": "1000.00", "amountToDestWallet": "0.02210",
                             "exchangeRate": "0.00002210325904376395", "state": "done"}]}
LIVE_SELL = {"transaction": [{"amountFromSourceWallet": "0.02210", "amountToDestWallet": "987.92",
                              "exchangeRate": "44702.35", "state": "done"}]}


def test_fill_price_from_the_live_answer():
    assert fill_price(LIVE_BUY, "BUY") == pytest.approx(45_242.20, abs=0.01)
    assert fill_price(LIVE_SELL, "SELL") == pytest.approx(44_702.35)
    assert fill_price({"transaction": []}, "BUY") is None


def test_fill_cost_is_positive_when_worse_for_us():
    assert fill_cost("BUY", 45_242.20, 44_720.0) == pytest.approx(0.01168, abs=1e-4)   # the bad fill we saw
    assert fill_cost("SELL", 44_702.35, 44_720.0) == pytest.approx(0.000395, abs=1e-5)


class Prices:
    def __init__(self, platform_seq):
        self.seq = list(platform_seq)

    def rate(self, coin):
        return self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]


def guard(platform_seq, market=44_720.0, **kw):
    t = [0.0]
    lines = []
    g = PriceGuard(Prices(platform_seq), lambda c: market, sleep=lambda s: t.__setitem__(0, t[0] + s),
                   clock=lambda: t[0], out=lines.append, **kw)
    return g, lines, t


def test_guard_waits_for_a_spike_to_pass():
    g, lines, t = guard([45_242.0, 45_197.0, 44_745.0])
    assert g.wait("BTC", "BUY")
    assert t[0] == 10.0 and "waiting" in lines[0] and "back to normal" in lines[-1]


def test_guard_gives_up_after_max_wait():
    g, lines, t = guard([45_242.0], max_wait_s=60)
    assert not g.wait("BTC", "BUY")
    assert t[0] >= 60


def test_a_high_spike_does_not_block_selling():
    g, _, _ = guard([45_242.0])
    assert g.wait("BTC", "SELL")


def test_no_market_price_means_no_blocking():
    g = PriceGuard(Prices([45_242.0]), lambda c: (_ for _ in ()).throw(ConnectionError()), out=lambda s: None)
    assert g.wait("BTC", "BUY")


def test_split_amounts():
    assert split_amounts("BUY", "BTC", 1_000_000.0, 1.0, 100_000) == [100_000.0] * 10
    parts = split_amounts("SELL", "ETH", 408.1632, 2450.0, 300_000)
    assert len(parts) == 4 and all(round(p, 4) == p for p in parts) and sum(parts) <= 408.1632
    assert split_amounts("BUY", "BTC", 50.0, 1.0, 100_000) == [50.0]


def test_limit_is_built_from_the_safer_price():
    from tradem.execution import conservative_price

    class P:
        def rate(self, coin):
            return 45_242.0                       # platform spiked +1.2%
    assert conservative_price(P(), "BTC", "SELL", lambda c: 44_720.0) == 44_720.0
    assert conservative_price(P(), "BTC", "BUY", lambda c: 44_720.0) == 45_242.0
    assert conservative_price(P(), "BTC", "SELL", None) == 45_242.0


def test_a_stale_quote_does_not_block_trading():
    g, lines, t = guard([1_383.0], market=1_305.0)          # quote stuck 6% above the market
    assert g.wait("ETH", "BUY") and t[0] == 0.0
