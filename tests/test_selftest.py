"""The self-test against a fake platform that behaves like the real one should."""
import math

import pytest

from tradem.selftest import run_selftest


STEPS = {"BTC": 5, "ETH": 4}


class FakePlatform:
    def __init__(self, fee=0.0025, team_on_board=True, hidden_fee=0.0, loan_fee=0.02):
        self.fee = fee
        self.hidden_fee = hidden_fee
        self.loan_fee = loan_fee
        self.prices = {"BTC": 44_000.0, "ETH": 1_400.0}
        self.bal = {"USD": 1_000_000.0, "BTC": 0.0, "ETH": 0.0}
        self.ids = {"USD": "wu", "BTC": "wb", "ETH": "we"}
        self.loans_list = []
        self.team_on_board = team_on_board

    def login(self):
        pass

    def wallets(self):
        # Like the live platform: this route answers 400; wallets come from /ui/api/user.
        raise RuntimeError('GET /ui/api/wallet rejected (HTTP 400): {"test":{}}')

    def user(self):
        # Same wrapping as the live platform: {"user": {..., "accounts": [...]}}
        return {"user": {"id": "u1", "defaultAccountId": None, "accounts": [{
            "id": "ACC", "name": "Monte Carlo Casino", "type": "team", "wallets": [
                {"id": self.ids[c], "currencyId": c, "balance": str(b)} for c, b in self.bal.items()]}]}}

    def rate(self, coin):
        return self.prices[coin]

    def ranking(self):
        return [{"id": "ACC" if self.team_on_board else "X", "name": "Monte Carlo Casino", "latestBaseCurrencyBalance": "1000000"}]

    def ranking_timeline(self, start, end):
        return [{"createdAt": "2026-12-05T10:00:00.000Z", "snapshot": self.ranking()}]

    def create_transaction(self, src, dst, amount, rate):
        """Answers like the live platform: a list under "transaction", coins rounded down to the step."""
        code = {v: k for k, v in self.ids.items()}
        s, d = code[src], code[dst]
        if self.bal[s] < amount - 1e-12:
            raise RuntimeError("insufficient balance")
        if s == "USD":
            ex_rate = (1 - self.fee) / self.prices[d]                 # coins per USD
            got = math.floor(amount * ex_rate * 10 ** STEPS[d]) / 10 ** STEPS[d]
        else:
            ex_rate = self.prices[s] * (1 - self.fee)                 # USD per coin
            got = math.floor(amount * ex_rate * 100) / 100
        self.bal[s] -= amount
        self.bal[d] += got
        if s == "USD":
            self.bal["USD"] -= self.hidden_fee
        return {"transaction": [{"amountFromSourceWallet": str(amount), "amountToDestWallet": str(got),
                                 "exchangeRate": str(ex_rate), "state": "done"}]}

    def loans(self, account_id):
        return {"data": self.loans_list}

    def allowed_loan_value(self, account_id, coin):
        value = sum(b * (1.0 if c == "USD" else self.prices[c]) for c, b in self.bal.items())
        return {"data": {"allowedLoanValue": str(value / self.prices[coin.upper()]), "takenLoanValue": "0"}}

    def create_loan(self, account_id, amount, coin):
        coin = coin.upper()
        self.bal["USD"] -= self.loan_fee * amount * self.prices[coin]
        self.bal[coin] += amount
        self.loans_list.append({"id": f"L{len(self.loans_list) + 1}", "amount": str(amount), "paidAmount": "0",
                                "closedAt": None, "currencyId": coin.lower()})
        return {"ok": True}

    def pay_off_loan(self, account_id, loan_id):
        loan = next(x for x in self.loans_list if x["id"] == loan_id)
        need = float(loan["amount"])
        coin = loan["currencyId"].upper()
        if self.bal[coin] < need - 1e-9:
            raise RuntimeError("not enough coins")
        self.bal[coin] -= need
        loan["paidAmount"], loan["closedAt"] = loan["amount"], "now"
        return {"ok": True}


def run(platform, tmp_path, monkeypatch, **kw):
    monkeypatch.chdir(tmp_path)
    prices = kw.pop("market", None) or platform.prices
    monkeypatch.setattr("tradem.selftest._coinbase_spot", lambda coin: prices[coin])   # offline "Coinbase"
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    lines = []
    rep = run_selftest(platform, out=lines.append, **kw)
    return rep, "\n".join(lines)


def test_read_only_checks_pass_and_trade_nothing(tmp_path, monkeypatch):
    p = FakePlatform()
    rep, text = run(p, tmp_path, monkeypatch)
    assert rep.all_ok
    assert p.bal == {"USD": 1_000_000.0, "BTC": 0.0, "ETH": 0.0}


def test_live_trade_measures_the_fee(tmp_path, monkeypatch):
    p = FakePlatform(fee=0.0025)
    rep, text = run(p, tmp_path, monkeypatch, live=True)
    assert rep.all_ok, text
    assert "typical 0.25" in text and "per trade vs the real market" in text and "0 spike fill(s)" in text
    assert p.bal["BTC"] < 1e-4                          # only rounding dust is left
    assert 999_985 < p.bal["USD"] < 1_000_000           # four 0.25% fees on $1,000


def test_lower_real_fee_is_reported(tmp_path, monkeypatch):
    rep, text = run(FakePlatform(fee=0.0008), tmp_path, monkeypatch, live=True)
    assert "typical 0.080% per trade" in text and "TRADEM_FEE=0.0015" in text


def test_spike_fills_are_flagged(tmp_path, monkeypatch):
    p = FakePlatform(fee=0.0008)
    market = {"BTC": p.prices["BTC"] / 1.011, "ETH": p.prices["ETH"]}   # platform 1.1% above the market
    rep, text = run(p, tmp_path, monkeypatch, live=True, market=market)
    assert "<- SPIKE" in text and "2 spike fill(s)" in text


def test_hidden_fee_is_caught(tmp_path, monkeypatch):
    rep, text = run(FakePlatform(hidden_fee=2.5), tmp_path, monkeypatch, live=True)
    assert not rep.all_ok and "separate fee" in text


def test_live_short_opens_and_closes(tmp_path, monkeypatch):
    p = FakePlatform()
    rep, text = run(p, tmp_path, monkeypatch, live=True, short=True)
    assert rep.all_ok, text
    assert p.loans_list[-1]["closedAt"] == "now"


def test_missing_team_is_reported(tmp_path, monkeypatch):
    rep, text = run(FakePlatform(team_on_board=False), tmp_path, monkeypatch)
    assert not rep.all_ok and "TRADEM_TEAM_NAME" in text


def test_kill_switch_stops_live_tests(tmp_path, monkeypatch):
    (tmp_path / "STOP").write_text("")
    p = FakePlatform()
    rep, text = run(p, tmp_path, monkeypatch, live=True)
    assert "kill switch" in text and p.bal["BTC"] == 0.0
