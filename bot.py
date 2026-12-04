#!/usr/bin/env python3
"""Monte Carlo Casino: command line tool for the trade'm 2026 competition.

  python bot.py demo                     try everything on a fake leaderboard (no login)
  python bot.py discover                 sign in and dump raw API answers (run this first)
  python bot.py status                   holdings, value, weights, rank
  python bot.py field                    estimated BTC/ETH exposure of every team
  python bot.py advise                   best position for finishing in the top K
  python bot.py rebalance --eth 1        move to target weights (dry run unless --live)
  python bot.py watch                    advise every 10 minutes (and trade with --auto --live)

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

from tradem import engine
from tradem.config import ROUNDS
from tradem.executor import Executor, plan_rebalance
from tradem.market import DEFAULT_STATS, Coinbase, fetch_stats

LOG_DIR = "logs"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stats(cb: Coinbase):
    try:
        return fetch_stats(cb)
    except Exception as exc:  # network trouble should not stop advice
        print(f"(could not fetch market stats, using defaults: {exc})")
        return DEFAULT_STATS


def _pct(x: float) -> str:
    return f"{x:7.1%}" if x == x else "    n/a"


# --------------------------------------------------------------------- commands
def cmd_discover(args) -> None:
    client = engine.make_client()
    client.login()
    print("Signed in.\n")
    now = _now()
    calls = {
        "user": client.user,
        "wallets": client.wallets,
        "ranking_top5": lambda: client.ranking()[:5],
        "rate_btc_raw": lambda: client.request("GET", "/ui/api/rates", params={"currencyId": "BTC", "type": "current"}),
        "timeline_last_2": lambda: client.ranking_timeline(now - timedelta(hours=1), now)[-2:],
    }
    out = {}
    for name, fn in calls.items():
        try:
            out[name] = fn()
        except Exception as exc:
            out[name] = f"ERROR: {exc}"
        print(f"== {name}\n{json.dumps(out[name], indent=2, default=str)[:1500]}\n")
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, "discover.json")
    with open(path, "w") as fh:
        json.dump(out, fh, indent=2, default=str)
    print(f"Full answers saved to {path}. Do not share it publicly: it contains your wallet ids.")
    try:
        acc = engine.load_account(client)
        print(f"\nParsed OK: account {acc.account_id}, value ${acc.value:,.2f}")
    except Exception as exc:
        print(f"\nCould not parse the account yet: {exc}")


def cmd_status(args) -> None:
    client = engine.make_client()
    acc = engine.load_account(client)
    wb, we = acc.weights
    print(f"Account {acc.account_id}")
    print(f"  USD {acc.holdings.usd:>16,.2f}")
    print(f"  BTC {acc.holdings.btc:>16.8f}  @ ${acc.prices['BTC']:,.2f}  ({wb:.1%})")
    print(f"  ETH {acc.holdings.eth:>16.8f}  @ ${acc.prices['ETH']:,.2f}  ({we:.1%})")
    print(f"  Value ${acc.value:,.2f}  ({acc.value / 1e6 - 1:+.2%} vs start)")
    ranking = client.ranking()
    me = engine.find_me(ranking, acc.account_id)
    k = ROUNDS[args.round]["target_rank"]
    for i, entry in enumerate(ranking):
        if str(entry.get("id")) == me:
            print(f"  Rank {i + 1} of {len(ranking)}")
    if len(ranking) >= k:
        cut = ranking[k - 1]
        print(f"  Cutoff (#{k}): {cut.get('name')} at ${float(cut.get('latestBaseCurrencyBalance') or cut.get('balance') or 0):,.2f}")
    if me is None:
        print("  (could not find our team on the leaderboard: set TRADEM_TEAM_ID or TRADEM_TEAM_NAME)")


def _print_field(field, me_id) -> None:
    print(f"{'#':>3}  {'team':<28} {'value':>14} {'BTC':>7} {'ETH':>7} {'total':>7} {'last 1h':>7} {'fit R2':>7} {'obs':>4}")
    for i, e in enumerate(field.exposures, 1):
        mark = "*" if e.team_id == me_id else " "
        moved = "  <- just traded?" if e.moved else ""
        print(f"{i:>3}{mark} {e.name[:28]:<28} {e.value:>14,.0f} {_pct(e.w_btc)} {_pct(e.w_eth)} {_pct(e.total)} "
              f"{_pct(e.recent_total)} {(f'{e.r2:7.2f}' if e.r2 == e.r2 else '    n/a')} {e.n_obs:>4}{moved}")


def _save_field(field) -> str:
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, f"field_{_now():%Y%m%d_%H%M}.csv")
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["team_id", "name", "value", "w_btc", "w_eth", "total", "recent_total", "r2", "idio_vol_h", "n_obs"])
        for e in field.exposures:
            w.writerow([e.team_id, e.name, e.value, e.w_btc, e.w_eth, e.total, e.recent_total, e.r2, e.idio_vol_h, e.n_obs])
    return path


def cmd_field(args) -> None:
    client = engine.make_client()
    cb = Coinbase()
    field = engine.build_field(client, cb, hours=args.hours)
    if not field.exposures:
        print("Not enough leaderboard history yet (need at least two snapshots).")
        return
    me = None
    try:
        me = engine.find_me(client.ranking(), engine.load_account(client).account_id)
    except Exception:
        pass
    _print_field(field, me)
    print(f"\nSaved to {_save_field(field)}. '*' = us. Weights from the last {args.hours:g} hours of 10-minute snapshots.")


def _advise_once(client, cb, stats, args):
    acc = engine.load_account(client)
    field = engine.build_field(client, cb, hours=args.hours)
    me = engine.find_me(client.ranking(), acc.account_id)
    k = args.target_rank or ROUNDS[args.round]["target_rank"]
    horizon = args.hours_left if args.hours_left is not None else engine.hours_left(args.round)
    outcomes, current, comps = engine.advise(
        acc, field, me, stats, target_rank=k, horizon_h=horizon, allow_short=args.allow_short,
        view_btc=args.view_btc, view_eth=args.view_eth, n_sims=args.sims, loan_nights=args.loan_nights)
    return acc, outcomes, current, comps, k, horizon


def _print_advice(acc, outcomes, current, comps, k, horizon, stats) -> None:
    print(f"Value ${acc.value:,.2f}  now: BTC {current.w_btc:.0%} / ETH {current.w_eth:.0%}  "
          f"| {len(comps)} competitors | {horizon:.1f} h left | target: top {k}")
    print(f"Market: {stats.describe()}\n")
    print(f"{'position':<34} {'P(top ' + str(k) + ')':>10} {'P(1st)':>7} {'E[rank]':>8} {'E[value]':>13} {'bad case':>13} {'cost':>9}")
    for o in outcomes:
        print(f"{o.allocation.name[:34]:<34} {o.p_target:>10.1%} {o.p_first:>7.1%} {o.expected_rank:>8.1f} "
              f"{o.expected_value:>13,.0f} {o.p10_value:>13,.0f} {o.cost:>9,.0f}")
    best = outcomes[0]
    hold = next(o for o in outcomes if o.allocation.name == "Hold (current)")
    if best is hold:
        print(f"\nBest: keep the current position (BTC {hold.allocation.w_btc:.0%}, ETH {hold.allocation.w_eth:.0%}). "
              f"Nothing on the menu does better.")
    else:
        print(f"\nBest: {best.allocation.name} (BTC {best.allocation.w_btc:.0%}, ETH {best.allocation.w_eth:.0%}), "
              f"{best.p_target - hold.p_target:+.1%} chance of top {k} vs holding.")


def cmd_advise(args) -> None:
    client = engine.make_client()
    cb = Coinbase()
    stats = _stats(cb)
    acc, outcomes, current, comps, k, horizon = _advise_once(client, cb, stats, args)
    _print_advice(acc, outcomes, current, comps, k, horizon, stats)


def cmd_demo(args) -> None:
    from tradem.demo import DemoPlatform
    from tradem.executor import Holdings

    cb = Coinbase()
    print(f"Fake leaderboard: {args.teams} teams on the last {args.hours:g} hours of real Coinbase prices.\n")
    demo = DemoPlatform(cb, hours=args.hours, n_teams=args.teams)
    field = engine.build_field(demo, cb, hours=args.hours)
    print(f"{'team':<34} {'value':>12} {'est BTC':>8} {'est ETH':>8} {'last 1h':>8} {'true BTC':>9} {'true ETH':>9}")
    for e in field.exposures:
        tb, te = demo.truth[e.team_id]
        mark = "*" if e.team_id == demo.me else " "
        moved = "  <- just traded?" if e.moved else ""
        print(f"{mark}{e.name[:33]:<33} {e.value:>12,.0f} {_pct(e.w_btc)}  {_pct(e.w_eth)}  {_pct(e.recent_total)}  "
              f"{tb:>8.0%}  {te:>8.0%}{moved}")
    stats = _stats(cb)
    acc = engine.Account("demo", {}, Holdings(float(demo.values[demo.me][-1]), 0.0, 0.0), demo.prices_now())
    k = args.target_rank or ROUNDS[args.round]["target_rank"]
    horizon = args.hours_left if args.hours_left is not None else 24.0
    outcomes, current, comps = engine.advise(
        acc, field, demo.me, stats, target_rank=k, horizon_h=horizon, allow_short=args.allow_short,
        view_btc=args.view_btc, view_eth=args.view_eth, n_sims=args.sims, loan_nights=args.loan_nights)
    print(f"\n'*' = us (in cash). Advice with {horizon:g} hours left:\n")
    _print_advice(acc, outcomes, current, comps, k, horizon, stats)


def _executor(client, acc, args) -> Executor:
    def usd_balance() -> float:
        return engine.load_account(client).holdings.usd
    return Executor(client, acc.wallets, live=args.live, max_trades_per_day=args.max_trades,
                    log_path=os.path.join(LOG_DIR, "trades.csv"), usd_balance=usd_balance)


def cmd_rebalance(args) -> None:
    client = engine.make_client()
    acc = engine.load_account(client)
    orders = plan_rebalance(acc.holdings, acc.prices, args.btc, args.eth, band=args.band, slippage=args.slippage)
    if not orders:
        print("Already at target (within the band). Nothing to do.")
        return
    print("Plan:")
    for o in orders:
        print("  " + o.describe())
    if args.live and not args.yes:
        if input("Type YES to send these trades: ").strip() != "YES":
            print("Cancelled.")
            return
    _executor(client, acc, args).execute(orders)


def cmd_watch(args) -> None:
    client = engine.make_client()
    cb = Coinbase()
    stats, stats_time = _stats(cb), time.time()
    last_trade = 0.0
    os.makedirs(LOG_DIR, exist_ok=True)
    advice_log = os.path.join(LOG_DIR, "advice.csv")
    print(f"Watching every {args.interval}s. Auto-trading: {'ON (LIVE)' if args.auto and args.live else 'off'}. Ctrl+C to stop.\n")
    while True:
        try:
            if time.time() - stats_time > 3600:
                stats, stats_time = _stats(cb), time.time()
            acc, outcomes, current, comps, k, horizon = _advise_once(client, cb, stats, args)
            print(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}")
            _print_advice(acc, outcomes, current, comps, k, horizon, stats)
            best = outcomes[0]
            hold = next(o for o in outcomes if o.allocation.name == "Hold (current)")
            new = not os.path.exists(advice_log)
            with open(advice_log, "a", newline="") as fh:
                w = csv.writer(fh)
                if new:
                    w.writerow(["time", "value", "w_btc", "w_eth", "hours_left", "best", "best_w_btc", "best_w_eth", "p_best", "p_hold"])
                w.writerow([_now().isoformat(), f"{acc.value:.2f}", current.w_btc, current.w_eth, f"{horizon:.2f}",
                            best.allocation.name, best.allocation.w_btc, best.allocation.w_eth, f"{best.p_target:.4f}", f"{hold.p_target:.4f}"])
            gain = best.p_target - hold.p_target
            if args.auto and gain >= args.min_edge:
                if not best.allocation.is_long_only:
                    print(f"!! Best position needs a short ({best.allocation.name}). Do it by hand if you agree.")
                elif time.time() - last_trade < args.cooldown * 60:
                    print("(cooldown: not trading yet)")
                else:
                    orders = plan_rebalance(acc.holdings, acc.prices, best.allocation.w_btc, best.allocation.w_eth,
                                            band=args.band, slippage=args.slippage)
                    if orders:
                        print(f"Rebalancing to {best.allocation.name} ({gain:+.1%} chance of top {k}):")
                        _executor(client, acc, args).execute(orders)
                        last_trade = time.time()
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            print(f"!! {type(exc).__name__}: {exc}")
        time.sleep(args.interval)


# ------------------------------------------------------------------------ main
def main(argv=None) -> None:
    engine.load_env()
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "WARNING"))
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--round", choices=sorted(ROUNDS), default=os.environ.get("TRADEM_ROUND", "elimination"))
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("discover", help="sign in and dump raw API answers").set_defaults(fn=cmd_discover)
    sub.add_parser("status", help="holdings, value and rank").set_defaults(fn=cmd_status)

    f = sub.add_parser("field", help="estimated exposure of every team")
    f.add_argument("--hours", type=float, default=6.0, help="leaderboard history to use (default 6)")
    f.set_defaults(fn=cmd_field)

    def advice_args(sp):
        sp.add_argument("--hours", type=float, default=6.0, help="leaderboard history for exposures (default 6)")
        sp.add_argument("--target-rank", type=int, help="finish in the top K (default: 20 elimination, 3 final)")
        sp.add_argument("--hours-left", type=float, help="override time to the end of the round")
        sp.add_argument("--allow-short", action="store_true", help="include short positions (need a loan)")
        sp.add_argument("--loan-nights", type=int, default=None,
                        help="nights a short would pay 10%% interest (default: midnights before the end)")
        sp.add_argument("--view-btc", type=float, default=0.0, help="your expected BTC move to the end, e.g. 0.02")
        sp.add_argument("--view-eth", type=float, default=0.0, help="your expected ETH move to the end")
        sp.add_argument("--sims", type=int, default=20000)

    a = sub.add_parser("advise", help="best position for the top K")
    advice_args(a)
    a.set_defaults(fn=cmd_advise)

    d = sub.add_parser("demo", help="try field + advise on a fake leaderboard (no login)")
    advice_args(d)
    d.add_argument("--teams", type=int, default=30, help="number of fake teams (default 30)")
    d.set_defaults(fn=cmd_demo)

    def trade_args(sp):
        sp.add_argument("--live", action="store_true", help="really send trades (default: dry run)")
        sp.add_argument("--band", type=float, default=0.02, help="skip changes smaller than this weight (default 0.02)")
        sp.add_argument("--slippage", type=float, default=0.005, help="max price move accepted (default 0.5%%)")
        sp.add_argument("--max-trades", type=int, default=12, help="daily live trade budget")

    r = sub.add_parser("rebalance", help="move to target weights")
    r.add_argument("--btc", type=float, default=0.0, help="target BTC weight, 0 to 1")
    r.add_argument("--eth", type=float, default=0.0, help="target ETH weight, 0 to 1")
    r.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    trade_args(r)
    r.set_defaults(fn=cmd_rebalance)

    w = sub.add_parser("watch", help="advise in a loop, optionally trade")
    advice_args(w)
    trade_args(w)
    w.add_argument("--interval", type=int, default=600, help="seconds between runs (default 600)")
    w.add_argument("--auto", action="store_true", help="trade when the best position is clearly better")
    w.add_argument("--min-edge", type=float, default=0.05, help="min gain in P(top K) before auto-trading (default 0.05)")
    w.add_argument("--cooldown", type=float, default=60, help="minutes between auto trades (default 60)")
    w.set_defaults(fn=cmd_watch)

    args = p.parse_args(argv)
    try:
        args.fn(args)
    except KeyboardInterrupt:
        print("\nStopped.")
        sys.exit(130)


if __name__ == "__main__":
    main()
