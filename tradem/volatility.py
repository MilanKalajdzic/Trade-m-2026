"""Hourly volatility forecast for BTC and ETH (numpy only), from our research (docs/RESEARCH.md section 10).

Model: HAR-RV in logs with a leverage term, fit directly for each 24-hour block k = 1..7 ahead,
on returns deseasonalized by UTC-hour multipliers (separate weekday / weekend tables). Fit on
Coinbase hourly closes 2022-12-06 to 2026-12-05. Out of sample it beat every EWMA in 12 of 12
walk-forward folds (QLIKE 8 to 18% lower), and it is the only variant that stays calibrated
after sharp drops (the leverage term).

    r_i   = log(close_i / close_(i-1))        hourly log return of the hour starting at t_i (UTC)
    m_i   = MULT[coin][weekday|weekend][hour of t_i]
    rd_i  = r_i / m_i
    RV_d, RV_w, RV_m = mean(rd^2) over the last 24, 168, 720 hours
    lev   = min(sum of the last 24 r_i, 0) / sqrt(24 * RV_w)
    x     = [1, log RV_d, log RV_w, log RV_m, lev]
    for an hour j = 1..168 ahead, k = ceil(j / 24):
        sigma_j = sqrt(exp(x . b_k + s2_k / 2)) * m(hour j)        (b_k, s2_k = COEF[coin][k])

Hourly moves standardized by this forecast have fat tails (Student t, about 2.9 degrees of freedom),
and 5-day sums are about 15% wider than independent hours imply (MULTIDAY_VARIANCE_RATIO).
Use only complete hourly candles (the last close must be the end of a finished hour).
"""
from __future__ import annotations

import numpy as np

MULT = {
 "BTC": {
  "weekday": [1.1007, 1.2409, 1.0719, 0.903, 0.7942, 0.8868, 0.8624, 0.8918, 1.0341, 0.9336, 0.7975, 0.8468, 1.0707, 1.4003, 1.8145, 1.766, 1.2159, 1.3423, 1.2301, 1.2445, 1.2158, 1.11, 1.0492, 0.85],
  "weekend": [0.8308, 0.7363, 0.819, 0.6668, 0.6303, 0.5483, 0.7235, 0.5763, 0.621, 0.7024, 0.4924, 0.5412, 0.5728, 0.7158, 0.7313, 0.7104, 0.7357, 0.8131, 0.6649, 0.7604, 0.8267, 0.8648, 1.128, 0.9054]},
 "ETH": {
  "weekday": [1.1642, 1.2421, 1.0846, 0.8711, 0.7406, 0.8677, 0.8487, 0.894, 1.0288, 0.9152, 0.8046, 0.8582, 1.0429, 1.3049, 1.6215, 1.6625, 1.1703, 1.2817, 1.1503, 1.2279, 1.2089, 1.1639, 1.1245, 0.7927],
  "weekend": [0.8435, 0.8365, 0.8015, 0.6509, 0.6251, 0.7355, 0.7098, 0.5993, 0.6792, 0.6285, 0.5308, 0.5966, 0.5829, 0.7869, 0.9314, 0.7716, 0.9081, 1.003, 0.7687, 0.7897, 0.9349, 1.047, 1.1422, 0.9168]},
}

# COEF[coin][k] = [b0, b_d, b_w, b_m, b_lev, s2]; "POOL" is a single fit on both coins.
COEF = {
 "BTC": {
  "1": [-2.07405, 0.25264, 0.40244, 0.17672, -0.14844, 0.59472],
  "2": [-2.85702, 0.1303, 0.4041, 0.22551, -0.06073, 0.68246],
  "3": [-3.38049, 0.09454, 0.37216, 0.24725, -0.09355, 0.71087],
  "4": [-3.77111, 0.11334, 0.31941, 0.2424, -0.01923, 0.72984],
  "5": [-4.16539, 0.06178, 0.3078, 0.27274, -0.07701, 0.75151],
  "6": [-4.45828, 0.08274, 0.23403, 0.29982, -0.11674, 0.76083],
  "7": [-4.72518, 0.19043, 0.09751, 0.30236, -0.12678, 0.75475],
 },
 "ETH": {
  "1": [-1.53139, 0.23549, 0.39764, 0.24359, -0.16581, 0.58091],
  "2": [-2.00889, 0.15326, 0.35847, 0.31719, -0.05662, 0.66376],
  "3": [-2.40772, 0.1273, 0.30585, 0.35827, -0.05988, 0.69798],
  "4": [-2.70623, 0.12983, 0.26309, 0.36876, -0.03553, 0.71825],
  "5": [-2.93494, 0.09842, 0.2383, 0.40474, -0.05845, 0.73775],
  "6": [-3.14, 0.09391, 0.1801, 0.44854, -0.07024, 0.75281],
  "7": [-3.34186, 0.17461, 0.06293, 0.46459, -0.08782, 0.752],
 },
 "POOL": {
  "1": [-1.4598, 0.2451, 0.40124, 0.23973, -0.15748, 0.58927],
  "2": [-1.94082, 0.14239, 0.38382, 0.31384, -0.05997, 0.67604],
  "3": [-2.30701, 0.11136, 0.34215, 0.35369, -0.07817, 0.7087],
  "4": [-2.56777, 0.12272, 0.29438, 0.3636, -0.02905, 0.72945],
  "5": [-2.81743, 0.08088, 0.27678, 0.40222, -0.06962, 0.75109],
  "6": [-3.01801, 0.08952, 0.21059, 0.4419, -0.09487, 0.76429],
  "7": [-3.19958, 0.18429, 0.08359, 0.45567, -0.10844, 0.76192],
 },
}

Z_QUANTILES = [-1.962, -1.177, -0.866, -0.676, -0.535, -0.421, -0.319, -0.232, -0.152, -0.076, -0.003, 0.076, 0.155, 0.235, 0.324, 0.417, 0.529, 0.67, 0.853, 1.156, 1.895]
Z_NODES = [-2.723, -1.201, -0.877, -0.681, -0.538, -0.423, -0.321, -0.233, -0.153, -0.077, -0.003, 0.076, 0.156, 0.237, 0.325, 0.419, 0.532, 0.674, 0.863, 1.18, 2.648]
T_DF = 2.85


def multiplier(coin, t):
    """UTC-hour volatility multiplier for hours starting at unix times t (weekend = Sat, Sun UTC)."""
    t = np.asarray(t, dtype=np.int64)
    hour = (t % 86400) // 3600
    weekend = ((t // 86400) + 3) % 7 >= 5
    wd = np.asarray(MULT[coin]["weekday"])
    we = np.asarray(MULT[coin]["weekend"])
    return np.where(weekend, we[hour], wd[hour])


def har_inputs(times, closes, coin):
    """x = [1, log RV_d, log RV_w, log RV_m, lev] from hourly candle start times and closes (>= 721 rows)."""
    times = np.asarray(times, dtype=np.int64)
    closes = np.asarray(closes, dtype=float)
    r = np.diff(np.log(closes))
    rd2 = (r / multiplier(coin, times[1:])) ** 2
    rv_d, rv_w, rv_m = rd2[-24:].mean(), rd2[-168:].mean(), rd2[-720:].mean()
    lev = min(r[-24:].sum(), 0.0) / np.sqrt(24.0 * rv_w)
    return np.array([1.0, np.log(rv_d), np.log(rv_w), np.log(rv_m), lev])


def forecast_hourly_vol(times, closes, coin, hours=120, coef_set=None):
    """Forecast standard deviation of the hourly log return for each of the next `hours` hours (max 168).

    times: unix seconds of the hourly candle starts (ascending, gapless); closes: their close prices.
    Hour j covers [times[-1] + 3600 * j, times[-1] + 3600 * (j + 1)).
    coef_set: "BTC", "ETH" or "POOL" (default: the coin's own fit).
    """
    x = har_inputs(times, closes, coin)
    c = COEF[coef_set or coin]
    j = np.arange(1, hours + 1)
    k = np.minimum((j - 1) // 24 + 1, 7)
    base = np.array([np.sqrt(np.exp(x @ np.asarray(c[str(kk)][:5]) + c[str(kk)][5] / 2.0)) for kk in k])
    t_next = np.asarray(times, dtype=np.int64)[-1] + 3600 * j
    return base * multiplier(coin, t_next)


MULTIDAY_VARIANCE_RATIO = 1.2     # variance of 120h sums / sum of hourly forecasts (measured 1.21 to 1.23)


def variance_inflation(hours: float) -> float:
    """Factor on hourly vol so the whole horizon gets its measured extra spread (1 at a few hours)."""
    return float(np.sqrt(1.0 + (MULTIDAY_VARIANCE_RATIO - 1.0) * min(max(hours, 0.0), 120.0) / 120.0))


def complete_candles(times, closes, now_s: float):
    """Drop a last candle that has not finished yet (its hour ends after now)."""
    times = np.asarray(times, dtype=np.int64)
    closes = np.asarray(closes, dtype=float)
    if len(times) and times[-1] + 3600 > now_s:
        return times[:-1], closes[:-1]
    return times, closes


def hourly_vol_path(times, closes, coin: str, hours: int) -> np.ndarray:
    """Forecast hourly vol for the next `hours` hours (beyond 168 the last forecast is repeated),
    with the multi-day inflation applied."""
    hours = max(int(hours), 1)
    sig = forecast_hourly_vol(times, closes, coin, min(hours, 168))
    if hours > 168:
        t_next = np.asarray(times, dtype=np.int64)[-1] + 3600 * np.arange(169, hours + 1)
        base = sig[-1] / multiplier(coin, np.array([np.asarray(times, dtype=np.int64)[-1] + 3600 * 168]))[0]
        sig = np.concatenate([sig, base * multiplier(coin, t_next)])
    return sig * variance_inflation(hours)
