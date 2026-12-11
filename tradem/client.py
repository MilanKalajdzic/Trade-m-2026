"""HTTP client for the trade'm platform.

The routes below are the ones the platform's own web app calls (read from its JavaScript
bundle in December 2026). The official README on GitHub describes an older 2023 API
(/api/transaction); this client uses the current /ui/api routes instead.

Auth works like the web app: sign in with Firebase (email + password), then exchange the
Firebase ID token for a session cookie at /ui/api/auth/login. If the cookie route does not
work for your account, set TRADEM_AUTH_MODE=bearer or raw to send the token as a header.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Callable

import requests

from .config import BASE_URL, FIREBASE_API_KEY

log = logging.getLogger(__name__)

FIREBASE_SIGN_IN = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
FIREBASE_REFRESH = "https://securetoken.googleapis.com/v1/token"
USER_AGENT = "monte-carlo-casino-bot/0.1"


class TradeMError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: Any = None):
        text = f"{message} (HTTP {status}): {body}" if status is not None else message
        super().__init__(text)
        self.status = status
        self.body = body


def _safe_body(resp) -> str:
    try:
        return str(resp.text)[:500]
    except Exception:  # pragma: no cover - defensive
        return "<unreadable body>"


def _retry_after(resp, default: float) -> float:
    try:
        return float(resp.headers.get("Retry-After", default))
    except (TypeError, ValueError, AttributeError):
        return default


def unwrap(payload: Any) -> Any:
    """Most routes answer {"data": ...}. Return the inner value when it is there."""
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def iso_utc(dt: datetime) -> str:
    """Format like JavaScript's Date.toISOString(), which is what the web app sends."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def parse_current_rate(payload: Any) -> float:
    """Read a USD price from GET /ui/api/rates?type=current.

    The web app reads rates.ticker.lastTrade.p, then rates.ticker.day.c, then
    rates.ticker.min.c (Polygon snapshot format). We do the same.
    """
    rates = payload.get("rates", payload) if isinstance(payload, dict) else {}
    ticker = rates.get("ticker", rates) if isinstance(rates, dict) else {}
    for path in (("lastTrade", "p"), ("day", "c"), ("min", "c")):
        node: Any = ticker
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        try:
            value = float(node)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    raise TradeMError(f"could not read a price from the rates response: {str(payload)[:300]}")


def find_wallets(wallet_list: Any, account_id: str | None = None) -> dict[str, dict]:
    """Map USD / BTC / ETH to {"id", "balance", "accountId"} for one account."""
    if isinstance(wallet_list, dict):
        wallet_list = wallet_list.get("wallets", [])
    found: dict[str, dict] = {}
    accounts_seen: set[Any] = set()
    for wallet in wallet_list or []:
        if not isinstance(wallet, dict) or "id" not in wallet:
            continue
        if account_id and wallet.get("accountId") not in (None, account_id):
            continue
        cur = wallet.get("currencyId") or wallet.get("currency") or wallet.get("currencyCode") or ""
        if isinstance(cur, dict):   # e.g. {"id": "BTC", "symbol": "btc"}
            cur = cur.get("id") or cur.get("symbol") or cur.get("code") or ""
        code = str(cur).upper()
        if code not in ("USD", "BTC", "ETH"):
            continue
        accounts_seen.add(wallet.get("accountId"))
        if code in found:
            continue
        found[code] = {
            "id": wallet["id"],
            "balance": float(wallet.get("balance") or 0.0),
            "accountId": wallet.get("accountId"),
        }
    accounts_seen.discard(None)
    if account_id is None and len(accounts_seen) > 1:
        raise TradeMError(
            "your login has wallets in several accounts; set TRADEM_ACCOUNT_ID to pick one: "
            + ", ".join(sorted(map(str, accounts_seen)))
        )
    return found


class TradeMClient:
    AUTH_MODES = ("cookie", "bearer", "raw")

    def __init__(
        self,
        email: str,
        password: str,
        *,
        base_url: str = BASE_URL,
        api_key: str = FIREBASE_API_KEY,
        auth_mode: str = "cookie",
        session: Any = None,
        timeout: float = 20.0,
        min_interval: float = 0.25,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if auth_mode not in self.AUTH_MODES:
            raise ValueError(f"auth_mode must be one of {self.AUTH_MODES}")
        self.email = email
        self._password = password
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.auth_mode = auth_mode
        self.session = session if session is not None else requests.Session()
        headers = getattr(self.session, "headers", None)
        if headers is not None:
            headers.setdefault("User-Agent", USER_AGENT)
        self.timeout = timeout
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._id_token: str | None = None
        self._refresh_token: str | None = None
        self._expires_at = 0.0
        self._last_call = 0.0

    def __repr__(self) -> str:
        return f"TradeMClient(email={self.email!r}, base_url={self.base_url!r}, auth_mode={self.auth_mode!r})"

    # ------------------------------------------------------------------ auth
    def login(self) -> None:
        resp = self.session.post(
            FIREBASE_SIGN_IN,
            params={"key": self.api_key},
            json={"email": self.email, "password": self._password, "returnSecureToken": True},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise TradeMError("sign-in failed, check TRADEM_EMAIL and TRADEM_PASSWORD", resp.status_code, _safe_body(resp))
        self._store_tokens(resp.json(), "idToken", "refreshToken", "expiresIn")
        self._open_session()

    def _store_tokens(self, data: dict, id_key: str, refresh_key: str, expires_key: str) -> None:
        self._id_token = data[id_key]
        self._refresh_token = data.get(refresh_key, self._refresh_token)
        self._expires_at = self._clock() + float(data.get(expires_key, 3600))

    def _open_session(self) -> None:
        resp = self.session.post(
            self.base_url + "/ui/api/auth/login",
            headers={"Authorization": self._id_token},
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            # Not fatal: the bearer and raw modes do not need the cookie.
            log.warning("session login returned HTTP %s: %s", resp.status_code, _safe_body(resp))

    def _refresh(self) -> None:
        if not self._refresh_token:
            self.login()
            return
        resp = self.session.post(
            FIREBASE_REFRESH,
            params={"key": self.api_key},
            data={"grant_type": "refresh_token", "refresh_token": self._refresh_token},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            log.warning("token refresh failed (HTTP %s), signing in again", resp.status_code)
            self.login()
            return
        self._store_tokens(resp.json(), "id_token", "refresh_token", "expires_in")
        self._open_session()

    def ensure_auth(self) -> None:
        if self._id_token is None:
            self.login()
        elif self._clock() > self._expires_at - 300:
            self._refresh()

    def _auth_headers(self) -> dict:
        if self.auth_mode == "bearer":
            return {"Authorization": f"Bearer {self._id_token}"}
        if self.auth_mode == "raw":
            return {"Authorization": self._id_token}
        return {}

    def _throttle(self) -> None:
        wait = self._last_call + self.min_interval - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._last_call = self._clock()

    # ------------------------------------------------------------- transport
    def request(self, method: str, path: str, *, params: dict | None = None, json: Any = None) -> Any:
        """Call a /ui/api route and return the decoded JSON.

        GET requests are retried on network errors and 5xx. Other methods are never
        retried once the server may have acted, so a trade is never sent twice. A 401 is
        retried once after signing in again, and a 429 after waiting, because in both
        cases the server refused the request before acting on it.
        """
        method = method.upper()
        idempotent = method == "GET"
        self.ensure_auth()
        attempts = 0
        reauthed = False
        while True:
            attempts += 1
            self._throttle()
            try:
                resp = self.session.request(
                    method,
                    self.base_url + path,
                    params=params,
                    json=json,
                    headers=self._auth_headers(),
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                if idempotent and attempts < 3:
                    self._sleep(2 ** attempts)
                    continue
                raise TradeMError(f"{method} {path} failed: {exc}. If this was a trade, check your balances before retrying.") from exc
            if resp.status_code == 401 and not reauthed:
                reauthed = True
                self.login()
                continue
            if resp.status_code == 429 and attempts < 4:
                self._sleep(_retry_after(resp, default=2 ** attempts))
                continue
            if resp.status_code >= 500 and idempotent and attempts < 3:
                self._sleep(2 ** attempts)
                continue
            if resp.status_code >= 400:
                raise TradeMError(f"{method} {path} rejected", resp.status_code, _safe_body(resp))
            if not resp.content:
                return None
            try:
                return resp.json()
            except ValueError:
                return resp.text

    # ------------------------------------------------------------- endpoints
    def user(self) -> Any:
        return unwrap(self.request("GET", "/ui/api/user"))

    def wallets(self) -> Any:
        return unwrap(self.request("GET", "/ui/api/wallet"))

    def wallet_states(self, wallet_id: str) -> Any:
        return unwrap(self.request("GET", f"/ui/api/wallet/{wallet_id}/states"))

    def ranking(self) -> list[dict]:
        """Current leaderboard, best first. Items carry id, name and latestBaseCurrencyBalance."""
        data = unwrap(self.request("GET", "/ui/api/ranking"))
        return data if isinstance(data, list) else []

    def ranking_timeline(self, start: datetime, end: datetime) -> list[dict]:
        """Leaderboard history: [{"createdAt", "snapshot": [{"id", "name", "latestBaseCurrencyBalance"}]}]."""
        data = unwrap(self.request("GET", "/ui/api/ranking/timeline", params={"from": iso_utc(start), "to": iso_utc(end)}))
        return data if isinstance(data, list) else []

    def account_valuation(self, account_id: str, start: datetime, end: datetime) -> Any:
        return unwrap(self.request(
            "GET", f"/ui/api/accounts/{account_id}/valuation", params={"from": iso_utc(start), "to": iso_utc(end)}
        ))

    def transactions(self, start: datetime | None = None) -> Any:
        params = {"from": iso_utc(start)} if start else None
        return unwrap(self.request("GET", "/ui/api/transactions", params=params))

    def rate(self, coin: str) -> float:
        """Live USD price of BTC or ETH as the platform sees it."""
        payload = self.request("GET", "/ui/api/rates", params={"currencyId": coin.upper(), "type": "current"})
        return parse_current_rate(payload)

    def rate_snapshot(self, coin: str) -> dict:
        """Live price plus where it came from: the platform shows the last trade on any exchange in
        its Polygon feed (lastTrade: t = time in ms, x = exchange; measured Dec 11: x=1 like Coinbase,
        x=23 like Kraken, x=2 about +0.09%, x=6). An old last trade means a frozen quote."""
        payload = self.request("GET", "/ui/api/rates", params={"currencyId": coin.upper(), "type": "current"})
        rates = payload.get("rates", payload) if isinstance(payload, dict) else {}
        ticker = rates.get("ticker", rates) if isinstance(rates, dict) else {}
        last = ticker.get("lastTrade") if isinstance(ticker, dict) else None
        last = last if isinstance(last, dict) else {}
        return {"price": parse_current_rate(payload), "trade_ms": last.get("t"), "venue": last.get("x")}

    def rate_history(self, coin: str, start_ms: int, end_ms: int, multiplier: int | None = None, timespan: str | None = None) -> list[dict]:
        """Price bars from the platform (Polygon aggregate format: t, o, h, l, c, vw)."""
        params: dict[str, Any] = {"currencyId": coin.upper(), "type": "history", "from": int(start_ms), "to": int(end_ms)}
        if multiplier is not None:
            params["multiplier"] = multiplier
        if timespan is not None:
            params["timespan"] = timespan
        payload = self.request("GET", "/ui/api/rates", params=params)
        rates = payload.get("rates", payload) if isinstance(payload, dict) else {}
        results = rates.get("results") if isinstance(rates, dict) else None
        return results if isinstance(results, list) else []

    def create_transaction(self, source_wallet_id: str, dest_wallet_id: str, amount_from_source: float, min_rate: float) -> Any:
        """Move funds between two wallets at the live rate.

        min_rate is the worst acceptable rate, quoted as destination units per source
        unit (USD to BTC: BTC per USD, BTC to USD: USD per BTC). The platform rejects the
        trade if the live rate is lower when it executes.
        """
        if amount_from_source <= 0 or min_rate <= 0:
            raise ValueError("amount_from_source and min_rate must be positive")
        body = {
            "sourceWalletId": source_wallet_id,
            "destWalletId": dest_wallet_id,
            "amountFromSourceWallet": float(amount_from_source),
            "exchangeRate": float(min_rate),
        }
        return self.request("POST", "/ui/api/transactions", json=body)

    def create_transaction_to_dest(self, source_wallet_id: str, dest_wallet_id: str, amount_to_dest: float,
                                   min_rate: float) -> Any:
        """Like create_transaction, but names the amount to RECEIVE (e.g. exactly the coins a loan needs).
        The web app sends `amountToDestinationWallet` (the README says `amountToDestWallet`); not yet
        tried live by this bot, so callers fall back to create_transaction if it is refused."""
        if amount_to_dest <= 0 or min_rate <= 0:
            raise ValueError("amount_to_dest and min_rate must be positive")
        body = {
            "sourceWalletId": source_wallet_id,
            "destWalletId": dest_wallet_id,
            "amountToDestinationWallet": float(amount_to_dest),
            "exchangeRate": float(min_rate),
        }
        return self.request("POST", "/ui/api/transactions", json=body)

    # ----------------------------------------------------------------- loans
    def loans(self, account_id: str, status: str | None = None, limit: int | None = None,
              offset: int | None = None) -> Any:
        params = {k: v for k, v in (("status", status), ("limit", limit), ("offset", offset)) if v is not None}
        return unwrap(self.request("GET", f"/ui/api/accounts/{account_id}/loans", params=params or None))

    def allowed_loan_value(self, account_id: str, coin: str) -> Any:
        return unwrap(self.request("GET", f"/ui/api/accounts/{account_id}/loans/{coin.lower()}/allowed_value"))

    def create_loan(self, account_id: str, amount: float, coin: str) -> Any:
        """Borrow BTC or ETH. Costs a 2% fee in USD up front plus daily interest at 00:00."""
        # Lowercase, like the web app (createLoan(..., currency.toLowerCase())). Uppercase made
        # the platform compute a maximum loan of 0.
        return self.request("POST", f"/ui/api/accounts/{account_id}/loans", json={"amount": float(amount), "currencyId": coin.lower()})

    def pay_off_loan(self, account_id: str, loan_id: str) -> Any:
        return self.request("PATCH", f"/ui/api/accounts/{account_id}/loans", params={"loanId": loan_id})
