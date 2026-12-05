"""End-to-end check of the bot against the real platform, with tiny amounts.

  python bot.py selftest                  read-only: login, wallets, prices, leaderboard, loans
  python bot.py selftest --live           + two $1,000 BTC round trips, measuring the real cost per trade
  python bot.py selftest --live --short   + open a $20 ETH short and close it again

Each step prints OK or FAIL with the raw answer, so the output can be pasted for debugging.
The trade test costs a few dollars of virtual money in fees (about $0.45 for the short).
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .config import FEE, floor_coin
from .execution import fill_cost, tx_detail as _tx_detail
from .executor import append_trade_log, min_rate
from .shorts import ShortDesk, active_loan, parse_loans


@dataclass
class Report:
    out: Callable[[str], None] = print
    results: list[tuple[str, bool, str]] = field(default_factory=list)

    def step(self, name: str, ok: bool, detail: str = "") -> bool:
        self.results.append((name, ok, detail))
        self.out(f"[{'OK' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""))
        return ok

    def raw(self, label: str, payload: Any, limit: int = 700) -> None:
        self.out(f"       {label}: {json.dumps(payload, default=str)[:limit]}")

    @property
    def all_ok(self) -> bool:
        return all(ok for _, ok, _ in self.results)


def _balances(client, account_id) -> dict[str, dict]:
    from .engine import account_wallets
    return account_wallets(client, account_id)[0]


def _shape(x: Any, depth: int = 0) -> Any:
    """Field names and types only, so a failing answer can be shared without personal values."""
    if depth > 5:
        return "..."
    if isinstance(x, dict):
        return {k: _shape(v, depth + 1) for k, v in list(x.items())[:25]}
    if isinstance(x, list):
        return [_shape(x[0], depth + 1), f"({len(x)} items)"] if x else []
    return type(x).__name__


def _coinbase_spot(coin: str) -> float:
    try:
        from .market import Coinbase
        return Coinbase(timeout=5).spot(coin)
    except Exception:
        return float("nan")


def run_selftest(client: Any, *, live: bool = False, short: bool = False, account_id: str | None = None,
                 out: Callable[[str], None] = print, log_path: str = "logs/trades.csv",
                 history_path: str = "logs/ranking_history.jsonl", trade_usd: float = 1000.0,
                 rounds: int = 2) -> Report:
    rep = Report(out)
    out(f"Self-test {'(LIVE: tiny real trades)' if live else '(read-only)'} at {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC\n")

    try:
        client.login()
        rep.step("login", True)
    except Exception as exc:
        rep.step("login", False, f"{exc}. Check TRADEM_EMAIL / TRADEM_PASSWORD; try TRADEM_AUTH_MODE=bearer")
        return rep

    from .engine import account_wallets
    try:
        wallets, account_id = account_wallets(client, account_id)
        rep.step("wallets", True, ", ".join(f"{c} {w['balance']:,.8g}" for c, w in wallets.items()) + f" (account {account_id})")
    except Exception as exc:
        rep.step("wallets", False, str(exc))
        try:
            rep.raw("shape of /ui/api/user", _shape(client.user()), 2500)
        except Exception as exc2:
            rep.raw("/ui/api/user failed", str(exc2))
        return rep

    prices = {}
    for coin in ("BTC", "ETH"):
        try:
            prices[coin] = client.rate(coin)
            rep.step(f"price {coin}", prices[coin] > 0, f"${prices[coin]:,.2f}")
        except Exception as exc:
            rep.step(f"price {coin}", False, str(exc))
    if len(prices) < 2:
        return rep

    ranking: list = []
    try:
        ranking = client.ranking()
        rep.step("leaderboard", True, f"{len(ranking)} teams")
        if ranking:
            rep.raw("first entry", ranking[0], 300)
            ids = {str(e.get("id")) for e in ranking}
            rep.step("our team on the leaderboard", str(account_id) in ids,
                     "found by account id" if str(account_id) in ids else
                     "not found by account id: set TRADEM_TEAM_NAME in .env")
    except Exception as exc:
        rep.step("leaderboard", False, str(exc))

    try:
        now = datetime.now(timezone.utc)
        tl = client.ranking_timeline(now - timedelta(hours=2), now)
        rep.step("leaderboard history", bool(tl), f"{len(tl)} snapshots in the last 2 hours")
        if tl:
            snaps = sorted(tl, key=lambda x: str(x.get("createdAt") or ""))
            counts = [len(x.get("snapshot") or []) for x in snaps]
            covered = counts[-1] >= len(ranking)
            rep.step("history coverage", True, f"the platform's history has {counts[-1]} of {len(ranking)} teams" +
                     ("" if covered else "; the bot records the full leaderboard itself while watch or record runs"))
    except Exception as exc:
        rep.step("leaderboard history", False, str(exc))

    try:
        from .history import RankingRecorder
        saved = RankingRecorder(client, history_path).poll()
        rep.step("leaderboard recorder", True, f"saved {len(saved['snapshot'])} teams at {saved['createdAt']}"
                 if saved else "already up to date")
    except Exception as exc:
        rep.step("leaderboard recorder", False, str(exc))

    try:
        loans_raw = client.loans(account_id)
        loans = parse_loans(loans_raw)
        rep.step("loans list", True, f"{len(loans)} loans, {sum(l.active for l in loans)} open")
        allowed = client.allowed_loan_value(account_id, "ETH")
        rep.raw("allowed ETH loan", allowed, 300)
    except Exception as exc:
        rep.step("loans list", False, str(exc))

    if not live:
        out("\nRead-only checks done. Run with --live to measure the real trading cost.")
        return rep

    # ---------------------------------------------------------------- live trade
    if os.path.exists("STOP"):
        rep.step("kill switch", False, "a STOP file exists: delete it to run live tests")
        return rep
    start_bal = _balances(client, account_id)
    usd_id, btc_id = start_bal["USD"]["id"], start_bal["BTC"]["id"]
    costs: list[float] = []        # vs the platform's own price just before
    market_costs: list[float] = []  # vs Coinbase just before (the real market)
    spent = received = 0.0
    held = 0.0

    def measure(side: str, fill: float, platform: float, market: float, label: str, ok: bool, extra: str) -> None:
        c = fill_cost(side, fill, platform)
        costs.append(c)
        m = fill_cost(side, fill, market) if market == market else float("nan")
        if m == m:
            market_costs.append(m)
        flag = "  <- SPIKE" if m == m and m > 0.005 else ""
        rep.step(label, ok, f"platform ${platform:,.2f}, Coinbase ${market:,.2f}, filled ${fill:,.2f}: "
                            f"cost {m:+.3%} vs market ({c:+.3%} vs platform), {extra}{flag}")

    try:
        for i in range(rounds):
            pb, cbp = client.rate("BTC"), _coinbase_spot("BTC")
            resp = client.create_transaction(usd_id, btc_id, trade_usd, min_rate("BUY", pb))
            tx = _tx_detail(resp)
            got = float(tx.get("amountToDestWallet") or 0.0)
            rate = float(tx.get("exchangeRate") or 0.0)
            fill = 1.0 / rate if rate > 0 else (trade_usd / got if got else float("nan"))
            held += got
            spent += trade_usd
            append_trade_log(log_path, "TEST", "BUY", "BTC", trade_usd, trade_usd, min_rate("BUY", pb), "ok", "selftest")
            measure("BUY", fill, pb, cbp, f"buy ${trade_usd:,.0f} of BTC ({i + 1}/{rounds})", got > 0, f"got {got} BTC")
            if i == 0:
                rep.raw("trade response", resp, 400)
            pb2, cbp2 = client.rate("BTC"), _coinbase_spot("BTC")
            amount = floor_coin("BTC", got)
            resp = client.create_transaction(btc_id, usd_id, amount, min_rate("SELL", pb2))
            tx = _tx_detail(resp)
            back = float(tx.get("amountToDestWallet") or 0.0)
            rate = float(tx.get("exchangeRate") or 0.0)
            fill = rate if rate > 0 else (back / amount if amount else float("nan"))
            held -= amount
            received += back
            append_trade_log(log_path, "TEST", "SELL", "BTC", amount, back, min_rate("SELL", pb2), "ok", "selftest")
            measure("SELL", fill, pb2, cbp2, f"sell it back ({i + 1}/{rounds})", back > 0, f"got ${back:,.2f}")
    except Exception as exc:
        rep.step("live trade test", False, f"{exc}. Check the app: we may still hold {held:.5f} BTC from the test.")
        return rep
    after = _balances(client, account_id)
    total = start_bal["USD"]["balance"] - after["USD"]["balance"]
    unexplained = (start_bal["USD"]["balance"] - spent + received) - after["USD"]["balance"]
    if market_costs:
        normal = sorted(market_costs)[len(market_costs) // 2]
        spikes = sum(c > 0.005 for c in market_costs)
        rep.step("measured trading cost", True,
                 f"typical {normal:.3%} per trade vs the real market (median of {len(market_costs)}); "
                 f"{spikes} spike fill(s) worse than 0.5%; test cost ${total:,.2f}")
        suggestion = math.ceil((max(normal, 0.0) + 0.0005) * 2000) / 2000
        out(f"       -> The bot assumes {FEE:.2%}. With the price guard on (it avoids most spikes), a fair "
            f"setting is TRADEM_FEE={suggestion:.4f} in .env (typical cost plus a margin).")
    else:
        avg = sum(costs) / len(costs)
        rep.step("measured trading cost", True, f"{avg:.3%} per trade vs the platform price (Coinbase unavailable); "
                                                f"test cost ${total:,.2f}")
    rep.step("no hidden fees", abs(unexplained) < 0.02,
             "USD balance matches the trades" if abs(unexplained) < 0.02 else
             f"USD is ${unexplained:,.2f} lower than the trades explain: a separate fee may be charged")

    if not short:
        out("\nLive trade test done. Run with --live --short to test a $20 short.")
        return rep

    # ---------------------------------------------------------------- live short
    desk = ShortDesk(client, account_id, after, live=True, log_path=log_path)
    pe = client.rate("ETH")
    usd_before = after["USD"]["balance"]
    try:
        desk.open("ETH", 20.0, pe, usd_before)
        loans = parse_loans(client.loans(account_id))
        loan = active_loan(loans)
        now_b = _balances(client, account_id)
        usd_change = now_b["USD"]["balance"] - usd_before
        typical = sorted(market_costs)[len(market_costs) // 2] if market_costs else 0.001
        sold = loan.amount if loan else 0.0
        loan_fee_paid = sold * pe * (1 - typical) - usd_change
        rep.step("open $20 ETH short", loan is not None,
                 f"loan {loan.id if loan else '?'} owes {loan.remaining if loan else 0:.8f} ETH; USD {usd_change:+.2f}; "
                 f"loan fee charged about ${loan_fee_paid:.2f} (2% would be ${0.02 * sold * pe:.2f})")
        if loan and abs(loan_fee_paid) < 0.25 * 0.02 * sold * pe:
            out("       -> No loan fee seen. If the organizers confirm, TRADEM_LOAN_FEE=0 in .env makes the "
                "optimizer price shorts correctly.")
        if loan:
            rep.raw("loan object", loan.raw, 500)
    except Exception as exc:
        rep.step("open $20 ETH short", False, str(exc))
        return rep

    try:
        closed = desk.close({"BTC": client.rate("BTC"), "ETH": client.rate("ETH")},
                            {"BTC": now_b["BTC"]["balance"], "ETH": now_b["ETH"]["balance"]})
        still = active_loan(parse_loans(client.loans(account_id)))
        final = _balances(client, account_id)
        leftover = final["ETH"]["balance"] - after["ETH"]["balance"]
        cost = usd_before - final["USD"]["balance"] - leftover * client.rate("ETH")
        rep.step("close the short", closed and still is None,
                 f"loan closed: {still is None}; leftover {leftover:+.4f} ETH (we buy one step extra); "
                 f"real cost of the short test ${cost:.2f}")
    except Exception as exc:
        rep.step("close the short", False, f"{exc}. Repay the loan in the app if it is still open.")
    return rep
