import numpy as np
import pytest

from tradem import engine
from tradem.exposure import Panel, TeamExposure

WALLETS = [
    {"id": "u", "currencyId": "USD", "balance": "500000", "accountId": "ACC"},
    {"id": "b", "currencyId": "BTC", "balance": "5", "accountId": "ACC"},
    {"id": "e", "currencyId": "ETH", "balance": "0", "accountId": "ACC"},
]


class FakeClient:
    def __init__(self, wallets, user=None):
        self._wallets, self._user = wallets, user or {}

    def wallets(self):
        return self._wallets

    def user(self):
        return self._user

    def rate(self, coin):
        return {"BTC": 100_000.0, "ETH": 2_500.0}[coin]


def test_load_account_from_wallet_list(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    acc = engine.load_account(FakeClient(WALLETS))
    assert acc.account_id == "ACC"
    assert acc.value == pytest.approx(1_000_000)
    assert acc.weights == pytest.approx((0.5, 0.0))


def test_load_account_falls_back_to_user_accounts(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    nested = [{k: v for k, v in w.items() if k != "accountId"} for w in WALLETS]
    acc = engine.load_account(FakeClient([], {"accounts": [{"id": "ACC2", "wallets": nested}]}))
    assert acc.account_id == "ACC2" and acc.holdings.btc == 5.0


def test_load_account_explains_missing_wallets(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    with pytest.raises(Exception, match="discover"):
        engine.load_account(FakeClient(WALLETS[:1]))


def test_find_me(monkeypatch):
    monkeypatch.delenv("TRADEM_TEAM_ID", raising=False)
    monkeypatch.delenv("TRADEM_TEAM_NAME", raising=False)
    ranking = [{"id": "X", "name": "Other"}, {"id": "ACC", "name": "Monte Carlo Casino"}]
    assert engine.find_me(ranking, "ACC") == "ACC"
    monkeypatch.setenv("TRADEM_TEAM_NAME", "Monte Carlo Casino")
    assert engine.find_me(ranking, None) == "ACC"


@pytest.mark.parametrize("start,hours,nights", [
    ((2026, 12, 10, 14, 0, 0), 2, 0),      # afternoon, 2 hours left
    ((2026, 12, 10, 14, 0, 0), 24, 1),     # crosses one midnight
    ((2026, 12, 10, 23, 59, 59), 24, 1),   # one second before midnight
    ((2026, 12, 11, 0, 0, 0), 23.99, 0),   # starting exactly at midnight does not count it
    ((2026, 12, 7, 0, 0, 0), 119.99, 4),   # a full round: 4 midnights inside it
])
def test_midnights_between(start, hours, nights):
    from datetime import datetime
    from tradem.config import CET
    assert engine.midnights_between(datetime(*start, tzinfo=CET), hours) == nights


def test_competitor_values_roll_forward_to_now():
    exps = [
        TeamExposure("me", "Us", 1_000_000, 0.0, 0.0, 1.0, 0.0, 30),
        TeamExposure("btc", "BTC team", 1_000_000, 1.0, 0.0, 1.0, 0.0, 30),
        TeamExposure("new", "No data", 990_000, float("nan"), float("nan"), float("nan"), float("nan"), 2),
    ]
    field = engine.Field(Panel(np.array([0.0]), [], {}, np.zeros((1, 0))), exps, {"BTC": 50_000.0, "ETH": 2_500.0})
    comps = {c.team_id: c for c in engine.to_competitors(field, "me", {"BTC": 51_000.0, "ETH": 2_500.0})}
    assert "me" not in comps
    assert comps["btc"].value == pytest.approx(1_020_000)
    # No estimate yet: assume the typical exposure of the field (here the median of us-excluded teams).
    assert (comps["new"].w_btc, comps["new"].w_eth) == (1.0, 0.0)
