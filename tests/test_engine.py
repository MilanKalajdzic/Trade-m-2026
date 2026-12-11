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


class LivePlatformClient(FakeClient):
    """Wallet route answers 400 like the live platform; accounts come from /ui/api/user."""
    def wallets(self):
        from tradem.client import TradeMError
        raise TradeMError("GET /ui/api/wallet rejected", 400, '{"test":{}}')


def nested(acc_id, name="Team"):
    return {"id": acc_id, "name": name, "wallets": [{k: v for k, v in w.items() if k != "accountId"} for w in WALLETS]}


def test_wallets_come_from_the_user_accounts(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    acc = engine.load_account(LivePlatformClient([], {"accounts": [nested("A1")]}))
    assert acc.account_id == "A1" and acc.holdings.usd == 500_000.0


def test_live_wrapping_under_user_key(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    acc = engine.load_account(LivePlatformClient([], {"user": {"id": "u", "defaultAccountId": None,
                                                               "accounts": [nested("A9")]}}))
    assert acc.account_id == "A9"


def test_default_account_breaks_the_tie(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    client = LivePlatformClient([], {"user": {"defaultAccountId": "A2", "accounts": [nested("A1"), nested("A2")]}})
    assert engine.load_account(client).account_id == "A2"


def test_several_accounts_need_an_explicit_choice(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    client = LivePlatformClient([], {"accounts": [nested("A1", "Practice"), nested("A2", "Competition")]})
    with pytest.raises(Exception, match="TRADEM_ACCOUNT_ID.*Competition = A2"):
        engine.load_account(client)
    monkeypatch.setenv("TRADEM_ACCOUNT_ID", "A2")
    assert engine.load_account(client).account_id == "A2"


def test_load_account_explains_missing_wallets(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    with pytest.raises(Exception, match="create one in the app"):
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
    ((2026, 12, 10, 14, 0, 0), 24, 1),     # crosses one nightly charge (00:50 Polish time)
    ((2026, 12, 10, 23, 59, 59), 24, 1),   # one second before midnight
    ((2026, 12, 11, 0, 50, 0), 23.99, 0),  # starting exactly at the charge does not count it
    ((2026, 12, 11, 0, 0, 0), 0.5, 0),     # Polish midnight is not a charge any more
    ((2026, 12, 11, 0, 0, 0), 1.0, 1),     # 00:50 Polish time (23:50 UTC) is
    ((2026, 12, 7, 0, 0, 0), 119.99, 5),   # a full round from 00:00: charges at 00:50 on all 5 days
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


def test_tie_winners_are_teams_above_us_with_the_same_value():
    ranking = [{"id": "a", "latestBaseCurrencyBalance": "1000500"},
               {"id": "b", "latestBaseCurrencyBalance": "1000000"},
               {"id": "c", "latestBaseCurrencyBalance": "1000000"},
               {"id": "us", "latestBaseCurrencyBalance": "1000000"},
               {"id": "d", "latestBaseCurrencyBalance": "1000000"}]
    assert engine.tie_winners(ranking, "us") == {"b", "c"}
    assert engine.tie_winners(ranking, "nobody") == set()


def test_market_prices_are_used_when_available(monkeypatch):
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    acc = engine.load_account(FakeClient(WALLETS), market=lambda c: {"BTC": 90_000.0, "ETH": 2_400.0}[c])
    assert acc.prices == {"BTC": 90_000.0, "ETH": 2_400.0}
    assert acc.platform_prices == {"BTC": 100_000.0, "ETH": 2_500.0}
    broken = engine.load_account(FakeClient(WALLETS), market=lambda c: 1 / 0)
    assert broken.prices == {"BTC": 100_000.0, "ETH": 2_500.0}
