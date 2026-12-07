"""Glue between the platform, market data, the exposure estimator and the optimizer."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import numpy as np

from .client import TradeMClient, TradeMError, find_wallets
from .config import CET, COINS, ROUNDS, VALUATION_SPIKE_P, VALUATION_SPIKE_SIZE
from .events import Event, events_between, extra_variance
from .executor import Holdings
from .exposure import Panel, TeamExposure, correct_loans, estimate_exposures, parse_timeline
from .history import DEFAULT_PATH as DEFAULT_HISTORY, load_history
from .market import DEFAULT_STATS, Coinbase, MarketStats, fetch_hourly, price_asof, realized_stats
from .shorts import parse_loans
from .signals import View, ewma_vol, trend_score, view_from_score
from .tournament import Allocation, Competitor, Outcome, default_candidates, evaluate, switch_rate

log = logging.getLogger(__name__)


def load_env(path: str = ".env") -> None:
    """Read KEY=VALUE lines from a .env file. Real environment variables win."""
    from .config import load_dotenv
    load_dotenv(path)


def make_client() -> TradeMClient:
    email = os.environ.get("TRADEM_EMAIL")
    password = os.environ.get("TRADEM_PASSWORD")
    if not email or not password:
        raise SystemExit("Set TRADEM_EMAIL and TRADEM_PASSWORD in your environment or in a .env file (see .env.example).")
    return TradeMClient(email, password, auth_mode=os.environ.get("TRADEM_AUTH_MODE", "cookie"))


@dataclass
class Account:
    account_id: str | None
    wallets: dict[str, dict]
    holdings: Holdings
    prices: dict[str, float]                 # market prices when available (what trades fill near)
    platform_prices: dict[str, float] | None = None   # the platform's own quote (can be stale)

    @property
    def value(self) -> float:
        return self.holdings.value(self.prices)

    @property
    def weights(self) -> tuple[float, float]:
        return self.holdings.weights(self.prices)


FULL = {"USD", "BTC", "ETH"}


def account_wallets(client: TradeMClient, account_id: str | None = None) -> tuple[dict[str, dict], str | None]:
    """USD/BTC/ETH wallets of our trading account, and the account id.

    The web app reads them from GET /ui/api/user (accounts[].wallets). GET /ui/api/wallet
    is only a fallback: on the live platform it answers 400.
    """
    account_id = account_id or os.environ.get("TRADEM_ACCOUNT_ID") or None
    problems = []
    try:
        user = client.user()
        if isinstance(user, dict) and isinstance(user.get("user"), dict):
            user = user["user"]      # the live platform answers {"user": {..., "accounts": [...]}}
        accounts = [a for a in (user.get("accounts") or [] if isinstance(user, dict) else []) if isinstance(a, dict)]
        if account_id:
            accounts = [a for a in accounts if str(a.get("id")) == str(account_id)]
        complete = [(a, find_wallets(a.get("wallets") or [])) for a in accounts]
        complete = [(a, w) for a, w in complete if set(w) == FULL]
        default_id = user.get("defaultAccountId") if isinstance(user, dict) else None
        if len(complete) > 1 and default_id:
            complete = [(a, w) for a, w in complete if str(a.get("id")) == str(default_id)] or complete
        if len(complete) == 1:
            acc, wallets = complete[0]
            return wallets, str(acc.get("id")) if acc.get("id") is not None else None
        if len(complete) > 1:
            listing = ", ".join(f"{a.get('name')} = {a.get('id')}" for a, _ in complete)
            raise TradeMError(f"you are in several trading accounts; set TRADEM_ACCOUNT_ID in .env to one of: {listing}")
        problems.append(f"/ui/api/user lists {len(accounts)} account(s) but none with USD, BTC and ETH wallets")
    except TradeMError as exc:
        if "several trading accounts" in str(exc):
            raise
        problems.append(str(exc))
    try:
        wallets = find_wallets(client.wallets(), account_id)
        if set(wallets) == FULL:
            acc_id = account_id or next((w["accountId"] for w in wallets.values() if w.get("accountId")), None)
            return wallets, acc_id
        problems.append("/ui/api/wallet has no complete set of wallets")
    except Exception as exc:
        problems.append(str(exc))
    raise TradeMError("could not find your USD, BTC and ETH wallets (" + "; ".join(problems) + "). "
                      "If the team has no trading account yet, create one in the app (Accounts page), "
                      "then run `python bot.py discover`.")


def load_account(client: TradeMClient, account_id: str | None = None, market=None) -> Account:
    """Our account. market(coin) gives the real market price (Coinbase): live tests showed the
    platform's quote can be stuck about 5% away while trades fill at the market price."""
    wallets, account_id = account_wallets(client, account_id)
    platform = {c: client.rate(c) for c in COINS}
    prices = dict(platform)
    if market is not None:
        for c in COINS:
            try:
                m = float(market(c))
            except Exception:
                continue
            if m > 0:
                prices[c] = m
    debt = {"BTC": 0.0, "ETH": 0.0}
    if account_id:
        try:
            for loan in parse_loans(client.loans(account_id)):
                if loan.active and loan.coin in debt:
                    debt[loan.coin] += loan.remaining
        except Exception as exc:
            log.warning("could not read loans, assuming none: %s", exc)
    holdings = Holdings(wallets["USD"]["balance"], wallets["BTC"]["balance"], wallets["ETH"]["balance"],
                        debt["BTC"], debt["ETH"])
    return Account(account_id, wallets, holdings, prices, platform)


def find_me(ranking: list[dict], account_id: str | None) -> str | None:
    """Our id on the leaderboard. Override with TRADEM_TEAM_ID or TRADEM_TEAM_NAME."""
    team_id = os.environ.get("TRADEM_TEAM_ID")
    team_name = os.environ.get("TRADEM_TEAM_NAME")
    for entry in ranking:
        eid = str(entry.get("id"))
        if team_id and eid == team_id:
            return eid
        if account_id and eid == str(account_id):
            return eid
        if team_name and entry.get("name") == team_name:
            return eid
    return None


@dataclass
class Field:
    panel: Panel
    exposures: list[TeamExposure]
    snapshot_prices: dict[str, float]   # Coinbase prices at the latest leaderboard snapshot


def build_field(client: TradeMClient, cb: Coinbase, hours: float = 6.0, now: datetime | None = None,
                history_path: str | None = DEFAULT_HISTORY, since: datetime | None = None,
                loans: bool = True) -> Field:
    """Exposures of every team. Uses our recorded full leaderboard (logs/ranking_history.jsonl)
    plus the platform's own history, which only covers the top 5 teams.

    loans: subtract other teams' open loans (detected from the leaderboard), like the final ranking.
    since: the current round's start. The window never reaches back before it: the accounts are
    reset then, and a practice value jumping to exactly $1M would look like a team trading.
    """
    end = now or datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)
    if since is not None and since <= end:
        start = max(start, since)
    timeline = load_history(history_path, start, end) if history_path else []
    timeline += client.ranking_timeline(start, end)
    panel = parse_timeline(timeline)
    if len(panel.times) < 2:
        return Field(panel, [], {})
    t0 = datetime.fromtimestamp(panel.times[0] - 600, tz=timezone.utc)
    t1 = datetime.fromtimestamp(panel.times[-1] + 60, tz=timezone.utc)
    at = {}
    for coin in COINS:
        times, closes = cb.closes(coin, t0, t1, granularity=60)
        at[coin] = price_asof(times, closes, panel.times, max_gap=600)
    if loans:                                      # the leaderboard does not subtract open loans
        panel = correct_loans(panel, at["ETH"])
    exposures = estimate_exposures(panel, at["BTC"], at["ETH"])
    return Field(panel, exposures, {c: float(at[c][-1]) for c in COINS})


def midnights_between(start: datetime, hours: float, tz=CET) -> int:
    """How many 00:00 (Polish time) fall after start and up to start + hours.

    A loan pays a day of interest at each one, so this is how many nights a short held
    to the end of the round would pay for.
    """
    end = start + timedelta(hours=max(hours, 0.0))
    local = start.astimezone(tz)
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    count = 0
    while midnight <= end:
        count += 1
        midnight += timedelta(days=1)
    return count


def active_round(name: str, now: datetime, grace_h: float = 1.0, before_start_h: float = 0.5) -> tuple[str, bool]:
    """(round to play, quiet) where quiet means: close shorts and open nothing new.

    Plays `name` until it ends, then moves on to the next round by itself, so a bot left running
    goes from the elimination to the finals. It stays quiet for grace_h hours after a round ends
    (nothing open around that round's final valuation) and for before_start_h hours before a
    round starts (no practice loan may be open when the platform resets the accounts).
    """
    order = sorted(ROUNDS, key=lambda r: ROUNDS[r]["start"])
    current = name
    while now > ROUNDS[current]["end"] and order.index(current) + 1 < len(order):
        current = order[order.index(current) + 1]
    ended = [ROUNDS[r]["end"] for r in order if ROUNDS[r]["end"] < now]
    quiet = bool(ended) and (now - max(ended)).total_seconds() < grace_h * 3600.0
    to_start = (ROUNDS[current]["start"] - now).total_seconds()
    quiet = quiet or 0.0 < to_start <= before_start_h * 3600.0
    return current, quiet


def hours_left(round_name: str, now: datetime | None = None) -> float:
    end = ROUNDS[round_name]["end"]
    if os.environ.get("ROUND_END"):
        end = datetime.fromisoformat(os.environ["ROUND_END"])
    now = now or datetime.now(timezone.utc)
    return max(0.0, (end - now).total_seconds() / 3600.0)


def tie_winners(ranking: list[dict] | None, me_id: str | None) -> set[str]:
    """Teams listed above us on the live leaderboard with exactly our value: they win ties."""
    if not ranking or me_id is None:
        return set()
    ids = [str(e.get("id")) for e in ranking]
    if me_id not in ids:
        return set()
    mine = ranking[ids.index(me_id)]
    my_val = str(mine.get("latestBaseCurrencyBalance", mine.get("balance")))
    out = set()
    for e in ranking[: ids.index(me_id)]:
        if str(e.get("latestBaseCurrencyBalance", e.get("balance"))) == my_val:
            out.add(str(e.get("id")))
    return out


def to_competitors(field: Field, me_id: str | None, prices_now: dict[str, float],
                   ranking: list[dict] | None = None) -> list[Competitor]:
    """Competitors with values rolled forward from the last snapshot to now."""
    winners = tie_winners(ranking, me_id)
    exps = [e for e in field.exposures if e.team_id != me_id and np.isfinite(e.value)]
    known = [(e.w_btc, e.w_eth) for e in exps if np.isfinite(e.w_btc) and np.isfinite(e.w_eth)]
    fill = tuple(np.median(np.array(known), axis=0)) if known else (0.0, 0.0)
    rb = re = 0.0
    if field.snapshot_prices and all(np.isfinite(field.snapshot_prices.get(c, np.nan)) for c in COINS):
        rb = prices_now["BTC"] / field.snapshot_prices["BTC"] - 1.0
        re = prices_now["ETH"] / field.snapshot_prices["ETH"] - 1.0
    out = []
    for e in exps:
        known = np.isfinite(e.w_btc) and np.isfinite(e.w_eth)
        wb, we = e.current_weights() if known else fill
        idio = e.idio_vol_h if np.isfinite(e.idio_vol_h) else 0.0
        value_now = e.value * (1.0 + wb * rb + we * re)
        w_sd = e.w_sd if known and np.isfinite(e.w_sd) else (0.0 if e.static else 0.3)
        if e.moved:
            w_sd = max(w_sd, 0.2)
        out.append(Competitor(e.team_id, e.name, value_now, float(wb), float(we), float(idio),
                              switch_rate_h=switch_rate(e.changes, e.hours_observed, e.static), w_sd=float(w_sd),
                              wins_ties=e.team_id in winners))
    return out


@dataclass
class MarketContext:
    """Volatility, correlation and trend for the optimizer, from the last few weeks of prices."""
    stats: MarketStats
    scores: dict[str, float]     # trend score per coin
    vols: dict[str, float]       # hourly volatility per coin (one-week half-life)

    def views(self, horizon_h: float) -> dict[str, View]:
        return {c: view_from_score(self.scores[c], self.vols[c], horizon_h, c) for c in COINS}


def market_context(cb: Coinbase, now: datetime | None = None, days: int = 35) -> MarketContext:
    _, btc, eth = fetch_hourly(cb, days, now)
    stats = realized_stats(btc[-169:], eth[-169:])
    return MarketContext(
        stats=stats,
        scores={"BTC": trend_score(btc), "ETH": trend_score(eth)},
        vols={"BTC": ewma_vol(np.log(btc)), "ETH": ewma_vol(np.log(eth))},
    )


def fallback_context() -> MarketContext:
    s = DEFAULT_STATS
    return MarketContext(s, {"BTC": 0.0, "ETH": 0.0}, {"BTC": s.vol_btc_h, "ETH": s.vol_eth_h})


@dataclass
class Advice:
    outcomes: list[Outcome]          # best first
    current: Allocation
    competitors: list[Competitor]
    views: dict[str, float]          # expected move per coin to the end of the round
    view_source: str                 # "trend signal", "manual" or "none"
    events: list[Event]              # scheduled events inside the horizon
    loan_nights: int

    @property
    def best(self) -> Outcome:
        return self.outcomes[0]

    @property
    def hold(self) -> Outcome:
        return next(o for o in self.outcomes if o.allocation.name == "Hold (current)")


def advise(account: Account, field: Field, me_id: str | None, ctx: MarketContext, *, target_rank: int,
           horizon_h: float, allow_short: bool = False, view_btc: float | None = None,
           view_eth: float | None = None, use_signal: bool = True, use_events: bool = True,
           n_sims: int = 20000, loan_nights: int | None = None, now: datetime | None = None,
           ranking: list[dict] | None = None) -> Advice:
    now = now or datetime.now(timezone.utc)
    if loan_nights is None:
        loan_nights = midnights_between(now, horizon_h)
    if view_btc is not None or view_eth is not None:
        views, source = {"BTC": view_btc or 0.0, "ETH": view_eth or 0.0}, "manual"
    elif use_signal:
        views, source = {c: v.expected_return for c, v in ctx.views(horizon_h).items()}, "trend signal"
    else:
        views, source = {"BTC": 0.0, "ETH": 0.0}, "none"
    events = events_between(now, horizon_h) if use_events else []
    extra = extra_variance(now, horizon_h) if use_events else (0.0, 0.0)
    competitors = to_competitors(field, me_id, account.prices, ranking)
    wb, we = account.weights
    current = Allocation("Hold (current)", round(wb, 4), round(we, 4))
    candidates = default_candidates(current, competitors, target_rank, allow_short=allow_short,
                                    my_value=account.value)
    outcomes = evaluate(account.value, current, candidates, competitors, target_rank, horizon_h, ctx.stats,
                        n_sims=n_sims, view_btc=views["BTC"], view_eth=views["ETH"], loan_nights=loan_nights,
                        extra_var=extra, valuation_spike=(VALUATION_SPIKE_P, VALUATION_SPIKE_SIZE))
    return Advice(outcomes, current, competitors, views, source, events, loan_nights)
