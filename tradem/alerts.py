"""Discord alerts. Set DISCORD_WEBHOOK_URL in .env (Server Settings > Integrations > Webhooks).

Alerts never raise: a broken webhook must not stop the bot.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Callable

import requests

log = logging.getLogger(__name__)


class Alerter:
    def __init__(self, url: str | None = None, session: Any = None, clock: Callable[[], float] = time.time):
        self.url = url if url is not None else os.environ.get("DISCORD_WEBHOOK_URL", "")
        self.session = session if session is not None else requests.Session()
        self._clock = clock
        self._last: dict[str, float] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def send(self, text: str, key: str | None = None, cooldown_s: float = 0.0) -> bool:
        """Post a message. With key, skip it if the same key was sent less than cooldown_s ago."""
        if not self.enabled:
            return False
        now = self._clock()
        if key is not None and now - self._last.get(key, -1e18) < cooldown_s:
            return False
        try:
            resp = self.session.post(self.url, json={"content": f"**Monte Carlo Casino** | {text}"[:1900]}, timeout=10)
            ok = resp.status_code < 300
        except Exception as exc:
            log.warning("discord alert failed: %s", type(exc).__name__)     # its text holds the secret address
            return False
        if not ok:
            log.warning("discord alert refused: HTTP %s", resp.status_code)
        if ok and key is not None:
            self._last[key] = now
        return ok
