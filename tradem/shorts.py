"""Short selling through the platform's loans.

How a short works here:
  open:  borrow coins (loan fee about 0.2%, paid in USD when the loan opens), then sell them for USD
  close: buy back the coins still owed, then repay the loan
Interest is 1% of the loan per night, charged at 00:00 UTC (01:00 Polish time), after the
platform's loan-payment job at 23:50 UTC (00:50 Polish time). So a short should be closed before
00:50 Polish time and, if still wanted, opened again after 01:00 ("rolling" costs the loan fee and
two trades, about 0.4%, not 1%). `watch` closes shorts automatically before then when it is allowed
to trade. (Functions below keep the name "midnight" for that nightly charge.)

The loan routes and fields come from the platform's web app code (loan objects look like
{id, amount, paidAmount, closedAt, currencyId}). They have not been tested with a real
account yet: try a tiny short first (python bot.py short --coin ETH --usd 20 --live, then
python bot.py cover --live) before trusting it with size.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from .config import FEE, LOAN_CHARGE_UTC, LOAN_FEE, MIN_TRADE_USD, STEP_DECIMALS, ceil_coin, floor_coin, ORDER_FEE
from .execution import conservative_price, send_with_rate_retry
from .executor import Order, append_trade_log, min_rate


@dataclass
class Loan:
    id: str
    coin: str
    amount: float      # coins borrowed (may grow with interest)
    paid: float        # coins repaid
    closed: bool
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def remaining(self) -> float:
        return max(0.0, self.amount - self.paid)

    @property
    def active(self) -> bool:
        return not self.closed and self.remaining > 0

    @property
    def disbursed(self) -> float | None:
        """Coins paid out when the loan opened (its "Loan disbursement" transaction), or None."""
        total, seen = 0.0, False
        for t in self.raw.get("transactions") or []:
            if isinstance(t, dict) and str(t.get("comment") or "").lower().startswith("loan disbursement"):
                try:
                    total += float(t.get("amountToDestWallet") or 0.0)
                    seen = True
                except (TypeError, ValueError):
                    pass
        return total if seen else None

    @property
    def added(self) -> float:
        """Coins the platform added to the debt since it opened (interest: 1% a night, measured)."""
        d = self.disbursed
        return max(0.0, self.amount - d) if d else 0.0


def parse_loans(payload: Any) -> list[Loan]:
    if isinstance(payload, dict):
        payload = payload.get("loans") or payload.get("data") or []
    loans = []
    for x in payload or []:
        if not isinstance(x, dict) or x.get("id") is None:
            continue
        try:
            amount = float(x.get("amount") or 0.0)
            paid = float(x.get("paidAmount") or 0.0)
        except (TypeError, ValueError):
            continue
        loans.append(Loan(str(x["id"]), str(x.get("currencyId") or "BTC").upper(), amount, paid,
                          bool(x.get("closedAt")), x))
    return loans


def active_loan(loans: list[Loan]) -> Loan | None:
    return next((loan for loan in loans if loan.active), None)


def next_loan_charge(now: datetime | None = None) -> datetime:
    """The next start of the platform's nightly loan jobs (23:50 UTC = 00:50 Polish time in winter).

    A short must be closed before it: the interest (1% of the loan) follows at 00:00 UTC.
    """
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    hour, minute = LOAN_CHARGE_UTC
    charge = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if charge <= now:
        charge += timedelta(days=1)
    return charge


def minutes_to_midnight(now: datetime | None = None) -> float:
    """Minutes until the next nightly loan charge (see next_loan_charge; the name is historical:
    the bot used to assume 00:00 Polish time)."""
    now = now or datetime.now(timezone.utc)
    return (next_loan_charge(now) - now).total_seconds() / 60.0


def plan_open(coin: str, usd_notional: float, price: float, *, fee: float = ORDER_FEE,
              slippage: float = 0.005) -> tuple[float, Order]:
    """Coins to borrow, and the sell order that turns them into USD."""
    coins = floor_coin(coin, usd_notional / price)
    return coins, Order("SELL", coin, coins, coins * price, min_rate("SELL", price, fee, slippage))


def plan_close(loan: Loan, coin_balance: float, price: float, *, fee: float = ORDER_FEE, slippage: float = 0.005,
               buffer: float = 0.002) -> Order | None:
    """The buy order needed before repaying, or None if the wallet already holds enough coins.

    buffer buys a little extra, so a small price move between the two steps cannot leave
    us a few satoshis short of the repayment.
    """
    need = loan.remaining - coin_balance
    if need <= 1e-12:
        return None
    # The platform rounds the coins we receive down to its step, so buy one step extra.
    step = 10.0 ** -STEP_DECIMALS[loan.coin]
    coins = ceil_coin(loan.coin, need) + step
    usd = math.ceil(coins * price * (1 + fee) * (1 + buffer) * 100) / 100
    usd = max(usd, MIN_TRADE_USD)
    return Order("BUY", loan.coin, usd, usd, min_rate("BUY", price, fee, slippage))


def allowed_coins(payload: Any) -> float | None:
    data = payload.get("data", payload) if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        return None
    try:
        return float(data.get("allowedLoanValue"))
    except (TypeError, ValueError):
        return None


@dataclass
class ShortDesk:
    client: Any
    account_id: str
    wallets: dict[str, dict]
    live: bool = False
    kill_switch: str = "STOP"
    log_path: str = "logs/trades.csv"
    guard: Any = None     # PriceGuard: do not sell into a low spike or buy into a high one
    coin_balance: Any = None   # callable(coin) -> live coin balance, to top up a buy-back
    exact_buyback: bool = False   # first try to buy exactly the coins owed (amountToDestinationWallet)


    def _extra(self) -> dict | None:
        """Platform and market price from the last price check, for the full trade log."""
        last = getattr(self.guard, "last", None) if self.guard is not None else None
        return {"guard": last} if last else None
    def _check_kill_switch(self) -> None:
        if os.path.exists(self.kill_switch):
            raise RuntimeError(f"kill switch is on: delete the file '{self.kill_switch}' to allow trading")

    def loans(self) -> list[Loan]:
        return parse_loans(self.client.loans(self.account_id))

    def open(self, coin: str, usd_notional: float, price: float, usd_balance: float, *, slippage: float = 0.005) -> None:
        """Borrow coins worth usd_notional and sell them."""
        self._check_kill_switch()
        coin = coin.upper()
        if coin not in ("BTC", "ETH"):
            raise ValueError("coin must be BTC or ETH")
        if active_loan(self.loans()):
            raise RuntimeError("a loan is already open (the platform allows one at a time): cover it first")
        coins, sell = plan_open(coin, usd_notional, price, slippage=slippage)
        if sell.usd_notional < MIN_TRADE_USD:
            raise ValueError(f"short is too small: minimum trade is ${MIN_TRADE_USD:.0f}")
        loan_fee = LOAN_FEE * coins * price
        if usd_balance < loan_fee:
            raise RuntimeError(f"need ${loan_fee:,.2f} USD for the loan fee, have ${usd_balance:,.2f}")
        allowed = allowed_coins(self.client.allowed_loan_value(self.account_id, coin))
        if allowed is not None and coins > allowed:
            raise RuntimeError(f"platform allows at most {allowed:.8f} {coin} on loan, asked for {coins:.8f}")
        print(f"  1. borrow {coins:.8f} {coin} (about ${coins * price:,.2f}; loan fee {LOAN_FEE:.1%} = ${loan_fee:,.2f} from USD)")
        print(f"  2. {sell.describe()}")
        if not self.live:
            print("  [dry run] nothing sent. Add --live to do it.")
            append_trade_log(self.log_path, "DRY", "LOAN", coin, coins, coins * price, 0.0, "skipped")
            return
        if self.guard is not None and not self.guard.wait(coin, "SELL"):
            raise RuntimeError(f"{coin} platform price is below the market; not opening the short now")
        try:
            res = self.client.create_loan(self.account_id, coins, coin)
        except Exception as exc:
            append_trade_log(self.log_path, "LIVE", "LOAN", coin, coins, coins * price, 0.0, "error", str(exc))
            raise
        append_trade_log(self.log_path, "LIVE", "LOAN", coin, coins, coins * price, 0.0, "ok", str(res))
        reference = self.guard.reference if self.guard is not None else None
        try:
            res, _ = send_with_rate_retry(self.client, self.wallets[coin]["id"], self.wallets["USD"]["id"], coins,
                                          "SELL", coin, reference=reference)
        except Exception as exc:
            append_trade_log(self.log_path, "LIVE", "SELL", coin, coins, sell.usd_notional, sell.min_rate, "error", str(exc), self._extra())
            # We still hold the borrowed coins: give them straight back, so no loan is left open.
            try:
                loan = active_loan(self.loans())
                if loan is not None:
                    self.client.pay_off_loan(self.account_id, loan.id)
                    append_trade_log(self.log_path, "LIVE", "REPAY", coin, loan.remaining, 0.0, 0.0, "ok", "undo after failed sell")
            except Exception as exc2:
                raise RuntimeError(f"loan taken, the sell failed ({exc}) and repaying failed too ({exc2}): "
                                   "repay the loan in the app now") from exc
            raise RuntimeError(f"short not opened: the sell was rejected ({exc}); the loan was repaid") from exc
        append_trade_log(self.log_path, "LIVE", "SELL", coin, coins, sell.usd_notional, sell.min_rate, "ok", str(res), self._extra())
        print("  [live] short is open.")

    def _buy_exact(self, loan: "Loan", have: float, reference) -> float:
        """Buy exactly the coins still missing for the repayment, naming the amount to receive. Any
        refusal falls back to the usual buy (which tops up from the live balance anyway). Returns
        the coins we hold afterwards."""
        need = ceil_coin(loan.coin, loan.remaining - have)
        if need <= 0:
            return have
        price = conservative_price(self.client, loan.coin, "BUY", reference)
        rate = min_rate("BUY", price, ORDER_FEE, 0.005)
        try:
            res = self.client.create_transaction_to_dest(self.wallets["USD"]["id"], self.wallets[loan.coin]["id"],
                                                         need, rate)
        except Exception as exc:
            # The order may have gone through even though the answer did not come back (a timeout):
            # read the balance before buying the usual way, or we would buy everything twice.
            append_trade_log(self.log_path, "LIVE", "BUY", loan.coin, need, need * price, rate, "error",
                             f"exact buy-back failed, checking the balance before buying the usual way: {exc}",
                             self._extra())
            try:
                now_have = float(self.coin_balance(loan.coin))
            except Exception as exc2:
                raise RuntimeError(f"exact buy-back failed ({exc}) and the {loan.coin} balance could not be read "
                                   f"({exc2}); not buying again blind. The next cycle starts from the real "
                                   f"balance.") from exc
            print(f"  exact buy-back failed ({exc}): {now_have:.4f} {loan.coin} held, buying the rest the usual way")
            return now_have
        append_trade_log(self.log_path, "LIVE", "BUY", loan.coin, need, need * price, rate, "ok",
                         f"exact buy-back: {res}", self._extra())
        return float(self.coin_balance(loan.coin))

    def close(self, prices: dict[str, float], coin_balances: dict[str, float], *, slippage: float = 0.005,
              force: bool = False) -> bool:
        """Buy back what is owed and repay. Returns False if there was no open loan.

        force: buy back even if the platform price stays spiked (used before midnight, when
        10% interest is worse than a 1% spike).
        """
        self._check_kill_switch()
        loan = active_loan(self.loans())
        if loan is None:
            print("  No open loan.")
            return False
        buy = plan_close(loan, coin_balances.get(loan.coin, 0.0), prices[loan.coin], slippage=slippage)
        print(f"  Open loan {loan.id}: owe {loan.remaining:.8f} {loan.coin}")
        if buy:
            print(f"  1. {buy.describe()}")
        print(f"  {'2' if buy else '1'}. repay the loan")
        if not self.live:
            print("  [dry run] nothing sent. Add --live to do it.")
            return True
        if buy and self.guard is not None and not self.guard.wait(loan.coin, "BUY"):
            if not force:
                raise RuntimeError(f"{loan.coin} platform price is spiked above the market; try cover again shortly")
            print("  Price still spiked, but buying back anyway: midnight interest would cost more.")
        if buy:
            # Size with the higher of quote and market (a stale low quote would buy too little),
            # then check the balance and buy the rest, so the repayment never comes up short.
            reference = self.guard.reference if self.guard is not None else None
            have = coin_balances.get(loan.coin, 0.0)
            if self.exact_buyback and self.coin_balance is not None:
                have = self._buy_exact(loan, have, reference)
            paid = 0.0          # the price we actually paid on the last buy (learned from the balance)
            for attempt in range(4):
                price = max(conservative_price(self.client, loan.coin, "BUY", reference), paid * 1.002)
                step = plan_close(loan, have, price, slippage=slippage)
                if step is None:
                    break
                before = have
                try:
                    res, _ = send_with_rate_retry(self.client, self.wallets["USD"]["id"], self.wallets[loan.coin]["id"],
                                                  step.amount_from_source, "BUY", loan.coin, reference=reference)
                except Exception as exc:
                    append_trade_log(self.log_path, "LIVE", "BUY", loan.coin, step.amount_from_source,
                                     step.usd_notional, step.min_rate, "error", str(exc))
                    raise
                append_trade_log(self.log_path, "LIVE", "BUY", loan.coin, step.amount_from_source, step.usd_notional,
                                 step.min_rate, "ok", str(res))
                if self.coin_balance is None:
                    break
                have = float(self.coin_balance(loan.coin))
                if have > before:
                    paid = step.amount_from_source / (have - before)
                if have >= loan.remaining - 1e-9:
                    break
                print(f"  bought too little ({have:.4f} of {loan.remaining:.4f} {loan.coin}): buying the rest")
        try:
            res = self.client.pay_off_loan(self.account_id, loan.id)
        except Exception as exc:
            append_trade_log(self.log_path, "LIVE", "REPAY", loan.coin, loan.remaining, 0.0, 0.0, "error", str(exc))
            raise RuntimeError(f"bought the coins but the repayment failed ({exc}). Repay by hand in the app "
                               "before midnight.") from exc
        append_trade_log(self.log_path, "LIVE", "REPAY", loan.coin, loan.remaining, 0.0, 0.0, "ok", str(res))
        print("  [live] short is closed.")
        return True
