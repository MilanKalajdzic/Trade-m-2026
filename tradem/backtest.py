"""Tournament backtest: replay historical 5-day rounds against a simulated field.

For every 5-day window in the price history, a field of teams with typical student
strategies trades through it (cash, buy and hold, trend followers, dip buyers, random
traders, gamblers). Each of our candidate policies then plays the same window against the
same field, and we record its final rank. The optimizer policy uses the exact same
optimizer and decision rules as the live bot (tournament.evaluate and autopilot.decide).

The field is an assumption: real teams may behave differently. Treat the results as "how
does each policy do against a plausible field", not as a promise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

import numpy as np

from .autopilot import Settings, decide
from .config import CET, FEE, LOAN_FEE
from .market import realized_stats
from .signals import ewma_vol, trend_score, view_from_score
from .tournament import Allocation, Competitor, default_candidates, evaluate, switch_rate

ROUND_H = 120
WARMUP_H = 721
MENU = [(0.0, 0.0), (0.5, 0.0), (1.0, 0.0), (0.0, 0.5), (0.0, 1.0)]
# A field like the practice leaderboard on Dec 5: most teams never trade.
IDLE_FIELD_MIX = [("cash", 0.70), ("hodl_btc", 0.05), ("hodl_eth", 0.05), ("random_daily", 0.08),
                  ("trend", 0.04), ("dip_buyer", 0.05), ("gambler", 0.03)]
# A field where most teams trade, some of them recklessly.
COMPETITIVE_FIELD_MIX = [("cash", 0.10), ("hodl_btc", 0.10), ("hodl_eth", 0.10), ("hodl_mix", 0.05),
                         ("random_daily", 0.20), ("trend", 0.20), ("dip_buyer", 0.10), ("gambler", 0.15)]
# Competitive, with teams that short (loans exist and cost little in practice).
SHORTING_FIELD_MIX = [("cash", 0.10), ("hodl_btc", 0.05), ("hodl_eth", 0.10), ("random_daily", 0.15),
                      ("trend", 0.10), ("dip_buyer", 0.10), ("gambler", 0.10), ("short_eth", 0.10),
                      ("trend_ls", 0.20)]
FIELD_MIX = [("cash", 0.20), ("hodl_btc", 0.10), ("hodl_eth", 0.10), ("hodl_mix", 0.10),
             ("random_daily", 0.20), ("trend", 0.15), ("dip_buyer", 0.10), ("gambler", 0.05)]


@dataclass
class Book:
    """Holdings of one team: USD and coin units (negative units = short)."""
    usd: float = 1_000_000.0
    btc: float = 0.0
    eth: float = 0.0
    trades: int = 0

    def value(self, pb: float, pe: float) -> float:
        return self.usd + self.btc * pb + self.eth * pe

    def weights(self, pb: float, pe: float) -> tuple[float, float]:
        v = self.value(pb, pe)
        return (self.btc * pb / v, self.eth * pe / v) if v > 0 else (0.0, 0.0)

    def set_weights(self, wb: float, we: float, pb: float, pe: float, band: float = 0.0) -> None:
        cb, ce = self.weights(pb, pe)
        turnover = abs(wb - cb) + abs(we - ce)
        if turnover <= band:
            return
        v = self.value(pb, pe)
        new_short = max(0.0, -wb) - max(0.0, -cb) + max(0.0, -we) - max(0.0, -ce)
        cost = FEE * turnover * v + LOAN_FEE * max(new_short, 0.0) * v
        v -= cost
        self.btc, self.eth = wb * v / pb, we * v / pe
        self.usd = v - self.btc * pb - self.eth * pe
        self.trades += 1

    def charge_rolling(self, pb: float, pe: float) -> None:
        """A short kept over 00:00 is closed and reopened: 2% loan fee + two 0.25% trades."""
        short_usd = max(0.0, -self.btc) * pb + max(0.0, -self.eth) * pe
        self.usd -= (LOAN_FEE + 2 * FEE) * short_usd


@dataclass
class Window:
    start: int                 # index of the first hour
    btc: np.ndarray            # prices from start - WARMUP_H to start + ROUND_H
    eth: np.ndarray
    times: np.ndarray

    @property
    def offset(self) -> int:
        return WARMUP_H

    def price(self, h: int) -> tuple[float, float]:
        return float(self.btc[self.offset + h]), float(self.eth[self.offset + h])

    def is_cet_midnight(self, h: int) -> bool:
        return datetime.fromtimestamp(self.times[self.offset + h], tz=timezone.utc).astimezone(CET).hour == 0

    def start_score(self) -> float:
        return 0.5 * (trend_score(self.btc[: self.offset + 1]) + trend_score(self.eth[: self.offset + 1]))


# ----------------------------------------------------------------- field teams
def field_policy(kind: str, rng: np.random.Generator) -> Callable[[Window, int, Book], tuple[float, float] | None]:
    """Return a function (window, hour, book) -> target weights, or None to do nothing."""
    offset_h = int(rng.integers(0, 24))
    if kind == "cash":
        return lambda w, h, b: None
    if kind in ("hodl_btc", "hodl_eth", "hodl_mix"):
        target = {"hodl_btc": (1.0, 0.0), "hodl_eth": (0.0, 1.0), "hodl_mix": (0.5, 0.5)}[kind]
        start = int(rng.integers(0, 6))
        return lambda w, h, b: target if h == start else None
    if kind == "random_daily":
        return lambda w, h, b: MENU[int(rng.integers(0, len(MENU)))] if h % 24 == offset_h else None
    if kind == "gambler":
        choices = [(0.0, 1.0), (0.0, 1.0), (1.0, 0.0), (0.0, 0.0)]
        return lambda w, h, b: choices[int(rng.integers(0, 4))] if h % 12 == offset_h % 12 else None

    def trend(w: Window, h: int, b: Book):
        if h % 6 != offset_h % 6:
            return None
        i = w.offset + h
        mb, me = np.log(w.btc[i] / w.btc[i - 72]), np.log(w.eth[i] / w.eth[i - 72])
        if max(mb, me) <= 0:
            return (0.0, 0.0)
        return (1.0, 0.0) if mb >= me else (0.0, 1.0)

    def dip_buyer(w: Window, h: int, b: Book):
        if h % 6 != offset_h % 6:
            return None
        i = w.offset + h
        r24 = 0.5 * (np.log(w.btc[i] / w.btc[i - 24]) + np.log(w.eth[i] / w.eth[i - 24]))
        if r24 < -0.02:
            return (0.5, 0.5)
        if r24 > 0.02:
            return (0.0, 0.0)
        return None

    if kind == "short_eth":
        start = int(rng.integers(0, 6))
        return lambda w, h, b: (0.0, -1.0) if h == start else None

    def trend_ls(w: Window, h: int, b: Book):
        """Long when the 3-day trend is up, short when it is down (rolls its loan daily)."""
        if h % 6 != offset_h % 6:
            return None
        i = w.offset + h
        me = np.log(w.eth[i] / w.eth[i - 72])
        return (0.0, 1.0) if me > 0 else (0.0, -1.0)

    return {"trend": trend, "dip_buyer": dip_buyer, "trend_ls": trend_ls}[kind]


def make_field(n: int, rng: np.random.Generator, mix=None) -> list[tuple[str, Callable]]:
    kinds = [k for k, share in (mix or FIELD_MIX) for _ in range(int(round(share * n)))]
    while len(kinds) < n:
        kinds.append("random_daily")
    kinds = kinds[:n]
    return [(kind, field_policy(kind, rng)) for kind in kinds]


def run_field(w: Window, teams: list[tuple[str, Callable]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Values and weights of every field team at every hour: arrays of shape (ROUND_H + 1, n)."""
    n = len(teams)
    books = [Book() for _ in teams]
    values = np.zeros((ROUND_H + 1, n))
    wbs = np.zeros((ROUND_H + 1, n))
    wes = np.zeros((ROUND_H + 1, n))
    for h in range(ROUND_H + 1):
        pb, pe = w.price(h)
        for j, (_, policy) in enumerate(teams):
            if h < ROUND_H:
                target = policy(w, h, books[j])
                if target is not None:
                    books[j].set_weights(*target, pb, pe, band=0.02)
            values[h, j] = books[j].value(pb, pe)
            wbs[h, j], wes[h, j] = books[j].weights(pb, pe)
    return values, wbs, wes


# ------------------------------------------------------------------ our policies
@dataclass
class OptimizerConfig:
    target_rank: int
    every_h: int = 4
    n_sims: int = 1500
    allow_short: bool = False
    use_signal: bool = True
    min_edge: float = 0.05
    exposure_noise: float = 0.1   # error of our exposure estimates for other teams
    mix_tau_h: float | None = None   # None: per-team activity model (what the live bot uses)
    start_h: int = 0              # stay in cash until this hour, then let the optimizer act
    ties_against_us: bool = False # idle teams at exactly our value rank above us (registration order)
    lock_in: bool = True          # include lock-in plans in the menu
    seed: int = 0


def run_optimizer(w: Window, field_values: np.ndarray, field_wb: np.ndarray, field_we: np.ndarray,
                  cfg: OptimizerConfig) -> Book:
    rng = np.random.default_rng(cfg.seed)
    book = Book()
    settings = Settings(auto=True, allow_short=cfg.allow_short, min_edge=cfg.min_edge, cooldown_min=0)
    n = field_values.shape[1]
    for h in range(ROUND_H):
        pb, pe = w.price(h)
        if h > 0 and w.is_cet_midnight(h):
            book.charge_rolling(pb, pe)
        if h % cfg.every_h or h < cfg.start_h:
            continue
        i = w.offset + h
        horizon = ROUND_H - h
        stats = realized_stats(w.btc[i - 168:i + 1], w.eth[i - 168:i + 1])
        views = (0.0, 0.0)
        if cfg.use_signal:
            views = tuple(view_from_score(trend_score(p[: i + 1]), ewma_vol(np.log(p[i - 720:i + 1])), horizon).expected_return
                          for p in (w.btc, w.eth))
        # What the live estimator would see: weights with some error, and how often each team
        # has changed position so far. Teams whose value never moved are known exactly.
        noise = rng.normal(0.0, cfg.exposure_noise / np.sqrt(2), (n, 2))
        comps = []
        for j in range(n):
            static = bool(np.all(field_values[: h + 1, j] == field_values[0, j]))
            changes = int(np.sum(np.abs(np.diff(field_wb[: h + 1, j])) + np.abs(np.diff(field_we[: h + 1, j])) > 0.05))
            nz = (0.0, 0.0) if static else noise[j]
            comps.append(Competitor(
                str(j), str(j), float(field_values[h, j]), float(field_wb[h, j] + nz[0]), float(field_we[h, j] + nz[1]),
                switch_rate_h=switch_rate(changes, h, static) if cfg.mix_tau_h is None else None,
                w_sd=0.0 if static else cfg.exposure_noise, wins_ties=cfg.ties_against_us))
        wb, we = book.weights(pb, pe)
        current = Allocation("Hold (current)", wb, we)
        nights = sum(1 for k in range(h + 1, ROUND_H) if w.is_cet_midnight(k))
        menu = default_candidates(current, comps, cfg.target_rank, allow_short=cfg.allow_short,
                                  my_value=book.value(pb, pe) if cfg.lock_in else None)
        outcomes = evaluate(book.value(pb, pe), current, menu, comps, cfg.target_rank, horizon, stats,
                            n_sims=cfg.n_sims, seed=int(rng.integers(1 << 31)), view_btc=views[0],
                            view_eth=views[1], loan_nights=nights, mix_tau_h=cfg.mix_tau_h)
        best = outcomes[0]
        hold = next(o for o in outcomes if o.allocation.name == "Hold (current)")
        has_short = book.btc < 0 or book.eth < 0
        action = decide(best.allocation, best.p_target - hold.p_target, has_short, 1e9, 1e9, settings, current=current)
        if action.kind in ("rebalance", "cover_then_rebalance", "open_short"):
            book.set_weights(best.allocation.w_btc, best.allocation.w_eth, pb, pe)
    return book


def lockin_policy(buffer: float = 0.0005, risk: tuple[float, float] = (0.0, 1.0)):
    """The live lock-in rule (tradem.lockin), checked every hour."""
    from .lockin import lockin_target

    def policy(w: Window, h: int, b: Book):
        pb, pe = w.price(h)
        target, _ = lockin_target(b.value(pb, pe), b.weights(pb, pe), buffer=buffer, risk=risk)
        return target
    return policy


def aggressive_policy(lock_gain: float, multiplier: float, **kw):
    """The live chase-then-protect rule (tradem.lockin.aggressive_target), checked every hour."""
    from .lockin import aggressive_target

    def policy(w: Window, h: int, b: Book):
        pb, pe = w.price(h)
        target, _ = aggressive_target(b.value(pb, pe), b.weights(pb, pe), lock_gain=lock_gain,
                                      multiplier=multiplier, **kw)
        return target
    return policy


def trend_lockin_policy(lock_gain: float, multiplier: float = 0.0, **kw):
    """Chase-then-protect in the direction of the 30-day trend at the round start
    (short ETH in a downtrend, long in an uptrend)."""
    from .lockin import aggressive_target
    state: dict = {}

    def policy(w: Window, h: int, b: Book):
        if "risk" not in state:
            state["risk"] = (0.0, 1.0) if trend_score(w.eth[: w.offset + 1]) >= 0 else (0.0, -1.0)
        pb, pe = w.price(h)
        target, _ = aggressive_target(b.value(pb, pe), b.weights(pb, pe), lock_gain=lock_gain,
                                      multiplier=multiplier, risk=state["risk"], **kw)
        return target
    return policy


def run_simple(w: Window, policy: Callable[[Window, int, Book], tuple[float, float] | None]) -> Book:
    book = Book()
    for h in range(ROUND_H):
        target = policy(w, h, book)
        if target is not None:
            book.set_weights(*target, *w.price(h), band=0.02)
    return book


# ------------------------------------------------------------------------ driver
@dataclass
class Result:
    policy: str
    ranks: list[int] = field(default_factory=list)
    returns: list[float] = field(default_factory=list)
    trend: list[float] = field(default_factory=list)   # market trend score at the window start
    trades: list[int] = field(default_factory=list)

    def p_top(self, k: int, mask: np.ndarray | None = None) -> float:
        r = np.array(self.ranks)
        r = r[mask] if mask is not None else r
        return float(np.mean(r <= k)) if len(r) else float("nan")


def windows(times: np.ndarray, btc: np.ndarray, eth: np.ndarray, stride_h: int = ROUND_H) -> list[Window]:
    out = []
    for start in range(WARMUP_H, len(times) - ROUND_H - 1, stride_h):
        sl = slice(start - WARMUP_H, start + ROUND_H + 1)
        out.append(Window(start, btc[sl], eth[sl], times[sl]))
    return out


def run_backtest(times: np.ndarray, btc: np.ndarray, eth: np.ndarray, *, field_size: int, target_rank: int,
                 stride_h: int = ROUND_H, n_sims: int = 1500, every_h: int = 4, seed: int = 1,
                 progress: Callable[[int, int], None] | None = None, mix=None,
                 ties_against_us: bool = False) -> list[Result]:
    """ties_against_us: idle teams tied with us at exactly $1M rank above us (the live platform
    orders ties by registration, so a late-registered team loses them)."""
    wins = windows(times, btc, eth, stride_h)
    policies = {
        "Cash all round": lambda: (lambda w, h, b: None),
        "All-in ETH, hold": lambda: (lambda w, h, b: (0.0, 1.0) if h == 0 else None),
        "Trend follower": lambda: field_policy("trend", np.random.default_rng(0)),
        "Lock-in above $1M": lambda: lockin_policy(),
    }
    results = {name: Result(name) for name in list(policies) + ["Optimizer", "Optimizer + shorts"]}
    for n_done, w in enumerate(wins):
        rng = np.random.default_rng(seed + w.start)
        teams = make_field(field_size, rng, mix)
        fv, fwb, fwe = run_field(w, teams)
        final_field = fv[-1]
        pb, pe = w.price(ROUND_H)
        score = w.start_score()
        books = {name: run_simple(w, make()) for name, make in policies.items()}
        base = OptimizerConfig(target_rank=target_rank, every_h=every_h, n_sims=n_sims, seed=seed + w.start,
                               ties_against_us=ties_against_us)
        books["Optimizer"] = run_optimizer(w, fv, fwb, fwe, base)
        books["Optimizer + shorts"] = run_optimizer(w, fv, fwb, fwe, OptimizerConfig(
            target_rank=target_rank, every_h=every_h, n_sims=n_sims, allow_short=True, seed=seed + w.start,
            ties_against_us=ties_against_us))
        for name, book in books.items():
            v = book.value(pb, pe)
            res = results[name]
            ahead = final_field >= v if ties_against_us else final_field > v
            res.ranks.append(1 + int(np.sum(ahead)))
            res.returns.append(v / 1_000_000.0 - 1.0)
            res.trend.append(score)
            res.trades.append(book.trades)
        if progress:
            progress(n_done + 1, len(wins))
    return list(results.values())
