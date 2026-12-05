"""The self-test against a fake platform that behaves like the real one should."""
import pytest

from tradem.selftest import run_selftest


class FakePlatform:
    def __init__(self, fee=0.0025, team_on_board=True):
        self.fee = fee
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
        code = {v: k for k, v in self.ids.items()}
        s, d = code[src], code[dst]
        if self.bal[s] < amount:
            raise RuntimeError("insufficient balance")
        price = self.prices[d] if s == "USD" else self.prices[s]
        got = amount / price * (1 - self.fee) if s == "USD" else amount * price * (1 - self.fee)
        self.bal[s] -= amount
        self.bal[d] += got
        return {"transaction": {"attributes": {"amountFromSourceWallet": amount, "amountToDestWallet": got}}}

    def loans(self, account_id):
        return {"data": self.loans_list}

    def allowed_loan_value(self, account_id, coin):
        return {"data": {"allowedLoanValue": "500", "takenLoanValue": "0"}}

    def create_loan(self, account_id, amount, coin):
        self.bal["USD"] -= 0.02 * amount * self.prices[coin]
        self.bal[coin] += amount
        self.loans_list.append({"id": "L1", "amount": str(amount), "paidAmount": "0", "closedAt": None, "currencyId": coin})
        return {"ok": True}

    def pay_off_loan(self, account_id, loan_id):
        loan = self.loans_list[-1]
        need = float(loan["amount"])
        if self.bal[loan["currencyId"]] < need:
            raise RuntimeError("not enough coins")
        self.bal[loan["currencyId"]] -= need
        loan["paidAmount"], loan["closedAt"] = loan["amount"], "now"
        return {"ok": True}


def run(platform, tmp_path, monkeypatch, **kw):
    monkeypatch.chdir(tmp_path)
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
    assert rep.all_ok
    assert "implied fee 0.250%" in text
    assert p.bal["BTC"] == pytest.approx(0.0, abs=1e-12)
    assert 999_999.9 < p.bal["USD"] < 1_000_000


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
