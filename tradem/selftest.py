"""End-to-end check of the bot against the real platform, with tiny amounts.

  python bot.py selftest                  read-only: login, wallets, prices, leaderboard, loans
  python bot.py selftest --live           + buy $10 of BTC and sell it back, measuring the fee
  python bot.py selftest --live --short   + open a $20 ETH short and close it again

Each step prints OK or FAIL with the raw answer, so the output can be pasted for debugging.
The live steps cost a few cents in fees (and about $0.40 of loan fee for the short).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .config import FEE, LOAN_FEE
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


def _tx_detail(resp: Any) -> dict:
    """Find the transaction attributes in a trade response, whatever its wrapping."""
    node = resp
    for key in ("transaction", "data"):
        if isinstance(node, dict) and key in node:
            node = node[key]
    if isinstance(node, list) and node:
        node = node[0]
    if isinstance(node, dict) and "attributes" in node:
        node = node["attributes"]
    return node if isinstance(node, dict) else {}


def run_selftest(client: Any, *, live: bool = False, short: bool = False, account_id: str | None = None,
                 out: Callable[[str], None] = print, log_path: str = "logs/trades.csv") -> Report:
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
            order = "newest first" if str(tl[0].get("createdAt")) > str(tl[-1].get("createdAt")) else "oldest first"
            rep.raw("history", {"oldest": snaps[0].get("createdAt"), "newest": snaps[-1].get("createdAt"),
                                "teams per snapshot": counts, "API order": order}, 600)
            covered = counts[-1] >= len(ranking)
            rep.step("history covers every team", covered,
                     f"newest snapshot has {counts[-1]} of {len(ranking)} teams" +
                     ("" if covered else ": the position estimator cannot see the missing teams"))
    except Exception as exc:
        rep.step("leaderboard history", False, str(exc))

    try:
        loans_raw = client.loans(account_id)
        loans = parse_loans(loans_raw)
        rep.step("loans list", True, f"{len(loans)} loans, {sum(l.active for l in loans)} open")
        allowed = client.allowed_loan_value(account_id, "ETH")
        rep.raw("allowed ETH loan", allowed, 300)
    except Exception as exc:
        rep.step("loans list", False, str(exc))

    if not live:
        out("\nRead-only checks done. Run with --live to test a $10 trade.")
        return rep

    # ---------------------------------------------------------------- live trade
    if os.path.exists("STOP"):
        rep.step("kill switch", False, "a STOP file exists: delete it to run live tests")
        return rep
    before = _balances(client, account_id)
    p = prices["BTC"]
    spend = 10.0
    try:
        resp = client.create_transaction(before["USD"]["id"], before["BTC"]["id"], spend, min_rate("BUY", p))
        append_trade_log(log_path, "LIVE", "BUY", "BTC", spend, spend, min_rate("BUY", p), "ok", "selftest")
        mid = _balances(client, account_id)
        got = mid["BTC"]["balance"] - before["BTC"]["balance"]
        paid = before["USD"]["balance"] - mid["USD"]["balance"]
        fee = 1 - got * p / paid if paid > 0 else float("nan")
        rep.step("buy $10 of BTC", got > 0, f"paid ${paid:.2f}, got {got:.8f} BTC, implied fee {fee:.3%} "
                                            f"(we assume {FEE:.2%})")
        rep.raw("trade response", resp)
        detail = _tx_detail(resp)
        if detail:
            rep.raw("trade fields", sorted(detail.keys()), 400)
    except Exception as exc:
        rep.step("buy $10 of BTC", False, str(exc))
        return rep

    try:
        p2 = client.rate("BTC")
        resp = client.create_transaction(before["BTC"]["id"], before["USD"]["id"], got, min_rate("SELL", p2))
        append_trade_log(log_path, "LIVE", "SELL", "BTC", got, got * p2, min_rate("SELL", p2), "ok", "selftest")
        after = _balances(client, account_id)
        back = after["USD"]["balance"] - mid["USD"]["balance"]
        fee2 = 1 - back / (got * p2) if got > 0 else float("nan")
        rep.step("sell it back", back > 0, f"got ${back:.2f} back, implied fee {fee2:.3%}; "
                                           f"round trip cost ${paid - back:.2f}")
    except Exception as exc:
        rep.step("sell it back", False, f"{exc}. We still hold {got:.8f} BTC from the test: sell it in the app.")
        return rep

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
        rep.step("open $20 ETH short", loan is not None,
                 f"loan {loan.id if loan else '?'} owes {loan.remaining if loan else 0:.8f} ETH; USD change "
                 f"${now_b['USD']['balance'] - usd_before:+.2f} (expected about +$19.55 = sale minus 2% fee)")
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
        rep.step("close the short", closed and still is None,
                 f"loan closed: {still is None}; leftover ETH {final['ETH']['balance'] - after['ETH']['balance']:+.8f}; "
                 f"total short test cost ${usd_before - final['USD']['balance']:.2f} "
                 f"(2% loan fee alone is ${LOAN_FEE * 20:.2f})")
    except Exception as exc:
        rep.step("close the short", False, f"{exc}. Repay the loan in the app if it is still open.")
    return rep
