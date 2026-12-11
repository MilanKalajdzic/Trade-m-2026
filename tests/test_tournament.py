import numpy as np
import pytest

from tradem.market import MarketStats
from tradem.tournament import (Allocation, Competitor, default_candidates, evaluate, simulate_market,
                               switching_cost)

STATS = MarketStats(vol_btc_h=0.0075, vol_eth_h=0.01, corr=0.85)
CASH = Allocation("Hold (current)", 0.0, 0.0)
MENU = [CASH, Allocation("BTC 100%", 1.0, 0.0), Allocation("ETH 100%", 0.0, 1.0)]


def run(my_value, current, comps, k=1, hours=24):
    menu = [Allocation("Hold (current)", current.w_btc, current.w_eth)] + [a for a in MENU[1:]] + [Allocation("Cash", 0, 0)]
    return evaluate(my_value, current, menu, comps, k, hours, STATS, n_sims=20000, seed=3, exposure_sd=0.0)


def test_leader_with_big_lead_stays_in_cash():
    comps = [Competitor(str(i), f"T{i}", 1_000_000, 0.0, 0.0) for i in range(5)]
    best = run(1_100_000, CASH, comps)[0]
    assert (best.allocation.w_btc, best.allocation.w_eth) == (0.0, 0.0)
    assert best.p_target == 1.0


def test_trailing_team_takes_the_most_volatile_bet():
    comps = [Competitor("lead", "Leader", 1_050_000, 0.0, 0.0)]
    out = {o.allocation.name: o for o in run(1_000_000, CASH, comps)}
    assert out["Cash"].p_target == 0.0
    assert out["ETH 100%"].p_target > out["BTC 100%"].p_target > 0.0
    assert run(1_000_000, CASH, comps)[0].allocation.name == "ETH 100%"


def test_leader_covers_the_chaser():
    # We lead by 2%; the only rival is all in ETH. Copying them locks the win.
    comps = [Competitor("chaser", "Chaser", 1_000_000, 0.0, 1.0)]
    out = {o.allocation.name: o for o in run(1_020_000, CASH, comps)}
    assert out["ETH 100%"].p_target > 0.99
    assert out["Cash"].p_target < 0.9
    assert run(1_020_000, CASH, comps)[0].allocation.name == "ETH 100%"


def test_switching_costs():
    v = 1_000_000
    assert switching_cost(v, CASH, Allocation("e", 0, 1)) == pytest.approx(2500)
    assert switching_cost(v, Allocation("e", 0, 1), Allocation("b", 1, 0)) == pytest.approx(5000)
    # Short half the portfolio in ETH: 0.25% trading fee on 50% + 2% loan fee on 50%.
    assert switching_cost(v, CASH, Allocation("s", 0, -0.5)) == pytest.approx(1250 + 10000)
    # A night costs the cheaper of the 1% interest (measured) and rolling the loan (2% + two 0.25% trades = 2.5%).
    assert switching_cost(v, CASH, Allocation("s", 0, -0.5), loan_nights=1) == pytest.approx(1250 + 10000 + 5000)
    assert switching_cost(v, CASH, Allocation("s", 0, -0.5), loan_nights=1,
                          daily_interest=0.10) == pytest.approx(1250 + 10000 + 12500)


def test_simulated_market_matches_inputs():
    rng = np.random.default_rng(0)
    rb, re = simulate_market(200_000, 24, STATS, rng=rng)
    lb, le = np.log1p(rb), np.log1p(re)
    assert np.std(lb) == pytest.approx(0.0075 * np.sqrt(24), rel=0.05)
    assert np.std(le) == pytest.approx(0.01 * np.sqrt(24), rel=0.05)
    assert np.corrcoef(lb, le)[0, 1] == pytest.approx(0.85, abs=0.03)
    assert abs(np.mean(rb)) < 0.002   # no view means no expected move


def test_candidate_menu_copies_teams_at_the_cutoff():
    comps = [Competitor(str(i), f"T{i}", 1_000_000 + 1000 * (10 - i), 0.1 * i, 0.0) for i in range(5)]
    names = [a.name for a in default_candidates(CASH, comps, target_rank=3)]
    # To finish top 3 we must beat the 3rd best other team (#3); #4 is the next threat.
    assert "Copy #3 T2" in names and "Copy #4 T3" in names
    assert not any(n.startswith("Short") for n in names)
    shorts = [a for a in default_candidates(CASH, comps, 3, allow_short=True) if a.name.startswith("Short")]
    assert len(shorts) == 4 and all(not a.is_long_only for a in shorts)   # BTC/ETH x 50%/100%


def test_ties_at_one_million_follow_the_platform_order():
    """Competition start: everyone, us included, idle at exactly $1M. 25 teams sort ahead of us."""
    from tradem.tournament import switch_rate
    idle = [Competitor(str(i), "idle", 1_000_000.0, 0.0, 0.0, switch_rate_h=switch_rate(0, 1, True), wins_ties=i < 25)
            for i in range(35)]
    cash = Allocation("Hold (current)", 0.0, 0.0)
    out = evaluate(1_000_000.0, cash, [cash], idle, 20, 24, STATS, n_sims=2000, seed=1, exposure_sd=0.0)
    assert out[0].p_target == 0.0                 # staying idle cannot get us into the top 20
    for c in idle:
        c.wins_ties = False
    out = evaluate(1_000_000.0, cash, [cash], idle, 20, 24, STATS, n_sims=2000, seed=1, exposure_sd=0.0)
    assert out[0].p_target == 1.0                 # the old, too friendly assumption


def test_valuation_spikes_can_lift_long_teams_over_a_cash_team():
    """Two hours left, we are $200 above a fully long rival, both just at the $1M wall."""
    rival = [Competitor("r", "Rival", 999_800.0, 1.0, 0.0, switch_rate_h=0.0)]
    cash = Allocation("Hold (current)", 0.0, 0.0)
    calm = MarketStats(1e-6, 1e-6, 0.85)                  # no market moves, only the valuation spike
    plain = evaluate(1_000_000.0, cash, [cash], rival, 1, 2, calm, n_sims=20000, seed=2, exposure_sd=0.0)
    spiky = evaluate(1_000_000.0, cash, [cash], rival, 1, 2, calm, n_sims=20000, seed=2, exposure_sd=0.0,
                     valuation_spike=(0.15, 0.007))
    assert plain[0].p_target == 1.0
    assert spiky[0].p_target == pytest.approx(0.85, abs=0.02)   # a spiked final valuation lifts the rival past us


def test_lock_in_plan_beats_holding_against_an_idle_wall():
    """We are $2,000 below 30 idle teams at exactly $1M; top 20 needs a finish above $1M."""
    from tradem.tournament import lockin_candidates, switch_rate
    idle = [Competitor(str(i), "idle", 1_000_000.0, 0.0, 0.0, switch_rate_h=switch_rate(0, 48, True), wins_ties=True)
            for i in range(30)]
    cur = Allocation("Hold (current)", 0.0, 0.0)
    from tradem.config import FEE
    plans = lockin_candidates(998_000.0, idle, 20)        # same fee setting as the simulation uses
    assert plans and all(p.lock_at == pytest.approx(1_000_000 * (1 + FEE + 0.0005)) for p in plans)
    menu = [cur, Allocation("ETH 100%", 0.0, 1.0)] + plans
    out = {o.allocation.name: o for o in evaluate(998_000.0, cur, menu, idle, 20, 96, STATS, n_sims=20000, seed=4)}
    eth_plan = out[plans[0].name]
    assert out["Hold (current)"].p_target == 0.0
    assert eth_plan.p_target > 0.8 > out["ETH 100%"].p_target    # touching beats finishing above
    assert lockin_candidates(1_004_000.0, idle, 20) == []   # already above: just cash
