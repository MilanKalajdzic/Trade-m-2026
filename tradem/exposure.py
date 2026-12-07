"""Estimate how much BTC and ETH every team holds, from the leaderboard history.

The platform values every portfolio every 10 minutes. A team holding weights (w_btc,
w_eth) sees its value change by about w_btc * r_btc + w_eth * r_eth each interval, so a
regression of each team's returns on BTC and ETH returns recovers the weights.

BTC and ETH move together (correlation around 0.8 to 0.9), so the split between them is
hard to pin down, while the total crypto exposure is easy. We therefore regress on
  m = (r_btc + r_eth) / 2   (the common move)  -> total exposure b = w_btc + w_eth
  s = (r_eth - r_btc) / 2   (the spread)       -> tilt d = w_eth - w_btc
and shrink only the tilt toward an equal split. Huber weights stop single trades (fee
jumps, rebalancing) from dragging the fit, and recent intervals count more.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np


def parse_iso(text: str) -> float:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()


@dataclass
class Panel:
    times: np.ndarray          # epoch seconds, ascending, shape (T,)
    team_ids: list[str]
    names: dict[str, str]
    values: np.ndarray         # USD values, shape (T, N), nan where missing


def parse_timeline(timeline: list[dict]) -> Panel:
    """Turn GET /ui/api/ranking/timeline into a time x team matrix of values."""
    rows: dict[float, dict[str, float]] = {}
    names: dict[str, str] = {}
    for snap in timeline or []:
        if not isinstance(snap, dict) or not snap.get("createdAt"):
            continue
        t = parse_iso(snap["createdAt"])
        row = rows.setdefault(t, {})
        for entry in snap.get("snapshot") or []:
            if not isinstance(entry, dict):
                continue
            team = str(entry.get("id") or entry.get("name") or "")
            if not team:
                continue
            names.setdefault(team, str(entry.get("name") or team))
            try:
                value = float(entry.get("latestBaseCurrencyBalance", entry.get("balance")))
            except (TypeError, ValueError):
                continue
            if np.isfinite(value) and value > 0:
                row[team] = value
    times = np.array(sorted(rows), dtype=float)
    team_ids = sorted(names)
    col = {team: j for j, team in enumerate(team_ids)}
    values = np.full((len(times), len(team_ids)), np.nan)
    for i, t in enumerate(times):
        for team, value in rows[t].items():
            values[i, col[team]] = value
    return Panel(times, team_ids, names, values)


@dataclass
class TeamExposure:
    team_id: str
    name: str
    value: float          # latest portfolio value in USD
    w_btc: float          # fraction of the portfolio in BTC (negative = short)
    w_eth: float
    r2: float             # how well the fit explains the team's moves (nan if flat)
    idio_vol_h: float     # leftover noise per sqrt(hour), as a fraction of value
    n_obs: int
    recent_total: float = float("nan")   # total exposure from the last hour only
    static: bool = False      # value never moved: idle team, or sitting in cash all along
    changes: int = 0          # position changes seen in the history (hour by hour fits)
    hours_observed: float = 0.0
    w_sd: float = float("nan")   # standard error of the total exposure estimate

    @property
    def total(self) -> float:
        return self.w_btc + self.w_eth

    @property
    def moved(self) -> bool:
        """True when the last hour disagrees with the longer fit: the team probably just traded."""
        return bool(np.isfinite(self.recent_total) and abs(self.recent_total - self.total) > 0.25)

    def current_weights(self) -> tuple[float, float]:
        """Best guess of the weights right now: the long fit, rescaled to the recent total if they moved."""
        if not self.moved:
            return self.w_btc, self.w_eth
        if abs(self.total) > 0.1:
            k = self.recent_total / self.total
            return self.w_btc * k, self.w_eth * k
        return self.recent_total / 2.0, self.recent_total / 2.0


def fit_exposure(y: np.ndarray, m: np.ndarray, s: np.ndarray, time_w: np.ndarray,
                 tilt_prior_sd: float = 0.7, huber_k: float = 2.0, iters: int = 6) -> tuple[float, float, float, float]:
    """Robust weighted fit of y = b*m + d*s with a normal prior d ~ N(0, tilt_prior_sd^2).

    Returns (b, d, residual sd per observation, r2).
    """
    tw = time_w / time_w.mean()
    if not np.any(y):
        return 0.0, 0.0, 0.0, float("nan")
    w = tw.copy()
    sigma2 = float(np.average(y ** 2, weights=w)) or 1e-12
    b = d = 0.0
    e = y
    for _ in range(iters):
        lam = sigma2 / tilt_prior_sd ** 2
        a11 = np.sum(w * m * m)
        a12 = np.sum(w * m * s)
        a22 = np.sum(w * s * s) + lam
        r1 = np.sum(w * m * y)
        r2_ = np.sum(w * s * y)
        det = a11 * a22 - a12 * a12
        if det <= 1e-30:
            b = r1 / a11 if a11 > 0 else 0.0
            d = 0.0
        else:
            b = (a22 * r1 - a12 * r2_) / det
            d = (a11 * r2_ - a12 * r1) / det
        e = y - b * m - d * s
        scale = max(1.4826 * float(np.median(np.abs(e))), 1e-7)
        h = np.minimum(1.0, huber_k * scale / np.maximum(np.abs(e), 1e-12))
        w = tw * h
        sigma2 = max(float(np.sum(w * e ** 2) / np.sum(w)), 1e-14)
    total = float(np.sum(w * y ** 2))
    r2 = 1.0 - float(np.sum(w * e ** 2)) / total if total > 0 else float("nan")
    return float(b), float(d), float(np.sqrt(sigma2)), r2


def count_changes(y: np.ndarray, m: np.ndarray, s: np.ndarray, *, block: int = 6, threshold: float = 0.35,
                  tilt_prior_sd: float = 0.7) -> int:
    """How many times the total exposure jumped between consecutive one-hour blocks."""
    totals = []
    for k in range(0, len(y) - block + 1, block):
        sl = slice(k, k + block)
        if np.sum(m[sl] ** 2) > 0:
            b, _, _, _ = fit_exposure(y[sl], m[sl], s[sl], np.ones(block), tilt_prior_sd=tilt_prior_sd)
            totals.append(b)
    return int(np.sum(np.abs(np.diff(totals)) > threshold)) if len(totals) > 1 else 0


def spiked_intervals(panel: Panel, rb: np.ndarray, re: np.ndarray, exps: list["TeamExposure"], *,
                     threshold: float = 0.004, min_teams: int = 3) -> np.ndarray:
    """Intervals touched by a platform price spike at a valuation snapshot.

    The platform's price sometimes sits about 1% above the market. If a snapshot is taken
    then, every team holding crypto jumps by about 1% times its exposure, and drops back at
    the next snapshot, while Coinbase did not move. We look at the residuals of the teams
    with real exposure: if their median, scaled by exposure, is beyond the threshold, the
    interval is marked.
    """
    by_id = {e.team_id: e for e in exps}
    rows = []
    for j, team in enumerate(panel.team_ids):
        e = by_id.get(team)
        if e is None or not np.isfinite(e.total) or abs(e.total) < 0.3:
            continue
        v = panel.values[:, j]
        y = v[1:] / v[:-1] - 1.0
        rows.append((y - (e.w_btc * rb + e.w_eth * re)) / e.total)
    flags = np.zeros(len(rb), dtype=bool)
    if len(rows) < min_teams:
        return flags
    R = np.vstack(rows)
    enough = np.sum(np.isfinite(R), axis=0) >= min_teams
    if not enough.any():
        return flags
    z = np.full(len(rb), np.nan)
    z[enough] = np.nanmedian(R[:, enough], axis=0)
    flags[enough] = np.abs(z[enough]) > threshold
    return flags


def correct_loans(panel: Panel, eth_at: np.ndarray, jump: float = 0.25) -> Panel:
    """Values with open loans subtracted, like the final ranking (the live leaderboard does not).

    A team that borrows coins and sells them jumps up by the loan's value between two snapshots
    (more than +25% in 10 minutes, impossible from market moves) and stays there; repaying drops
    it back. The debt is tracked in ETH (the coin most teams short) at the price of each snapshot.
    Loans under 25% of a team's value are not detected.
    """
    raw = panel.values
    vals = raw.copy()
    eth_at = np.asarray(eth_at, dtype=float)
    drop = -jump / (1.0 + jump)
    for j in range(raw.shape[1]):
        debt, prev = 0.0, float("nan")
        for t in range(raw.shape[0]):
            v, p = raw[t, j], eth_at[t] if t < len(eth_at) else float("nan")
            if not (np.isfinite(v) and np.isfinite(p) and p > 0):
                continue
            if np.isfinite(prev) and prev > 0:
                change = v / prev - 1.0
                if change > jump:                       # borrowed and sold: proceeds show up as cash
                    debt += (v - prev) / p
                elif change < drop and debt > 0:        # bought back and repaid
                    debt = max(0.0, debt - (prev - v) / p)
            prev = v
            vals[t, j] = v - debt * p
    return Panel(panel.times, panel.team_ids, panel.names, vals)


def estimate_exposures(panel: Panel, btc_at: np.ndarray, eth_at: np.ndarray, *,
                       window: int = 36, half_life: float = 12.0, min_obs: int = 6,
                       tilt_prior_sd: float = 0.7, recent_obs: int = 6, spike_filter: bool = True,
                       exclude: np.ndarray | None = None) -> list[TeamExposure]:
    """Estimate every team's current weights.

    btc_at and eth_at are prices at panel.times. window is the number of most recent
    intervals used (36 x 10 min = 6 hours) and half_life how fast older ones fade.
    recent_obs intervals (6 = one hour) give a quick total-exposure reading that catches
    teams who just traded. Teams with fewer than min_obs usable intervals get nan weights.
    """
    btc_at = np.asarray(btc_at, dtype=float)
    eth_at = np.asarray(eth_at, dtype=float)
    T = len(panel.times)
    if T < 2:
        return []
    rb = btc_at[1:] / btc_at[:-1] - 1.0
    re = eth_at[1:] / eth_at[:-1] - 1.0
    if spike_filter and exclude is None:
        kw = dict(window=window, half_life=half_life, min_obs=min_obs, tilt_prior_sd=tilt_prior_sd, recent_obs=recent_obs)
        first = estimate_exposures(panel, btc_at, eth_at, spike_filter=False, **kw)
        flags = spiked_intervals(panel, rb, re, first)
        return estimate_exposures(panel, btc_at, eth_at, spike_filter=False, exclude=flags, **kw) if flags.any() else first
    keep = ~exclude if exclude is not None else np.ones(len(rb), dtype=bool)
    dt = np.diff(panel.times)
    step = float(np.median(dt)) if len(dt) else 600.0
    per_sqrt_hour = np.sqrt(3600.0 / step) if step > 0 else 1.0
    out: list[TeamExposure] = []
    for j, team in enumerate(panel.team_ids):
        v = panel.values[:, j]
        y = v[1:] / v[:-1] - 1.0
        ok = np.isfinite(y) & np.isfinite(rb) & np.isfinite(re) & keep
        all_idx = np.flatnonzero(ok)
        idx = all_idx[-window:]
        finite_v = v[np.isfinite(v)]
        last_value = finite_v[-1] if len(finite_v) else float("nan")
        static = bool(len(finite_v) >= 2 and np.ptp(finite_v) == 0.0)
        hours = len(all_idx) * step / 3600.0
        changes = count_changes(y[all_idx], (rb[all_idx] + re[all_idx]) / 2.0, (re[all_idx] - rb[all_idx]) / 2.0,
                                block=recent_obs, tilt_prior_sd=tilt_prior_sd) if not static else 0
        if len(idx) < min_obs:
            out.append(TeamExposure(team, panel.names.get(team, team), float(last_value),
                                    float("nan"), float("nan"), float("nan"), float("nan"), int(len(idx)),
                                    static=static, changes=changes, hours_observed=hours))
            continue
        age = (len(idx) - 1) - np.arange(len(idx))
        tw = 0.5 ** (age / half_life)
        m = (rb[idx] + re[idx]) / 2.0
        s = (re[idx] - rb[idx]) / 2.0
        b, d, resid, r2 = fit_exposure(y[idx], m, s, tw, tilt_prior_sd=tilt_prior_sd)
        recent = slice(-recent_obs, None)
        b_recent, _, _, _ = fit_exposure(y[idx][recent], m[recent], s[recent], np.ones(len(m[recent])),
                                         tilt_prior_sd=tilt_prior_sd)
        recent_total = float(b_recent)
        tw_n = tw / tw.mean()
        se_total = resid / np.sqrt(max(float(np.sum(tw_n * m * m)), 1e-18))
        out.append(TeamExposure(
            team_id=team,
            name=panel.names.get(team, team),
            value=float(last_value),
            w_btc=(b - d) / 2.0,
            w_eth=(b + d) / 2.0,
            r2=r2,
            idio_vol_h=resid * per_sqrt_hour,
            n_obs=int(len(idx)),
            recent_total=recent_total,
            static=static,
            changes=changes,
            hours_observed=hours,
            w_sd=0.0 if static else float(min(0.5, se_total + 0.05)),
        ))
    out.sort(key=lambda x: -x.value if np.isfinite(x.value) else float("inf"))
    return out
