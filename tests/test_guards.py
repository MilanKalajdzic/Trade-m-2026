"""Guards for five unattended days (tradem.guards) and their use in the watch loop."""
import json
import os
import time
from types import SimpleNamespace

import pytest

import bot
from tradem import guards as G


def test_the_same_error_in_separate_attempts_trips_the_tracker():
    t = G.ErrorTracker()
    k1, n1 = t.add(RuntimeError("POST /ui/api/transactions rejected (HTTP 500) after 3.2s"), 0.0)
    t.ok()
    k2, n2 = t.add(RuntimeError("POST /ui/api/transactions rejected (HTTP 502) after 1.0s"), 60.0)
    assert k1 == k2 and (n1, n2) == (1, 2)               # other numbers, the same failure
    t.ok()
    _, n3 = t.add(RuntimeError("POST /ui/api/transactions rejected (HTTP 500) after 9s"), 120.0)
    assert t.tripped(n3)
    t.ok()
    _, later = t.add(RuntimeError("POST /ui/api/transactions rejected (HTTP 500) after 9s"), 120.0 + 3600.0)
    assert later == 1                                     # outside the 30-minute window: a fresh count
    _, other = t.add(ValueError("something else"), 130.0)
    assert other == 1


def test_one_outage_over_several_cycles_is_one_attempt():
    t = G.ErrorTracker()
    counts = [t.add(ConnectionError("Read timed out"), 60.0 * i)[1] for i in range(5)]   # no cycle got through
    assert counts == [1, 1, 1, 1, 1]
    t.ok()
    assert t.add(ConnectionError("Read timed out"), 400.0)[1] == 2


def test_deliberate_refusals_do_not_count():
    t = G.ErrorTracker()
    stop = RuntimeError("kill switch is on: delete the file 'STOP' to allow trading")
    for i in range(5):
        assert t.add(stop, 60.0 * i)[1] == 0
        t.ok()
    spiked = RuntimeError("ETH platform price stayed away from the market; stopped")
    assert t.add(spiked, 400.0)[1] == 0


def test_the_breaker_ignores_market_noise_and_trips_on_a_catastrophe():
    b = G.TradeBreaker()
    # $1M, a $970k switch costs ~0.3% ($2.9k); a $4k market move on top is noise
    assert b.trade(1_000_000, 993_000, 970_000, now=0.0) is None
    assert not b.blocks_new_risk(1.0)
    why = b.trade(1_000_000, 955_000, 970_000, now=10.0)  # 4.5% gone, 4.2% beyond the cost
    assert why and b.blocks_new_risk(11.0) and not b.blocks_new_risk(10.0 + 3601.0)


def test_two_bad_trades_in_a_day_trip_the_breaker():
    b = G.TradeBreaker()
    assert b.trade(1_000_000, 982_000, 970_000, now=0.0) is None        # 1.5% beyond cost: noted
    assert b.trade(1_000_000, 982_000, 970_000, now=3600.0) is not None  # the second within 24h trips
    c = G.TradeBreaker()
    c.trade(1_000_000, 982_000, 970_000, now=0.0)
    assert c.trade(1_000_000, 982_000, 970_000, now=90_000.0) is None    # a day apart: not a pattern


def test_flip_flopping_trips_the_breaker():
    b = G.TradeBreaker()
    assert all(b.switch(60.0 * i) is None for i in range(4))
    assert b.switch(300.0) is not None                   # 5 changes of position within 2 hours
    c = G.TradeBreaker()
    assert all(c.switch(3600.0 * i) is None for i in range(6))   # one an hour is a plan, not a loop


def _starts(path, times):
    with open(path, "w", encoding="utf-8") as fh:
        for t in times:
            fh.write(json.dumps({"t": t}) + "\n")


def test_restart_gate_reports_and_never_delays_the_start(tmp_path):
    _starts(tmp_path / "starts.jsonl", [1000.0 + 60 * i for i in range(5)])
    for mode, decision in ((G.OBSERVE, "would hold new risk"), (G.ENFORCE, "hold new risk")):
        hold, msg = G.restart_gate(str(tmp_path), mode, now=lambda: 1400.0, out=lambda s: None)
        assert hold > 0 and msg
        rows = [json.loads(x) for x in open(tmp_path / "guards.jsonl", encoding="utf-8")]
        assert rows[-1]["guard"] == "restart" and rows[-1]["decision"] == decision
    hold, _ = G.restart_gate(str(tmp_path), G.ENFORCE, now=lambda: 1400.0, out=lambda s: None)
    assert hold == pytest.approx(1120.0 + 3600.0 - 1400.0)        # until the 5th-newest start leaves the hour
    _starts(tmp_path / "starts.jsonl", [1000.0 + 60 * i for i in range(4)])
    assert G.restart_gate(str(tmp_path), G.ENFORCE, now=lambda: 1400.0, out=lambda s: None) == (0.0, "")
    assert len(open(tmp_path / "starts.jsonl").readlines()) == 5          # this start is noted too


def test_only_one_copy_holds_the_lock(tmp_path):
    path = str(tmp_path / "bot.lock")
    first, second = G.SingleInstance(path), G.SingleInstance(path)
    assert first.acquire()
    assert not second.acquire()
    first.release()
    assert second.acquire()
    second.release()


def test_guard_mode_defaults_to_observation(monkeypatch):
    monkeypatch.delenv("TRADEM_GUARDS", raising=False)
    assert G.guard_mode() == G.OBSERVE and G.guard_mode("nonsense") == G.OBSERVE
    monkeypatch.setenv("TRADEM_GUARDS", "enforce")
    assert G.guard_mode() == G.ENFORCE
    assert bot.build_parser().parse_args(["watch"]).guards == "enforce"
    monkeypatch.delenv("TRADEM_GUARDS")
    assert bot.build_parser().parse_args(["watch"]).guards == "observe"


class _Alerts:
    enabled = True

    def __init__(self):
        self.sent = []

    def send(self, msg, key=None, cooldown_s=None):
        self.sent.append(msg)
        return True


def _args(mode):
    return bot.build_parser().parse_args(["watch", "--guards", mode])


def test_loop_guards_hold_new_risk_only_in_enforce_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "LOG_DIR", str(tmp_path))
    for mode, blocks in (("observe", False), ("enforce", True)):
        alerts = _Alerts()
        g = bot._LoopGuards(_args(mode), alerts)
        for i in range(3):
            g.on_error(RuntimeError(f"HTTP 500 at try {i}"), 100.0 + i)
            g.cycle_ok()
        assert g.blocks_new_risk(200.0) is blocks
        assert len(alerts.sent) == 1                       # said once, not on every error
    rows = [json.loads(x) for x in open(tmp_path / "guards.jsonl", encoding="utf-8")]
    assert [r["decision"] for r in rows] == ["would hold new risk", "hold new risk"]


def test_second_live_copy_is_reported_or_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(bot, "Alerter", lambda: _Alerts())
    held = G.SingleInstance(os.path.join(str(tmp_path), "bot.lock"))
    assert held.acquire()
    try:
        live = ["watch", "--auto", "--live"]
        assert bot._start_guards(bot.build_parser().parse_args(live + ["--guards", "observe"])) is None
        with pytest.raises(SystemExit):
            bot._start_guards(bot.build_parser().parse_args(live + ["--guards", "enforce"]))
    finally:
        held.release()
    lock = bot._start_guards(bot.build_parser().parse_args(["watch", "--auto", "--live"]))
    assert lock is not None                                # free again: this copy holds it
    lock.release()


def test_a_flip_from_long_to_short_is_new_risk():
    step = lambda cur, tgt: SimpleNamespace(current=cur, target=tgt)
    assert bot._adds_risk(step(1.0, -0.97)) and bot._adds_risk(step(1.0, -0.5)) and bot._adds_risk(step(0.0, -0.97))
    assert not bot._adds_risk(step(-0.97, 0.0)) and not bot._adds_risk(step(1.0, 0.5))


def test_restarts_only_count_for_live_trading_and_hold_new_risk_when_enforced(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(bot, "Alerter", lambda: _Alerts())
    for _ in range(3):
        assert bot._start_guards(bot.build_parser().parse_args(["watch"])) is None
    assert not (tmp_path / "starts.jsonl").exists()               # dry runs do not count
    _starts(tmp_path / "starts.jsonl", [time.time() - 60] * 5)
    args = bot.build_parser().parse_args(["watch", "--auto", "--live", "--guards", "enforce"])
    lock = bot._start_guards(args)
    lock.release()
    assert args.restart_hold_until > time.time()
    g = bot._LoopGuards(args, _Alerts())
    assert g.blocks_new_risk(time.time())
