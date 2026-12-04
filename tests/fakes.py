"""Fake HTTP objects so tests never touch the network."""
from __future__ import annotations

import json as jsonlib
from typing import Any, Callable


class FakeResponse:
    def __init__(self, status: int = 200, data: Any = None, headers: dict | None = None):
        self.status_code = status
        self._data = data
        self.headers = headers or {}
        self.text = jsonlib.dumps(data) if data is not None else ""
        self.content = self.text.encode()

    def json(self) -> Any:
        if self._data is None:
            raise ValueError("no json")
        return self._data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    """Routes every call to handler(method, url, kwargs) and records it."""

    def __init__(self, handler: Callable[[str, str, dict], FakeResponse]):
        self.handler = handler
        self.calls: list[tuple[str, str, dict]] = []
        self.headers: dict = {}

    def _call(self, method: str, url: str, **kwargs) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        return self.handler(method, url, kwargs)

    def post(self, url: str, **kwargs) -> FakeResponse:
        return self._call("POST", url, **kwargs)

    def get(self, url: str, **kwargs) -> FakeResponse:
        return self._call("GET", url, **kwargs)

    def request(self, method: str, url: str, **kwargs) -> FakeResponse:
        return self._call(method, url, **kwargs)

    def api_calls(self) -> list[tuple[str, str, dict]]:
        return [c for c in self.calls if "/ui/api/" in c[1] and not c[1].endswith("/ui/api/auth/login")]


SIGN_IN_OK = {"idToken": "ID1", "refreshToken": "R1", "expiresIn": "3600"}
