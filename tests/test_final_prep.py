"""Changes for the final (Dec 14-18): round start, frozen quotes, the dearer exchange, exact buy-back,
the value check, valuation timing and the Bellman grid."""
import json
import math
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pytest

import bot
from tradem import bellman as B
from tradem import engine
from tradem.checks import implied_prices
from tradem.client import TradeMClient
from tradem.execution import PriceGuard
from tradem.executor import Holdings
from tradem.shorts import ShortDesk

START = datetime(2026, 12, 14, 0, 0, tzinfo=timezone(timedelta(hours=1)))


def _history(path, stamp, values):
    snap = [{"id": f"T{i}", "name": f"T{i}", "latestBaseCurrencyBalance": str(v)} for i, v in enumerate(values)]
    iso = stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"createdAt": iso, "snapshot": snap}) + "\n")


ELIM_END = [1_170_000, 1_090_000, 1_017_878, 985_000, 1_040_000, 1_000_000, 1_000_000, 1_000_000]


def test_round_start_sees_a_reset_in_the_teams_that_stood_away_from_1m(tmp_path):
    reset = tmp_path / "reset.jsonl"
    _history(reset, START - timedelta(minutes=10), ELIM_END)
    # the first copy of the first valuation is partial: most teams still show their old value
    _history(reset, START + timedelta(minutes=1), [1_000_000, 1_090_000, 1_017_878, 985_000, 1_040_000]
             + [1_000_000] * 3)
    assert engine.round_start(str(reset), START).reset is None          # 1 of 5 movers: not decided yet
    _history(reset, START + timedelta(minutes=9), [1_000_000, 1_000_000, 1_000_000, 998_500, 1_000_000]
             + [1_000_000] * 3)                                         # one already traded: still a reset
    info = engine.round_start(str(reset), START)
    assert info.reset is True and info.share_reset == pytest.approx(0.8)      # 4 of 5 seen at exactly $1M


def test_round_start_says_not_reset_only_after_enough_of_the_round(tmp_path):
    carried = tmp_path / "carried.jsonl"
    _history(carried, START - timedelta(minutes=10), ELIM_END)
    _history(carried, START + timedelta(minutes=1), ELIM_END)
    assert engine.round_start(str(carried), START).reset is None        # 1 minute in: too early to say no
    _history(carried, START + timedelta(minutes=30), [1_180_000, 1_085_000, 1_020_000, 984_000, 1_041_000]
             + [1_000_000] * 3)
    info = engine.round_start(str(carried), START)
    assert info.reset is False and info.values["T0"] == 1_170_000 and info.span_min == pytest.approx(30.0)
    assert engine.round_start(str(tmp_path / "none.jsonl"), START).reset is None


def test_the_reset_can_be_set_by_hand(tmp_path, monkeypatch):
    path = tmp_path / "carried.jsonl"
    _history(path, START - timedelta(minutes=10), ELIM_END)
    _history(path, START + timedelta(minutes=1), ELIM_END)
    monkeypatch.setattr(bot, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(bot, "Alerter", lambda: _Alerts())
    monkeypatch.setattr(bot, "_ROUND_START", {})
    monkeypatch.setattr(bot, "_now", lambda: START + timedelta(minutes=5))
    monkeypatch.setattr(__import__("tradem.history", fromlist=["x"]), "DEFAULT_PATH", str(path))
    rnd = {"start": START}
    assert bot._round_start_info(rnd).reset is None
    monkeypatch.setenv("TRADEM_ROUND_RESET", "no")
    info = bot._round_start_info(rnd)
    assert info.reset is False and info.values["T0"] == 1_170_000


def test_without_a_reset_loans_are_followed_from_the_eliminations(monkeypatch):
    seen = []

    def fake_load(path, start, end):
        seen.append(start)
        return []
    monkeypatch.setattr(engine, "load_history", fake_load)
    elim = datetime(2026, 12, 7, 0, 0, tzinfo=START.tzinfo)
    now = START + timedelta(hours=10)
    client = SimpleNamespace(ranking_timeline=lambda start, end: [])
    engine.build_field(client, None, now=now, history_path="x", since=START, loans=True, loan_since=elim)
    engine.build_field(client, None, now=now, history_path="x", since=START, loans=True)
    assert seen == [elim, START]


def test_idle_teams_are_the_ones_still_at_their_start_value(monkeypatch):
    monkeypatch.delenv("TRADEM_TEAM_ID", raising=False)
    monkeypatch.delenv("TRADEM_TEAM_NAME", raising=False)
    monkeypatch.setattr(engine, "build_field", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no history")))
    ranking = [{"id": "ME", "name": "us", "latestBaseCurrencyBalance": "1017878"},
               {"id": "A", "name": "idle carried", "latestBaseCurrencyBalance": "1090000"},
               {"id": "B", "name": "traded", "latestBaseCurrencyBalance": "1000000"},
               {"id": "C", "name": "new short", "latestBaseCurrencyBalance": "2180000"}]
    acc = SimpleNamespace(account_id="ME", prices={"BTC": 46_000.0, "ETH": 1_415.0})
    start = {"A": 1_090_000.0, "B": 1_120_000.0, "C": 1_090_000.0}
    comps, me = bot._field_competitors(None, None, acc, ranking, start_values=start)
    by = {c.team_id: c for c in comps}
    assert me == "ME" and by["A"].w_sd == 0.0 and by["B"].w_sd > 0.0
    assert by["C"].value == 1_090_000.0 and by["C"].w_eth == -1.0     # a short worth about its start value
    # with a reset, $1M is the start for everyone (as before)
    comps, _ = bot._field_competitors(None, None, acc, ranking)
    assert {c.team_id: c for c in comps}["B"].w_sd == 0.0


class Snapshots:
    """Platform quotes with the exchange (x) and the time of the last trade."""

    def __init__(self, seq):
        self.seq = list(seq)
        self.calls = 0

    def rate_snapshot(self, coin):
        self.calls += 1
        price, venue, age = self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]
        return {"price": price, "venue": venue, "trade_ms": (time.time() - age) * 1000.0}

    def rate(self, coin):
        return self.rate_snapshot(coin)["price"]


def _guard(seq, market=1_400.0, **kw):
    t = [0.0]
    lines = []
    g = PriceGuard(Snapshots(seq), lambda c: market, sleep=lambda s: t.__setitem__(0, t[0] + s),
                   clock=lambda: t[0], out=lines.append, **kw)
    return g, lines, t


def test_a_frozen_quote_is_reported_and_held_only_when_enforced(monkeypatch):
    from tradem import execution
    monkeypatch.setattr(execution, "_AGE_FLOOR", {"s": 1.0})   # earlier quotes were about 1 s old
    stale = [(1_400.0, 1, 600.0)]                       # the last trade was 10 minutes ago
    g, lines, t = _guard(stale)
    assert g.wait("ETH", "BUY") and any("frozen" in x for x in lines) and t[0] == 0.0
    g, lines, t = _guard(stale, block_frozen=True, max_wait_s=60)
    assert not g.wait("ETH", "BUY") and t[0] >= 60
    g, lines, _ = _guard([(1_400.0, 1, 2.0)], block_frozen=True)
    assert g.wait("ETH", "BUY") and not any("frozen" in x for x in lines)


def test_a_wrong_pc_clock_does_not_make_every_quote_frozen(monkeypatch):
    from tradem import execution
    monkeypatch.setattr(execution, "_AGE_FLOOR", {})
    for skew in (-300.0, 300.0):                        # our clock 5 minutes behind or ahead
        execution._AGE_FLOOR.clear()
        g, lines, _ = _guard([(1_400.0, 1, skew + 1.0), (1_400.0, 1, skew + 2.0)], block_frozen=True)
        assert g.wait("ETH", "BUY") and g.wait("ETH", "BUY") and not any("frozen" in x for x in lines)


def test_a_buy_waits_a_few_seconds_for_a_print_from_a_cheaper_exchange():
    seq = [(1_401.26, 2, 1.0), (1_401.26, 2, 1.0), (1_400.1, 1, 1.0)]   # +0.09% on x=2, then Coinbase-like
    g, _, t = _guard(seq, venue_wait_s=15.0)
    assert g.wait("ETH", "BUY")
    assert t[0] == 2.0 and g.last["venue"] == 1 and g.last["venue_wait_s"] == 2.0
    g, _, t = _guard([(1_401.26, 2, 1.0)], venue_wait_s=15.0)
    assert g.wait("ETH", "BUY") and t[0] == 15.0          # never cheaper: buys after 15 s anyway
    g, _, t = _guard([(1_401.26, 2, 1.0)], venue_wait_s=15.0)
    assert g.wait("ETH", "SELL") and t[0] == 0.0          # a sell takes the dearer print at once
    g, _, t = _guard([(1_401.26, 2, 1.0)])
    assert g.wait("ETH", "BUY") and t[0] == 0.0           # off by default in PriceGuard
    assert bot.build_parser().parse_args(["watch"]).venue_wait == 0.0   # and in the bot (not tried live)


def test_a_spike_during_the_venue_wait_is_waited_out_like_any_spike():
    seq = [(1_401.26, 2, 1.0)] + [(1_414.0, 1, 1.0)] * 20 + [(1_400.2, 1, 1.0)]   # +1% while waiting
    g, lines, t = _guard(seq, venue_wait_s=15.0)
    assert g.wait("ETH", "BUY")
    assert g.last["platform"] == 1_400.2 and any("waiting" in x for x in lines)


def test_rate_snapshot_reads_the_last_trade():
    payload = {"rates": {"ticker": {"lastTrade": {"p": 1431.61, "x": 23, "t": 1796999691138, "s": 0.07},
                                    "day": {"c": 1437.18}}}}
    fake = SimpleNamespace(request=lambda method, path, params=None: payload)
    snap = TradeMClient.rate_snapshot(fake, "eth")
    assert snap == {"price": 1431.61, "trade_ms": 1796999691138, "venue": 23}


class ExactClient:
    def __init__(self, refuse=False):
        self.refuse = refuse
        self.calls = []
        self.coins = 0.0

    def rate(self, coin):
        return 2_000.0

    def loans(self, account_id):
        return {"data": [{"id": "L1", "amount": "100.0", "paidAmount": "20.0", "closedAt": None, "currencyId": "eth"}]}

    def create_transaction_to_dest(self, src, dst, coins, rate):
        if self.refuse:
            raise RuntimeError("POST /ui/api/transactions rejected (HTTP 400): amountFromSourceWallet required")
        self.calls.append(("exact", coins))
        self.coins += coins
        return {"transaction": [{"amountToDestWallet": str(coins), "state": "done"}]}

    def create_transaction(self, src, dst, amount, rate):
        self.calls.append(("tx", amount))
        self.coins += amount / 2_000.0 * 0.999
        return {"transaction": [{"state": "done"}]}

    def pay_off_loan(self, account_id, loan_id):
        self.calls.append(("repay", loan_id))
        return {"ok": True}


WALLETS = {"USD": {"id": "W_USD"}, "BTC": {"id": "W_BTC"}, "ETH": {"id": "W_ETH"}}


def _desk(client, exact):
    return ShortDesk(client, "ACC", WALLETS, live=True, coin_balance=lambda c: client.coins, exact_buyback=exact)


def test_exact_buyback_that_went_through_without_an_answer_is_not_bought_twice(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    class Timeout(ExactClient):
        def create_transaction_to_dest(self, src, dst, coins, rate):
            super().create_transaction_to_dest(src, dst, coins, rate)      # done on the server...
            raise TimeoutError("Read timed out")                          # ...but the answer is lost
    c = Timeout()
    assert _desk(c, True).close({"ETH": 2_000.0, "BTC": 1.0}, {"ETH": 0.0})
    assert c.calls == [("exact", 80.0), ("repay", "L1")]
    c = Timeout()
    desk = ShortDesk(c, "ACC", WALLETS, live=True, exact_buyback=True,
                     coin_balance=lambda coin: (_ for _ in ()).throw(ConnectionError("down")))
    with pytest.raises(RuntimeError, match="not buying again blind"):
        desk.close({"ETH": 2_000.0, "BTC": 1.0}, {"ETH": 0.0})
    assert [x[0] for x in c.calls] == ["exact"]


def test_exact_buyback_buys_the_coins_owed_and_falls_back_when_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = ExactClient()
    assert _desk(c, True).close({"ETH": 2_000.0, "BTC": 1.0}, {"ETH": 0.0})
    assert c.calls == [("exact", 80.0), ("repay", "L1")]          # no surplus coins left over
    c = ExactClient(refuse=True)
    assert _desk(c, True).close({"ETH": 2_000.0, "BTC": 1.0}, {"ETH": 0.0})
    assert c.calls[0][0] == "tx" and c.calls[-1] == ("repay", "L1")
    c = ExactClient()
    assert _desk(c, False).close({"ETH": 2_000.0, "BTC": 1.0}, {"ETH": 0.0})
    assert c.calls[0][0] == "tx"                                   # off by default


class _Alerts:
    enabled = True

    def __init__(self):
        self.sent = []

    def send(self, msg, key=None, cooldown_s=None):
        self.sent.append(msg)
        return True


def test_value_check_alerts_after_two_gaps_in_a_row(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "LOG_DIR", str(tmp_path))
    acc = SimpleNamespace(value=1_017_878.0, prices={"ETH": 1_415.26, "BTC": 46_000.0},
                          holdings=Holdings(usd=1_967_444.53, btc=0.0, eth=0.0, debt_eth=670.9487))
    alerts, state = _Alerts(), {}
    board_ok = 1_967_444.53
    for i, (board, alerted) in enumerate([(board_ok, 0), (board_ok - 30_000, 0), (board_ok - 30_000, 1),
                                          (board_ok, 1)]):
        bot._LAST_BOARD.update(value=board, time=1000.0 + i)
        bot._check_value_gap(acc, alerts, state)
        assert len(alerts.sent) == alerted
    bot._LAST_BOARD.clear()
    assert (tmp_path / "value_gap.jsonl").exists()
    assert bot._check_value_gap(acc, alerts, state) is None        # nothing new on the board
    state = {"traded": 2000.0}                                     # we just traded: the board is behind
    for i in range(3):
        bot._LAST_BOARD.update(value=board_ok - 30_000, time=2100.0 + i)
        assert bot._check_value_gap(acc, alerts, state) is None
    bot._LAST_BOARD.clear()
    assert len(alerts.sent) == 1


def test_implied_prices_use_the_valuation_lag_and_haircut():
    t0 = 1_765_000_000
    recs = [{"createdAt": f"{np.datetime64(t0, 's')}Z",
             "snapshot": [{"id": "us", "latestBaseCurrencyBalance": str(500_000 + 10 * 45_000.0 * 0.999)}]}]
    (t, p), = implied_prices(recs, "us", 500_000, 10, lag_s=60.0, haircut=0.001)
    assert t == t0 + 60.0 and p == pytest.approx(45_000.0)


def test_the_grid_is_anchored_on_our_value_so_a_small_gain_is_not_a_tie():
    m = np.random.default_rng(0).normal(0.0, 0.01 * math.sqrt(24), 4000)
    c = np.full(4000, 1_000_000.0)                        # third place: an idle team at exactly $1M
    cash = B.EXPOSURES.index(0.0)
    v = 1_000_108.0
    old = B.solve(v, 2000.0, 24, 0.01, m, c, current=cash, fee=0.001, loan_fee=0.002)
    new = B.solve(v, 2000.0, 24, 0.01, m, c, current=cash, fee=0.001, loan_fee=0.002, wall=v)
    assert old.action(0, v, 2000.0, cash) != cash          # snapped to $1M: a lost tie, so it gambled
    assert new.action(0, v, 2000.0, cash) == cash          # $108 above the idle teams: hold
    assert new.chances(v, 2000.0)[cash] == pytest.approx(1.0)


def test_the_whole_finals_loop_runs_with_every_new_part_switched_on(monkeypatch, tmp_path, capsys):
    """watch --auto --live in the finals with guards enforced, the venue wait and exact buy-back on,
    accounts NOT reset: no part may fail inside the loop (the loop catches and only prints errors)."""
    from tests.test_bellman import IdleField
    from tests.test_watch import run_cycles
    from tradem.config import CET

    class Finals(IdleField):
        def rate_snapshot(self, coin):
            return {"price": self.prices[coin], "venue": 1, "trade_ms": time.time() * 1000.0}

        def create_transaction_to_dest(self, src, dst, coins, rate):
            usd = coins * self.prices["ETH"] / (1 - self.fee)
            return self.create_transaction(src, dst, round(usd, 2), rate)

    final = datetime(2026, 12, 14, 0, 0, tzinfo=CET)
    logs = tmp_path / "logs"
    logs.mkdir()
    movers = [1_170_000, 1_090_000, 1_040_000, 985_000, 1_120_000, 1_060_000]
    for minutes in (-10, 1, 11, 21, 31):
        _history(logs / "ranking_history.jsonl", final + timedelta(minutes=minutes), movers + [1_000_000] * 24)
    monkeypatch.setattr(bot, "_ROUND_START", {})
    monkeypatch.setattr(bot, "_LAST_BOARD", {})
    monkeypatch.setattr(bot, "_now", lambda: datetime(2026, 12, 18, 20, 0, tzinfo=CET))
    monkeypatch.setattr(bot, "minutes_to_midnight", lambda: 240.0)
    monkeypatch.setattr(bot, "_context", lambda cb: bot.engine.fallback_context())
    monkeypatch.setattr(bot, "Alerter", lambda *a, **k: _Alerts())
    monkeypatch.delenv("TRADEM_ROUND_RESET", raising=False)
    p = Finals(fee=0.001)

    def eth_up(pl):
        pl.prices["ETH"] *= 1.02
    run_cycles(monkeypatch, tmp_path, p, [eth_up, lambda pl: None, lambda pl: None],
               argv_extra=["--strategy", "bellman", "--guards", "enforce", "--venue-wait", "1", "--exact-buyback"])
    out = capsys.readouterr().out
    errors = [line for line in out.splitlines() if line.startswith("!! ") and "Error" in line]
    assert errors == [], errors
    assert "the accounts were NOT reset" in out
    rows = [json.loads(x) for x in open(logs / "round_start.jsonl", encoding="utf-8")]
    assert rows[-1]["reset"] is False
    assert (logs / "starts.jsonl").exists() and (logs / "bot.lock").exists()
    trades = open(logs / "trades.csv", encoding="utf-8").read()
    assert trades.count("LIVE") >= 2 and ",ok," in trades              # it traded (in and out)
    full = [json.loads(x) for x in open(logs / "trades_full.jsonl", encoding="utf-8")]
    assert any((r.get("guard") or {}).get("venue") == 1 for r in full)   # the exchange is logged
