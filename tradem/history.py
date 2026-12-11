"""Our own copy of the full leaderboard over time.

The platform's leaderboard history (GET /ui/api/ranking/timeline) only holds the top 5
teams, but the live leaderboard (GET /ui/api/ranking) lists every team with its latest
valuation. The platform revalues everyone every 10 minutes, so saving each new valuation
of the live leaderboard gives the full history the position estimator needs.

Each line of logs/ranking_history.jsonl is one snapshot in the platform's own format:
  {"createdAt": "...", "snapshot": [{"id", "name", "latestBaseCurrencyBalance"}, ...]}
It is stamped with the platform's valuation time (the newest createdAt in its history), so
our snapshots line up with the real valuation moments.

Keep `watch` or `record` running: history only exists for the time the recorder was on.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from .client import iso_utc
from .exposure import parse_iso

DEFAULT_PATH = os.path.join("logs", "ranking_history.jsonl")


def _key(snapshot: list[dict]) -> str:
    return json.dumps(sorted((str(x["id"]), str(x["latestBaseCurrencyBalance"])) for x in snapshot))


class RankingRecorder:
    def __init__(self, client: Any, path: str = DEFAULT_PATH):
        self.client = client
        self.path = path
        self.last_stamp: str | None = None
        self.last_key: str | None = None
        self.platform_stamp: str | None = None   # newest valuation time the platform reported
        if os.path.exists(path):
            last = None
            with open(path) as fh:
                for line in fh:
                    if line.strip():
                        last = line
            if last:
                try:
                    rec = json.loads(last)
                    self.last_stamp, self.last_key = rec["createdAt"], _key(rec["snapshot"])
                except (ValueError, KeyError):
                    pass

    def poll(self, now: datetime | None = None) -> dict | None:
        """Save the leaderboard if the platform has revalued since the last save. Returns the record."""
        now = now or datetime.now(timezone.utc)
        ranking = self.client.ranking()
        if not ranking:
            return None
        snapshot = [{"id": str(e.get("id")), "name": e.get("name"),
                     "latestBaseCurrencyBalance": e.get("latestBaseCurrencyBalance", e.get("balance"))}
                    for e in ranking if isinstance(e, dict) and e.get("id") is not None]
        key = _key(snapshot)
        stamp = None
        try:
            stamps = [str(x["createdAt"]) for x in self.client.ranking_timeline(now - timedelta(minutes=30), now)
                      if isinstance(x, dict) and x.get("createdAt")]
            stamp = max(stamps, key=parse_iso) if stamps else None
        except Exception:
            stamp = None
        if stamp is not None:
            self.platform_stamp = stamp
        if stamp is None:
            # No platform time stamp: save when values change, or every 10 minutes.
            if key == self.last_key and self.last_stamp and (now.timestamp() - parse_iso(self.last_stamp)) < 600:
                return None
            stamp = iso_utc(now)
        elif key == self.last_key:
            # Same values as last time. Either nothing changed, or (seen live) the platform has
            # stamped a new valuation but the leaderboard still shows the previous values for up
            # to a minute. Wait for the new values instead of saving stale ones under a new time.
            return None
        record = {"createdAt": stamp, "snapshot": snapshot}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a") as fh:
            fh.write(json.dumps(record) + "\n")
        self.last_stamp, self.last_key = stamp, key
        return record


def stamp_gap_minutes(recorder: Any, now: datetime | None = None) -> float | None:
    """Minutes since the newest valuation we know of (the platform's stamp, else our last save)."""
    stamp = getattr(recorder, "platform_stamp", None) or getattr(recorder, "last_stamp", None)
    if not stamp:
        return None
    now = now or datetime.now(timezone.utc)
    return (now.timestamp() - parse_iso(stamp)) / 60.0


def load_history(path: str, start: datetime, end: datetime) -> list[dict]:
    """Saved snapshots between start and end, in the platform's timeline format."""
    if not path or not os.path.exists(path):
        return []
    t0, t1 = start.timestamp(), end.timestamp()
    out = []
    with open(path) as fh:
        for line in fh:
            try:
                rec = json.loads(line)
                if t0 <= parse_iso(rec["createdAt"]) <= t1:
                    out.append(rec)
            except (ValueError, KeyError, TypeError):
                continue
    return out
