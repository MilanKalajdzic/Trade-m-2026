from datetime import datetime

import pytest

from tradem.config import CET
from tradem.executor import Holdings, plan_rebalance
from tradem.shorts import (Loan, ShortDesk, active_loan, minutes_to_midnight, parse_loans, plan_close,
                           plan_open)

WALLETS = {"USD": {"id": "W_USD"}, "BTC": {"id": "W_BTC"}, "ETH": {"id": "W_ETH"}}
RAW_LOANS = [
    {"id": "old", "amount": "1.0", "paidAmount": "1.0", "closedAt": "2026-12-08T10:00:00Z", "currencyId": "btc"},
    {"id": "L1", "amount": "100.0", "paidAmount": "20.0", "closedAt": None, "currencyId": "eth"},
]


def test_parse_loans_and_find_the_active_one():
    loans = parse_loans({"data": RAW_LOANS})
    assert [loan.active for loan in loans] == [False, True]
    loan = active_loan(loans)
    assert (loan.id, loan.coin, loan.remaining) == ("L1", "ETH", 80.0)


def test_loan_and_cover_amounts_respect_steps():
    coins, _ = plan_open("BTC", 1_000.0, 44_628.38)
    assert coins == 0.02240                         # 0.0224075... rounded down to 0.00001 BTC
    loan = Loan("L", "BTC", 0.02240, 0.0, False)
    buy = plan_close(loan, coin_balance=0.0, price=44_628.38, fee=0.0, buffer=0.0)
    got = int(buy.amount_from_source / 44_628.38 * 1e5) / 1e5   # what the platform would credit
    assert got >= 0.02240


def test_minutes_to_midnight_counts_to_the_nightly_loan_charge_in_utc():
    # The platform's loan jobs run at 23:50 UTC (payments) and 00:00 UTC (interest): 00:50 Polish time.
    assert minutes_to_midnight(datetime(2026, 12, 9, 23, 40, tzinfo=CET)) == pytest.approx(70)
    assert minutes_to_midnight(datetime(2026, 12, 9, 0, 0, tzinfo=CET)) == pytest.approx(50)
    assert minutes_to_midnight(datetime(2026, 12, 9, 0, 50, tzinfo=CET)) == pytest.approx(24 * 60)


def test_plan_open_and_close():
    coins, sell = plan_open("ETH", 100_000, 2_000.0)
    assert coins == 50.0 and sell.side == "SELL" and sell.amount_from_source == 50.0
    loan = Loan("L", "ETH", 50.0, 0.0, False)
    buy = plan_close(loan, coin_balance=0.0, price=2_000.0)
    # One extra 0.0001 ETH step, because the platform rounds received coins down.
    assert buy.side == "BUY" and buy.amount_from_source == pytest.approx(50.0001 * 2000 * 1.0025 * 1.002, abs=0.01)
    assert plan_close(loan, coin_balance=50.0, price=2_000.0) is None


def test_short_shows_up_as_negative_exposure():
    # Sold 50 borrowed ETH at 2000: USD went up by 100k, and we owe 50 ETH.
    h = Holdings(1_100_000, 0.0, 0.0, debt_eth=50.0)
    prices = {"BTC": 50_000.0, "ETH": 2_000.0}
    assert h.value(prices) == pytest.approx(1_000_000)
    assert h.weights(prices) == pytest.approx((0.0, -0.1))
    with pytest.raises(ValueError, match="cover"):
        plan_rebalance(h, prices, 0.5, 0.0)


class FakeLoanClient:
    def __init__(self, loans=None, allowed=1000.0):
        self._loans = loans or []
        self.allowed = allowed
        self.calls = []

    def rate(self, coin):
        return {"BTC": 50_000.0, "ETH": 2_000.0}[coin.upper()]

    def loans(self, account_id):
        return {"data": self._loans}

    def allowed_loan_value(self, account_id, coin):
        return {"data": {"allowedLoanValue": str(self.allowed), "takenLoanValue": "0"}}

    def create_loan(self, account_id, amount, coin):
        self.calls.append(("loan", amount, coin))
        return {"ok": True}

    def create_transaction(self, src, dst, amount, rate):
        self.calls.append(("tx", src, dst, amount))
        return {"transaction": {"state": "done"}}

    def pay_off_loan(self, account_id, loan_id):
        self.calls.append(("repay", loan_id))
        return {"ok": True}


def test_open_short_live_borrows_then_sells(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = FakeLoanClient()
    ShortDesk(client, "ACC", WALLETS, live=True).open("ETH", 100_000, 2_000.0, usd_balance=1_000_000)
    assert client.calls[0] == ("loan", 50.0, "ETH")
    assert client.calls[1] == ("tx", "W_ETH", "W_USD", 50.0)


def test_open_short_dry_run_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = FakeLoanClient()
    ShortDesk(client, "ACC", WALLETS, live=False).open("ETH", 100_000, 2_000.0, usd_balance=1_000_000)
    assert client.calls == []


@pytest.mark.parametrize("kwargs,match", [
    (dict(loans=RAW_LOANS), "already open"),
    (dict(allowed=10.0), "allows at most"),
])
def test_open_short_refuses(tmp_path, monkeypatch, kwargs, match):
    monkeypatch.chdir(tmp_path)
    client = FakeLoanClient(**kwargs)
    with pytest.raises(RuntimeError, match=match):
        ShortDesk(client, "ACC", WALLETS, live=True).open("ETH", 100_000, 2_000.0, usd_balance=1_000_000)
    assert not any(c[0] == "loan" for c in client.calls)


def test_open_short_needs_usd_for_the_loan_fee(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="for the loan fee"):
        ShortDesk(FakeLoanClient(), "ACC", WALLETS, live=True).open("ETH", 100_000, 2_000.0, usd_balance=100.0)


def test_close_buys_back_then_repays(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = FakeLoanClient(loans=RAW_LOANS)
    assert ShortDesk(client, "ACC", WALLETS, live=True).close({"BTC": 50_000.0, "ETH": 2_000.0}, {"BTC": 0.0, "ETH": 0.0})
    assert client.calls[0][:3] == ("tx", "W_USD", "W_ETH")
    assert client.calls[1] == ("repay", "L1")


def test_close_without_loan_does_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = FakeLoanClient()
    assert not ShortDesk(client, "ACC", WALLETS, live=True).close({"BTC": 1.0, "ETH": 1.0}, {})
    assert client.calls == []


class SpikeGuard:
    reference = None

    def __init__(self, ok):
        self.ok = ok

    def wait(self, coin, side):
        return self.ok


def test_short_is_not_opened_into_a_spike(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = FakeLoanClient()
    with pytest.raises(RuntimeError, match="below the market"):
        ShortDesk(client, "ACC", WALLETS, live=True, guard=SpikeGuard(False)).open("ETH", 100_000, 2_000.0, 1_000_000)
    assert client.calls == []


def test_cover_waits_for_spikes_unless_forced(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prices, coins = {"BTC": 50_000.0, "ETH": 2_000.0}, {"BTC": 0.0, "ETH": 0.0}
    client = FakeLoanClient(loans=RAW_LOANS)
    with pytest.raises(RuntimeError, match="try cover again"):
        ShortDesk(client, "ACC", WALLETS, live=True, guard=SpikeGuard(False)).close(prices, coins)
    assert client.calls == []
    assert ShortDesk(client, "ACC", WALLETS, live=True, guard=SpikeGuard(False)).close(prices, coins, force=True)
    assert client.calls[-1] == ("repay", "L1")


class RejectingClient(FakeLoanClient):
    """The platform rejects the sell's price limit (seen live: "Invalid exchange rate")."""
    def __init__(self, rejections):
        super().__init__()
        self.rejections = rejections

    def create_loan(self, account_id, amount, coin):
        super().create_loan(account_id, amount, coin)
        self._loans = [{"id": "L9", "amount": str(amount), "paidAmount": "0", "closedAt": None, "currencyId": coin.lower()}]
        return {"ok": True}

    def create_transaction(self, src, dst, amount, rate):
        if self.rejections > 0:
            self.rejections -= 1
            raise RuntimeError('rejected (HTTP 400): {"code":"transaction/invalid/exchange_rate","message":"Invalid exchange rate"}')
        return super().create_transaction(src, dst, amount, rate)


def test_rejected_price_limit_is_retried(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("tradem.execution.time.sleep", lambda s: None)
    client = RejectingClient(rejections=1)
    ShortDesk(client, "ACC", WALLETS, live=True).open("ETH", 100_000, 2_000.0, usd_balance=1_000_000)
    assert [c[0] for c in client.calls] == ["loan", "tx"]


def test_a_short_that_cannot_be_sold_is_undone(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("tradem.execution.time.sleep", lambda s: None)
    client = RejectingClient(rejections=99)
    with pytest.raises(RuntimeError, match="the loan was repaid"):
        ShortDesk(client, "ACC", WALLETS, live=True).open("ETH", 100_000, 2_000.0, usd_balance=1_000_000)
    assert client.calls[-1] == ("repay", "L9")


class StaleQuoteClient(FakeLoanClient):
    """Quotes ETH at $2,000 but fills buys at $2,100 (seen live: quote stuck while fills follow the market)."""
    def __init__(self):
        super().__init__(loans=[{"id": "L1", "amount": "50.0", "paidAmount": "0", "closedAt": None, "currencyId": "eth"}])
        self.eth = 0.0

    def create_transaction(self, src, dst, amount, rate):
        self.calls.append(("tx", src, dst, amount))
        if dst == "W_ETH":
            self.eth += int(amount / 2_100.0 * 1e4) / 1e4
        return {"transaction": [{"state": "done"}]}

    def pay_off_loan(self, account_id, loan_id):
        if self.eth < 50.0:
            raise RuntimeError("not enough coins to repay")
        return super().pay_off_loan(account_id, loan_id)


def test_cover_buys_the_rest_when_the_quote_was_too_low(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = StaleQuoteClient()
    desk = ShortDesk(client, "ACC", WALLETS, live=True, coin_balance=lambda coin: client.eth)
    assert desk.close({"BTC": 50_000.0, "ETH": 2_000.0}, {"BTC": 0.0, "ETH": 0.0})
    buys = [c for c in client.calls if c[0] == "tx"]
    assert len(buys) == 2 and client.eth >= 50.0          # topped up, then repaid
    assert client.calls[-1] == ("repay", "L1")


LIVE_LOAN = {   # shape of GET /accounts/{id}/loans on Dec 10 (ids shortened), after one night of interest
    "id": "L1", "amount": "637.82589285", "paidAmount": "0.00001500000005", "closedAt": None, "currencyId": "eth",
    "transactions": [
        {"amountToDestWallet": "631.5108", "comment": "Loan disbursement - Loan ID: L1"},
        {"amountToDestWallet": "1901.12", "comment": "Loan provision - Loan ID: L1"},
        {"amountToDestWallet": "0.00001500000005", "comment": "Loan repayment - Loan ID: L1"},
    ],
}


def test_loan_knows_what_the_platform_added():
    loan = parse_loans({"loans": [LIVE_LOAN]})[0]
    assert loan.disbursed == pytest.approx(631.5108)
    assert loan.added == pytest.approx(6.31509285)                  # exactly 1% of the loan, minus nothing
    assert loan.added / loan.disbursed == pytest.approx(0.01, abs=1e-6)
    fresh = parse_loans({"loans": [{"id": "L2", "amount": "5", "paidAmount": "0", "currencyId": "eth"}]})[0]
    assert fresh.disbursed is None and fresh.added == 0.0          # no transactions: nothing to compare


def test_loan_growth_is_reported_once(tmp_path, monkeypatch):
    import json
    import bot
    from types import SimpleNamespace
    monkeypatch.setattr(bot, "LOG_DIR", str(tmp_path))
    sent = []
    alerter = SimpleNamespace(send=lambda msg, key=None, cooldown_s=0.0: sent.append(msg))
    acc = SimpleNamespace(loans=parse_loans({"loans": [LIVE_LOAN]}))
    seen = {}
    bot._check_loan_growth(acc, alerter, seen)
    bot._check_loan_growth(acc, alerter, seen)
    assert len(sent) == 1 and "6.3151 ETH" in sent[0] and "1.00%" in sent[0]
    rows = [json.loads(x) for x in (tmp_path / "loans.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["amount"] == pytest.approx(637.82589285)   # one row per change


def test_a_failed_loan_read_keeps_the_last_known_debt(monkeypatch):
    from tradem import engine
    from tradem.client import TradeMError

    class Client:
        fail = False

        def user(self):
            return {"accounts": [{"id": "ACC", "wallets": [
                {"id": "u", "currencyId": "USD", "balance": "1967444"},
                {"id": "b", "currencyId": "BTC", "balance": "0"},
                {"id": "e", "currencyId": "ETH", "balance": "0"}]}]}

        def rate(self, coin):
            return {"BTC": 47_000.0, "ETH": 1_450.0}[coin]

        def loans(self, account_id):
            if self.fail:
                raise TradeMError("GET loans rejected", 502, "bad gateway")
            return {"loans": [LIVE_LOAN]}

    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    engine._LAST_LOANS.clear()
    c = Client()
    first = engine.load_account(c)
    c.fail = True
    second = engine.load_account(c)
    assert second.holdings.debt_eth == pytest.approx(first.holdings.debt_eth) and first.holdings.debt_eth > 600
