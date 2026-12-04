"""Glue between the platform, market data, the exposure estimator and the optimizer."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import numpy as np

from .client import TradeMClient, TradeMError, find_wallets
from .config import CET, COINS, ROUNDS
from .executor import Holdings
from .exposure import Panel, TeamExposure, estimate_exposures, parse_timeline
from .market import Coinbase, MarketStats, price_asof
from .tournament import Allocation, Competitor, Outcome, default_candidates, evaluate


def load_env(path: str = ".env") -> None:
    """Read KEY=VALUE lines from a .env file. Real environment variables win."""
    if not os.path.exists(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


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
    prices: dict[str, float]

    @property
    def value(self) -> float:
        return self.holdings.value(self.prices)

    @property
    def weights(self) -> tuple[float, float]:
        return self.holdings.weights(self.prices)


def load_account(client: TradeMClient, account_id: str | None = None) -> Account:
    account_id = account_id or os.environ.get("TRADEM_ACCOUNT_ID") or None
    wallets = find_wallets(client.wallets(), account_id)
    if set(wallets) != {"USD", "BTC", "ETH"}:
        # Fallback: some responses nest wallets inside the user's accounts.
        user = client.user()
        for acc in (user.get("accounts", []) if isinstance(user, dict) else []):
            if account_id and acc.get("id") != account_id:
                continue
            nested = find_wallets(acc.get("wallets", []))
            if set(nested) == {"USD", "BTC", "ETH"}:
                wallets, account_id = nested, acc.get("id")
                break
    missing = {"USD", "BTC", "ETH"} - set(wallets)
    if missing:
        raise TradeMError(f"could not find your {', '.join(sorted(missing))} wallet(s). "
                          "Run `python bot.py discover` and look at the wallet list.")
    if account_id is None:
        account_id = next((w["accountId"] for w in wallets.values() if w.get("accountId")), None)
    prices = {c: client.rate(c) for c in COINS}
    holdings = Holdings(wallets["USD"]["balance"], wallets["BTC"]["balance"], wallets["ETH"]["balance"])
    return Account(account_id, wallets, holdings, prices)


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


def build_field(client: TradeMClient, cb: Coinbase, hours: float = 6.0, now: datetime | None = None) -> Field:
    end = now or datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)
    panel = parse_timeline(client.ranking_timeline(start, end))
    if len(panel.times) < 2:
        return Field(panel, [], {})
    t0 = datetime.fromtimestamp(panel.times[0] - 600, tz=timezone.utc)
    t1 = datetime.fromtimestamp(panel.times[-1] + 60, tz=timezone.utc)
    at = {}
    for coin in COINS:
        times, closes = cb.closes(coin, t0, t1, granularity=60)
        at[coin] = price_asof(times, closes, panel.times, max_gap=600)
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


def hours_left(round_name: str, now: datetime | None = None) -> float:
    end = ROUNDS[round_name]["end"]
    if os.environ.get("ROUND_END"):
        end = datetime.fromisoformat(os.environ["ROUND_END"])
    now = now or datetime.now(timezone.utc)
    return max(0.0, (end - now).total_seconds() / 3600.0)


def to_competitors(field: Field, me_id: str | None, prices_now: dict[str, float]) -> list[Competitor]:
    """Competitors with values rolled forward from the last snapshot to now."""
    exps = [e for e in field.exposures if e.team_id != me_id and np.isfinite(e.value)]
    known = [(e.w_btc, e.w_eth) for e in exps if np.isfinite(e.w_btc) and np.isfinite(e.w_eth)]
    fill = tuple(np.median(np.array(known), axis=0)) if known else (0.0, 0.0)
    rb = re = 0.0
    if field.snapshot_prices and all(np.isfinite(field.snapshot_prices.get(c, np.nan)) for c in COINS):
        rb = prices_now["BTC"] / field.snapshot_prices["BTC"] - 1.0
        re = prices_now["ETH"] / field.snapshot_prices["ETH"] - 1.0
    out = []
    for e in exps:
        wb, we = e.current_weights() if np.isfinite(e.w_btc) and np.isfinite(e.w_eth) else fill
        idio = e.idio_vol_h if np.isfinite(e.idio_vol_h) else 0.0
        value_now = e.value * (1.0 + wb * rb + we * re)
        out.append(Competitor(e.team_id, e.name, value_now, float(wb), float(we), float(idio)))
    return out


def advise(account: Account, field: Field, me_id: str | None, stats: MarketStats, *, target_rank: int,
           horizon_h: float, allow_short: bool = False, view_btc: float = 0.0, view_eth: float = 0.0,
           n_sims: int = 20000, loan_nights: int | None = None,
           now: datetime | None = None) -> tuple[list[Outcome], Allocation, list[Competitor]]:
    if loan_nights is None:
        loan_nights = midnights_between(now or datetime.now(timezone.utc), horizon_h)
    competitors = to_competitors(field, me_id, account.prices)
    wb, we = account.weights
    current = Allocation("Hold (current)", round(wb, 4), round(we, 4))
    candidates = default_candidates(current, competitors, target_rank, allow_short=allow_short)
    outcomes = evaluate(account.value, current, candidates, competitors, target_rank, horizon_h, stats,
                        n_sims=n_sims, view_btc=view_btc, view_eth=view_eth, loan_nights=loan_nights)
    return outcomes, current, competitors
