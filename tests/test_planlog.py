"""logs/plans.jsonl: enough to say afterwards what the controller wanted and why."""
import json
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

import bot
from tests.test_bellman import IdleField
from tests.test_watch import run_cycles
from tradem import bellman as B
from tradem.config import CET
from tradem.planlog import PlanLog, plan_row
from tradem.tournament import Competitor


def _run(monkeypatch, tmp_path, extra=()):
    """The bot buys ETH behind 30 idle teams, ETH rises 2%, and it locks in (as in test_bellman)."""
    p = IdleField(fee=0.001)
    monkeypatch.setattr(bot, "_now", lambda: datetime(2026, 12, 11, 20, 0, tzinfo=CET))
    monkeypatch.setattr(bot, "minutes_to_midnight", lambda: 240.0)
    monkeypatch.setattr(bot, "_context", lambda cb: bot.engine.fallback_context())
    monkeypatch.setattr(bot.engine, "build_field", lambda client, cb: (_ for _ in ()).throw(RuntimeError("no history")))

    def eth_up(pl):
        pl.prices["ETH"] *= 1.02
    run_cycles(monkeypatch, tmp_path, p, [eth_up, lambda pl: None, lambda pl: None],
               argv_extra=["--strategy", "bellman", *extra])
    return p


def _rows(tmp_path):
    text = (tmp_path / "logs" / "plans.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()], text


def test_the_live_loop_saves_the_plan_and_each_change_of_mind(monkeypatch, tmp_path):
    _run(monkeypatch, tmp_path)
    rows, text = _rows(tmp_path)
    plan, steps = rows[0], [r for r in rows if r["kind"] == "step"]
    assert plan["kind"] == "plan" and plan["mode"] == "LIVE" and plan["round"] == "elimination"
    assert plan["goal"] == 20 and plan["hours_left"] == 4 and plan["value"] == 1_000_000
    assert plan["held"] == "cash" and plan["best"] in ("half long", "long")
    assert set(plan["chances"]) == {"short", "half short", "cash", "half long", "long"}
    assert plan["chances"][plan["best"]] == max(plan["chances"].values())
    assert plan["field"]["teams"] == 30 and plan["field"]["cash"] == 30 and plan["bar"]["median"] == 1_000_000
    # one line per change of mind, not one a minute: buy, then lock in, then hold cash
    assert [(s["action"], s["held"], s["target"]) for s in steps] == [
        ("switch", "cash", plan["best"]), ("switch", plan["best"], "cash"), ("hold", "cash", "cash")]
    assert all(s["reason"] for s in steps)
    assert "Idle" not in text and "T1" not in text and "ACC" not in text          # no team names or ids


def test_a_run_that_does_not_trade_says_so(monkeypatch, tmp_path):
    p = IdleField(fee=0.001)
    log = PlanLog(str(tmp_path), "advice only")
    log.step(B.LiveStep("switch", 1.0, 0.0, "cash -> long"), p.prices["ETH"], 1e6)
    row = json.loads((tmp_path / "plans.jsonl").read_text())
    assert row["mode"] == "advice only" and row["target"] == "long"


def test_a_step_held_back_is_written_with_the_reason(tmp_path):
    log, step = PlanLog(str(tmp_path), "LIVE"), B.LiveStep("switch", 1.0, 0.0, "cash -> long")
    for _ in range(3):
        log.step(step, 1500.0, 1e6)
        log.step(step, 1500.0, 1e6, held_back="paused after an error")
    rows = [json.loads(x) for x in (tmp_path / "plans.jsonl").read_text().splitlines()]
    assert [r.get("held_back") for r in rows] == [None, "paused after an error"]         # each said once


def test_a_plan_file_that_cannot_be_written_never_stops_a_trade(monkeypatch, tmp_path, capsys):
    (tmp_path / "logs" / "plans.jsonl").mkdir(parents=True)                    # a folder in its place
    p = _run(monkeypatch, tmp_path)
    assert p.bal["ETH"] < 0.001 and p.bal["USD"] > 1_000_000                   # bought, sold, ahead
    assert "Error" not in capsys.readouterr().out


def test_the_row_describes_the_field_and_the_bar(tmp_path):
    def team(we, wb=0.0, value=1e6):
        return Competitor("secret-id", "Secret name", value, wb, we)
    field = [team(0.0), team(0.01), team(0.9), team(0.3, 0.6, 1.1e6), team(-0.9)]
    m = np.linspace(-0.1, 0.1, 3000)
    plan = SimpleNamespace(exposures=B.EXPOSURES, chances=lambda v, p: np.array([0.1, 0.2, 0.3, float("nan"), 0.5]))
    row = plan_row(plan, 1e6, 1500.0, held=2, best=4, goal=3, hours=10, field=field, m=m, cut=1e6 * np.exp(m),
                   rank=4, teams=6, vol_day=0.047)
    json.dumps(row, allow_nan=False)                                           # valid JSON even with a nan chance
    assert row["field"] == {"teams": 5, "cash": 2, "long": 2, "short": 1, "above_us": 1,
                            "average_eth": pytest.approx(0.062), "average_btc": pytest.approx(0.12)}
    bar = row["bar"]
    assert bar["if_eth_falls"] < bar["if_eth_flat"] < bar["if_eth_rises"]      # a field that follows ETH
    assert row["chances"]["half long"] is None and row["best"] == "long"
    assert plan_row(plan, 1e6, 1500.0, held=2, best=4, goal=3, hours=10, field=[], m=m, cut=None, rank=None,
                    teams=1, vol_day=0.047)["bar"] is None                     # fewer teams than the goal
