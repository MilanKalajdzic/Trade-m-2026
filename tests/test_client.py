import pytest

from tests.fakes import SIGN_IN_OK, FakeResponse, FakeSession
from tradem.client import (FIREBASE_REFRESH, FIREBASE_SIGN_IN, TradeMClient, TradeMError, find_wallets,
                           iso_utc, parse_current_rate)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def make(handler, auth_mode="cookie"):
    clock = Clock()
    session = FakeSession(handler)
    client = TradeMClient("a@b.c", "pw", auth_mode=auth_mode, session=session, clock=clock, sleep=clock.sleep)
    return client, session, clock


def base_handler(api):
    def handler(method, url, kw):
        if url == FIREBASE_SIGN_IN:
            return FakeResponse(200, SIGN_IN_OK)
        if url.endswith("/ui/api/auth/login"):
            return FakeResponse(200, {"ok": True})
        return api(method, url, kw)
    return handler


def test_login_exchanges_token_for_session_cookie():
    client, session, _ = make(base_handler(lambda m, u, k: FakeResponse(200, {"data": []})))
    client.ranking()
    sign_in = session.calls[0]
    assert sign_in[1] == FIREBASE_SIGN_IN
    assert sign_in[2]["json"] == {"email": "a@b.c", "password": "pw", "returnSecureToken": True}
    login = session.calls[1]
    assert login[1].endswith("/ui/api/auth/login")
    assert login[2]["headers"] == {"Authorization": "ID1"}
    method, url, kw = session.api_calls()[0]
    assert (method, url) == ("GET", "https://platform.tradem.online/ui/api/ranking")
    assert kw["headers"] == {}  # cookie mode sends no auth header, like the web app


def test_bearer_mode_sends_token_header():
    client, session, _ = make(base_handler(lambda m, u, k: FakeResponse(200, {"data": []})), auth_mode="bearer")
    client.ranking()
    assert session.api_calls()[0][2]["headers"] == {"Authorization": "Bearer ID1"}


def test_bad_password_raises_clear_error():
    client, _, _ = make(lambda m, u, k: FakeResponse(400, {"error": {"message": "INVALID_PASSWORD"}}))
    with pytest.raises(TradeMError, match="sign-in failed"):
        client.login()


def test_401_signs_in_again_and_retries_once():
    responses = [FakeResponse(401, {"ok": False}), FakeResponse(200, {"data": [{"id": "x"}]})]
    client, session, _ = make(base_handler(lambda m, u, k: responses.pop(0)))
    assert client.ranking() == [{"id": "x"}]
    assert sum(1 for c in session.calls if c[1] == FIREBASE_SIGN_IN) == 2


def test_trade_is_never_retried_after_a_server_error():
    client, session, _ = make(base_handler(lambda m, u, k: FakeResponse(502, {"error": "bad gateway"})))
    with pytest.raises(TradeMError):
        client.create_transaction("usd", "btc", 100.0, 0.00001)
    assert len(session.api_calls()) == 1


def test_get_is_retried_after_a_server_error():
    responses = [FakeResponse(503, {}), FakeResponse(200, {"data": []})]
    client, session, _ = make(base_handler(lambda m, u, k: responses.pop(0)))
    assert client.ranking() == []
    assert len(session.api_calls()) == 2


def test_rate_limited_trade_waits_and_retries():
    responses = [FakeResponse(429, {}, {"Retry-After": "3"}), FakeResponse(200, {"transaction": {"state": "done"}})]
    client, session, clock = make(base_handler(lambda m, u, k: responses.pop(0)))
    before = clock.t
    assert client.create_transaction("usd", "btc", 100.0, 0.00001) == {"transaction": {"state": "done"}}
    assert clock.t - before >= 3
    assert len(session.api_calls()) == 2


def test_create_transaction_body():
    client, session, _ = make(base_handler(lambda m, u, k: FakeResponse(200, {"transaction": {}})))
    client.create_transaction("W_USD", "W_BTC", 250.5, 1.9e-5)
    method, url, kw = session.api_calls()[0]
    assert (method, url) == ("POST", "https://platform.tradem.online/ui/api/transactions")
    assert kw["json"] == {"sourceWalletId": "W_USD", "destWalletId": "W_BTC",
                          "amountFromSourceWallet": 250.5, "exchangeRate": 1.9e-5}


def test_token_is_refreshed_before_it_expires():
    def handler(method, url, kw):
        if url == FIREBASE_REFRESH:
            return FakeResponse(200, {"id_token": "ID2", "refresh_token": "R2", "expires_in": "3600"})
        return base_handler(lambda m, u, k: FakeResponse(200, {"data": []}))(method, url, kw)
    client, session, clock = make(handler, auth_mode="raw")
    client.ranking()
    clock.t += 3400  # inside the last 5 minutes of the token's life
    client.ranking()
    assert any(c[1] == FIREBASE_REFRESH for c in session.calls)
    assert session.api_calls()[-1][2]["headers"] == {"Authorization": "ID2"}


def test_password_not_in_repr():
    client, _, _ = make(lambda m, u, k: FakeResponse(200, {}))
    assert "pw" not in repr(client)


@pytest.mark.parametrize("payload,expected", [
    ({"rates": {"ticker": {"lastTrade": {"p": 52125.8}, "day": {"c": 1}}}}, 52125.8),
    ({"rates": {"ticker": {"day": {"c": "2459.5"}}}}, 2459.5),
    ({"rates": {"ticker": {"lastTrade": {"p": 0}, "min": {"c": 51000}}}}, 51000.0),
])
def test_parse_current_rate(payload, expected):
    assert parse_current_rate(payload) == expected


def test_parse_current_rate_fails_loudly():
    with pytest.raises(TradeMError):
        parse_current_rate({"rates": {}})


def test_find_wallets_normalizes_and_filters():
    wallets = [
        {"id": "u", "currencyId": "usd", "balance": "999770.00", "accountId": "A"},
        {"id": "b", "currencyId": "BTC", "balance": "0.5", "accountId": "A"},
        {"id": "e", "currencyId": "ETH", "balance": None, "accountId": "A"},
        {"id": "x", "currencyId": "BTC", "balance": "9", "accountId": "B"},
    ]
    found = find_wallets(wallets, "A")
    assert found["USD"] == {"id": "u", "balance": 999770.0, "accountId": "A"}
    assert found["BTC"]["balance"] == 0.5 and found["ETH"]["balance"] == 0.0
    with pytest.raises(TradeMError, match="TRADEM_ACCOUNT_ID"):
        find_wallets(wallets)


def test_iso_utc_matches_javascript_format():
    from datetime import datetime, timedelta, timezone
    dt = datetime(2026, 12, 7, 1, 2, 3, 456789, tzinfo=timezone(timedelta(hours=1)))
    assert iso_utc(dt) == "2026-12-07T00:02:03.456Z"


def test_loans_use_lowercase_currency_like_the_web_app():
    client, session, _ = make(base_handler(lambda m, u, k: FakeResponse(200, {"ok": True})))
    client.create_loan("ACC", 0.0141, "ETH")
    assert session.api_calls()[0][2]["json"] == {"amount": 0.0141, "currencyId": "eth"}
