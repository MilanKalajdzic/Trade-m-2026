import math
from datetime import datetime, timedelta

import numpy as np
import pytest

import bot
from tests.test_selftest import FakePlatform
from tests.test_watch import run_cycles
from tradem import bellman as B
from tradem.config import CET
from tradem.events import Event

WALL = 1_000_000.0


def idle_wall(n=4000, sigma_t=0.05):
    m = np.random.default_rng(0).normal(0.0, sigma_t, n)
    return m, np.full(n, WALL)


def test_kernel_is_a_martingale_with_fat_tails():
    p = B.kernel(0.01, 0.01, 5, B.default_z())
    moves = (np.arange(11) - 5) * 0.01
    assert p.sum() == pytest.approx(1.0)
    assert np.sum(p * np.exp(moves)) == pytest.approx(1.0, abs=1e-9)


def test_cutoff_table_counts_ties_against_us():
    lv = math.log(WALL) + np.array([-0.001, 0.0, 0.001])
    m, c = idle_wall()
    F = B.cutoff_table(lv, np.array([0.0]), m, c)
    assert F[:, 0].tolist() == [0.0, 0.0, 1.0]          # exactly at the wall is a lost tie
    assert np.all(B.cutoff_table(lv, np.array([0.0]), m, None) == 1.0)   # fewer than K teams


def test_cutoff_table_follows_the_market():
    rng = np.random.default_rng(1)
    m = rng.normal(0, 0.05, 20000)
    c = WALL * np.exp(m)                                 # an all-long field
    lv = np.array([math.log(WALL)])
    F = B.cutoff_table(lv, np.array([-0.05, 0.05]), m, c)
    assert F[0, 0] > 0.9 and F[0, 1] < 0.1               # cash beats them when ETH falls


def test_switch_costs():
    assert B.switch_cost(0.0, 1.0, fee=0.001, loan_fee=0.002) == pytest.approx(0.001)
    assert B.switch_cost(0.0, -0.5, fee=0.001, loan_fee=0.002) == pytest.approx(0.0005 + 0.001)
    # One loan at a time: resizing a short closes it and opens a new one.
    assert B.switch_cost(-0.97, -0.5, fee=0.001, loan_fee=0.002) == pytest.approx(0.001 * 1.47 + 0.002 * 0.5)
    assert B.switch_cost(1.0, 1.0) == 0.0


def test_against_an_idle_wall_it_chases_then_locks_in():
    m, c = idle_wall(sigma_t=0.01 * math.sqrt(24))
    plan = B.solve(WALL, 2000.0, 24, 0.01, m, c, current=2, fee=0.001, loan_fee=0.002)
    cash = B.EXPOSURES.index(0.0)
    assert plan.action(0, WALL, 2000.0, cash) != cash               # cash at the wall loses the tie: act
    assert plan.chances(WALL, 2000.0).max() > 0.85
    long_ = B.EXPOSURES.index(1.0)
    assert plan.action(2, WALL * 1.01, 2020.0, long_) == cash       # comfortably above the wall: lock in
    assert plan.action(2, WALL * 1.01, 2020.0, cash) == cash        # and stay there


def test_the_plan_keeps_its_promise():
    """Simulate the policy on random paths: the win rate must match what the plan predicted."""
    hours, sigma, fee, loan = 12, 0.01, 0.001, 0.002
    m, c = idle_wall(sigma_t=sigma * math.sqrt(hours))
    plan = B.solve(WALL, 2000.0, hours, sigma, m, c, current=2, fee=fee, loan_fee=loan, sticky=0.0)
    predicted = float(plan.chances(WALL, 2000.0).max())
    rng = np.random.default_rng(5)
    z = B.default_z()
    wins = 0
    n = 600
    for _ in range(n):
        v, p, j = WALL, 2000.0, 2
        for k in range(hours):
            jn = plan.action(k, v, p, j)
            v *= 1 - B.switch_cost(B.EXPOSURES[j], B.EXPOSURES[jn], fee, loan)
            j = jn
            dm = z[rng.integers(len(z))] * sigma - 0.5 * sigma ** 2
            v *= 1 + B.EXPOSURES[j] * math.expm1(dm)
            p *= math.exp(dm)
        if B.EXPOSURES[j] < 0:
            v *= 1 - fee * abs(B.EXPOSURES[j])
        wins += v > WALL
    assert wins / n == pytest.approx(predicted, abs=0.05)


def test_step_inputs_mark_midnight_rolls_and_events():
    now = datetime(2026, 12, 9, 22, 30, tzinfo=CET)
    end = datetime(2026, 12, 11, 23, 59, 59, tzinfo=CET)
    fomc = Event("x", datetime(2026, 12, 9, 23, 0, tzinfo=CET), 0.0, 0.02)
    sig, rolls = B.step_inputs(now, 50, 0.01, end, events=[fomc])
    assert sig[0] == pytest.approx(math.hypot(0.01, 0.02)) and sig[1] == pytest.approx(0.01)
    assert rolls[2] and rolls[26] and rolls.sum() == 2      # 00:50 Polish time (23:50 UTC) on Dec 10 and Dec 11
    _, last = B.step_inputs(datetime(2026, 12, 11, 22, 0, tzinfo=CET), 2, 0.01, end)
    assert not last.any()                                    # the round's end is not a roll


class _Plan:
    exposures = B.EXPOSURES

    def __init__(self, wants):
        self.wants = wants

    def action(self, age, value, price, current):
        return B.EXPOSURES.index(self.wants)


@pytest.mark.parametrize("exposure,wants,mins,round_over,expected", [
    (-0.97, -0.97, 15, False, "roll_close"),     # short near midnight: close
    (0.0, -0.97, 15, False, "wait"),             # no new short near midnight
    (0.0, -0.97, 24 * 60 - 5, False, "wait"),    # nor right after it
    (0.0, -0.97, 600, False, "switch"),
    (0.0, 0.0, 600, False, "hold"),
    (-0.97, 1.0, 600, True, "roll_close"),       # round over: buy back
    (0.0, 1.0, 600, True, "wait"),               # and open nothing
    (0.48, 1.0, 600, False, "switch"),
])
def test_decide_live(exposure, wants, mins, round_over, expected):
    step = B.decide_live(_Plan(wants), 0.0, WALL, 2000.0, exposure, minutes_to_midnight=mins,
                         roll_before_min=20, round_over=round_over)
    assert step.action == expected


def test_decide_live_does_not_ping_pong():
    step = B.decide_live(_Plan(1.0), 0.0, WALL, 2000.0, 0.5, minutes_to_midnight=600, roll_before_min=20,
                         last_switch=(1000.0, 1.0, 0.5, 2000.0), now_s=1000.0 + 300, cooldown_min=20)
    assert step.action == "wait"
    step = B.decide_live(_Plan(1.0), 0.0, WALL, 2000.0, 0.5, minutes_to_midnight=600, roll_before_min=20,
                         last_switch=(1000.0, 1.0, 0.5, 2000.0), now_s=1000.0 + 1300, cooldown_min=20)
    assert step.action == "switch"
    # ETH moved 1% since the last switch: not noise, switch back at once.
    step = B.decide_live(_Plan(1.0), 0.0, WALL, 2020.0, 0.5, minutes_to_midnight=600, roll_before_min=20,
                         last_switch=(1000.0, 1.0, 0.5, 2000.0), now_s=1000.0 + 300, cooldown_min=20)
    assert step.action == "switch"


class IdleField(FakePlatform):
    """Us plus 30 teams that never trade, listed above us at exactly $1M (they win the ties)."""

    def ranking(self):
        idle = [{"id": f"T{i}", "name": f"Idle {i}", "latestBaseCurrencyBalance": "1000000"} for i in range(30)]
        value = self.bal["USD"] + sum(self.bal[c] * self.prices[c] for c in ("BTC", "ETH"))
        return idle + [{"id": "ACC", "name": "Monte Carlo Casino", "latestBaseCurrencyBalance": str(value)}]


def test_watch_bellman_enters_then_locks_in_above_the_wall(monkeypatch, tmp_path):
    p = IdleField(fee=0.001)
    # Four hours before the end of the elimination round, so the plan is quick to solve.
    monkeypatch.setattr(bot, "_now", lambda: datetime(2026, 12, 11, 20, 0, tzinfo=CET))
    monkeypatch.setattr(bot, "minutes_to_midnight", lambda: 240.0)
    monkeypatch.setattr(bot, "_context", lambda cb: bot.engine.fallback_context())
    monkeypatch.setattr(bot.engine, "build_field", lambda client, cb: (_ for _ in ()).throw(RuntimeError("no history")))
    bought = {}

    def eth_up(pl):
        bought["eth"] = pl.bal["ETH"]                 # what the first cycle bought
        pl.prices["ETH"] *= 1.02
    run_cycles(monkeypatch, tmp_path, p, [eth_up, lambda pl: None], argv_extra=["--strategy", "bellman"])
    assert bought["eth"] > 0                           # went long ETH at the start (shorts cost 2% here)
    assert p.bal["ETH"] < 0.001 and p.bal["USD"] > WALL   # then locked in above the wall


def test_a_bot_left_running_moves_from_the_elimination_to_the_finals():
    from tradem.engine import active_round
    assert active_round("elimination", datetime(2026, 12, 10, 12, 0, tzinfo=CET)) == ("elimination", False)
    # Practice before the round: free, except the last half hour before the accounts reset.
    assert active_round("elimination", datetime(2026, 12, 6, 12, 0, tzinfo=CET)) == ("elimination", False)
    assert active_round("elimination", datetime(2026, 12, 6, 23, 45, tzinfo=CET)) == ("elimination", True)
    # Just after the elimination ends: finals next, but quiet for an hour (its final valuation).
    assert active_round("elimination", datetime(2026, 12, 12, 0, 30, tzinfo=CET)) == ("final", True)
    assert active_round("elimination", datetime(2026, 12, 12, 2, 0, tzinfo=CET)) == ("final", False)
    assert active_round("elimination", datetime(2026, 12, 13, 23, 40, tzinfo=CET)) == ("final", True)
    assert active_round("final", datetime(2026, 12, 19, 0, 30, tzinfo=CET)) == ("final", True)
    assert active_round("final", datetime(2026, 12, 20, 0, 0, tzinfo=CET)) == ("final", False)


def test_bellman_execution_opens_and_rolls_a_short(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    p = FakePlatform(fee=0.001, loan_fee=0.002)
    monkeypatch.setattr(bot, "_MARKET", None)
    monkeypatch.setattr(bot, "_market_price", lambda coin: p.prices[coin])
    monkeypatch.setattr(bot, "_guard", lambda client, args, max_wait_s=180.0: None)
    args = bot.build_parser().parse_args(["watch", "--auto", "--live"])

    class Quiet:
        def send(self, *a, **k):
            pass
    acc = bot._account(p)
    bot._bellman_execute(p, acc, B.LiveStep("switch", -0.97, 0.0, "cash -> short"), args, Quiet())
    assert len([x for x in p.loans_list if not x["closedAt"]]) == 1 and p.bal["USD"] > 1_900_000
    acc = bot._account(p)
    bot._bellman_execute(p, acc, B.LiveStep("roll_close", 0.0, -0.97, "midnight"), args, Quiet())
    assert not [x for x in p.loans_list if not x["closedAt"]]          # repaid before midnight
    assert abs(bot._account(p).value - WALL) < 10_000
    # Back to a long position straight from cash.
    bot._bellman_execute(p, bot._account(p), B.LiveStep("switch", 0.5, 0.0, "cash -> half long"), args, Quiet())
    acc = bot._account(p)
    assert acc.holdings.eth * p.prices["ETH"] / acc.value == pytest.approx(0.5, abs=0.02)


def test_a_sure_top_k_never_opens_a_position_even_without_a_threshold():
    """Fewer teams than K: every position is a sure top K. Ties must keep what we hold, not pick
    the first position on the list (a short)."""
    plan = B.solve(WALL, 2000.0, 24, 0.01, None, None, current=2, sticky=0.0)
    cash = B.EXPOSURES.index(0.0)
    assert plan.action(0, WALL, 2000.0, cash) == cash
    assert plan.action(5, WALL * 1.01, 2020.0, cash) == cash
    long_ = B.EXPOSURES.index(1.0)
    assert plan.action(0, WALL, 2000.0, long_) == long_          # holding: no pointless trade either
    short = B.EXPOSURES.index(-0.97)
    assert plan.action(0, WALL, 2000.0, short) == cash          # but a short is closed: it costs every night


def test_goals_per_round():
    from tradem.config import ROUNDS
    assert ROUNDS["elimination"]["goal_rank"] == 20 and ROUNDS["final"]["goal_rank"] == 1


def test_a_drifted_short_is_still_the_short_the_bot_chose():
    short, half = B.EXPOSURES.index(-0.97), B.EXPOSURES.index(-0.5)
    assert B.position_index(-0.72) == half                      # nearest entry alone would say half short
    assert B.position_index(-0.72, held=-0.97) == short          # ETH fell 15% since we shorted
    assert B.position_index(-0.3, held=-0.97) == B.position_index(-0.3)   # too far: something else happened
    assert B.position_index(0.5, held=-0.97) == B.EXPOSURES.index(0.5)
    step = B.decide_live(_Plan(-0.97), 0.0, WALL, 2000.0, -0.72, minutes_to_midnight=600, roll_before_min=20,
                         held=-0.97)
    assert step.action == "hold"                                 # no pointless close and reopen


def test_field_history_starts_at_the_round_start():
    from tradem.engine import build_field

    class Client:
        def ranking_timeline(self, start, end):
            self.start = start
            return []
    c = Client()
    now = datetime(2026, 12, 7, 2, 0, tzinfo=CET)
    build_field(c, None, now=now, history_path=None, since=datetime(2026, 12, 7, 0, 0, tzinfo=CET))
    assert c.start == datetime(2026, 12, 7, 0, 0, tzinfo=CET)    # not 20:00 the evening before
    build_field(c, None, now=now, history_path=None, since=datetime(2026, 12, 14, 0, 0, tzinfo=CET))
    assert c.start == now - timedelta(hours=6)                   # a round that has not started: no limit


def test_leaderboard_values_get_open_loans_subtracted():
    from tradem.exposure import Panel, correct_loans
    times = np.arange(8) * 600.0
    eth = np.array([1500, 1500, 1500, 1500, 1450, 1400, 1400, 1400], float)
    shorter = [1e6, 1e6, 1e6, 1.97e6, 1.97e6, 1.97e6, None, None]
    coins = 0.97e6 / 1500                                   # 646.67 ETH borrowed and sold at $1,500
    shorter[6] = shorter[7] = 1.97e6 - coins * 1400         # repaid at $1,400: real value stays
    idle = [1e6] * 8
    p = Panel(times, ["S", "I"], {"S": "S", "I": "I"}, np.array([shorter, idle], float).T)
    v = correct_loans(p, eth, cost=0.0).values                 # costs: test_exposure
    assert v[3, 0] == pytest.approx(1e6)                    # the moment of the loan: no gain at all
    assert v[5, 0] == pytest.approx(1.97e6 - coins * 1400)  # ETH fell: the short made money
    assert v[7, 0] == pytest.approx(v[5, 0])                # after repaying: same real value
    assert np.all(v[:, 1] == 1e6)                           # an idle team is untouched


def test_traded_since_reads_only_live_successful_trades(tmp_path):
    path = tmp_path / "trades.csv"
    path.write_text("time,mode,side,coin,amount_from_source,usd_notional,min_rate,status,detail\n"
                    "2026-12-14T00:30:00+00:00,DRY,BUY,ETH,20,20,1,ok,\n"
                    "2026-12-14T00:40:00+00:00,LIVE,LOAN,ETH,1,1,0,ok,\n"
                    "2026-12-14T00:50:00+00:00,LIVE,BUY,ETH,20,20,1,error,\n")
    start = datetime(2026, 12, 14, 0, 0, tzinfo=CET)
    assert not bot._traded_since(str(path), start)
    with open(path, "a") as fh:
        fh.write("2026-12-14T01:00:00+00:00,LIVE,SELL,ETH,1,1500,1,ok,\n")
    assert bot._traded_since(str(path), start)
    assert not bot._traded_since(str(path), datetime(2026, 12, 15, 0, 0, tzinfo=CET))
    assert not bot._traded_since(str(tmp_path / "missing.csv"), start)


def test_a_round_never_ends_without_a_trade(monkeypatch, tmp_path):
    """Rules Sec. 4(4): no trade in the final round means no prize. Here every position is a sure
    top K (we are the only team), so the plan holds cash; the bot still makes one token buy."""
    p = FakePlatform(fee=0.001)
    monkeypatch.setattr(bot, "_now", lambda: datetime(2026, 12, 15, 12, 0, tzinfo=CET))   # finals, day 2
    monkeypatch.setattr(bot, "minutes_to_midnight", lambda: 600.0)
    monkeypatch.setattr(bot, "_context", lambda cb: bot.engine.fallback_context())
    monkeypatch.setattr(bot.engine, "build_field", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no history")))
    run_cycles(monkeypatch, tmp_path, p, [lambda pl: None, lambda pl: None],
               argv_extra=["--strategy", "bellman", "--round", "final"])
    assert 0 < p.bal["ETH"] * p.prices["ETH"] < 25           # one $20 buy, nothing else
    # The log is stamped with the real clock, so look from before today rather than from the faked round start.
    assert bot._traded_since(str(tmp_path / "logs" / "trades.csv"), datetime(2020, 1, 1, tzinfo=CET))


def test_best_position_shown_on_a_tie_is_the_held_one_or_the_safest():
    ex = B.EXPOSURES
    assert ex[bot._best_position([1.0] * 5, ex, here=2)] == 0.0          # all sure: hold cash, not "short"
    assert ex[bot._best_position([1.0] * 5, ex, here=4)] == 1.0          # holding long: keep it
    assert ex[bot._best_position([0.5, 0.6, 0.6, 0.7, 0.6], ex, here=2)] == 0.5


def test_compliance_counts_only_trades_inside_the_round_in_either_time_zone():
    from datetime import timezone
    start = datetime(2026, 12, 14, 0, 0, tzinfo=CET)                 # 23:00 UTC on Dec 13
    assert bot._compliance_since(start) == datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
    assert bot.COMPLIANCE_AFTER_H == 3.0                                # 03:00 Polish time: inside the round either way
    assert start + timedelta(hours=bot.COMPLIANCE_AFTER_H) > bot._compliance_since(start) + timedelta(hours=1)
