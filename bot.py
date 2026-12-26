#!/usr/bin/env python3
"""Monte Carlo Casino: command line tool for the trade'm 2026 competition.

No login needed:
  python bot.py demo        try field + advice on a fake leaderboard with real prices
  python bot.py signal      trend, volatility, expected moves and upcoming events
  python bot.py backtest    replay 4 years of 5-day rounds against a simulated field

With your trade'm login (.env):
  python bot.py selftest    check login, wallets, prices, leaderboard, loans (run this first)
  python bot.py discover    sign in and dump raw API answers
  python bot.py status      holdings, value, weights, open short, rank
  python bot.py field       estimated BTC/ETH exposure of every team
  python bot.py advise      best position for finishing in the top K
  python bot.py rebalance   move to target weights, e.g. --eth 1 (dry run unless --live)
  python bot.py short       open a short with a loan, e.g. --coin ETH --weight 0.5
  python bot.py cover       close the open short
  python bot.py watch       run the lock-in strategy every minute; trade with --auto --live
  python bot.py record      only save the full leaderboard history (watch does this too)
  python bot.py pricecheck  compare the platform's prices with Coinbase for 10 minutes (no trades)
  python bot.py leaderboard the platform's leaderboard order and how it breaks ties
  python bot.py valuationcheck  which price the valuations used (hold one coin, do not trade)

Trading is a dry run unless you pass --live. Create a file named STOP to block all trades.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import numpy as np

from tradem import engine
from tradem.alerts import Alerter
from tradem.autopilot import Settings, decide, sleep_seconds
from tradem.config import CET, MIN_TRADE_USD, ROUNDS
from tradem.events import EVENTS, events_between
from tradem.executor import Executor, Holdings, plan_rebalance
from tradem.market import Coinbase, MarketReference, fetch_hourly
from tradem.shorts import ShortDesk, minutes_to_midnight

LOG_DIR = "logs"
log = logging.getLogger("bot")


_MARKET = None


def _market_price(coin: str) -> float:
    """Coinbase spot price (trades on the platform fill within about 0.1% of it); Kraken if
    Coinbase does not answer."""
    global _MARKET
    if _MARKET is None:
        _MARKET = MarketReference(Coinbase(timeout=5))
    return _MARKET.spot(coin)


def _account(client):
    return engine.load_account(client, market=_market_price)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _pct(x: float) -> str:
    return f"{x:7.1%}" if x == x else "    n/a"


def _context(cb: Coinbase) -> engine.MarketContext:
    try:
        return engine.market_context(cb)
    except Exception as exc:  # network trouble should not stop advice
        print(f"(could not fetch market data, using defaults and no trend view: {exc})")
        return engine.fallback_context()


def _cet(dt: datetime) -> str:
    return dt.astimezone(CET).strftime("%a %d %b %H:%M")


# ------------------------------------------------------------------ printing
def _print_advice(value: float, advice: engine.Advice, k: int, horizon: float, ctx: engine.MarketContext) -> None:
    cur = advice.current
    print(f"Value ${value:,.2f}  now: BTC {cur.w_btc:.0%} / ETH {cur.w_eth:.0%}  | {len(advice.competitors)} competitors "
          f"| {horizon:.1f} h left | target: top {k}")
    print(f"Market: {ctx.stats.describe()}")
    print(f"Views ({advice.view_source}): BTC {advice.views['BTC']:+.2%}, ETH {advice.views['ETH']:+.2%} by the end")
    if advice.events:
        print("Events before the end: " + "; ".join(f"{e.name} ({_cet(e.time)})" for e in advice.events))
    if any(not o.allocation.is_long_only for o in advice.outcomes):
        print(f"Shorts: {advice.loan_nights} nightly loan charge(s) before the end, each priced as the cheaper of 1% interest and a roll")
    print()
    print(f"{'position':<34} {'P(top ' + str(k) + ')':>10} {'P(1st)':>7} {'E[rank]':>8} {'E[value]':>13} {'bad case':>13} {'cost':>9}")
    for o in advice.outcomes:
        print(f"{o.allocation.name[:34]:<34} {o.p_target:>10.1%} {o.p_first:>7.1%} {o.expected_rank:>8.1f} "
              f"{o.expected_value:>13,.0f} {o.p10_value:>13,.0f} {o.cost:>9,.0f}")
    best, hold = advice.best, advice.hold
    if best is hold:
        print(f"\nBest: keep the current position (BTC {hold.allocation.w_btc:.0%}, ETH {hold.allocation.w_eth:.0%}). "
              "Nothing on the menu does better.")
    else:
        print(f"\nBest: {best.allocation.name} (BTC {best.allocation.w_btc:.0%}, ETH {best.allocation.w_eth:.0%}), "
              f"{best.p_target - hold.p_target:+.1%} chance of top {k} vs holding.")


def _print_field(field, me_id) -> None:
    print(f"{'#':>3}  {'team':<28} {'value':>14} {'BTC':>7} {'ETH':>7} {'total':>7} {'last 1h':>7} {'trades':>6}")
    for i, e in enumerate(field.exposures, 1):
        mark = "*" if e.team_id == me_id else " "
        note = "  idle" if e.static else ("  <- just traded?" if e.moved else "")
        print(f"{i:>3}{mark} {e.name[:28]:<28} {e.value:>14,.0f} {_pct(e.w_btc)} {_pct(e.w_eth)} {_pct(e.total)} "
              f"{_pct(e.recent_total)} {e.changes:>6}{note}")


# ------------------------------------------------------------ no-login commands
def cmd_demo(args) -> None:
    from tradem.demo import DemoPlatform

    cb = Coinbase()
    print(f"Fake leaderboard: {args.teams} teams on the last {args.hours:g} hours of real Coinbase prices.\n")
    demo = DemoPlatform(cb, hours=args.hours, n_teams=args.teams)
    field = engine.build_field(demo, cb, hours=args.hours, history_path=None)
    print(f"{'team':<34} {'value':>12} {'est BTC':>8} {'est ETH':>8} {'last 1h':>8} {'true BTC':>9} {'true ETH':>9}")
    for e in field.exposures:
        tb, te = demo.truth[e.team_id]
        mark = "*" if e.team_id == demo.me else " "
        moved = "  <- just traded?" if e.moved else ""
        print(f"{mark}{e.name[:33]:<33} {e.value:>12,.0f} {_pct(e.w_btc)}  {_pct(e.w_eth)}  {_pct(e.recent_total)}  "
              f"{tb:>8.0%}  {te:>8.0%}{moved}")
    ctx = _context(cb)
    acc = engine.Account("demo", {}, Holdings(float(demo.values[demo.me][-1]), 0.0, 0.0), demo.prices_now())
    horizon = args.hours_left if args.hours_left is not None else 48.0
    if args.optimizer:
        k = args.target_rank or ROUNDS[args.round]["target_rank"]
        advice = engine.advise(acc, field, demo.me, ctx, target_rank=k, horizon_h=horizon, allow_short=args.allow_short,
                               view_btc=args.view_btc, view_eth=args.view_eth, use_signal=not args.no_signal,
                               use_events=not args.no_events, n_sims=args.sims, loan_nights=args.loan_nights)
        print(f"\n'*' = us (in cash). Advice with {horizon:g} hours left:\n")
        _print_advice(acc.value, advice, k, horizon, ctx)
        return
    _demo_plan(args, demo, field, acc, ctx, args.target_rank or 3, max(1, int(round(horizon))))


def _demo_plan(args, demo, field, acc, ctx, k: int, hours: int) -> None:
    """Solve the Bellman plan for the fake field and show what it would do, now and later."""
    from tradem import bellman
    from tradem.policy_map import text_map
    comps = engine.to_competitors(field, demo.me, acc.prices, demo.ranking())
    now = _now()
    sig, rolls = bellman.step_inputs(now, hours, ctx.stats.vol_eth_h, now + timedelta(hours=hours))
    m, cut = bellman.cutoff_samples(comps, k, hours, ctx.stats, n_sims=args.sims)
    cash = bellman.EXPOSURES.index(0.0)
    t0 = time.time()
    plan = bellman.solve(acc.value, acc.prices["ETH"], hours, sig, m, cut, current=cash, roll_after=rolls, wall=acc.value)
    print(f"\n'*' = us, in cash with ${acc.value:,.0f}. {hours} hours left, playing for the top {k} of {len(comps) + 1}. "
          f"Solved in {time.time() - t0:.1f}s.\n")
    chances = plan.chances(acc.value, acc.prices["ETH"])
    pick = plan.action(0, acc.value, acc.prices["ETH"], cash)
    print(f"Chance of the top {k} if we take this position now and follow the plan from there:")
    for j, (e, c) in enumerate(zip(plan.exposures, chances)):
        print(f"  {bellman.position_name(e):<11}{c:>7.1%}{'   <- the plan' if j == pick else ''}")
    print("\nWhat the plan does for every account value (up the side, against $1M) and hour (across),\n"
          "if ETH stays where it is:\n")
    print(text_map(plan, np.arange(0.12, -0.121, -0.01)))


def cmd_postmortem(args) -> None:
    """Write a publishable report of a round from the bot's logs (tradem.postmortem)."""
    from tradem import postmortem
    rnd = ROUNDS[args.round]
    cb = Coinbase()
    report = postmortem.analyse(args.logs, rnd["start"], rnd["end"],
                                postmortem.coinbase_prices(cb, rnd["start"], rnd["end"]), team=args.team)
    text = postmortem.render(report, rnd["start"], title=f"The {args.round}, from the bot's logs")
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(text)
    print(f"Saved to {args.out}. It names no other team, account or loan, so it is safe to share.")


def cmd_signal(args) -> None:
    cb = Coinbase()
    ctx = engine.market_context(cb)
    left = engine.hours_left(args.round)
    print(f"Market now ({_cet(_now())} Polish time)\n")
    for coin in ("BTC", "ETH"):
        price = cb.spot(coin)
        v24 = ctx.views(24)[coin]
        vend = ctx.views(left)[coin] if left > 0 else None
        print(f"{coin}  ${price:,.2f}")
        print(f"   trend score {ctx.scores[coin]:+.2f} ({v24.describe().split('(')[1].split(')')[0]}), "
              f"volatility {ctx.vols[coin] * np.sqrt(24):.2%} per day (1-week average)")
        print(f"   expected move: {v24.expected_return:+.2%} over 24h"
              + (f", {vend.expected_return:+.2%} to the end of the {args.round} round ({left:.0f}h)" if vend else ""))
    print(f"\nLast few days (what the optimizer uses): {ctx.stats.describe()}")
    print("\nHow to read this: uptrends have tended to continue; downtrends have not, reliably")
    print("(they bounced in 2023-24 and kept falling in 2025-26). The expected moves are small on")
    print("purpose. Volatility matters more: it sets how far teams can spread apart.")
    upcoming = events_between(_now(), 24 * 21)
    if upcoming:
        print("\nScheduled events (Polish time):")
        for e in upcoming:
            print(f"   {_cet(e.time)}  {e.name}  (typical extra move: BTC {e.move_btc:.1%}, ETH {e.move_eth:.1%})")
    print(f"\nNext nightly loan charge (00:50-01:00 Polish time) in {minutes_to_midnight() / 60:.1f} hours.")


def _hourly_data(days: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    path = os.path.join(LOG_DIR, f"hourly_{days}d.npz")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < 6 * 3600:
        d = np.load(path)
        return d["t"], d["btc"], d["eth"]
    print(f"Downloading {days} days of hourly prices from Coinbase (about a minute)...")
    t, btc, eth = fetch_hourly(Coinbase(), days)
    os.makedirs(LOG_DIR, exist_ok=True)
    np.savez(path, t=t, btc=btc, eth=eth)
    return t, btc, eth


def cmd_backtest(args) -> None:
    from tradem.backtest import run_backtest

    t, btc, eth = _hourly_data(args.days)
    final = args.round == "final"
    field_size, k = (66, 3) if final else (59, 20)   # Dec 11: all 67 teams play the final
    print(f"Replaying 5-day rounds every {args.stride}h over {args.days} days: {field_size} simulated teams + us, "
          f"target top {k}. This takes a few minutes.")

    def progress(done, total):
        if done % 10 == 0 or done == total:
            print(f"  {done}/{total} rounds", flush=True)

    results = run_backtest(t, btc, eth, field_size=field_size, target_rank=k, stride_h=args.stride,
                           n_sims=args.sims, every_h=args.every, progress=progress)
    trend = np.array(results[0].trend)
    down, up = trend < -0.5, trend > 0.5
    print(f"\n{len(trend)} rounds: {down.sum()} started in a downtrend, {up.sum()} in an uptrend.\n")
    print(f"{'policy':<22}{'P(top ' + str(k) + ')':>10}{'downtrend':>11}{'uptrend':>9}{'median rank':>13}{'avg return':>12}{'trades':>8}")
    for r in results:
        print(f"{r.policy:<22}{r.p_top(k):>10.1%}{r.p_top(k, down):>11.1%}{r.p_top(k, up):>9.1%}"
              f"{np.median(r.ranks):>13.0f}{np.mean(r.returns):>12.2%}{np.mean(r.trades):>8.1f}")
    se = np.sqrt(0.25 / len(trend))
    print(f"\nEach percentage is +-{se:.0%} (one standard error). Ties at exactly $1,000,000 count in our favor here;")
    print("ask the organizers how the leaderboard breaks ties.")


def cmd_league(args) -> None:
    """Chase-and-lock vs the Bellman controller on historical rounds, against a simulated field."""
    from tradem import backtest as bt

    t, btc, eth = _hourly_data(args.days)
    mixes = {"idle": bt.IDLE_FIELD_MIX, "default": bt.FIELD_MIX, "competitive": bt.COMPETITIVE_FIELD_MIX,
             "shorting": bt.SHORTING_FIELD_MIX}
    final = args.round == "final"
    size, k = (67, 3) if final else (60, 20)   # Dec 11: the eliminations were cancelled, all 67 teams play the final
    gain = ROUNDS[args.round]["lock_gain"]
    policies = {
        "Cash": lambda: (lambda w, h, b: None),
        f"Short chase +{gain:.2%}": lambda: bt.ChasePolicy("short", gain),
        f"Long chase +{gain:.2%}": lambda: bt.ChasePolicy("long", gain),
        "Bellman": lambda: bt.BellmanPolicy(args.goal_rank or k),
    }
    print(f"{args.field} field: {size - 1} simulated teams + us, top {k}, rounds every {args.stride}h over "
          f"{args.days} days. Ties count against us; every short pays its nightly roll.")

    def progress(done, total):
        if done % 20 == 0 or done == total:
            print(f"  {done}/{total} rounds", flush=True)
    res = bt.run_league(t, btc, eth, policies, field_size=size, mix=mixes[args.field], stride_h=args.stride,
                        processes=args.processes, progress=progress)
    print(f"\n{'policy':<22}{'P(top ' + str(k) + ')':>10}{'P(1st)':>8}{'avg return':>12}{'trades':>8}")
    for r in res.values():
        ranks = np.array(r.ranks)
        print(f"{r.policy:<22}{np.mean(ranks <= k):>10.1%}{np.mean(ranks == 1):>8.1%}{np.mean(r.returns):>12.2%}"
              f"{np.mean(r.trades):>8.1f}")
    print(f"\nEach percentage is +-{np.sqrt(0.25 / max(len(ranks), 1)):.0%} (one standard error).")


# ---------------------------------------------------------------- login commands
def cmd_selftest(args) -> None:
    from tradem.selftest import run_selftest

    client = engine.make_client()
    if args.live and not args.yes:
        what = (f"make two ${args.size:,.0f} BTC round trips (costs a few dollars of fees)"
                + (", then open and close a $20 ETH short" if args.short else ""))
        if input(f"This will {what} for real. Type YES to continue: ").strip() != "YES":
            print("Cancelled.")
            return
    rep = run_selftest(client, live=args.live, short=args.short, log_path=os.path.join(LOG_DIR, "trades.csv"),
                       trade_usd=args.size)
    print("\n" + ("ALL CHECKS PASSED" if rep.all_ok else "SOME CHECKS FAILED: paste this whole output to Claude"))


def cmd_discover(args) -> None:
    client = engine.make_client()
    client.login()
    print("Signed in.\n")
    now = _now()
    out: dict = {}
    calls = {
        "user": client.user,
        "wallets": client.wallets,
        "ranking_top5": lambda: client.ranking()[:5],
        "rate_btc_raw": lambda: client.request("GET", "/ui/api/rates", params={"currencyId": "BTC", "type": "current"}),
        "timeline_last_2": lambda: client.ranking_timeline(now - timedelta(hours=1), now)[-2:],
    }
    for name, fn in calls.items():
        try:
            out[name] = fn()
        except Exception as exc:
            out[name] = f"ERROR: {exc}"
        print(f"== {name}\n{json.dumps(out[name], indent=2, default=str)[:1500]}\n")
    try:
        acc = _account(client)
        out["loans"] = client.loans(acc.account_id) if acc.account_id else "no account id"
        print(f"== loans\n{json.dumps(out['loans'], indent=2, default=str)[:1500]}\n")
        print(f"Parsed OK: account {acc.account_id}, value ${acc.value:,.2f}")
    except Exception as exc:
        print(f"Could not parse the account yet: {exc}")
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, "discover.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=2, default=str)
    print(f"\nFull answers saved to {path}. Do not share it publicly: it contains your wallet ids.")


def cmd_status(args) -> None:
    client = engine.make_client()
    acc = _account(client)
    h = acc.holdings
    wb, we = acc.weights
    print(f"Account {acc.account_id}")
    print(f"  USD {h.usd:>16,.2f}")
    print(f"  BTC {h.btc:>16.8f}  @ ${acc.prices['BTC']:,.2f}")
    print(f"  ETH {h.eth:>16.8f}  @ ${acc.prices['ETH']:,.2f}")
    for c in ("BTC", "ETH"):
        q = (acc.platform_prices or {}).get(c)
        if q and abs(q / acc.prices[c] - 1) > 0.005:
            print(f"  note: the platform quotes {c} at ${q:,.2f}, {q / acc.prices[c] - 1:+.1%} vs the market "
                  f"(stale or spiked quote; values above use the market price)")
    if h.has_debt:
        for coin, debt in (("BTC", h.debt_btc), ("ETH", h.debt_eth)):
            if debt > 0:
                print(f"  SHORT: owe {debt:.8f} {coin} (about ${debt * acc.prices[coin]:,.2f}). "
                      f"Loan interest (1%) at 01:00 Polish time, nightly jobs from 00:50: {minutes_to_midnight() / 60:.1f} h, cover before then.")
    print(f"  Exposure: BTC {wb:+.1%}, ETH {we:+.1%}")
    print(f"  Value ${acc.value:,.2f}  ({acc.value / 1e6 - 1:+.2%} vs start)")
    ranking = client.ranking()
    me = engine.find_me(ranking, acc.account_id)
    k = ROUNDS[args.round]["target_rank"]
    for i, entry in enumerate(ranking):
        if str(entry.get("id")) == me:
            print(f"  Rank {i + 1} of {len(ranking)} (target: top {k})")
    if len(ranking) >= k:
        cut = ranking[k - 1]
        print(f"  Cutoff (#{k}): {cut.get('name')} at ${float(cut.get('latestBaseCurrencyBalance') or cut.get('balance') or 0):,.2f}")
    if me is None:
        print("  (could not find our team on the leaderboard: set TRADEM_TEAM_ID or TRADEM_TEAM_NAME)")
    from tradem.lockin import lockin_target
    print(f"  Lock-in rule: {lockin_target(acc.value, acc.weights)[1]}")


def cmd_field(args) -> None:
    client = engine.make_client()
    cb = Coinbase()
    field = engine.build_field(client, cb, hours=args.hours)
    if not field.exposures:
        print("Not enough leaderboard history yet (need at least two snapshots).")
        return
    me = None
    try:
        me = engine.find_me(client.ranking(), _account(client).account_id)
    except Exception:
        pass
    _print_field(field, me)
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, f"field_{_now():%Y%m%d_%H%M}.csv")
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["team_id", "name", "value", "w_btc", "w_eth", "total", "recent_total", "static", "changes", "w_sd"])
        for e in field.exposures:
            w.writerow([e.team_id, e.name, e.value, e.w_btc, e.w_eth, e.total, e.recent_total, e.static, e.changes, e.w_sd])
    idle = sum(e.static for e in field.exposures)
    print(f"\n'*' = us. {idle} idle teams (value never moved). Saved to {path}.")


def _advise_once(client, cb, ctx, args):
    acc = _account(client)
    field = engine.build_field(client, cb, hours=args.hours)
    ranking = client.ranking()
    me = engine.find_me(ranking, acc.account_id)
    rank = next((i + 1 for i, e in enumerate(ranking) if str(e.get("id")) == me), None)
    k = args.target_rank or ROUNDS[args.round]["target_rank"]
    horizon = args.hours_left if args.hours_left is not None else engine.hours_left(args.round)
    advice = engine.advise(acc, field, me, ctx, target_rank=k, horizon_h=horizon, allow_short=args.allow_short,
                           view_btc=args.view_btc, view_eth=args.view_eth, use_signal=not args.no_signal,
                           use_events=not args.no_events, n_sims=args.sims, loan_nights=args.loan_nights,
                           ranking=ranking)
    return acc, advice, k, horizon, rank, len(ranking)


STAMP_GAP_ALERT_MIN = 12.0   # valuations come every 10 minutes


def _check_stamp_gap(recorder, alerter, now: datetime | None = None) -> None:
    """Report once when no new valuation has come for STAMP_GAP_ALERT_MIN minutes (Dec 8 14:20-15:10
    two stamps were missing and values stood still), and once when they are back."""
    from tradem.history import stamp_gap_minutes
    gap = stamp_gap_minutes(recorder, now)
    stamp = getattr(recorder, "platform_stamp", None) or getattr(recorder, "last_stamp", None)
    if gap is None:
        return
    if gap > STAMP_GAP_ALERT_MIN:
        if getattr(recorder, "gap_reported", None) != stamp:
            recorder.gap_reported = stamp
            msg = (f"No new leaderboard valuation for {gap:.0f} min (last at {stamp}). Either the platform's "
                   f"valuations are stuck or we cannot read them: rivals' values and the field are getting old.")
            print(f"  !! {msg}")
            if alerter is not None:
                alerter.send(msg, key=f"stamp-gap:{stamp}")
    elif getattr(recorder, "gap_reported", None):
        recorder.gap_reported = None
        msg = f"Leaderboard valuations are back (latest at {stamp})."
        print(f"  {msg}")
        if alerter is not None:
            alerter.send(msg, key=f"stamp-back:{stamp}")


def _sleep_recording(seconds: float, recorder, alerter=None) -> None:
    """Sleep, but save every new leaderboard valuation in the meantime (checked each minute)."""
    end = time.time() + seconds
    while True:
        try:
            rec = recorder.poll()
            if rec and rec["createdAt"] != getattr(recorder, "printed_stamp", None):
                print(f"  (saved leaderboard: {len(rec['snapshot'])} teams at {rec['createdAt']})")
                recorder.printed_stamp = rec["createdAt"]
        except Exception as exc:
            print(f"  (could not save the leaderboard: {exc})")
        try:
            _check_stamp_gap(recorder, alerter)
        except Exception as exc:
            log.warning("stamp gap check failed: %s", exc)
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(60.0, left))


def cmd_pricecheck(args) -> None:
    from tradem import pricecheck

    client = engine.make_client()
    cb = Coinbase(timeout=5)
    print(f"Comparing the platform's BTC and ETH prices with Coinbase every {args.interval:g}s for {args.minutes:g} min.")
    print("No trades. Deviations beyond 0.3% are printed as they happen.\n")
    samples = pricecheck.run(client, cb.spot, args.minutes, args.interval, path=os.path.join(LOG_DIR, "price_check.csv"))
    print()
    if samples:
        for line in pricecheck.describe(pricecheck.summarize(samples)):
            print(line)
        print(f"\nAll samples saved to {os.path.join(LOG_DIR, 'price_check.csv')}.")


def cmd_loans(args) -> None:
    """Every loan of our account: borrowed, repaid, times, and the balances its transactions left."""
    client = engine.make_client()
    acc = _account(client)
    raw = client.loans(acc.account_id, limit=100)
    items = raw
    if isinstance(raw, dict):
        print(f"(answer fields: {', '.join(f'{k}={type(v).__name__}' for k, v in raw.items())})")
        items = raw.get("loans") or raw.get("data") or raw.get("items") or raw.get("rows") or \
            ([raw] if "id" in raw else [])
    items = [x for x in (items or []) if isinstance(x, dict)]
    print(f"{len(items)} loan(s) on account {acc.account_id}\n")
    for x in items[-args.last:]:
        print(f"loan {x.get('id')}  {str(x.get('currencyId')).upper()}  borrowed {x.get('amount')}  repaid {x.get('paidAmount')}")
        print(f"   opened {x.get('createdAt')}  closed {x.get('closedAt')}")
        for t in x.get("transactions") or []:
            keep = {k: t.get(k) for k in ("createdAt", "amountFromSourceWallet", "amountToDestWallet",
                                          "sourceWalletBalance", "destWalletBalance", "comment", "type")
                    if t.get(k) is not None}
            print(f"     tx {json.dumps(keep)}")
        other = {k: v for k, v in x.items() if k not in ("id", "currencyId", "amount", "paidAmount", "createdAt",
                                                         "closedAt", "transactions", "accountId", "updatedAt", "time")}
        if other:
            print(f"   other fields: {json.dumps(other, default=str)[:400]}")
        print()


def cmd_leaderboard(args) -> None:
    from tradem.checks import tie_order

    client = engine.make_client()
    ranking = client.ranking()
    me = None
    try:
        me = engine.find_me(ranking, _account(client).account_id)
    except Exception:
        pass
    print(f"{'#':>3}  {'team':<32} {'value':>16}")
    for i, e in enumerate(ranking[: args.top], 1):
        mark = "*" if str(e.get("id")) == me else " "
        value = float(e.get("latestBaseCurrencyBalance") or e.get("balance") or 0)
        print(f"{i:>3}{mark} {str(e.get('name'))[:32]:<32} {value:>16,.2f}")
    ties = tie_order(ranking)
    print(f"\nBiggest tie: {ties['size']} teams at {float(ties['value']):,.2f}. Tie order looks like: {ties['rule']}.")
    print("Lesson: after any trade we sit a few dollars below the idle teams at exactly $1,000,000.")


def cmd_valuationcheck(args) -> None:
    from tradem.checks import compare_with_market, implied_prices, last_live_trade
    from tradem.history import DEFAULT_PATH, load_history
    from tradem.market import Coinbase as CB

    client = engine.make_client()
    acc = _account(client)
    h = acc.holdings
    # Coins worth under $5 (leftover change from tests) count as cash.
    dust = {c: u for c, u in (("BTC", h.btc), ("ETH", h.eth)) if 0 < u * acc.prices[c] < MIN_TRADE_USD}
    held = [(c, u) for c, u in (("BTC", h.btc), ("ETH", h.eth)) if u > 0 and c not in dust]
    if len(held) != 1 or h.has_debt:
        print("Hold exactly one coin (and no short) for this check, e.g. python bot.py rebalance --btc 0.5 --live,")
        print("then keep watch or record running for an hour without trading.")
        return
    coin, units = held[0]
    usd = h.usd + sum(u * acc.prices[c] for c, u in dust.items())
    me = engine.find_me(client.ranking(), acc.account_id)
    end = _now()
    start = end - timedelta(hours=args.hours)
    last = last_live_trade(os.path.join(LOG_DIR, "trades.csv"))
    if last and last + timedelta(seconds=30) > start:
        start = last + timedelta(seconds=30)
        print(f"Using valuations after our last trade ({_cet(last)} Polish time).")
    recs = load_history(DEFAULT_PATH, start, end)
    from tradem.config import VALUATION_HAIRCUT, VALUATION_LAG_S
    imp = implied_prices(recs, me, usd, units, lag_s=VALUATION_LAG_S, haircut=VALUATION_HAIRCUT)
    if len(imp) < 2:
        print(f"Only {len(imp)} recorded valuation(s) of our team since {_cet(start)}. Keep watch or record running.")
        return
    t, c = CB().closes(coin, start - timedelta(minutes=5), end, granularity=60)
    res = compare_with_market(imp, t, c)
    print(f"Valuations of our team (holding {units} {coin} + ${h.usd:,.2f}), price they imply vs Coinbase:")
    for ts, p, m, d in res["rows"]:
        print(f"  {datetime.fromtimestamp(ts):%H:%M:%S}  valuation used ${p:,.2f}  market ${m:,.2f}  {d:+.2%}"
              + ("  <- SPIKE" if d > 0.003 else ""))
    print(f"\n{res['spiked']} of {res['snapshots']} valuations used a spiked price (median difference {res['median_dev']:+.3%}).")
    print("Only valid if we did not trade during this time.")


def cmd_record(args) -> None:
    from tradem.history import RankingRecorder

    client = engine.make_client()
    recorder = RankingRecorder(client)
    print(f"Saving every new leaderboard valuation to {recorder.path}. Leave this running (Ctrl+C to stop).")
    print("watch does the same while it runs; use this when watch is not running.")
    while True:
        _sleep_recording(3600, recorder)


def cmd_advise(args) -> None:
    client = engine.make_client()
    cb = Coinbase()
    ctx = _context(cb)
    acc, advice, k, horizon, rank, n = _advise_once(client, cb, ctx, args)
    if rank:
        print(f"We are rank {rank} of {n}.")
    _print_advice(acc.value, advice, k, horizon, ctx)


def _guard(client, args, max_wait_s: float = 180.0):
    """Waits out platform price spikes before each trade (the platform ignores our price limit)."""
    if getattr(args, "no_guard", False):
        return None
    from tradem import guards
    from tradem.execution import PriceGuard
    ref = MarketReference(Coinbase(timeout=5))
    enforce = guards.guard_mode(getattr(args, "guards", None)) == guards.ENFORCE
    return PriceGuard(client, ref.spot, max_dev=getattr(args, "max_dev", 0.003), max_wait_s=max_wait_s,
                      block_without_reference=getattr(args, "block_without_price", False), on_blind=_blind_alert,
                      block_frozen=enforce, venue_wait_s=float(getattr(args, "venue_wait", 0.0) or 0.0))


_BLIND_ALERTER: Alerter | None = None


def _blind_alert(msg: str) -> None:
    global _BLIND_ALERTER
    if _BLIND_ALERTER is None:
        _BLIND_ALERTER = Alerter()
    _BLIND_ALERTER.send("Price check: " + msg, key="blind-price", cooldown_s=600)


def _executor(client, acc, args, alerter: Alerter | None = None) -> Executor:
    def usd_balance() -> float:
        return _account(client).holdings.usd
    return Executor(client, acc.wallets, live=args.live, max_trades_per_day=args.max_trades,
                    log_path=os.path.join(LOG_DIR, "trades.csv"), usd_balance=usd_balance,
                    guard=_guard(client, args), max_chunk_usd=getattr(args, "chunk", 100_000.0),
                    on_bad_fill=(lambda msg: alerter.send(msg)) if alerter else None)


def _desk(client, acc, args, max_wait_s: float = 180.0) -> ShortDesk:
    if not acc.account_id:
        raise RuntimeError("no account id: set TRADEM_ACCOUNT_ID")
    def coin_balance(coin: str) -> float:
        return _account(client).holdings.coin(coin)
    return ShortDesk(client, acc.account_id, acc.wallets, live=args.live, log_path=os.path.join(LOG_DIR, "trades.csv"),
                     guard=_guard(client, args, max_wait_s), coin_balance=coin_balance,
                     exact_buyback=bool(getattr(args, "exact_buyback", False)))


def _confirm(args, what: str) -> bool:
    if not args.live or args.yes:
        return True
    return input(f"Type YES to {what}: ").strip() == "YES"


def cmd_rebalance(args) -> None:
    client = engine.make_client()
    acc = _account(client)
    orders = plan_rebalance(acc.holdings, acc.prices, args.btc, args.eth, band=args.band, slippage=args.slippage)
    if not orders:
        print("Already at target (within the band). Nothing to do.")
        return
    print("Plan:")
    for o in orders:
        print("  " + o.describe())
    if _confirm(args, "send these trades"):
        _executor(client, acc, args).execute(orders)


def cmd_short(args) -> None:
    client = engine.make_client()
    acc = _account(client)
    usd = args.usd if args.usd else args.weight * acc.value
    print(f"Short {args.coin} worth ${usd:,.2f} ({usd / acc.value:.0%} of the portfolio):")
    mins = minutes_to_midnight()
    if mins < 120:
        print(f"  Warning: interest is charged in {mins:.0f} minutes. Cover before 00:50 Polish time or wait until after 01:00.")
    if _confirm(args, "open this short"):
        _desk(client, acc, args).open(args.coin, usd, acc.prices[args.coin.upper()], acc.holdings.usd, slippage=args.slippage)


def cmd_cover(args) -> None:
    client = engine.make_client()
    acc = _account(client)
    if _confirm(args, "close the short"):
        _desk(client, acc, args).close(acc.prices, {"BTC": acc.holdings.btc, "ETH": acc.holdings.eth}, slippage=args.slippage)


def _execute(client, acc, action, args, alerter: Alerter) -> None:
    mode = "" if args.live else "[dry run] "
    if action.kind in ("cover", "cover_then_rebalance"):
        # Before the nightly charge we buy back even into a price spike: 1% interest costs more.
        _desk(client, acc, args).close(acc.prices, {"BTC": acc.holdings.btc, "ETH": acc.holdings.eth},
                                       slippage=args.slippage, force=action.kind == "cover")
        alerter.send(f"{mode}Closed the short: {action.reason}")
        if action.kind == "cover":
            return
        acc = _account(client)
    target = action.target
    if action.kind in ("rebalance", "cover_then_rebalance"):
        orders = plan_rebalance(acc.holdings, acc.prices, target.w_btc, target.w_eth, band=args.band, slippage=args.slippage)
        if orders:
            print(f"Rebalancing to {target.name}:")
            _executor(client, acc, args, alerter).execute(orders)
            alerter.send(f"{mode}Moved to {target.name}: {action.reason}")
    elif action.kind == "open_short":
        crypto_usd = acc.holdings.btc * acc.prices["BTC"] + acc.holdings.eth * acc.prices["ETH"]
        if crypto_usd >= MIN_TRADE_USD:
            print("Selling longs first:")
            _executor(client, acc, args, alerter).execute(plan_rebalance(acc.holdings, acc.prices, 0.0, 0.0, band=0.0,
                                                                         slippage=args.slippage))
            acc = _account(client)
        coin = "BTC" if target.w_btc < 0 else "ETH"
        size = -(target.w_btc if coin == "BTC" else target.w_eth)
        print(f"Opening {target.name}:")
        _desk(client, acc, args).open(coin, size * acc.value, acc.prices[coin], acc.holdings.usd, slippage=args.slippage)
        alerter.send(f"{mode}Opened {target.name}: {action.reason}. It will be closed before 00:00.")


def _rule_value(acc, cb, max_dev: float) -> float:
    """Our value for the chase/lock decision, priced conservatively against Coinbase so a short
    platform price spike cannot trigger a lock that lands below $1M: coins we own count at most
    0.3% above Coinbase, coins we owe (a short) at the higher of the two prices."""
    value = acc.holdings.usd
    for coin in ("BTC", "ETH"):
        price = acc.prices[coin]
        net = acc.holdings.net(coin)
        try:
            market = cb.spot(coin)
            price = min(price, market * (1.0 + max_dev)) if net > 0 else max(price, market)
        except Exception:
            pass
        value += net * price
    return value


def _announce_start(alerter, text: str) -> None:
    """Send the "watch started" message, and say loudly when nobody will get it: a silent Discord
    must mean trouble, not a webhook that was never copied (docs/LESSONS.md, lesson 6)."""
    if alerter.send(text):
        return
    if alerter.enabled:
        print("!! DISCORD DOES NOT WORK: the 'Watch started' message was not delivered, so do not count on any "
              "alert.\n!! Check DISCORD_WEBHOOK_URL in the .env file and your internet, then start the bot again.\n")
    else:
        print("!! DISCORD IS OFF: no webhook is set, so nobody will be told about trades, errors or a dead bot.\n"
              "!! Put DISCORD_WEBHOOK_URL=... in the .env file in this folder (git does not copy that file to a new "
              "computer), then start the bot again.\n")


def cmd_watch_lockin(args) -> None:
    from tradem import chase
    from tradem.history import RankingRecorder

    client = engine.make_client()
    cb = Coinbase(timeout=5)
    alerter = Alerter()
    recorder = RankingRecorder(client)
    interval = args.interval or 60
    rnd = ROUNDS[args.round]
    lock_gain = args.target if args.target is not None else rnd["lock_gain"]
    direction = args.direction
    state_path = os.path.join(LOG_DIR, "chase_state.json")
    state = chase.load_state(state_path, args.round, rnd["end"])
    level = chase.lock_value(lock_gain)
    mode = ("LIVE" if args.live else "dry run") if args.auto else "advice only"
    print(f"Chase-and-lock: {direction} ETH until ${level:,.2f} (+{lock_gain:.2%}), then cash. "
          f"Round: {args.round}. Every {interval}s ({mode}). State: {state.mode}. Ctrl+C to stop.\n")
    _announce_start(alerter, f"Watch started: {direction} ETH until ${level:,.2f}, then cash ({mode}).")
    last_rank_check, rank_txt = 0.0, ""
    last_state, last_print = None, 0.0
    pause_until = 0.0          # after a failed attempt, do not open new positions for a while
    started = time.time()

    def to_midnight() -> float:
        if args.roll_test is None:
            return minutes_to_midnight()
        # Pretend midnight is roll_test minutes after the start, to see a full roll now.
        return (args.roll_test - (time.time() - started) / 60.0) % (24 * 60)
    if args.roll_test is not None:
        print(f"ROLL TEST: acting as if midnight is in {args.roll_test:g} minutes "
              f"(close at {args.roll_test - chase.ROLL_BEFORE_MIN:g} min, reopen at "
              f"{args.roll_test + chase.REOPEN_AFTER_MIN:g} min).\n")
    while True:
        try:
            acc = _account(client)
            value = _rule_value(acc, cb, args.max_dev)
            eth_exposure = acc.holdings.net("ETH") * acc.prices["ETH"] / acc.value if acc.value > 0 else 0.0
            now = _now()
            name, quiet = engine.active_round(args.round, now)
            if name != state.round_name:
                rnd = ROUNDS[name]
                lock_gain = rnd["lock_gain"]
                level = chase.lock_value(lock_gain)
                state = chase.load_state(state_path, name, rnd["end"])
                print(f"  The {name} round is next: chasing until ${level:,.2f} (+{lock_gain:.2%}).")
                alerter.send(f"Moved on to the {name} round: target ${level:,.2f}.")
            if chase.refresh_state(state, now, rnd["start"]):
                print("  New round started: forgetting the lock from practice trading.")
                if args.live:
                    chase.save_state(state_path, state)
            mins = to_midnight()
            action, reason = chase.decide(state, value, eth_exposure, direction=direction, lock_gain=lock_gain,
                                          minutes_to_midnight=mins, round_over=now > rnd["end"] or quiet,
                                          roll_before_min=chase.roll_before(now, rnd["end"], mins))
            if time.time() - last_rank_check > 600:
                ranking = client.ranking()
                me = engine.find_me(ranking, acc.account_id)
                rank = next((i + 1 for i, e in enumerate(ranking) if str(e.get("id")) == me), None)
                rank_txt = f"  rank {rank}/{len(ranking)}" if rank else ""
                last_rank_check = time.time()
            shown = (action, state.mode, rank_txt)
            if shown != last_state or time.time() - last_print >= 600:
                print(f"{datetime.now():%H:%M:%S}  ${value:,.2f}  ETH {eth_exposure:+.0%}{rank_txt}  {reason}")
                last_state, last_print = shown, time.time()
            if action in ("enter", "lock", "roll_close") and not args.auto:
                if (action, reason.split(":")[0]) != getattr(cmd_watch_lockin, "_last_alert", None):
                    alerter.send(f"Strategy says: {reason} (auto-trading is off).")
                    cmd_watch_lockin._last_alert = (action, reason.split(":")[0])
            elif action in ("enter", "lock", "roll_close") and time.time() < pause_until and action == "enter":
                print(f"  (waiting until {datetime.fromtimestamp(pause_until):%H:%M} after a failed attempt)")
            elif action in ("enter", "lock", "roll_close"):
                done = _chase_execute(client, acc, action, direction, args, alerter, reason)
                if done and action == "lock":
                    state.mode, state.locked_value = "locked", _account(client).value
                    state.locked_at = _now().isoformat()
                    if args.live:
                        chase.save_state(state_path, state)
                    alerter.send(("" if args.live else "[dry run] ") + f"Locked in at ${state.locked_value:,.2f}.")
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            print(f"!! {type(exc).__name__}: {exc}")
            print("  Pausing new positions for 5 minutes.")
            pause_until = time.time() + 300
            alerter.send(f"Error: {type(exc).__name__}: {exc}", key=f"error:{type(exc).__name__}", cooldown_s=1800)
        _sleep_recording(interval, recorder, alerter)


def _chase_execute(client, acc, action: str, direction: str, args, alerter, reason: str) -> bool:
    """Carry out enter / lock / roll_close. Returns True when the account ended where it should."""
    mode = "" if args.live else "[dry run] "
    if acc.holdings.has_debt:                         # a short is open: close it first
        forced = action == "roll_close"      # before midnight / round end: wait at most a minute for a spike
        _desk(client, acc, args, 60.0 if forced else 180.0).close(
            acc.prices, {"BTC": acc.holdings.btc, "ETH": acc.holdings.eth}, slippage=args.slippage, force=forced)
        alerter.send(mode + reason)
        if action != "enter":
            return True
        acc = _account(client)
    crypto_usd = acc.holdings.btc * acc.prices["BTC"] + acc.holdings.eth * acc.prices["ETH"]
    if action in ("lock", "roll_close"):
        if crypto_usd >= MIN_TRADE_USD:
            _executor(client, acc, args, alerter).execute(
                plan_rebalance(acc.holdings, acc.prices, 0.0, 0.0, band=0.0, slippage=args.slippage))
            alerter.send(mode + reason)
        return True
    if direction == "long":
        orders = plan_rebalance(acc.holdings, acc.prices, 0.0, 1.0, band=0.0, slippage=args.slippage)
        if orders:
            _executor(client, acc, args, alerter).execute(orders)
            alerter.send(mode + reason)
        return True
    if crypto_usd >= MIN_TRADE_USD:                   # short: start from cash
        _executor(client, acc, args, alerter).execute(
            plan_rebalance(acc.holdings, acc.prices, 0.0, 0.0, band=0.0, slippage=args.slippage))
        acc = _account(client)
    _desk(client, acc, args).open("ETH", args.short_size * acc.value, acc.prices["ETH"], acc.holdings.usd,
                                  slippage=args.slippage)
    alerter.send(mode + reason)
    return True


def _field_competitors(client, cb, acc, ranking, since=None, loans: bool = True, loan_since=None,
                       start_values: dict | None = None):
    """The other teams as the optimizer sees them (estimated weights, how often they trade).
    Falls back to leaderboard values with no exposure when there is not enough history yet.
    since: the round's start (history from before the account reset is not used).
    loan_since / start_values: the accounts were not reset at `since` (engine.round_start): follow
    loans from the earlier round, and a team is idle when it still shows its value from the start."""
    from tradem.tournament import Competitor
    me = engine.find_me(ranking, acc.account_id)
    if me is None and ranking:
        print("  !! Could not find our team on the leaderboard, so it counts as a competitor. "
              "Set TRADEM_TEAM_ID or TRADEM_TEAM_NAME in .env (python bot.py leaderboard shows the ids).")
    try:
        comps = engine.to_competitors(engine.build_field(client, cb, since=since, loans=loans, loan_since=loan_since),
                                      me, acc.prices, ranking)
    except Exception as exc:
        print(f"  (could not estimate the field: {exc})")
        comps = []
    from tradem.config import START_VALUE
    from tradem.tournament import switch_rate
    winners = engine.tie_winners(ranking, me)
    known = {c.team_id for c in comps}
    out = list(comps)
    for e in ranking:                   # teams on the leaderboard without an estimate yet
        if str(e.get("id")) == me or str(e.get("id")) in known:
            continue
        v = float(e.get("latestBaseCurrencyBalance") or e.get("balance") or 0)
        at_start = (start_values or {}).get(str(e.get("id")), START_VALUE)
        idle = abs(v - at_start) < 0.5          # never traded: stays exactly where the round started
        w_eth = 0.0
        base = at_start if start_values and at_start < 1.35 * START_VALUE else START_VALUE
        if loans and v > 1.35 * base:           # shown with an open loan (proceeds counted, debt not):
            w_eth = -min(1.0, v / base - 1.0)   # most likely a short of that size, worth about its start
            v = base
        out.append(Competitor(str(e.get("id")), str(e.get("name")), v, 0.0, w_eth,
                              switch_rate_h=switch_rate(0, 0.0, idle), w_sd=0.0 if idle else 0.3,
                              wins_ties=str(e.get("id")) in winners))
    return out, me


_ROUND_START: dict = {}       # round start time -> engine.RoundStart once known
_LAST_BOARD: dict = {}        # our value on the leaderboard at the last re-plan


def _check_value_gap(acc, alerter, state: dict, threshold: float = 0.01) -> float | None:
    """Our value as the bot counts it vs the platform's (leaderboard minus our open loan, which the
    leaderboard does not subtract). Two re-plans in a row off by more than `threshold` the same way
    raise an alert: the bot may be steering by a wrong number (RITC: a log overstated a result by 33%).
    The leaderboard is up to 10 minutes old, so a gap below 1% is ordinary market movement."""
    board, t = _LAST_BOARD.get("value"), _LAST_BOARD.get("time")
    if board is None or t is None or t == state.get("checked") or acc.value <= 0:
        return None
    state["checked"] = t
    if t - state.get("traded", -1e18) < 1200:
        state["sign"] = 0           # the leaderboard may still show our position from before the trade
        return None
    h = acc.holdings
    platform = board - h.debt_eth * acc.prices["ETH"] - h.debt_btc * acc.prices["BTC"]
    gap = platform / acc.value - 1.0
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        if time.time() - state.get("logged", 0.0) >= 3600:
            state["logged"] = time.time()
            with open(os.path.join(LOG_DIR, "value_gap.jsonl"), "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"time": _now().isoformat(), "bot": acc.value, "leaderboard": board,
                                     "platform_net": platform, "gap": gap}) + "\n")
    except OSError:
        pass
    sign = 0 if abs(gap) <= threshold else (1 if gap > 0 else -1)
    if sign and sign == state.get("sign"):
        msg = (f"Value check: the platform has us at ${platform:,.0f} (leaderboard ${board:,.0f} minus our loan), "
               f"the bot at ${acc.value:,.0f} ({gap:+.2%}) twice in a row. Check the account in the app.")
        print(f"!! {msg}")
        alerter.send(msg, key="value-gap", cooldown_s=6 * 3600)
    state["sign"] = sign
    return gap


def _round_start_info(rnd: dict, alerter: "Alerter | None" = None):
    """Whether the accounts were reset when this round started (engine.round_start on our recorded
    leaderboard). Said once per round, so we know the field is read the right way.
    TRADEM_ROUND_RESET=yes|no in .env overrides the detection (e.g. after the organisers say)."""
    from tradem import history
    key = rnd["start"].isoformat()
    known = _ROUND_START.get(key)
    if known is not None and known.reset is not None:
        return known
    if _now() < rnd["start"]:
        return None
    info = engine.round_start(history.DEFAULT_PATH, rnd["start"])
    forced = os.environ.get("TRADEM_ROUND_RESET", "").strip().lower()
    if forced in ("yes", "no"):
        info.reset = forced == "yes"
        if info.reset:
            info.values = {}
    _ROUND_START[key] = info
    if info.reset is None:
        late = _now() > rnd["start"] + timedelta(minutes=45)
        if late and not _ROUND_START.get(key + ":told"):
            _ROUND_START[key + ":told"] = True
            msg = (f"Round start: the bot cannot tell whether the accounts were reset (recorded history before "
                   f"and after the start: {len(info.values)} teams, {info.span_min:.0f} min of the round; "
                   f"{info.share_reset:.0%} of the teams away from $1M were seen at exactly $1M). It reads the "
                   f"field as reset to $1M. If they were not, set TRADEM_ROUND_RESET=no in .env and restart.")
            print(f"  !! {msg}")
            try:
                (alerter or Alerter()).send(msg, key=f"round-start:{key}")
            except Exception:
                pass
        return info
    how = "set by TRADEM_ROUND_RESET" if forced in ("yes", "no") else \
        f"{info.share_reset:.0%} of the teams away from $1M before the start were seen at exactly $1M"
    if info.reset:
        msg = f"Round start: the accounts were reset to $1M ({how})."
    else:
        msg = (f"Round start: the accounts were NOT reset ({how}). Loans from the previous round are followed "
               f"from its start, and a team counts as idle while it shows its value from before the start. "
               f"If this is wrong, set TRADEM_ROUND_RESET=yes in .env and restart.")
    print(f"  {msg}")
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "round_start.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"round_start": key, "reset": info.reset, "share_reset": info.share_reset,
                                 "span_min": info.span_min, "forced": forced or None,
                                 "teams": len(info.values)}) + "\n")
        (alerter or Alerter()).send(msg, key=f"round-start:{key}")
    except Exception as exc:
        print(f"  (could not record the round start: {exc})")
    return info


def _best_position(chances, exposures, here: int) -> int:
    """The best position to show: highest chance; on a tie the one we hold, then the least risky
    (the same tie rule as the plan, so a sure win does not read as "best: short")."""
    return max(range(len(chances)), key=lambda j: (round(float(chances[j]), 6), j == here, -abs(exposures[j])))


def _bellman_solve(client, cb, acc, value: float, eth_exposure: float, k: int, rnd: dict, now: datetime, args,
                   held: float | None = None, plans=None):
    """Solve the Bellman plan for the rest of the round from the live field (saved to plans, a PlanLog)."""
    import math as _math
    from tradem import bellman
    from tradem.events import extra_variance
    ranking = client.ranking()
    try:
        start_info = _round_start_info(rnd)
    except Exception as exc:              # never let this stop a re-plan
        print(f"  (could not tell whether the accounts were reset: {exc})")
        start_info = None
    carried = start_info is not None and start_info.reset is False
    first_round = min(r["start"] for r in ROUNDS.values())
    comps, me = _field_competitors(client, cb, acc, ranking, since=rnd["start"], loans=args.loan_correction == "on",
                                   loan_since=first_round if carried else None,
                                   start_values=start_info.values if carried else None)
    ctx = _context(cb)
    hours = max(1, _math.ceil((rnd["end"] - now).total_seconds() / 3600.0))
    stats, sigma, vol_src = ctx.stats, ctx.stats.vol_eth_h, "EWMA"
    try:                     # hour-by-hour forecast (HAR model and time-of-day profile)
        from tradem.market import MarketStats
        from tradem.volatility import complete_candles, hourly_vol_path
        t, btc, eth = fetch_hourly(cb, 32, now)
        tb, btc = complete_candles(t, btc, now.timestamp())
        te, eth = complete_candles(t, eth, now.timestamp())
        sigma = hourly_vol_path(te, eth, "ETH", hours)
        sig_b = hourly_vol_path(tb, btc, "BTC", hours)
        stats = MarketStats(float(np.sqrt(np.mean(sig_b ** 2))), float(np.sqrt(np.mean(sigma ** 2))), ctx.stats.corr)
        vol_src = "HAR forecast"
    except Exception as exc:
        print(f"  (no volatility forecast, using the recent average: {exc})")
    sig, rolls = bellman.step_inputs(now, hours, sigma, rnd["end"])
    m, cut = bellman.cutoff_samples(comps, k, hours, stats, n_sims=args.sims,
                                    extra_var=extra_variance(now, hours))
    current = bellman.position_index(eth_exposure, held=held)
    t0 = time.time()
    plan = bellman.solve(value, acc.prices["ETH"], hours, sig, m, cut, current=current, roll_after=rolls,
                         sticky=args.sticky, wall=value)   # grid on our value: $1,000,108 is not a tie at $1M
    chances = plan.chances(value, acc.prices["ETH"])
    best = _best_position(chances, plan.exposures, current)
    menu = " | ".join(f"{bellman.position_name(e)} {c:.1%}" for e, c in zip(plan.exposures, chances))
    rank = next((i + 1 for i, e in enumerate(ranking) if str(e.get("id")) == me), None)
    mine = next((e for e in ranking if str(e.get("id")) == me), None)
    if mine is not None:                 # for the value check (_check_value_gap)
        try:
            _LAST_BOARD.update(value=float(mine.get("latestBaseCurrencyBalance")), time=time.time())
        except (TypeError, ValueError):
            pass
    print(f"  Plan for the top {k}: {hours}h left, {len(comps)} other teams "
          f"({'loans subtracted' if args.loan_correction == 'on' else 'values as shown, loans not subtracted'}), ETH vol "
          f"{stats.vol_eth_h * _math.sqrt(24):.1%}/day ({vol_src}), solved in {time.time() - t0:.1f}s"
          + (f", we are #{rank}" if rank else ""))
    print(f"  Chance of the top {k} if we switch now: {menu}  -> best: {bellman.position_name(plan.exposures[best])}")
    if plans is not None:
        plans.plan(plan, value, acc.prices["ETH"], held=current, best=best, goal=k, hours=hours, field=comps, m=m,
                   cut=cut, rank=rank, teams=len(ranking), vol_day=stats.vol_eth_h * _math.sqrt(24))
    return plan, float(chances[best]), rank, len(ranking)


def _log_loan(loan) -> None:
    """Loan state to logs/loans.jsonl, to check interest and payments against the platform later."""
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        row = {"time": _now().isoformat(), "loan": loan.id, "coin": loan.coin, "amount": loan.amount,
               "paid": loan.paid, "disbursed": loan.disbursed, "added": loan.added,
               "updatedAt": loan.raw.get("updatedAt"), "createdAt": loan.raw.get("createdAt")}
        with open(os.path.join(LOG_DIR, "loans.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except Exception as exc:
        log.warning("could not write the loan log: %s", exc)


def _check_loan_growth(acc, alerter, seen: dict) -> None:
    """Tell us (once per change) when the platform adds coins to an open loan. The web app says
    0.05% a day, its admin panel 10%, and we measured 1% a night at 00:00 UTC: any surprise shows here."""
    for loan in getattr(acc, "loans", None) or []:
        state = (round(loan.amount, 8), round(loan.paid, 8))
        if seen.get(("state", loan.id)) != state:      # opened, interest added, or paid: keep a record
            seen[("state", loan.id)] = state
            _log_loan(loan)
        added = loan.added
        if added <= 0 or added <= seen.get(loan.id, 0.0) + 1e-6:
            continue
        seen[loan.id] = added
        base = loan.disbursed or loan.amount
        msg = (f"Loan watch: the platform added {added:.4f} {loan.coin} to our loan "
               f"({added / base:.2%} of the {base:.4f} borrowed); we now owe {loan.remaining:.4f} {loan.coin}.")
        print(f"  {msg}")
        alerter.send(msg, key=f"loan-growth:{loan.id}:{added:.4f}")


def _bellman_execute(client, acc, step, args, alerter) -> None:
    """Move from the current position to step.target (ETH weight; negative = short with a loan)."""
    mode = "" if args.live else "[dry run] "
    forced = step.action == "roll_close"
    if acc.holdings.has_debt:
        _desk(client, acc, args, 60.0 if forced else 180.0).close(
            acc.prices, {"BTC": acc.holdings.btc, "ETH": acc.holdings.eth}, slippage=args.slippage, force=forced)
        acc = _account(client)
        if acc.holdings.has_debt:        # dry run: nothing was bought back
            alerter.send(mode + step.reason)
            return
    if step.target < 0:
        crypto_usd = acc.holdings.btc * acc.prices["BTC"] + acc.holdings.eth * acc.prices["ETH"]
        if crypto_usd >= MIN_TRADE_USD:
            _executor(client, acc, args, alerter).execute(
                plan_rebalance(acc.holdings, acc.prices, 0.0, 0.0, band=0.0, slippage=args.slippage))
            acc = _account(client)
        _desk(client, acc, args).open("ETH", abs(step.target) * acc.value, acc.prices["ETH"], acc.holdings.usd,
                                      slippage=args.slippage)
    else:
        orders = plan_rebalance(acc.holdings, acc.prices, 0.0, step.target, band=0.0, slippage=args.slippage)
        if orders:
            _executor(client, acc, args, alerter).execute(orders)
    alerter.send(mode + step.reason)


def _status_message(value: float, eth_exposure: float, position: str, chance: float, k: int, rank: int | None,
                    n: int | None, round_name: str, hours_left: float) -> str:
    """The periodic Discord status: proof of life plus where we stand."""
    from tradem.config import START_VALUE
    goal = "1st place" if k == 1 else f"the top {k}"
    odds = f"{chance:.1%}" if chance == chance else "n/a"
    if rank:
        board = f"leaderboard #{rank}/{n}" + (" (shown with our short's cash, not its debt)" if eth_exposure < -0.02 else "")
    else:
        board = "leaderboard rank unknown"
    left = f"{hours_left:.0f}h left in the {round_name}" if hours_left > 0 else f"the {round_name} is over"
    return (f"Status: ${value:,.2f} ({value / START_VALUE - 1:+.2%}), {position} (ETH {eth_exposure:+.0%}), "
            f"chance of {goal} {odds}, {board}, {left}.")


class _LoopGuards:
    """Repeated errors and the trade breaker for the watch loop (tradem.guards). Observation mode
    only reports; enforce holds back NEW risk for a while (reducing risk is always allowed)."""

    def __init__(self, args, alerter):
        from tradem import guards as G
        self.G, self.alerter = G, alerter
        self.mode = G.guard_mode(getattr(args, "guards", None))
        self.errors, self.breaker = G.ErrorTracker(), G.TradeBreaker()
        self.error_until, self.told = 0.0, None
        if self.enforce:                     # too many restarts in the last hour (_start_guards)
            self.error_until = float(getattr(args, "restart_hold_until", 0.0) or 0.0)

    def cycle_ok(self) -> None:
        self.errors.ok()

    @property
    def enforce(self) -> bool:
        return self.mode == self.G.ENFORCE

    def _report(self, guard: str, why: str, pause_s: float) -> None:
        msg = f"{why}: " + (f"no new risk for {pause_s / 3600:.0f}h (reducing risk is still allowed)" if self.enforce
                            else f"observation only, nothing blocked (enforce would hold back new risk for "
                                 f"{pause_s / 3600:.0f}h)")
        print(f"!! Guard: {msg}")
        self.G.record(LOG_DIR, guard, "hold new risk" if self.enforce else "would hold new risk", msg, self.mode)
        self.alerter.send(f"Guard: {msg}", key=f"guard:{guard}:{why[:40]}", cooldown_s=3600)

    def on_error(self, exc: BaseException, now: float) -> None:
        key, n = self.errors.add(exc, now)
        if self.errors.tripped(n) and now >= self.error_until:
            self.error_until = now + 7200.0
            self._report("repeated-error", f"the same error {n} times in 30 min ({key})", 7200.0)

    def after_trade(self, before: float, after: float, notional: float, switched: bool, now: float) -> None:
        for why in ((self.breaker.switch(now) if switched else None),
                    self.breaker.trade(before, after, notional, now)):
            if why:
                self._report("trade-breaker", why, self.breaker.pause_s)

    def blocks_new_risk(self, now: float) -> bool:
        until = max(self.breaker.until, self.error_until)
        if not self.enforce or now >= until:
            return False
        if self.told != round(until):
            self.told = round(until)
            why = self.breaker.reason if until == self.breaker.until else "repeated errors or restarts"
            print(f"  Guard: no new risk until {datetime.fromtimestamp(until):%H:%M} ({why})")
        return True


def _adds_risk(step) -> bool:
    """A bigger position or a flip (long -> short takes a new loan); reducing or closing does not."""
    return step.target * step.current < 0 or abs(step.target) > abs(step.current)


COMPLIANCE_AFTER_H = 3.0     # rules Sec. 4(4): a team needs one trade in the final round; check this long in
COMPLIANCE_USD = 20.0


def _compliance_since(start: datetime) -> datetime:
    """From when a trade surely counts for the round. The Regulations give no time zone: the bot
    assumes Polish time, but if the organisers use UTC the round starts an hour later. Only trades
    after both readings of the start count, and the check runs COMPLIANCE_AFTER_H hours in, so it is
    well inside the round either way and clear of the 00:00 UTC loan-interest job."""
    return max(start, start.replace(tzinfo=timezone.utc))


def _traded_since(path: str, since: datetime) -> bool:
    """Whether logs/trades.csv has a live, successful BUY or SELL at or after `since`."""
    if not os.path.exists(path):
        return False
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            if row.get("mode") != "LIVE" or row.get("side") not in ("BUY", "SELL") or row.get("status") != "ok":
                continue
            try:
                if datetime.fromisoformat(row["time"]) >= since:
                    return True
            except (KeyError, ValueError):
                continue
    return False


def _compliance_trade(client, acc, args, alerter) -> None:
    """Rules Sec. 4(4): a team that makes no BTC or ETH buy or sell in the final round keeps its rank but
    loses its diploma and prize. When the plan has not traded by then, buy a token $20 of ETH."""
    from tradem.executor import Order, min_rate
    price = acc.prices["ETH"]
    order = Order("BUY", "ETH", COMPLIANCE_USD, COMPLIANCE_USD, min_rate("BUY", price))
    _executor(client, acc, args, alerter).execute([order])
    msg = (f"Rules check: no trade yet in this round, so the bot bought ${COMPLIANCE_USD:.0f} of ETH "
           f"(every team needs at least one buy or sell in the final round to keep its prize).")
    print(f"  {msg}")
    alerter.send(msg)


def cmd_watch_bellman(args) -> None:
    """Bellman controller: re-solve the plan every --replan minutes from the live field, act on it every minute."""
    from tradem import bellman, chase
    from tradem.history import RankingRecorder
    from tradem.planlog import PlanLog

    client = engine.make_client()
    cb = Coinbase(timeout=5)
    alerter = Alerter()
    recorder = RankingRecorder(client)
    interval = args.interval or 60
    round_name = args.round
    rnd = ROUNDS[round_name]
    k = args.goal_rank or rnd["goal_rank"]
    mode = ("LIVE" if args.live else "dry run") if args.auto else "advice only"
    print(f"Bellman controller: the position with the best chance of the top {k}"
          f"{' (1st place)' if k == 1 else ''}, re-planned every "
          f"{args.replan:g} min. Round: {round_name} (then the next round by itself). "
          f"Checks every {interval}s ({mode}). Ctrl+C to stop.\n")
    _announce_start(alerter, f"Watch started: Bellman controller for the top {k} ({mode}).")
    if not args.auto or not args.live:
        print("!! " + ("ADVICE ONLY" if not args.auto else "DRY RUN") + ": this run does NOT trade. "
              "To trade, start it with: python bot.py watch --auto --live\n")
    plan, plan_t0, p_best, rank_txt = None, 0.0, float("nan"), ""
    rank, n_teams, last_status = None, None, 0.0
    last_shown, last_print, pause_until, last_switch = None, 0.0, 0.0, None
    last_cycle = time.time()
    held = None             # the position the bot last moved to (a short drifts as ETH moves)
    complied: dict = {}     # round start -> True once we have a trade in that round (rules Sec. 4(4))
    loan_alerts: dict = {}  # loan id -> coins added by the platform that we already reported
    guards = _LoopGuards(args, alerter)
    plans = PlanLog(LOG_DIR, mode, round_name)      # logs/plans.jsonl: what the plan wanted, and why
    gap_state: dict = {}    # value check: the last leaderboard time and the sign of the last gap
    while True:
        stalled = time.time() - last_cycle - interval
        last_cycle = time.time()
        if stalled > 300:
            msg = (f"The bot was paused for {stalled / 60:.0f} minutes. On Windows: the computer slept, or "
                   f"someone clicked in this window (QuickEdit 'Select' mode pauses the program: press Esc).")
            print(f"!! {msg}")
            alerter.send(msg, key="stall", cooldown_s=1800)
        try:
            acc = _account(client)
            _check_loan_growth(acc, alerter, loan_alerts)
            value = _rule_value(acc, cb, args.max_dev)
            guards.cycle_ok()                    # the account was read: the next error is a new attempt
            eth_exposure = (acc.holdings.net("ETH") * acc.prices["ETH"] + acc.holdings.net("BTC") * acc.prices["BTC"]) \
                / acc.value if acc.value > 0 else 0.0
            now = _now()
            name, quiet = engine.active_round(args.round, now)
            if name != round_name:
                round_name, rnd, plan = name, ROUNDS[name], None
                plans.round = name
                k = rnd["goal_rank"] if name != args.round or not args.goal_rank else args.goal_rank
                print(f"  The {name} round is next: now playing for the top {k}.")
                alerter.send(f"Moved on to the {name} round (top {k}).")
            round_over = now > rnd["end"] or quiet
            key = rnd["start"].isoformat()
            if args.auto and args.live and not round_over and not complied.get(key) \
                    and now >= rnd["start"] + timedelta(hours=COMPLIANCE_AFTER_H):
                if _traded_since(os.path.join(LOG_DIR, "trades.csv"), _compliance_since(rnd["start"])):
                    complied[key] = True
                else:
                    _compliance_trade(client, acc, args, alerter)
                    complied[key] = True
                    acc = _account(client)
            if not round_over and (plan is None or time.time() - plan_t0 >= args.replan * 60):
                plan, p_best, rank, n_teams = _bellman_solve(client, cb, acc, value, eth_exposure, k, rnd, now, args,
                                                             held=held, plans=plans)
                plan_t0 = time.time()
                _check_value_gap(acc, alerter, gap_state)
                rank_txt = f"  rank {rank}/{n_teams}" if rank else ""
            mins = minutes_to_midnight()
            step = bellman.decide_live(plan, (time.time() - plan_t0) / 3600.0, value, acc.prices["ETH"], eth_exposure,
                                       minutes_to_midnight=mins, roll_before_min=chase.roll_before(now, rnd["end"], mins),
                                       reopen_after_min=chase.REOPEN_AFTER_MIN, round_over=round_over,
                                       last_switch=last_switch, now_s=time.time(),
                                       cooldown_min=20.0 if args.cooldown is None else args.cooldown, held=held)
            reason, p_here = step.reason, (float("nan") if round_over else p_best)
            if plan is not None and step.action == "hold":
                # Say why we hold: the best switch and how much it would add, vs the threshold.
                chances = plan.chances(value, acc.prices["ETH"])
                here = bellman.position_index(eth_exposure, plan.exposures, held=held)
                if here == plan.from_pos:
                    p_here = float(chances[here])
                    best = _best_position(chances, plan.exposures, here)
                    if best != here:
                        gain = (chances[best] - chances[here]) * 100
                        reason = (f"holding {bellman.position_name(plan.exposures[here])}: "
                                  f"{bellman.position_name(plan.exposures[best])} would add only "
                                  f"{gain:.2f} points (switch threshold {args.sticky * 100:.2f})")
            if args.status_every > 0 and time.time() - last_status >= args.status_every * 3600:
                here_e = plan.exposures[bellman.position_index(eth_exposure, plan.exposures, held=held)] \
                    if plan is not None else bellman.EXPOSURES[bellman.position_index(eth_exposure, held=held)]
                alerter.send(_status_message(value, eth_exposure, bellman.position_name(here_e), p_here, k, rank,
                                             n_teams, round_name, (rnd["end"] - now).total_seconds() / 3600.0))
                last_status = time.time()
            shown = (step.action, step.target, rank_txt, reason)
            if shown != last_shown or time.time() - last_print >= 600:
                tag = "" if args.auto and args.live else ("[advice only] " if not args.auto else "[dry run] ")
                chance = f"{p_here:.1%}" if p_here == p_here else "n/a"
                print(f"{datetime.now():%H:%M:%S}  {tag}${value:,.2f}  ETH {eth_exposure:+.0%}{rank_txt}  "
                      f"P(top {k}) {chance}  {reason}")
                last_shown, last_print = shown, time.time()
            plans.step(step, acc.prices["ETH"], value, reason=reason)
            if step.action in ("switch", "roll_close"):
                if not args.auto:
                    key = (step.action, step.target)
                    if key != getattr(cmd_watch_bellman, "_last_alert", None):
                        alerter.send(f"Plan says: {step.reason} (auto-trading is off).")
                        cmd_watch_bellman._last_alert = key
                elif step.action == "switch" and time.time() < pause_until and _adds_risk(step):
                    # after an error: no new risk for 5 minutes (reducing it is fine)
                    plans.step(step, acc.prices["ETH"], value, held_back="paused for 5 minutes after an error")
                elif step.action == "switch" and _adds_risk(step) and guards.blocks_new_risk(time.time()):
                    # a guard tripped (enforce mode): no new risk for a while
                    plans.step(step, acc.prices["ETH"], value, held_back="a guard tripped (guards.jsonl)")
                else:
                    _bellman_execute(client, acc, step, args, alerter)
                    gap_state["traded"] = time.time()
                    held = step.target
                    if step.action == "switch":  # a midnight roll is not a change of mind
                        last_switch = (time.time(), step.current, step.target, acc.prices["ETH"])
                    if args.live:
                        try:
                            after = _rule_value(_account(client), cb, args.max_dev)
                            guards.after_trade(value, after, abs(step.target - step.current) * value,
                                               step.action == "switch", time.time())
                        except Exception as exc2:
                            print(f"  (could not check the trade's result: {exc2})")
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            print(f"!! {type(exc).__name__}: {exc}")
            print("  Pausing new positions for 5 minutes.")
            pause_until = time.time() + 300
            alerter.send(f"Error: {type(exc).__name__}: {exc}", key=f"error:{type(exc).__name__}", cooldown_s=1800)
            guards.on_error(exc, time.time())
        _sleep_recording(interval, recorder, alerter)


def _start_guards(args):
    """Restart limit and one live copy per account, for live trading only. Observation mode (default)
    only reports; --guards enforce holds back new risk after too many restarts and refuses to start a
    second copy. Returns the lock to release on exit (or None)."""
    from tradem import guards
    mode = guards.guard_mode(getattr(args, "guards", None))
    if not (args.auto and args.live):
        return None
    hold, msg = guards.restart_gate(LOG_DIR, mode)
    args.restart_hold_until = time.time() + hold if hold > 0 else 0.0
    if msg:
        try:
            Alerter().send(f"Guard: {msg}", key="guard:restart", cooldown_s=3600)
        except Exception:
            pass
    lock = guards.SingleInstance(os.path.join(LOG_DIR, "bot.lock"))
    if lock.acquire():
        return lock
    msg = ("another live copy of the bot is already running from this folder: two copies would both trade "
           "the team account")
    guards.record(LOG_DIR, "single-instance", "refuse" if mode == guards.ENFORCE else "would refuse", msg, mode)
    print(f"!! {msg}" + (" - not starting." if mode == guards.ENFORCE else " (observation: starting anyway)"))
    try:
        Alerter().send(f"Guard: {msg}" + (" - this copy did not start." if mode == guards.ENFORCE
                                           else " (observation mode: it started anyway)."))
    except Exception:
        pass
    if mode == guards.ENFORCE:
        raise SystemExit(2)
    return None


def cmd_watch(args) -> None:
    lock = _start_guards(args)
    try:
        if args.strategy == "lockin":
            return cmd_watch_lockin(args)
        if args.strategy == "bellman":
            return cmd_watch_bellman(args)
        return _cmd_watch_optimizer(args)
    finally:
        if lock is not None:
            lock.release()


def _cmd_watch_optimizer(args) -> None:
    from tradem.history import RankingRecorder

    client = engine.make_client()
    cb = Coinbase()
    alerter = Alerter()
    recorder = RankingRecorder(client)
    ctx, ctx_time = _context(cb), time.time()
    settings = Settings(auto=args.auto, auto_cover=args.auto or args.auto_cover, allow_short=args.allow_short,
                        min_edge=args.min_edge, cooldown_min=60.0 if args.cooldown is None else args.cooldown,
                        guard_min=args.guard)
    os.makedirs(LOG_DIR, exist_ok=True)
    advice_log = os.path.join(LOG_DIR, "advice.csv")
    trading = "LIVE" if args.live else "dry run"
    print(f"Watching every {args.interval or 600}s. Auto-trading: {'on (' + trading + ')' if args.auto else 'off'}. "
          f"Discord alerts: {'on' if alerter.enabled else 'off'}. Ctrl+C to stop.\n")
    _announce_start(alerter, f"Watch started ({args.round}, auto-trading {'on, ' + trading if args.auto else 'off'}).")
    last_trade, last_best, last_inside = 0.0, None, None
    while True:
        has_loan = False
        try:
            if time.time() - ctx_time > 3600:
                ctx, ctx_time = _context(cb), time.time()
            acc, advice, k, horizon, rank, n = _advise_once(client, cb, ctx, args)
            has_loan = acc.holdings.has_debt
            print(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}" + (f"  rank {rank}/{n}" if rank else ""))
            _print_advice(acc.value, advice, k, horizon, ctx)
            best, hold = advice.best, advice.hold
            gain = best.p_target - hold.p_target
            new = not os.path.exists(advice_log)
            with open(advice_log, "a", newline="") as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(["time", "value", "rank", "w_btc", "w_eth", "hours_left", "best", "p_best", "p_hold"])
                w.writerow([_now().isoformat(), f"{acc.value:.2f}", rank, advice.current.w_btc, advice.current.w_eth,
                            f"{horizon:.2f}", best.allocation.name, f"{best.p_target:.4f}", f"{hold.p_target:.4f}"])
            if best.allocation.name != last_best:
                alerter.send(f"Best position now: {best.allocation.name} ({best.p_target:.0%} chance of top {k}, "
                             f"holding {hold.p_target:.0%}).")
                last_best = best.allocation.name
            if rank:
                inside = rank <= k
                if last_inside is not None and inside != last_inside:
                    alerter.send(f"We are now rank {rank} of {n}: {'INSIDE' if inside else 'OUTSIDE'} the top {k}.")
                last_inside = inside
            action = decide(best.allocation, gain, has_loan, minutes_to_midnight(),
                            (time.time() - last_trade) / 60.0, settings, current=advice.current)
            print(f"Action: {action.kind} ({action.reason})")
            if action.kind == "alert":
                alerter.send(f"WARNING: {action.reason}. Run: python bot.py cover --live", key="guard", cooldown_s=600)
            elif action.kind != "none":
                _execute(client, acc, action, args, alerter)
                last_trade = time.time()
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            print(f"!! {type(exc).__name__}: {exc}")
            alerter.send(f"Error: {type(exc).__name__}: {exc}", key=f"error:{type(exc).__name__}", cooldown_s=1800)
        _sleep_recording(sleep_seconds(args.interval or 600, has_loan, minutes_to_midnight(), args.guard), recorder,
                         alerter)


# ------------------------------------------------------------------------ main
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--round", choices=sorted(ROUNDS), default=os.environ.get("TRADEM_ROUND", "elimination"),
                   help="elimination (target top 20, default) or final (target top 3)")
    # --round also works after the command name (python bot.py backtest --round final).
    round_opt = argparse.ArgumentParser(add_help=False)
    round_opt.add_argument("--round", choices=sorted(ROUNDS), default=argparse.SUPPRESS,
                           help="elimination (target top 20) or final (target top 3)")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name: str, **kwargs) -> argparse.ArgumentParser:
        return sub.add_parser(name, parents=[round_opt], **kwargs)

    def advice_args(sp):
        sp.add_argument("--hours", type=float, default=6.0, help="leaderboard history for exposures (default 6)")
        sp.add_argument("--target-rank", type=int, help="finish in the top K (default: 20 elimination, 3 final)")
        sp.add_argument("--hours-left", type=float, help="override time to the end of the round")
        sp.add_argument("--allow-short", action="store_true", help="include short positions (they need a loan)")
        sp.add_argument("--loan-nights", type=int, default=None, help="midnights a short is held (default: counted)")
        sp.add_argument("--view-btc", type=float, default=None, help="your own expected BTC move, e.g. -0.02")
        sp.add_argument("--view-eth", type=float, default=None, help="your own expected ETH move")
        sp.add_argument("--no-signal", action="store_true", help="ignore the trend signal (no market view)")
        sp.add_argument("--no-events", action="store_true", help="ignore scheduled events (FOMC, CPI)")
        sp.add_argument("--sims", type=int, default=20000)

    def trade_args(sp):
        sp.add_argument("--live", action="store_true", help="really send trades (default: dry run)")
        sp.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
        sp.add_argument("--band", type=float, default=0.02, help="skip changes smaller than this weight (default 0.02)")
        sp.add_argument("--slippage", type=float, default=0.005, help="max price move accepted (default 0.5%%)")
        sp.add_argument("--max-trades", type=int, default=12, help="daily live trade budget")
        sp.add_argument("--max-dev", type=float, default=0.003,
                        help="only trade when the platform price is within this of Coinbase (default 0.003)")
        sp.add_argument("--no-guard", action="store_true", help="do not wait out platform price spikes")
        sp.add_argument("--block-without-price", action="store_true",
                        help="hold an order when neither Coinbase nor Kraken gives a market price "
                             "(default: send it and report, observation mode)")
        sp.add_argument("--chunk", type=float, default=100_000.0, help="split orders above this USD size (default 100000)")
        sp.add_argument("--venue-wait", type=float, default=0.0,
                        help="seconds a trade may wait for a cheaper print: the platform's price is the last trade "
                             "on any of 4 exchanges, one of them about 0.09%% dearer (default 0 = off; not yet "
                             "tried live, e.g. 15)")
        sp.add_argument("--exact-buyback", action="store_true",
                        help="cover a short by buying exactly the coins owed (amountToDestinationWallet), falling "
                             "back to the usual buy if the platform refuses it. Test with a small short first")

    d = add("demo", help="the Bellman controller on a fake leaderboard (no login)")
    advice_args(d)
    d.add_argument("--optimizer", action="store_true",
                   help="show the older Monte Carlo optimizer's advice instead (it uses the view, signal, event and "
                        "short options; the controller uses --target-rank, default 3, and --hours-left, default 48)")
    d.add_argument("--teams", type=int, default=30, help="number of fake teams (default 30)")
    d.set_defaults(fn=cmd_demo)

    add("signal", help="trend, volatility and events (no login)").set_defaults(fn=cmd_signal)

    pm = add("postmortem", help="report of a finished round from the bot's logs (no login)")
    pm.add_argument("--logs", default=LOG_DIR, help="the logs folder of the machine the bot ran on (default logs)")
    pm.add_argument("--out", default="postmortem.md", help="Markdown file to write (default postmortem.md)")
    pm.add_argument("--team", default="Monte Carlo Casino", help="our name or id on the leaderboard")
    pm.set_defaults(fn=cmd_postmortem)

    b = add("backtest", help="replay historical rounds against a simulated field (no login)")
    b.add_argument("--days", type=int, default=1460, help="history to use (default 1460 = 4 years)")
    b.add_argument("--stride", type=int, default=120, help="hours between round starts (default 120)")
    b.add_argument("--sims", type=int, default=1000, help="simulations per decision (default 1000)")
    b.add_argument("--every", type=int, default=4, help="hours between optimizer decisions (default 4)")
    b.set_defaults(fn=cmd_backtest)

    lg = add("league", help="chase-and-lock vs the Bellman controller on historical rounds (no login)")
    lg.add_argument("--field", choices=["idle", "default", "competitive", "shorting"], default="default",
                    help="kind of simulated field (default: default)")
    lg.add_argument("--days", type=int, default=1460, help="history to use (default 1460 = 4 years)")
    lg.add_argument("--stride", type=int, default=120, help="hours between round starts (default 120)")
    lg.add_argument("--goal-rank", type=int, default=None, help="Bellman's goal (default: the round's top K)")
    lg.add_argument("--processes", type=int, default=max(1, (os.cpu_count() or 2) - 1), help="worker processes")
    lg.set_defaults(fn=cmd_league)

    t = add("selftest", help="check everything against the real platform (tiny trades with --live)")
    t.add_argument("--live", action="store_true", help="also measure the real trading cost with two round trips")
    t.add_argument("--size", type=float, default=1000.0, help="USD per test trade (default 1000)")
    t.add_argument("--short", action="store_true", help="with --live: also open and close a $20 ETH short")
    t.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    t.set_defaults(fn=cmd_selftest)

    add("record", help="save the full leaderboard every 10 minutes (watch does this too)").set_defaults(fn=cmd_record)
    ln = add("loans", help="every loan: borrowed, repaid, times, balances (to spot fees or interest)")
    ln.add_argument("--last", type=int, default=5, help="how many recent loans to show (default 5)")
    ln.set_defaults(fn=cmd_loans)
    lb = add("leaderboard", help="the leaderboard as the platform orders it, and how ties are ordered")
    lb.add_argument("--top", type=int, default=50, help="how many teams to show (default 50)")
    lb.set_defaults(fn=cmd_leaderboard)
    vc = add("valuationcheck", help="which price the 10-minute valuations used (hold one coin, do not trade)")
    vc.add_argument("--hours", type=float, default=2.0, help="how far back to look (default 2)")
    vc.set_defaults(fn=cmd_valuationcheck)
    pc = add("pricecheck", help="compare the platform's prices with Coinbase for a few minutes (no trades)")
    pc.add_argument("--minutes", type=float, default=10.0, help="how long (default 10)")
    pc.add_argument("--interval", type=float, default=5.0, help="seconds between samples (default 5)")
    pc.set_defaults(fn=cmd_pricecheck)
    add("discover", help="sign in and dump raw API answers").set_defaults(fn=cmd_discover)
    add("status", help="holdings, value, open short and rank").set_defaults(fn=cmd_status)

    f = add("field", help="estimated exposure of every team")
    f.add_argument("--hours", type=float, default=6.0, help="leaderboard history to use (default 6)")
    f.set_defaults(fn=cmd_field)

    a = add("advise", help="best position for the top K")
    advice_args(a)
    a.set_defaults(fn=cmd_advise)

    r = add("rebalance", help="move to target weights")
    r.add_argument("--btc", type=float, default=0.0, help="target BTC weight, 0 to 1")
    r.add_argument("--eth", type=float, default=0.0, help="target ETH weight, 0 to 1")
    trade_args(r)
    r.set_defaults(fn=cmd_rebalance)

    s = add("short", help="borrow BTC or ETH and sell it")
    s.add_argument("--coin", choices=["BTC", "ETH"], required=True)
    size = s.add_mutually_exclusive_group(required=True)
    size.add_argument("--usd", type=float, help="size in USD")
    size.add_argument("--weight", type=float, help="size as a fraction of the portfolio, e.g. 0.5")
    trade_args(s)
    s.set_defaults(fn=cmd_short)

    c = add("cover", help="buy back and repay the open short")
    trade_args(c)
    c.set_defaults(fn=cmd_cover)

    w = add("watch", help="run the strategy in a loop (the Bellman controller by default), optionally trade")
    advice_args(w)
    trade_args(w)
    w.add_argument("--strategy", choices=["bellman", "lockin", "optimizer"],
                   default=os.environ.get("TRADEM_STRATEGY", "bellman"),
                   help="bellman (default): the dynamic-programming controller, the best chance of the top K. "
                        "lockin: chase with ETH until the target, then cash. "
                        "optimizer: follow the Monte Carlo optimizer. Or TRADEM_STRATEGY")
    w.add_argument("--goal-rank", type=int, default=None,
                   help="bellman: finish in the top this many (default: 20 in the elimination to qualify, "
                        "1 in the finals: only 1st place counts)")
    w.add_argument("--loan-correction", choices=["on", "off"], default=os.environ.get("TRADEM_LOAN_CORRECTION", "on"),
                   help="bellman: on (default) subtracts other teams' open loans from their leaderboard values, "
                        "like the final ranking; off takes the leaderboard as shown (more risk to beat "
                        "teams that only look ahead). Or TRADEM_LOAN_CORRECTION")
    w.add_argument("--status-every", type=float, default=4.0,
                   help="bellman: hours between Discord status messages (default 4; 0 turns them off)")
    w.add_argument("--replan", type=float, default=15.0,
                   help="bellman: minutes between re-plans from the latest leaderboard (default 15; "
                        "between re-plans it still acts every minute on our value and ETH's price)")
    w.add_argument("--sticky", type=float, default=0.001,
                   help="bellman: switch only for this much more chance (default 0.001 = 0.1 points, "
                        "as backtested; 0 acts on any gain)")
    w.add_argument("--direction", choices=["long", "short"], default=os.environ.get("TRADEM_DIRECTION", "short"),
                   help="chase short ETH (default: a loan, rolled every midnight) or long ETH. Or TRADEM_DIRECTION")
    w.add_argument("--target", type=float, default=None,
                   help="lock-in gain, e.g. 0.04 for +4%% (default: 0.0025 elimination, 0.04 final)")
    w.add_argument("--short-size", type=float, default=0.97, help="short size as a share of the portfolio (default 0.97)")
    w.add_argument("--roll-test", type=float, nargs="?", const=22.0, default=None,
                   help="test the midnight roll now: act as if midnight is this many minutes away (default 22)")
    w.add_argument("--interval", type=int, default=None, help="seconds between runs (lockin 60, optimizer 600)")
    w.add_argument("--guards", choices=["observe", "enforce"], default=os.environ.get("TRADEM_GUARDS", "observe"),
                   help="safety guards (restart limit, second copy, repeated errors, bad trades, flip-flopping, "
                        "frozen quote): observe (default) only logs to logs/guards.jsonl and alerts; enforce "
                        "acts on them. Or TRADEM_GUARDS")
    w.add_argument("--auto", action="store_true", help="trade (with --live for real)")
    w.add_argument("--auto-cover", action="store_true", help="close shorts before midnight even without --auto")
    w.add_argument("--guard", type=float, default=20.0, help="minutes before midnight to close shorts (default 20)")
    w.add_argument("--min-edge", type=float, default=0.05, help="min gain in P(top K) before trading (default 0.05)")
    w.add_argument("--cooldown", type=float, default=None,
                   help="minutes between trades (optimizer, default 60); bellman: before switching back (default 20)")
    w.set_defaults(fn=cmd_watch)

    return p


def main(argv=None) -> None:
    engine.load_env()
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "WARNING"))
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(130)
    except (RuntimeError, ValueError) as exc:   # includes TradeMError: show the message, not a traceback
        print(f"\nError: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
