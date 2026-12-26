"""What happened in a round, from the bot's own logs: `python bot.py postmortem`.

Writes a Markdown report that is safe to publish: it names no rival, account, wallet or loan. It
answers three questions: what the bot held and when, what each part cost or earned, and when the
gap to the podium opened.

Inputs (the logs folder of the machine the bot ran on):
    ranking_history.jsonl   the full leaderboard every 10 minutes
    trades.csv              every order, loan and repayment
    loans.jsonl             loan states, for the interest the platform added (optional)
plus Coinbase prices. Values have open loans subtracted, like the final ranking: ours from our own
loan orders, rivals' as detected on the leaderboard (exposure.correct_loans, within about 0.3%).
"""
from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import numpy as np

from .bellman import nearest_position, EXPOSURES, position_name
from .config import CET, LOAN_FEE, START_VALUE, VALUATION_HAIRCUT, VALUATION_LAG_S
from .exposure import correct_loans, parse_timeline
from .history import load_history

TRADE_COST = 0.001     # measured: the platform's spread, 0.1% of what is traded


@dataclass
class Order:
    time: datetime
    side: str            # BUY, SELL, LOAN or REPAY
    coin: str
    coins: float
    usd: float
    whole: bool = True   # False for the later parts of a split order


@dataclass
class Report:
    times: np.ndarray                    # seconds, one per leaderboard valuation
    value: np.ndarray                    # ours, loans subtracted
    rank: np.ndarray
    third: np.ndarray                    # third best rival value: what we had to beat for the podium
    eth: np.ndarray                      # ETH price at each valuation
    teams: int
    podium: list[float]                  # final values of the best three teams
    eth_open: float                      # ETH price when the round opened (the recording can start later)
    segments: list[dict] = field(default_factory=list)
    costs: dict = field(default_factory=dict)


def read_orders(path: str, start: datetime, end: datetime, price_at) -> list[Order]:
    """Live, successful rows of trades.csv in the round. price_at(coin, unix time) -> USD."""
    out: list[Order] = []
    if not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("mode") != "LIVE" or row.get("status") != "ok" or \
                    row.get("side") not in ("BUY", "SELL", "LOAN", "REPAY"):
                continue
            t = datetime.fromisoformat(row["time"])
            if not start <= t <= end:
                continue
            amount = float(row["amount_from_source"])
            part = re.match(r"chunk (\d+)/(\d+)", row.get("detail") or "")
            if part:                       # every part of a split order logs the whole order's amount
                amount /= int(part.group(2))
            price = price_at(row["coin"], t.timestamp())
            coins, usd = (amount / price, amount) if row["side"] == "BUY" else (amount, amount * price)
            out.append(Order(t, row["side"], row["coin"], coins, usd, whole=not part or part.group(1) == "1"))
    return sorted(out, key=lambda o: o.time)


def interest_coins(path: str, start: datetime, end: datetime) -> dict[str, float]:
    """Coins the platform added to our loans during the round, per coin."""
    seen: dict[str, tuple[str, float]] = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                    if start <= datetime.fromisoformat(r["time"]) <= end:
                        seen[r["loan"]] = (r["coin"], max(float(r.get("added") or 0.0), seen.get(r["loan"], ("", 0.0))[1]))
                except (ValueError, KeyError, TypeError):
                    continue
    out: dict[str, float] = {}
    for coin, added in seen.values():
        out[coin] = out.get(coin, 0.0) + added
    return out


def holding_segments(orders: list[Order], times: np.ndarray, value: np.ndarray, eth: np.ndarray,
                     settle_s: float = 1200.0) -> list[dict]:
    """Stretches with the same position: [{start, end, position, eth_move, change}].

    Orders are replayed from an empty account, so a position carried into the round is not seen.
    Orders less than settle_s apart (a big order is split into parts) count as one change, dated at the
    first. A stretch is measured from the last valuation made before it, so its own trades count in it.
    """
    def before(t: float) -> int:
        return max(int(np.searchsorted(times + VALUATION_LAG_S, t, side="left")) - 1, 0)
    began = None
    net, btc = {"BTC": 0.0, "ETH": 0.0}, 0.0
    marks: list[tuple[float, str]] = [(float(times[0]), "cash")]
    for i, o in enumerate(orders):
        if o.side in ("BUY", "SELL"):              # a loan or repayment alone does not change exposure
            net[o.coin] += o.coins if o.side == "BUY" else -o.coins
            btc = o.usd / o.coins if o.coin == "BTC" and o.coins else btc
        t = o.time.timestamp()
        began = t if began is None else began
        if i + 1 < len(orders) and orders[i + 1].time.timestamp() - t < settle_s:
            continue
        k = min(int(np.searchsorted(times, t)), len(times) - 1)
        weight = (net["ETH"] * eth[k] + net["BTC"] * btc) / value[k]
        name = position_name(EXPOSURES[nearest_position(weight)])
        if name != marks[-1][1]:
            marks.append((began, name))
        began = None
    out = []
    for (t0, name), t1 in zip(marks, [m[0] for m in marks[1:]] + [float(times[-1])]):
        a, b = before(t0), before(t1) if t1 < times[-1] else len(times) - 1
        out.append({"start": t0, "end": t1, "position": name, "eth_move": eth[b] / eth[a] - 1.0,
                    "change": value[b] / value[a] - 1.0})
    return [s for s in out if s["end"] > s["start"]]


def net_of_our_loans(times: np.ndarray, shown: np.ndarray, orders: list[Order], prices) -> np.ndarray:
    """Our leaderboard value minus what we owed, from our own loan orders (exact, unlike a rival's).

    The platform values a team 20 to 140 s after the stamp, so around a loan or repayment the shown
    value may be from before or after it: there, take whichever keeps our value closest to the last.
    """
    debts = [(-np.inf, {"BTC": 0.0, "ETH": 0.0})]
    for o in orders:
        if o.side in ("LOAN", "REPAY"):
            owed = dict(debts[-1][1])
            owed[o.coin] = owed[o.coin] + o.coins if o.side == "LOAN" else 0.0
            debts.append((o.time.timestamp(), owed))
    at = {coin: np.asarray(prices(coin, times + VALUATION_LAG_S), float) for coin in ("BTC", "ETH")
          if any(d[coin] for _, d in debts)}
    out = np.array(shown, float)
    for k, t in enumerate(times):
        now = [d for when, d in debts if when <= t - 60.0][-1:]
        near = [d for when, d in debts if t - 60.0 < when <= t + 200.0]
        options = [shown[k] - sum(d[c] * p[k] for c, p in at.items()) for d in now + near]
        options = [v for v in options if np.isfinite(v)] or [np.nan]
        last = out[k - 1] if k and np.isfinite(out[k - 1]) else START_VALUE
        out[k] = min(options, key=lambda v: abs(v - last))
    return out


def analyse(logs: str, start: datetime, end: datetime, prices, team: str = "Monte Carlo Casino") -> Report:
    """prices(coin, unix times) -> USD prices at those times."""
    panel = parse_timeline(load_history(os.path.join(logs, "ranking_history.jsonl"), start, end))
    if len(panel.times) < 2:
        raise RuntimeError(f"no leaderboard recorded in {logs} for this round (ranking_history.jsonl)")
    ours = [j for j, tid in enumerate(panel.team_ids) if team in (tid, panel.names.get(tid))]
    if not ours:
        raise RuntimeError(f"team {team!r} is not on the recorded leaderboard: pass --team with its name or id")
    j = ours[0]
    eth = np.asarray(prices("ETH", panel.times + VALUATION_LAG_S), float)

    def price_at(coin: str, t: float) -> float:
        return float(np.asarray(prices(coin, np.array([t])))[0])
    orders = read_orders(os.path.join(logs, "trades.csv"), start, end, price_at)
    values = correct_loans(panel, eth, start_value=START_VALUE).values
    values[:, j] = net_of_our_loans(panel.times, panel.values[:, j], orders, prices)
    for k in range(1, len(values)):                 # a team missing from one copy keeps its last value
        gap = ~np.isfinite(values[k])
        values[k, gap] = values[k - 1, gap]
    keep = np.isfinite(values[:, j]) & np.isfinite(eth)
    times, values, eth = panel.times[keep], values[keep], eth[keep]
    us, rivals = values[:, j], np.delete(values, j, axis=1)
    rivals = np.where(np.isfinite(rivals), rivals, -np.inf)
    top = -np.sort(-rivals, axis=1)
    interest = interest_coins(os.path.join(logs, "loans.jsonl"), start, end)
    traded = sum(o.usd for o in orders if o.side in ("BUY", "SELL"))
    borrowed = sum(o.usd for o in orders if o.side == "LOAN")
    costs = {"orders": sum(o.side in ("BUY", "SELL") and o.whole for o in orders), "traded": traded,
             "spread": TRADE_COST * traded, "loans": sum(o.side == "LOAN" for o in orders),
             "loan_fee": LOAN_FEE * borrowed,
             "interest": sum(c * price_at(coin, times[-1]) for coin, c in interest.items())}
    return Report(times, us, 1 + (rivals > us[:, None]).sum(axis=1), top[:, 2] if top.shape[1] > 2 else us * np.nan,
                  eth, rivals.shape[1] + 1, sorted([*top[-1, :3], us[-1]], reverse=True)[:3],
                  price_at("ETH", start.timestamp()), holding_segments(orders, times, us, eth), costs)


def render(r: Report, start: datetime, title: str = "The final, from the bot's logs") -> str:
    """The report as Markdown. Contains no names or ids."""
    def pct(x: float) -> str:
        return f"{x:+.1%}"

    def clock(t: float) -> str:
        return f"{datetime.fromtimestamp(t, tz=CET):%a %b %d %H:%M}"
    gain = r.value / START_VALUE - 1.0

    def hold(bought_at: float) -> str:
        return pct(r.eth[-1] / bought_at * (1 - TRADE_COST) * (1 - VALUATION_HAIRCUT) - 1.0)
    late = r.times[0] - start.timestamp() > 1200.0
    total = r.costs["spread"] + r.costs["loan_fee"] + r.costs["interest"]
    lines = [f"# {title}", "",
             f"Finished **{r.rank[-1]} of {r.teams}** at {pct(gain[-1])}. The podium stood at "
             + ", ".join(pct(v / START_VALUE - 1) for v in r.podium)
             + f". Buying ETH when the round opened and holding it would have made {hold(r.eth_open)}"
             + (f"; buying it when our records start, {hold(r.eth[0])}" if late else "") + ".", "",
             *([f"Our records start on {clock(r.times[0])}, not when the round opened.", ""] if late else []),
             "Values have open loans subtracted and are estimated from the recorded leaderboard (within about "
             "0.3%). Times are Polish.", "", "## Day by day", "",
             "| End of day | ETH since the round opened | Us | Our rank | 3rd best rival | Gap |", "|---|---|---|---|---|---|"]
    for d in range(1, 8):
        t = (start + timedelta(days=d)).timestamp()
        k = int(np.searchsorted(r.times, t, side="right")) - 1
        if k < 0 or (d > 1 and r.times[k] <= (start + timedelta(days=d - 1)).timestamp()):
            break
        lines.append(f"| {d} ({clock(r.times[k])}) | {pct(r.eth[k] / r.eth_open - 1)} | {pct(gain[k])} | {r.rank[k]} | "
                     f"{pct(r.third[k] / START_VALUE - 1)} | {(r.third[k] - r.value[k]) / START_VALUE * 100:+.1f} points |")
    ahead = np.flatnonzero(r.rank <= 3)
    lines += ["", (f"We were in the top three at {len(ahead)} of {len(r.rank)} valuations, the last time on "
                   f"{clock(r.times[ahead[-1]])}." if len(ahead) else "We were never in the top three.")]
    lines += ["", "## What the bot held", "", "| From | To | Position | ETH moved | We made |", "|---|---|---|---|---|"]
    lines += [f"| {clock(s['start'])} | {clock(s['end'])} | {s['position']} | {pct(s['eth_move'])} | {pct(s['change'])} |"
              for s in r.segments]
    by: dict[str, float] = {}
    for s in r.segments:
        by[s["position"]] = by.get(s["position"], 0.0) + float(np.log1p(s["change"]))
    if by:
        lines += ["", "In total: " + ", ".join(f"{k} {pct(np.expm1(v))}" for k, v in
                                               sorted(by.items(), key=lambda kv: kv[1])) + "."]
    c = r.costs
    lines += ["", "## What it cost", "", "| Cost | USD | Share of $1M |", "|---|---|---|",
              f"| Spread, 0.1% on ${c['traded']:,.0f} traded ({c['orders']} orders) | {c['spread']:,.0f} | {c['spread'] / START_VALUE:.2%} |",
              f"| Loan fees, {LOAN_FEE:.1%} ({c['loans']} loan{'s' if c['loans'] != 1 else ''}) | {c['loan_fee']:,.0f} | {c['loan_fee'] / START_VALUE:.2%} |",
              f"| Loan interest | {c['interest']:,.0f} | {c['interest'] / START_VALUE:.2%} |",
              f"| **Total** | **{total:,.0f}** | **{total / START_VALUE:.2%}** |", ""]
    return "\n".join(lines)


def coinbase_prices(cb, start: datetime, end: datetime):
    """prices(coin, times) from 5-minute Coinbase candles covering the round (about 6 requests a coin)."""
    from .market import price_asof
    cache: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    end = min(end + timedelta(hours=1), datetime.now(timezone.utc))

    def prices(coin: str, times: np.ndarray) -> np.ndarray:
        if coin not in cache:
            opened, closes = cb.closes(coin, start - timedelta(hours=1), end, granularity=300)
            cache[coin] = (opened + 300.0, closes)      # a candle's close is known when it ends
        return price_asof(*cache[coin], np.asarray(times, float), max_gap=1800)
    return prices
