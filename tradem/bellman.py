"""Bellman tournament controller: at every hour, the position with the best chance of a top-K finish.

We are ranked, not paid by profit. So instead of guessing the market, this solves the control
problem exactly (on a grid), by backward induction over the hours left in the round:

    state:    our value V, ETH's log return m since the solve, and our current position
    actions:  ETH weight in EXPOSURES (short with a loan, cash, half long, long)
    costs:    trading fee on the weight we change, loan fee on a new short, the nightly
              roll of a short (closed before the 00:50-01:00 Polish-time loan charge, reopened after), and
              buying back a short at the end of the round
    market:   hourly ETH moves with fat tails (a martingale: no view on direction)
    goal:     P(V_T > C_T), where C_T is the K-th best value in the field at the end

The field enters through C_T. We simulate the other teams to the end of the round (their
estimated positions, how often each one trades, with the same model as the optimizer) and
record, for every simulated ETH return m_T, where the cutoff landed. That gives the cutoff's
distribution conditional on the market, F(v | m) = P(C_T < v | m_T = m). Because the
field mostly moves with the market, this is what makes the controller contrarian when it
is behind and makes it copy the cutoff's exposure when it is ahead.

Special cases it reproduces without being told: against an idle field (cutoff = the $1M
wall) it chases until just above the wall and then sits in cash (the lock-in), and with
more time left it is willing to aim higher.

The policy is a lookup table over (hour, position, value, ETH return), so between solves
the bot only looks up the action for the state it is in. Ties are counted against us
(the live leaderboard lists equal values alphabetically by team name: 380 of 380 stamps in the
eliminations; how the final ranking breaks ties is not known).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .config import FEE, LOAN_FEE, START_VALUE, VALUATION_HAIRCUT

EXPOSURES = (-0.97, -0.5, 0.0, 0.5, 1.0)   # ETH weight of each position (negative: short with a loan)
STICKY = 0.001                              # switch only for at least +0.1 points of probability


# ------------------------------------------------------------------ market kernel
def t_samples(df: float = 3.0, n: int = 200_000, seed: int = 11) -> np.ndarray:
    """Unit-variance Student t draws: the shape of an hourly move. Hourly ETH and BTC moves,
    standardized by the volatility forecast, fit a t with about 2.9 degrees of freedom."""
    z = np.random.default_rng(seed).standard_t(df, n)
    return z / math.sqrt(df / (df - 2.0))


_DEFAULT_Z: np.ndarray | None = None


def default_z() -> np.ndarray:
    global _DEFAULT_Z
    if _DEFAULT_Z is None:
        _DEFAULT_Z = t_samples()
    return _DEFAULT_Z


def kernel(sigma: float, dm: float, k_max: int, z: np.ndarray, drift: float = 0.0) -> np.ndarray:
    """Probabilities of an hourly ETH log move of k * dm, for k = -k_max..k_max.

    The weights are tilted so that the price is a martingale (E[exp(move)] = exp(drift)):
    without that, the grid would add a fake drift of about -0.5 sigma^2 per hour.
    """
    k = np.clip(np.rint(z * sigma / dm), -k_max, k_max).astype(int) + k_max
    p = np.bincount(k, minlength=2 * k_max + 1).astype(float)
    p /= p.sum()
    moves = (np.arange(2 * k_max + 1) - k_max) * dm
    target = math.exp(drift)

    def mean_exp(theta: float) -> float:          # increasing in theta
        w = p * np.exp(theta * moves)
        return float(np.sum(w * np.exp(moves)) / np.sum(w))
    lo, hi = -60.0, 60.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if mean_exp(mid) > target:
            hi = mid
        else:
            lo = mid
    w = p * np.exp(0.5 * (lo + hi) * moves)
    return w / w.sum()


# ------------------------------------------------------------------ cutoff model
def cutoff_table(lv: np.ndarray, m: np.ndarray, m_samples: np.ndarray | None,
                 cutoff_samples: np.ndarray | None, n_bins: int = 40) -> np.ndarray:
    """F[i, l] = P(C_T < exp(lv[i]) | m_T = m[l]), from simulated (m_T, C_T) pairs.

    Samples are grouped into n_bins bins of equal count along m_T; the empirical CDF of the
    cutoff is taken in each bin and interpolated between bin centers (flat beyond them).
    """
    if m_samples is None or cutoff_samples is None or len(m_samples) == 0:
        return np.ones((len(lv), len(m)))
    order = np.argsort(m_samples)
    ms = np.asarray(m_samples, float)[order]
    lc = np.log(np.maximum(np.asarray(cutoff_samples, float)[order], 1e-9))
    n_bins = max(1, min(n_bins, len(ms) // 50))
    edges = np.linspace(0, len(ms), n_bins + 1).astype(int)
    centers = np.empty(n_bins)
    cdfs = np.empty((n_bins, len(lv)))
    for b in range(n_bins):
        seg = slice(edges[b], edges[b + 1])
        centers[b] = ms[seg].mean()
        cdfs[b] = np.searchsorted(np.sort(lc[seg]), lv, side="left") / (edges[b + 1] - edges[b])
    if n_bins == 1:
        return np.repeat(cdfs[0][:, None], len(m), axis=1)
    pos = np.interp(m, centers, np.arange(n_bins))
    i0 = np.clip(np.floor(pos).astype(int), 0, n_bins - 2)
    f = (pos - i0)[None, :]
    return cdfs[i0].T * (1.0 - f) + cdfs[i0 + 1].T * f


# ------------------------------------------------------------------ the solver
@dataclass
class Plan:
    """A solved policy. Look up the action for the state the account is in."""
    v_anchor_lv: float          # log value at grid index i0 (log of $1M: the idle wall is on the grid)
    i0: int
    dx: float
    nx: int
    l0: int
    dm: float
    nm: int
    eth0: float                 # ETH price when solved (m = log(price / eth0))
    exposures: tuple[float, ...]
    policy: np.ndarray          # (hours, positions_before, nx, nm): index of the position to hold
    p_now: np.ndarray           # (positions, nx, nm): chance of the top K at hour 0 holding each position,
                                # switching costs included, from the position held at solve time
    from_pos: int               # the position p_now was computed from
    hours: int

    def _index(self, value: float, eth_price: float) -> tuple[int, int]:
        i = int(round((math.log(max(value, 1e-9)) - self.v_anchor_lv) / self.dx)) + self.i0
        l = int(round(math.log(eth_price / self.eth0) / self.dm)) + self.l0
        return min(max(i, 0), self.nx - 1), min(max(l, 0), self.nm - 1)

    def action(self, hours_since_solve: float, value: float, eth_price: float, current: int) -> int:
        k = min(max(int(hours_since_solve), 0), self.hours - 1)
        i, l = self._index(value, eth_price)
        return int(self.policy[k, current, i, l])

    def chances(self, value: float, eth_price: float) -> np.ndarray:
        """Chance of the top K for each position if we switched to it now (from the solve-time position)."""
        i, l = self._index(value, eth_price)
        return self.p_now[:, i, l].copy()


def nearest_position(eth_weight: float, exposures: Sequence[float] = EXPOSURES) -> int:
    return int(np.argmin([abs(eth_weight - e) for e in exposures]))


def position_index(eth_weight: float, exposures: Sequence[float] = EXPOSURES, held: float | None = None) -> int:
    """Which position we hold. A short keeps its coins, so its weight drifts as ETH moves (a 97%
    short is about -72% after ETH falls 15%): if the weight is still within a drift band of the
    position the bot last chose, that is the position, not the nearest menu entry."""
    if held is not None and held in exposures and held != 0.0 and eth_weight * held > 0 \
            and 0.6 * abs(held) <= abs(eth_weight) <= 1.5 * abs(held):
        return list(exposures).index(held)
    return nearest_position(eth_weight, exposures)


def switch_cost(e_from: float, e_to: float, fee: float = FEE, loan_fee: float = LOAN_FEE) -> float:
    """Fraction of our value lost by moving from one ETH weight to another.

    One loan at a time: changing the size of a short means closing it and opening a new one.
    """
    if e_from == e_to:
        return 0.0
    if e_from < 0 and e_to < 0:
        return fee * (abs(e_from) + abs(e_to)) + loan_fee * abs(e_to)
    return fee * abs(e_to - e_from) + (loan_fee * abs(e_to) if e_to < 0 else 0.0)


def _shift(padded: np.ndarray, s: float, dx: float, pad: int, nx: int) -> np.ndarray:
    """Rows of the padded table moved by s in log value (linear interpolation between rows)."""
    q = s / dx
    a = math.floor(q)
    f = q - a
    a = max(-pad, min(pad - 1, a))
    lo = padded[pad + a: pad + a + nx]
    if f == 0.0:
        return lo
    return lo * (1.0 - f) + padded[pad + a + 1: pad + a + 1 + nx] * f


def solve(value: float, eth_price: float, hours: int, sigma_h: float | Sequence[float],
          m_samples: np.ndarray | None, cutoff_samples: np.ndarray | None, *,
          current: int, exposures: Sequence[float] = EXPOSURES, roll_after: Sequence[bool] | None = None,
          fee: float = FEE, loan_fee: float = LOAN_FEE, dx: float = 0.001, dm_per_sigma: float = 1.0,
          z: np.ndarray | None = None, drift_h: float = 0.0, sticky: float = STICKY,
          wall: float = START_VALUE) -> Plan:
    """Backward induction over `hours` hourly steps.

    sigma_h: ETH hourly volatility, one number or one per step (events, time of day).
    roll_after[k]: step k contains the nightly loan charge (a short held over it pays a roll).
    current: index of the position held now.
    """
    hours = max(int(hours), 1)
    sig = np.broadcast_to(np.asarray(sigma_h, float), (hours,)).copy()
    rolls = np.zeros(hours, bool) if roll_after is None else np.asarray(roll_after, bool)[:hours]
    ex = tuple(float(e) for e in exposures)
    npos = len(ex)
    z = default_z() if z is None else z

    dm = float(np.median(sig)) * dm_per_sigma
    k_max = max(2, int(math.ceil(5.0 * sig.max() / dm)))
    sigma_t = float(np.sqrt(np.sum(sig ** 2)))
    m_range = min(max(4.5 * sigma_t, 6 * dm), 0.9)
    l0 = int(math.ceil(m_range / dm))
    nm = 2 * l0 + 1
    m = (np.arange(nm) - l0) * dm

    lv_now = math.log(value)
    x_range = min(m_range, 0.4) + 0.03
    wall_lv = math.log(wall)
    lo_i = math.floor((lv_now - x_range - wall_lv) / dx)
    hi_i = math.ceil((lv_now + x_range - wall_lv) / dx)
    nx = hi_i - lo_i + 1
    i0 = -lo_i                               # grid index of the wall
    lv = wall_lv + (np.arange(nx) - i0) * dx

    F = cutoff_table(lv, m, m_samples, cutoff_samples).astype(np.float32)
    pad = int(math.ceil(max(abs(math.log1p(max(ex) * (math.exp(k_max * dm) - 1))),
                            abs(math.log(max(1e-6, 1 + min(ex) * (math.exp(k_max * dm) - 1)))),
                            0.06) / dx + 0.03 / dx)) + 2     # room for roll and switching costs too

    def padded(u: np.ndarray) -> np.ndarray:
        return np.pad(u, ((pad, pad), (k_max, k_max)), mode="edge")

    # End of the round: shorts are bought back (one more trade); longs are valued at the market
    # price x 0.999 (the platform's valuation, measured), which costs the same as selling them.
    U = np.empty((npos, nx, nm), np.float32)
    for j, e in enumerate(ex):
        close = math.log1p(-(fee if e < 0 else VALUATION_HAIRCUT) * abs(e))
        U[j] = _shift(np.pad(F, ((pad, pad), (0, 0)), mode="edge"), close, dx, pad, nx)

    policy = np.empty((hours, npos, nx, nm), np.int8)
    p_now = np.empty((npos, nx, nm), np.float32)
    cost_shift = np.array([[math.log1p(-switch_cost(a, b, fee, loan_fee)) for b in ex] for a in ex])
    # Ties (e.g. every position is a sure top K) go to the position we hold, then to less risk:
    # never to whichever position happens to come first in the list. A short in a tie is closed
    # (its nightly roll costs money for nothing), so shorts lose ties even when we hold one.
    tie_break = np.array([-1e-6 * abs(e) - (3e-5 if e < 0 else 0.0) for e in ex], np.float32)[:, None, None]
    moves = (np.arange(2 * k_max + 1) - k_max) * dm
    kernels: dict[float, np.ndarray] = {}
    acc = np.empty((nx, nm), np.float32)
    tmp = np.empty((nx, nm), np.float32)
    # Row shift of every (position, move): constant over the steps, so computed once.
    shifts = []
    for e in ex:
        row = []
        for q in range(2 * k_max + 1):
            growth = 1.0 + e * math.expm1(moves[q])
            row.append(math.log(growth) if growth > 1e-6 else -10.0)
        shifts.append(row)
    for k in range(hours - 1, -1, -1):
        key = round(float(sig[k]) / dm, 3)            # the kernel depends on sigma / dm only
        if key not in kernels:
            kernels[key] = kernel(key * dm, dm, k_max, z, drift_h).astype(np.float32)
        p = kernels[key]
        nodes = np.nonzero(p > 1e-7)[0]
        W = np.empty_like(U)
        for j, e in enumerate(ex):
            roll = math.log1p(-(loan_fee + 2 * fee) * abs(e)) if (e < 0 and rolls[k]) else 0.0
            P = padded(U[j])
            acc.fill(0.0)
            for q in nodes:
                t = (shifts[j][q] + roll) / dx
                a = math.floor(t)
                f = t - a
                a = max(-pad, min(pad - 2, a))
                lo = P[pad + a: pad + a + nx, q: q + nm]
                np.multiply(lo, np.float32(p[q] * (1.0 - f)), out=tmp)
                acc += tmp
                if f > 0.0:
                    np.multiply(P[pad + a + 1: pad + a + 1 + nx, q: q + nm], np.float32(p[q] * f), out=tmp)
                    acc += tmp
            W[j] = acc
        Wp = [np.pad(W[j], ((pad, pad), (0, 0)), mode="edge") for j in range(npos)]
        newU = np.empty_like(U)
        for jp in range(npos):
            vals = np.stack([_shift(Wp[j], cost_shift[jp, j], dx, pad, nx) for j in range(npos)])
            bonus = tie_break.copy()
            bonus[jp] += np.float32(sticky + 1e-5)
            best = np.argmax(vals + bonus, axis=0).astype(np.int8)
            policy[k, jp] = best
            newU[jp] = np.take_along_axis(vals, best[None].astype(np.intp), axis=0)[0]
            if k == 0 and jp == current:
                p_now[:] = vals
        U = newU
    return Plan(wall_lv, i0, dx, nx, l0, dm, nm, float(eth_price), ex, policy, p_now, int(current), hours)


# ------------------------------------------------------------------ field -> cutoff samples
def cutoff_samples(competitors, target_rank: int, horizon_h: float, stats, *, n_sims: int = 6000,
                   seed: int | None = 7, extra_var: tuple[float, float] = (0.0, 0.0),
                   mix_tau_h: float | None = None) -> tuple[np.ndarray, np.ndarray | None]:
    """Simulate the field to the end of the round: (ETH log return, K-th best value) per path.

    Returns cutoff None when the field has fewer than K teams (any value makes the top K).
    """
    from .tournament import simulate_field

    rb, re, finals = simulate_field(competitors, horizon_h, stats, n_sims=n_sims, seed=seed,
                                    extra_var=extra_var, mix_tau_h=mix_tau_h)
    m = np.log1p(np.maximum(re, -0.999))
    if finals.shape[1] < target_rank:
        return m, None
    kth = -np.partition(-finals, target_rank - 1, axis=1)[:, target_rank - 1]
    return m, kth


# ------------------------------------------------------------------ live use
NAMES = {-0.97: "short", -0.5: "half short", 0.0: "cash", 0.5: "half long", 1.0: "long"}


def position_name(e: float) -> str:
    return NAMES.get(e, f"ETH {e:+.0%}")


def step_inputs(now, hours: int, sigma_h, round_end, events=None) -> tuple[np.ndarray, np.ndarray]:
    """Per-step ETH volatility (one number, or a forecast per hour; scheduled events are added)
    and which steps end with a nightly roll.

    A roll is the platform's nightly loan charge (shorts.next_loan_charge: 23:50 UTC, i.e. 00:50
    Polish time) inside the step, before the round's end. (On the last night the short is closed
    for good: the terminal cost covers that.)
    """
    from datetime import timedelta

    from .events import EVENTS
    from .shorts import next_loan_charge

    events = EVENTS if events is None else events
    sig = np.asarray(sigma_h, dtype=float)
    if sig.ndim == 0 or len(sig) == 0:
        sig = np.full(hours, float(sig) if sig.ndim == 0 else 0.01)
    elif len(sig) < hours:
        sig = np.concatenate([sig, np.full(hours - len(sig), sig[-1])])
    var = sig[:hours] ** 2
    rolls = np.zeros(hours, bool)
    for k in range(hours):
        t0, t1 = now + timedelta(hours=k), now + timedelta(hours=k + 1)
        var[k] += sum(e.move_eth ** 2 for e in events if t0 < e.time <= t1)
        charge = next_loan_charge(t0)
        rolls[k] = charge <= t1 and charge < round_end
    return np.sqrt(var), rolls


@dataclass
class LiveStep:
    action: str          # hold, switch, roll_close, wait
    target: float        # ETH weight to move to
    current: float       # ETH weight held now (nearest position)
    reason: str


def decide_live(plan: Plan | None, plan_age_h: float, value: float, eth_price: float, eth_exposure: float, *,
                minutes_to_midnight: float, roll_before_min: float, reopen_after_min: float = 20.0,
                round_over: bool = False, last_switch: tuple | None = None,
                now_s: float = 0.0, cooldown_min: float = 20.0, moved: float = 0.005,
                held: float | None = None) -> LiveStep:
    """What to do this minute.

    Rules on top of the plan: shorts are closed before midnight (and when the round is over), no
    short is opened in the minutes around midnight, and a switch straight back to the position
    we just left waits cooldown_min unless ETH has moved by `moved` since (so noise in the field
    estimate cannot make us ping-pong, but a lock-in after a real move happens at once).
    last_switch: (time in seconds, from weight, to weight, ETH price) of our last switch.
    """
    exposures = plan.exposures if plan is not None else EXPOSURES
    here = position_index(eth_exposure, exposures, held)
    current = exposures[here]
    if round_over:
        if eth_exposure < -0.02:
            return LiveStep("roll_close", 0.0, current, "round over: buy back the short")
        return LiveStep("wait", current, current, "round over: no new positions")
    near_midnight = minutes_to_midnight <= roll_before_min
    if eth_exposure < -0.02 and near_midnight:
        return LiveStep("roll_close", 0.0, current,
                        f"midnight in {minutes_to_midnight:.0f} min: close the short (1% loan interest at 01:00 Polish time)")
    if plan is None:
        return LiveStep("wait", current, current, "no plan yet")
    j = plan.action(plan_age_h, value, eth_price, here)
    target = exposures[j]
    if target == current:
        return LiveStep("hold", current, current, f"{position_name(current)} is still the best position")
    if target < 0 and (near_midnight or minutes_to_midnight > 24 * 60 - reopen_after_min):
        return LiveStep("wait", current, current, "the plan wants a short, but not this close to midnight")
    if last_switch is not None:
        when, frm, to, price_then = last_switch
        quiet = abs(eth_price / price_then - 1.0) < moved if price_then else True
        if to == current and frm == target and quiet and now_s - when < cooldown_min * 60:
            return LiveStep("wait", current, current,
                            f"the plan wants {position_name(target)} again: waiting {cooldown_min:.0f} min before switching back")
    return LiveStep("switch", target, current, f"{position_name(current)} -> {position_name(target)}")
