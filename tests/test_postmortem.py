"""A made-up final where every answer is known: short through a fall, cash, then long through a rise."""
import csv
import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from tradem import postmortem as P
from tradem.config import CET, VALUATION_LAG_S

START = datetime(2026, 12, 14, 0, 0, tzinfo=CET)
END = START + timedelta(days=5)
SHORT_AT, COVER_AT, LONG_AT = 6.0, 30.0, 60.0          # hours into the round
COINS = 640.0


def eth_path(hours):
    """1500, down to 1350 at hour 30, flat to hour 60, up to 1620 at the end."""
    return np.interp(hours, [0, 6, 30, 60, 120], [1500, 1500, 1350, 1350, 1620])


def prices(coin, times):
    return eth_path((np.asarray(times, float) - START.timestamp()) / 3600.0) * (30.0 if coin == "BTC" else 1.0)


@pytest.fixture
def logs(tmp_path):
    fee = 0.001
    cash, eth, debt = 1_000_000.0, 0.0, 0.0
    rows, loans, events = [], [], []

    def row(h, side, amount, detail="id 123-secret"):
        t = (START + timedelta(hours=h)).astimezone(timezone.utc)
        rows.append([t.isoformat(), "LIVE", side, "ETH", f"{amount:.8f}", "0", "0", "ok", detail])
    # short: borrow and sell, cover with 1% interest added overnight, then all in long
    p = float(eth_path(SHORT_AT)); cash += COINS * p * (1 - fee) - 0.002 * COINS * p; debt = COINS
    row(SHORT_AT, "LOAN", COINS); row(SHORT_AT + 0.01, "SELL", COINS); events.append((SHORT_AT, cash, eth))
    owed = COINS * 1.01
    loans.append({"time": (START + timedelta(hours=26)).isoformat(), "loan": "L1", "coin": "ETH", "added": COINS * 0.01})
    p = float(eth_path(COVER_AT)); cash -= owed * p / (1 - fee); row(COVER_AT, "BUY", owed * p / (1 - fee))
    row(COVER_AT + 0.01, "REPAY", owed); events.append((COVER_AT, cash, eth))
    p = float(eth_path(LONG_AT)); eth = cash * (1 - fee) / p; long_usd = cash
    for k in range(1, 11):                 # split in 10: the executor logs the whole order's amount on every row
        row(LONG_AT + k / 600, "BUY", long_usd, f"chunk {k}/10 | id 123-secret")
    events.append((LONG_AT, 0.0, eth))
    rows.append([START.isoformat(), "DRY", "BUY", "ETH", "999999", "0", "0", "ok", ""])     # must be ignored
    with open(tmp_path / "trades.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["time", "mode", "side", "coin", "amount_from_source", "usd_notional", "min_rate", "status", "detail"])
        w.writerows(rows)
    (tmp_path / "loans.jsonl").write_text("\n".join(json.dumps(x) for x in loans))
    with open(tmp_path / "ranking_history.jsonl", "w") as fh:
        for i in range(int(120 * 6)):
            h = i / 6.0
            when = START + timedelta(hours=h)
            c, e = 1_000_000.0, 0.0
            for at, c1, e1 in events:
                if h * 3600 + VALUATION_LAG_S >= at * 3600:       # the platform values us a minute after the stamp
                    c, e = c1, e1
            px = float(prices("ETH", [when.timestamp() + VALUATION_LAG_S])[0])
            board = {"us": c + e * px * 0.999, "idle": 1_000_000.0, "a": 1e6 * (1 + 0.0010 * h), "b": 1e6 * (1 + 0.0008 * h),
                     "c": 1e6 * (1 + 0.0002 * h), "d": 1e6 * (1 - 0.0005 * h)}
            snap = [{"id": k, "name": "Monte Carlo Casino" if k == "us" else f"Rival {k}",
                     "latestBaseCurrencyBalance": f"{v:.2f}"} for k, v in board.items()]
            fh.write(json.dumps({"createdAt": when.astimezone(timezone.utc).isoformat(), "snapshot": snap}) + "\n")
    return tmp_path, eth, long_usd


def test_values_positions_and_costs_are_recovered(logs):
    folder, eth_held, long_usd = logs
    r = P.analyse(str(folder), START, END, prices)
    # The leaderboard showed us near $1.95M while short; the report must not.
    assert r.value.max() < 1.35e6 and abs(np.diff(r.value)).max() < 20_000
    assert [s["position"] for s in r.segments] == ["cash", "short", "cash", "long"]
    assert r.segments[1]["eth_move"] == pytest.approx(-0.10, abs=0.005)
    assert r.segments[1]["change"] > 0.07 and r.segments[3]["change"] == pytest.approx(0.20, abs=0.01)
    assert r.value[-1] == pytest.approx(eth_held * r.eth[-1] * 0.999, rel=1e-3)
    assert r.teams == 6 and r.rank[-1] == 1 and r.rank[0] == 1
    c = r.costs
    assert c["orders"] == 3 and c["loans"] == 1                       # a split order is one order
    sold, bought = COINS * 1500, COINS * 1.01 * 1350 / 0.999
    assert c["traded"] == pytest.approx(sold + bought + long_usd, rel=1e-3)
    assert c["loan_fee"] == pytest.approx(P.LOAN_FEE * COINS * 1500, rel=1e-3)
    assert c["interest"] == pytest.approx(COINS * 0.01 * r.eth[-1], rel=1e-3)


def test_report_reads_well_and_names_nobody(logs):
    folder, *_ = logs
    text = P.render(P.analyse(str(folder), START, END, prices), START)
    assert "Finished **1 of 6**" in text and "| short |" in text and "Loan fees" in text
    assert not any(word in text for word in ("Rival a", "idle", "secret", "L1", "Monte Carlo"))
    assert "Buying ETH when the round opened and holding it would have made +7.7%" in text
    assert text.count("\n| 5 (") == 1 and "| 6 (" not in text          # five days, no more


def test_missing_logs_and_unknown_team_say_so(logs, tmp_path):
    folder, *_ = logs
    with pytest.raises(RuntimeError, match="no leaderboard recorded"):
        P.analyse(str(tmp_path / "nowhere"), START, END, prices)
    with pytest.raises(RuntimeError, match="not on the recorded leaderboard"):
        P.analyse(str(folder), START, END, prices, team="Somebody else")


def test_a_recording_that_starts_late_says_so(logs):
    folder, *_ = logs
    path = folder / "ranking_history.jsonl"
    path.write_text("\n".join(path.read_text().splitlines()[int(20 * 6):]))          # first 20 hours missing
    text = P.render(P.analyse(str(folder), START, END, prices), START)
    assert "Our records start on Mon Dec 14 20:00" in text
    last = float(eth_path(119 + 5 / 6 + VALUATION_LAG_S / 3600))                      # the 23:50 valuation
    opened, recorded = last / 1500 * 0.999**2 - 1, last / float(eth_path(20.0)) * 0.999**2 - 1
    assert f"when the round opened and holding it would have made {opened:+.1%}" in text
    assert f"when our records start, {recorded:+.1%}" in text


def test_a_position_opened_between_valuations_gets_its_own_result(logs):
    """The first segment is cash until the trade: it must not be credited with the coin's move after it."""
    folder, *_ = logs
    r = P.analyse(str(folder), START, END, prices)
    assert r.segments[0]["change"] == pytest.approx(0.0, abs=1e-6)
    whole = np.prod([1 + s["change"] for s in r.segments])
    assert whole == pytest.approx(r.value[-1] / r.value[0], rel=1e-9)            # nothing lost between stretches


def test_rare_podium_visits_are_counted_not_rounded_to_zero():
    t = START.timestamp() + 600.0 * np.arange(668)
    rank = np.full(668, 40); rank[[1, 4]] = 3
    ones = np.full(668, 1e6)
    r = P.Report(t, ones, rank, ones, ones / 1000, 71, [1e6] * 3, 1000.0, [],
                 {"orders": 0, "traded": 0, "spread": 0, "loans": 0, "loan_fee": 0, "interest": 0})
    assert "in the top three at 2 of 668 valuations, the last time on Mon Dec 14 00:40" in P.render(r, START)
