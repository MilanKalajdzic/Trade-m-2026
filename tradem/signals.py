"""Market views from the price trend, calibrated on four years of hourly data.

Research (docs/RESEARCH.md, Coinbase hourly data Dec 2022 to Dec 2026):
- Trend score: average of volatility-normalized log returns over 3, 7, 14 and 30 days.
- Signals over 1 to 24 hours predicted nothing, so fast trading cannot beat the fees.
- Uptrends tend to continue: slope +0.158 (standard error 0.035), in units of the forward
  return divided by its volatility. Stable in sign across both halves of the data.
- Downtrends: slope +0.068 (standard error 0.045), not significant, and the sign flipped
  between halves (bounces in 2023-2024, continuation in 2025-2026). Crashes pull the
  average down through fat tails, while the median day after a big drop is often up.

We use half of each fitted slope and cap the view at 0.3 standard deviations. The view
is a gentle tilt for the optimizer, never a reason on its own to bet everything.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

LOOKBACKS_H = (72, 168, 336, 720)
B_UP = 0.079      # half of the fitted +0.158
B_DOWN = 0.034    # half of the fitted +0.068
MAX_Z = 0.3
VOL_HALFLIFE_H = 168


def ewma_vol(log_prices: np.ndarray, halflife_h: float = VOL_HALFLIFE_H) -> float:
    """Hourly volatility (standard deviation of hourly log returns), recent hours weigh more."""
    r = np.diff(np.asarray(log_prices, dtype=float))
    r = r[np.isfinite(r)]
    if len(r) == 0:
        return float("nan")
    w = 0.5 ** ((len(r) - 1 - np.arange(len(r))) / halflife_h)
    w /= w.sum()
    return float(np.sqrt(np.sum(w * r * r)))


def trend_score(closes: np.ndarray) -> float:
    """Average volatility-normalized return over the lookbacks (needs hourly closes).

    About 0.8 is one standard deviation of this score historically. Below -1.5 is a
    strong downtrend, above +1.5 a strong uptrend.
    """
    lp = np.log(np.asarray(closes, dtype=float))
    vol = ewma_vol(lp)
    if not np.isfinite(vol) or vol <= 0:
        return 0.0
    parts = [(lp[-1] - lp[-1 - L]) / (vol * np.sqrt(L)) for L in LOOKBACKS_H if len(lp) > L]
    return float(np.mean(parts)) if parts else 0.0


@dataclass
class View:
    coin: str
    score: float            # trend score
    vol_h: float            # hourly volatility
    horizon_h: float
    z: float                # expected move in standard deviations
    expected_return: float  # expected simple return over the horizon

    def describe(self) -> str:
        trend = "uptrend" if self.score > 0.5 else "downtrend" if self.score < -0.5 else "no clear trend"
        return (f"{self.coin}: trend score {self.score:+.2f} ({trend}) -> expected {self.expected_return:+.2%} "
                f"over {self.horizon_h:.0f}h")


def view_from_score(score: float, vol_h: float, horizon_h: float, coin: str = "") -> View:
    z = B_UP * max(score, 0.0) + B_DOWN * min(score, 0.0)
    z = float(np.clip(z, -MAX_Z, MAX_Z))
    h = max(float(horizon_h), 0.0)
    expected = float(np.expm1(z * vol_h * np.sqrt(h))) if np.isfinite(vol_h) else 0.0
    return View(coin, float(score), float(vol_h), h, z, expected)
