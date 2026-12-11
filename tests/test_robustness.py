"""Backup market price, a missing market price, the full trade log and the valuation-gap alarm."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import bot
from tradem.execution import PriceGuard
from tradem.executor import append_trade_log
from tradem.history import RankingRecorder, stamp_gap_minutes
from tradem.market import MarketReference


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.data


class KrakenSession:
    def __init__(self, ok=True):
        self.ok, self.calls, self.headers = ok, [], {}

    def get(self, url, params=None, timeout=None):
        self.calls.append(params["pair"])
        if not self.ok:
            return Resp({}, 503)
        return Resp({"error": [], "result": {params["pair"]: {"c": ["1445.10", "0.5"]}}})


class DeadCoinbase:
    def spot(self, coin):
        raise ConnectionError("coinbase down")


class LiveCoinbase:
    def spot(self, coin):
        return 1444.0


def test_reference_uses_coinbase_first_and_kraken_when_it_fails():
    s = KrakenSession()
    ref = MarketReference(LiveCoinbase(), session=s)
    assert ref.spot("ETH") == 1444.0 and ref.last_source == "coinbase" and s.calls == []
    ref = MarketReference(DeadCoinbase(), session=s)
    assert ref.spot("ETH") == pytest.approx(1445.10) and ref.last_source == "kraken" and s.calls == ["XETHZUSD"]
    with pytest.raises(Exception):
        MarketReference(DeadCoinbase(), session=KrakenSession(ok=False)).spot("BTC")


class Platform:
    def rate(self, coin):
        return 1450.0


def blind_guard(block):
    t = {"now": 0.0}
    told, out = [], []

    def no_market(coin):
        raise ConnectionError("no market")
    g = PriceGuard(Platform(), no_market, max_wait_s=30, poll_s=10, sleep=lambda s: t.update(now=t["now"] + s),
                   clock=lambda: t["now"], out=out.append, block_without_reference=block, on_blind=told.append)
    return g, told, out


def test_missing_market_price_is_reported_but_the_order_goes_in_observation_mode():
    g, told, out = blind_guard(block=False)
    assert g.wait("ETH", "BUY") is True
    assert len(told) == 1 and "observation" in told[0] and g.last["platform"] == 1450.0


def test_missing_market_price_holds_the_order_when_blocking_is_on():
    g, told, out = blind_guard(block=True)
    assert g.wait("ETH", "SELL") is False                 # held for max_wait_s, then given up
    assert len(told) == 1 and "holding" in told[0]


def test_full_trade_log_keeps_the_whole_answer_and_the_prices(tmp_path):
    path = tmp_path / "trades.csv"
    answer = "x" * 1000
    append_trade_log(str(path), "LIVE", "BUY", "ETH", 100.0, 100.0, 0.0007, "ok", answer,
                     {"guard": {"platform": 1450.0, "market": 1449.0}})
    row = json.loads((tmp_path / "trades_full.jsonl").read_text().strip())
    assert row["detail"] == answer and row["guard"]["platform"] == 1450.0
    assert len(path.read_text().splitlines()[1]) < 500       # the CSV still keeps 300 characters


class TimelineClient:
    def __init__(self, stamp, values):
        self.stamp, self.values = stamp, values

    def ranking(self):
        return [{"id": "A", "name": "A", "latestBaseCurrencyBalance": self.values}]

    def ranking_timeline(self, a, b):
        return [{"createdAt": self.stamp}]


def test_recorder_knows_the_platform_stamp_even_when_values_did_not_change(tmp_path):
    c = TimelineClient("2026-12-14T10:00:05.000Z", "1000000")
    r = RankingRecorder(c, path=str(tmp_path / "h.jsonl"))
    now = datetime(2026, 12, 14, 10, 1, tzinfo=timezone.utc)
    assert r.poll(now) is not None
    c.stamp = "2026-12-14T10:10:05.000Z"                    # new valuation, leaderboard not updated yet
    assert r.poll(now + timedelta(minutes=10)) is None
    assert r.platform_stamp == "2026-12-14T10:10:05.000Z" and r.last_stamp == "2026-12-14T10:00:05.000Z"
    assert stamp_gap_minutes(r, now + timedelta(minutes=10)) == pytest.approx(55 / 60)     # from the platform stamp


def test_valuation_gap_is_reported_once_and_its_end_too():
    class Rec:
        platform_stamp = "2026-12-08T14:20:05.000Z"
        last_stamp = None
    sent = []

    class Al:
        def send(self, msg, key=None, cooldown_s=0.0):
            sent.append(msg)
    rec, al = Rec(), Al()
    t = datetime(2026, 12, 8, 14, 30, tzinfo=timezone.utc)
    bot._check_stamp_gap(rec, al, t)                          # 10 min: normal
    assert sent == []
    bot._check_stamp_gap(rec, al, t + timedelta(minutes=5))   # 15 min: missing stamp
    bot._check_stamp_gap(rec, al, t + timedelta(minutes=8))
    assert len(sent) == 1 and "No new leaderboard valuation for 15 min" in sent[0]
    rec.platform_stamp = "2026-12-08T14:58:14.000Z"
    bot._check_stamp_gap(rec, al, datetime(2026, 12, 8, 14, 59, tzinfo=timezone.utc))
    assert len(sent) == 2 and "back" in sent[1]
