"""Monte Carlo rank optimizer.

We are ranked, not paid by profit, so the question is never "what makes the most money"
but "which position gives the best chance of finishing in the top K". For each candidate
position we simulate thousands of BTC/ETH paths to the end of the round, move every
competitor with its estimated exposure, and count how often we finish in the top K.

Model, in plain words:
- BTC and ETH returns to the end of the round: correlated, fat-tailed (Student t),
  with an optional expected move (your "view"; zero by default).
- Each competitor keeps roughly its current exposure, plus random changes that grow
  with the time left (they will trade too), plus its own leftover noise.
- Our cost of switching: 0.25% fee on each traded leg, plus the 2% loan fee and any
  overnight loan interest for short positions.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np

from .config import FEE, LOAN_DAILY_INTEREST, LOAN_FEE
from .market import MarketStats


@dataclass(frozen=True)
class Allocation:
    name: str
    w_btc: float
    w_eth: float
    lock_at: float | None = None   # lock-in plan: hold this until our value reaches lock_at, then cash

    @property
    def is_long_only(self) -> bool:
        return self.w_btc >= 0 and self.w_eth >= 0 and self.w_btc + self.w_eth <= 1.0 + 1e-9


@dataclass
class Competitor:
    team_id: str
    name: str
    value: float
    w_btc: float
    w_eth: float
    idio_vol_h: float = 0.0
    switch_rate_h: float | None = None   # how often it changes position, per hour (None: default)
    w_sd: float = 0.0                    # how unsure we are about its current weights
    wins_ties: bool = False              # ranked above us when our values are exactly equal


@dataclass
class Outcome:
    allocation: Allocation
    p_target: float        # chance of finishing in the top K
    p_first: float         # chance of finishing 1st
    expected_rank: float
    expected_value: float
    p10_value: float       # bad case: 10th percentile of final value
    cost: float            # fees paid to switch into this allocation


def simulate_market(n_sims: int, horizon_h: float, stats: MarketStats, *, view_btc: float = 0.0,
                    view_eth: float = 0.0, df: float = 4.0, extra_var: tuple[float, float] = (0.0, 0.0),
                    rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Simple returns of BTC and ETH from now to the end of the round.

    extra_var adds variance (BTC, ETH) for scheduled events inside the horizon.
    """
    h = max(float(horizon_h), 1e-6)
    corr = float(np.clip(stats.corr, -0.99, 0.99))
    chol = np.linalg.cholesky(np.array([[1.0, corr], [corr, 1.0]]))
    z = rng.standard_normal((n_sims, 2)) @ chol.T
    if df and df > 2:
        # Shared chi-square: both coins crash together in the tails, like real crypto.
        g = rng.chisquare(df, n_sims) / df
        z = z / np.sqrt(g)[:, None] * np.sqrt((df - 2) / df)
    sig = np.sqrt(np.array([stats.vol_btc_h, stats.vol_eth_h]) ** 2 * h + np.array(extra_var, dtype=float))
    mu = np.log1p([view_btc, view_eth]) - 0.5 * sig ** 2
    x = np.clip(mu + sig * z, -10 * sig, 10 * sig)
    r = np.expm1(x)
    return r[:, 0], r[:, 1]


def switching_cost(value: float, current: Allocation, target: Allocation, *, fee: float = FEE,
                   loan_fee: float = LOAN_FEE, loan_nights: int = 0,
                   daily_interest: float = LOAN_DAILY_INTEREST) -> float:
    """USD cost of moving from current to target weights.

    A short held across the nightly loan charge (00:50-01:00 Polish time) either pays the
    interest (1% of the loan, measured) or is rolled: closed before the charge and opened again
    after it (loan fee + two trades). Each night costs whichever is cheaper.
    """
    turnover = abs(target.w_btc - current.w_btc) + abs(target.w_eth - current.w_eth)
    cost = fee * turnover * value
    for cur, tgt in ((current.w_btc, target.w_btc), (current.w_eth, target.w_eth)):
        newly_borrowed = max(0.0, -tgt) - max(0.0, -cur)
        if newly_borrowed > 0:
            cost += loan_fee * newly_borrowed * value
    short_total = max(0.0, -target.w_btc) + max(0.0, -target.w_eth)
    per_night = min(daily_interest, loan_fee + 2 * fee)
    cost += per_night * loan_nights * short_total * value
    return cost


def switch_rate(changes: int, hours_observed: float, static: bool) -> float:
    """Position changes per hour, with a prior so a few hours of data do not mean "never".

    A team whose value has never moved (idle, or sitting in cash) gets a much smaller prior.
    """
    prior = 0.1 if static else 0.5
    return (changes + prior) / (max(hours_observed, 0.0) + 24.0)


def exposure_uncertainty(horizon_h: float) -> float:
    """How much a competitor's exposure may drift before the end (standard deviation).

    0.1 for the next few minutes, rising to 0.3 when two days or more are left.
    """
    return 0.1 + 0.2 * min(1.0, max(horizon_h, 0.0) / 48.0)


def _field_paths(competitors: Sequence[Competitor], rb: np.ndarray, re: np.ndarray, horizon_h: float, n_sims: int,
                 rng: np.random.Generator, exposure_sd: float | None, mix_tau_h: float | None
                 ) -> tuple[np.ndarray, np.ndarray]:
    """Final values of every competitor on each simulated market path, and who wins ties with us."""
    comps = [c for c in competitors if np.isfinite(c.value) and c.value > 0]
    if not comps:
        return np.zeros((n_sims, 0)), np.zeros(0, dtype=bool)
    v = np.array([c.value for c in comps])
    wb = np.nan_to_num(np.array([c.w_btc for c in comps]))
    we = np.nan_to_num(np.array([c.w_eth for c in comps]))
    idio = np.nan_to_num(np.array([c.idio_vol_h for c in comps])) * np.sqrt(max(horizon_h, 0.0))
    n = len(comps)
    h = max(horizon_h, 0.0)
    wb_s = np.broadcast_to(wb, (n_sims, n)).copy()
    we_s = np.broadcast_to(we, (n_sims, n)).copy()
    rates = [c.switch_rate_h for c in comps]
    per_team = any(r is not None for r in rates)
    if per_team or mix_tau_h:
        # Activity model: a team switches with its own rate to the position of another
        # team (picked at random) for a random part of the time left. Teams that never
        # trade keep their exact value, which keeps ties with idle $1M teams intact.
        default_rate = 1.0 / mix_tau_h if mix_tau_h else 1.0 / 24.0
        lam = np.array([default_rate if r is None else max(float(r), 0.0) for r in rates])
        switch = rng.random((n_sims, n)) < (1.0 - np.exp(-lam * h))[None, :]
        if n > 1:
            donor = rng.integers(0, n - 1, (n_sims, n))
            donor += donor >= np.arange(n)[None, :]     # never yourself
            share = rng.random((n_sims, n))
            wb_s += np.where(switch, (wb[donor] - wb_s) * share, 0.0)
            we_s += np.where(switch, (we[donor] - we_s) * share, 0.0)
        est_sd = np.array([max(float(c.w_sd), 0.0) for c in comps])
        if exposure_sd is not None:
            est_sd[:] = exposure_sd
        elif not per_team:
            est_sd[:] = 0.1
    else:
        est_sd = np.full(n, exposure_uncertainty(horizon_h) if exposure_sd is None else exposure_sd)
    wb_s += rng.standard_normal((n_sims, n)) * (est_sd / np.sqrt(2))[None, :]
    we_s += rng.standard_normal((n_sims, n)) * (est_sd / np.sqrt(2))[None, :]
    growth = 1.0 + rb[:, None] * wb_s + re[:, None] * we_s + idio[None, :] * rng.standard_normal((n_sims, n))
    comp_final = v[None, :] * np.maximum(growth, 0.0)
    wins = np.array([bool(c.wins_ties) for c in comps])
    return comp_final, wins


def simulate_field(competitors: Sequence[Competitor], horizon_h: float, stats: MarketStats, *, n_sims: int = 6000,
                   seed: int | None = 7, view_btc: float = 0.0, view_eth: float = 0.0,
                   extra_var: tuple[float, float] = (0.0, 0.0), mix_tau_h: float | None = None,
                   exposure_sd: float | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """BTC and ETH returns to the end of the round, and every competitor's final value on each path."""
    rng = np.random.default_rng(seed)
    rb, re = simulate_market(n_sims, horizon_h, stats, view_btc=view_btc, view_eth=view_eth,
                             extra_var=extra_var, rng=rng)
    finals, _ = _field_paths(competitors, rb, re, horizon_h, n_sims, rng, exposure_sd, mix_tau_h)
    return rb, re, finals


def evaluate(my_value: float, current: Allocation, candidates: Sequence[Allocation],
             competitors: Sequence[Competitor], target_rank: int, horizon_h: float, stats: MarketStats, *,
             n_sims: int = 20000, seed: int | None = 7, view_btc: float = 0.0, view_eth: float = 0.0,
             loan_nights: int = 0, exposure_sd: float | None = None,
             extra_var: tuple[float, float] = (0.0, 0.0), mix_tau_h: float | None = None,
             valuation_spike: tuple[float, float] | None = None) -> list[Outcome]:
    """Score every candidate. Best first (highest chance of top K, then expected value).

    mix_tau_h: if set, each competitor switches, with probability 1 - exp(-horizon/tau), to
    the position of another team picked at random, for a random part of the time left. That
    models a field which keeps trading, using the field's own mix of positions. Without it,
    competitors keep their position plus noise that grows with the time left.
    """
    rng = np.random.default_rng(seed)
    rb, re = simulate_market(n_sims, horizon_h, stats, view_btc=view_btc, view_eth=view_eth,
                             extra_var=extra_var, rng=rng)
    if valuation_spike:
        # The final leaderboard valuation may use the platform's spiked price (about +0.7%,
        # about 15% of the time per coin). It lifts every holder of that coin, us included.
        p, size = valuation_spike
        rb = rb + (rng.random(n_sims) < p) * size * (1.0 + rb)
        re = re + (rng.random(n_sims) < p) * size * (1.0 + re)
    comp_final, wins = _field_paths(competitors, rb, re, horizon_h, n_sims, rng, exposure_sd, mix_tau_h)

    h = max(horizon_h, 1e-6)
    outcomes: list[Outcome] = []
    for alloc in candidates:
        cost = switching_cost(my_value, current, alloc, loan_nights=loan_nights)
        start = my_value - cost
        mine = start * (1.0 + alloc.w_btc * rb + alloc.w_eth * re)
        if alloc.lock_at:
            mine = _apply_lock_in(mine, start, alloc, stats, h, extra_var, rng)
        # Exact ties only happen with idle teams while we are idle too (all at $1,000,000).
        # The live leaderboard orders ties alphabetically by team name; we count them against us.
        rank = 1 + (comp_final > mine[:, None]).sum(axis=1) + ((comp_final == mine[:, None]) & wins[None, :]).sum(axis=1)
        outcomes.append(Outcome(
            allocation=alloc,
            p_target=float(np.mean(rank <= target_rank)),
            p_first=float(np.mean(rank == 1)),
            expected_rank=float(rank.mean()),
            expected_value=float(mine.mean()),
            p10_value=float(np.percentile(mine, 10)),
            cost=float(cost),
        ))
    outcomes.sort(key=lambda o: (-o.p_target, -o.expected_value))
    return outcomes


def _apply_lock_in(terminal: np.ndarray, start: float, alloc: Allocation, stats: MarketStats, h: float,
                   extra_var: tuple[float, float], rng: np.random.Generator, fee: float = FEE) -> np.ndarray:
    """Final value of a lock-in plan: hold the allocation until the value touches lock_at, then cash.

    For a random walk that ends at x, the chance that it touched a level b > 0 on the way is
    exp(-2 b (b - x) / variance) (Brownian bridge; 1 if it ends above b). That lets us score the
    plan from the same terminal draws as every other candidate.
    """
    wb, we = alloc.w_btc, alloc.w_eth
    var = (wb * stats.vol_btc_h) ** 2 + (we * stats.vol_eth_h) ** 2 \
        + 2 * wb * we * stats.corr * stats.vol_btc_h * stats.vol_eth_h
    var = var * h + wb * wb * extra_var[0] + we * we * extra_var[1]
    if var <= 0 or start <= 0:
        return terminal
    b = np.log(alloc.lock_at / start)
    locked = alloc.lock_at * (1.0 - fee * (abs(wb) + abs(we)))
    if b <= 0:
        return np.full_like(terminal, locked)
    x = np.log(np.maximum(terminal, 1e-9) / start)
    p_hit = np.where(x >= b, 1.0, np.exp(-2.0 * b * (b - x) / var))
    return np.where(rng.random(len(terminal)) < p_hit, locked, terminal)


def lockin_candidates(my_value: float, competitors: Sequence[Competitor], target_rank: int, *,
                      fee: float = FEE, buffer: float = 0.0005) -> list[Allocation]:
    """Plans that hold ETH (or BTC) until we are above today's cutoff by the selling cost, then cash.

    The cutoff is the value of the K-th best competitor now (the idle teams' $1M wall when most
    of the field never trades). Backtests: this kind of plan reached the top 20 in about 90% of
    rounds against a mostly idle field.
    """
    ranked = sorted((c.value for c in competitors if np.isfinite(c.value)), reverse=True)
    if len(ranked) < target_rank:
        return []
    level = ranked[target_rank - 1] * (1.0 + fee + buffer)
    if my_value >= level:
        return []
    return [Allocation(f"ETH until ${level:,.0f}, then cash", 0.0, 1.0, lock_at=level),
            Allocation(f"BTC until ${level:,.0f}, then cash", 1.0, 0.0, lock_at=level)]


def default_candidates(current: Allocation, competitors: Sequence[Competitor], target_rank: int, *,
                       allow_short: bool = False, short_sizes: Sequence[float] = (0.5, 1.0),
                       my_value: float | None = None) -> list[Allocation]:
    """A small menu of positions worth comparing, including copies of the teams at the cutoff
    and, when my_value is given, lock-in plans."""
    menu = [
        Allocation("Hold (current)", current.w_btc, current.w_eth),
        Allocation("Cash", 0.0, 0.0),
        Allocation("BTC 50%", 0.5, 0.0),
        Allocation("BTC 100%", 1.0, 0.0),
        Allocation("ETH 50%", 0.0, 0.5),
        Allocation("ETH 100%", 0.0, 1.0),
        Allocation("BTC 50% / ETH 50%", 0.5, 0.5),
    ]
    ranked = sorted((c for c in competitors if np.isfinite(c.value)), key=lambda c: -c.value)
    # Teams just inside and just outside the cutoff are the ones we race against.
    for k in (target_rank - 1, target_rank):
        if 0 <= k < len(ranked):
            c = ranked[k]
            if np.isfinite(c.w_btc) and np.isfinite(c.w_eth):
                wb, we = float(c.w_btc), float(c.w_eth)
                if not allow_short:
                    wb, we = max(wb, 0.0), max(we, 0.0)
                    total = wb + we
                    if total > 1.0:
                        wb, we = wb / total, we / total
                menu.append(Allocation(f"Copy #{k + 1} {c.name}", round(wb, 2), round(we, 2)))
    if my_value is not None:
        menu += lockin_candidates(my_value, competitors, target_rank)
    if allow_short:
        for size in short_sizes:
            menu += [Allocation(f"Short BTC {size:.0%}", -size, 0.0),
                     Allocation(f"Short ETH {size:.0%}", 0.0, -size)]
    return _dedupe(menu)


def _dedupe(menu: Iterable[Allocation]) -> list[Allocation]:
    seen: set[tuple[float, float]] = set()
    out = []
    for a in menu:
        key = (round(a.w_btc, 2), round(a.w_eth, 2), a.lock_at)
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out
