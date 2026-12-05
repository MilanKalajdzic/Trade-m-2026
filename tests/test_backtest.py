import numpy as np
import pytest

from tradem.backtest import ROUND_H, WARMUP_H, Book, make_field, run_backtest, run_field, windows
from tradem.tournament import Competitor, MarketStats, evaluate, Allocation, switch_rate


def synthetic_history(hours=WARMUP_H + 3 * ROUND_H + 10, seed=0):
    rng = np.random.default_rng(seed)
    r = rng.multivariate_normal([0, 0], np.array([[1, 0.85], [0.85, 1]]) * 0.008 ** 2, size=hours)
    t = 1_700_000_000 + 3600.0 * np.arange(hours)
    return t, 50_000 * np.exp(np.cumsum(r[:, 0])), 2_000 * np.exp(np.cumsum(r[:, 1]))


def test_book_charges_fees_and_loan_fees():
    b = Book()
    b.set_weights(0.0, 1.0, 50_000, 2_000)
    assert b.value(50_000, 2_000) == pytest.approx(1_000_000 * (1 - 0.0025))
    s = Book()
    s.set_weights(0.0, -0.5, 50_000, 2_000)          # 0.25% on 50% + 2% loan fee on 50%
    assert s.value(50_000, 2_000) == pytest.approx(1_000_000 - 1_250 - 10_000)
    s.charge_rolling(50_000, 2_000)
    assert s.value(50_000, 2_000) < 1_000_000 - 11_250 - 12_000


def test_field_has_the_requested_size_and_cash_teams_stay_at_one_million():
    t, btc, eth = synthetic_history()
    w = windows(t, btc, eth)[0]
    teams = make_field(20, np.random.default_rng(1))
    values, wb, we = run_field(w, teams)
    assert values.shape == (ROUND_H + 1, 20)
    cash = [j for j, (kind, _) in enumerate(teams) if kind == "cash"]
    assert cash and np.all(values[:, cash] == 1_000_000)


def test_backtest_runs_end_to_end():
    t, btc, eth = synthetic_history()
    results = run_backtest(t, btc, eth, field_size=9, target_rank=3, n_sims=200, every_h=24)
    names = [r.policy for r in results]
    assert names == ["Cash all round", "All-in ETH, hold", "Trend follower", "Lock-in above $1M",
                     "Optimizer", "Optimizer + shorts"]
    assert all(len(r.ranks) == len(results[0].ranks) > 0 for r in results)
    assert all(1 <= rank <= 10 for r in results for rank in r.ranks)


def test_idle_teams_keep_their_tie_with_us():
    # Lesson from the backtest: 15 idle teams sit at exactly $1M. Staying in cash ties them.
    idle = [Competitor(str(i), "idle", 1_000_000, 0.0, 0.0, switch_rate_h=switch_rate(0, 96, True)) for i in range(15)]
    longs = [Competitor(f"L{i}", "long", 990_000, 1.0, 0.0, switch_rate_h=switch_rate(1, 96, False), w_sd=0.1)
             for i in range(10)]
    cash = Allocation("Hold (current)", 0.0, 0.0)
    out = {o.allocation.name: o for o in evaluate(1_000_000, cash, [cash, Allocation("BTC 100%", 1, 0)],
                                                  idle + longs, 20, 24, MarketStats(0.008, 0.009, 0.85),
                                                  n_sims=5000, seed=1)}
    assert out["Hold (current)"].p_target > 0.85
    assert out["Hold (current)"].p_target > out["BTC 100%"].p_target


def test_league_runs_every_policy_on_the_same_rounds():
    from tradem.backtest import BellmanPolicy, ChasePolicy, run_league
    t, btc, eth = synthetic_history()
    res = run_league(t, btc, eth, {"Cash": lambda: (lambda w, h, b: None),
                                   "Short chase": lambda: ChasePolicy("short", 0.0025),
                                   "Bellman": lambda: BellmanPolicy(3, n_sims=500, dx=0.003)},
                     field_size=9, limit=1)
    assert [len(r.ranks) for r in res.values()] == [1, 1, 1]
    assert all(1 <= r.ranks[0] <= 10 for r in res.values())
