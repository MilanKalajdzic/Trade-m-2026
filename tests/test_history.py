from datetime import datetime, timedelta, timezone

import numpy as np

from tradem import engine
from tradem.history import RankingRecorder, load_history
from tradem.market import Coinbase


class Board:
    """Live leaderboard with every team, but a history that only has the top 5 (like the platform)."""

    def __init__(self, n=41):
        self.values = {f"t{i}": 1_000_000.0 for i in range(n)}
        self.stamp = "2026-12-05T05:10:09.221Z"
        self.timeline_ok = True

    def ranking(self):
        top = sorted(self.values.items(), key=lambda kv: -kv[1])
        return [{"id": k, "name": k.upper(), "latestBaseCurrencyBalance": str(v)} for k, v in top]

    def ranking_timeline(self, start, end):
        if not self.timeline_ok:
            raise RuntimeError("timeline down")
        return [{"createdAt": self.stamp, "snapshot": self.ranking()[:5]}]


def test_saves_once_per_valuation(tmp_path):
    board = Board()
    rec = RankingRecorder(board, str(tmp_path / "h.jsonl"))
    assert rec.poll() is not None
    assert rec.poll() is None                         # same valuation: nothing new
    board.stamp = "2026-12-05T05:20:09.000Z"
    board.values["t3"] = 1_010_000.0
    saved = rec.poll()
    assert saved["createdAt"] == board.stamp and len(saved["snapshot"]) == 41


def test_resaves_when_values_change_under_the_same_stamp(tmp_path):
    board = Board()
    rec = RankingRecorder(board, str(tmp_path / "h.jsonl"))
    rec.poll()
    board.values["t1"] = 990_000.0                    # ranking caught up after the stamp appeared
    assert rec.poll() is not None


def test_survives_restart_without_duplicates(tmp_path):
    board = Board()
    path = str(tmp_path / "h.jsonl")
    RankingRecorder(board, path).poll()
    assert RankingRecorder(board, path).poll() is None


def test_without_platform_stamp_saves_on_change(tmp_path):
    board = Board()
    board.timeline_ok = False
    rec = RankingRecorder(board, str(tmp_path / "h.jsonl"))
    assert rec.poll() is not None
    assert rec.poll() is None
    board.values["t0"] = 1_000_500.0
    assert rec.poll() is not None


def test_field_sees_every_recorded_team(tmp_path):
    board = Board(n=12)
    path = str(tmp_path / "h.jsonl")
    rec = RankingRecorder(board, path)
    base = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    rng = np.random.default_rng(0)
    btc = 44_000 * np.cumprod(1 + rng.normal(0, 0.003, 20))
    for k in range(20):
        t = base + timedelta(minutes=10 * k)
        board.stamp = t.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        for i, team in enumerate(board.values):
            w = (i % 3) / 2.0                       # 0%, 50% or 100% in BTC
            board.values[team] = 1_000_000.0 * (1 + w * (btc[k] / btc[0] - 1))
        rec.poll(now=t)
    loaded = load_history(path, base - timedelta(minutes=1), base + timedelta(hours=4))
    assert len(loaded) == 20 and all(len(r["snapshot"]) == 12 for r in loaded)

    class FakeCoinbase(Coinbase):
        def closes(self, coin, start, end, granularity=60):
            t = np.array([(base + timedelta(minutes=10 * k)).timestamp() for k in range(20)])
            return t, (btc if coin == "BTC" else btc / 30)

    field = engine.build_field(board, FakeCoinbase(), hours=4, now=base + timedelta(hours=3.2), history_path=path)
    assert len(field.exposures) == 12                # not just the platform's top 5
    totals = sorted(round(e.total, 1) for e in field.exposures)
    assert totals[0] == 0.0 and totals[-1] == 1.0


def test_stale_values_under_a_new_stamp_are_not_saved(tmp_path):
    """Live behaviour: the new valuation time appears before the leaderboard shows the new values."""
    board = Board()
    rec = RankingRecorder(board, str(tmp_path / "h.jsonl"))
    rec.poll()
    board.stamp = "2026-12-05T05:20:09.000Z"          # new time, leaderboard not updated yet
    assert rec.poll() is None
    board.values["t5"] = 1_004_000.0                  # now the new values arrive
    saved = rec.poll()
    assert saved["createdAt"] == board.stamp
    assert any(x["latestBaseCurrencyBalance"] == "1004000.0" for x in saved["snapshot"])
