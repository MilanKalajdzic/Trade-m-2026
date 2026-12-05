import numpy as np

from tradem.checks import compare_with_market, implied_prices, last_live_trade, tie_order


def entry(i, name, value="1000000"):
    return {"id": f"id{i:02d}", "name": name, "latestBaseCurrencyBalance": value}


def test_tie_order_detects_alphabetical_and_unknown():
    board = [entry(9, "Zeta", "1010000"), entry(3, "alpha"), entry(1, "Beta"), entry(2, "gamma"), entry(0, "Omega", "999000")]
    assert "name A-Z" in tie_order(board)["rule"]
    board = [entry(3, "gamma"), entry(1, "alpha"), entry(2, "beta")]
    assert "none of name/id" in tie_order(board)["rule"]
    assert tie_order([entry(1, "a"), entry(2, "b", "5")])["rule"].startswith("not enough")


def test_implied_prices_and_spike_detection():
    # We hold $500k and 11 BTC. Valuations at three snapshots; the second used a +1.05% price.
    t0 = 1_765_000_000
    recs = []
    for k, price in enumerate([45_000.0, 45_472.5, 45_010.0]):
        stamp = np.datetime64(t0 + 600 * k, "s")
        recs.append({"createdAt": f"{stamp}Z", "snapshot": [
            {"id": "us", "name": "Us", "latestBaseCurrencyBalance": str(500_000 + 11 * price)},
            {"id": "x", "name": "X", "latestBaseCurrencyBalance": "1000000"}]})
    imp = implied_prices(recs, "us", 500_000, 11)
    assert [round(p) for _, p in imp] == [45_000, 45_472, 45_010]
    mt = np.array([t0 - 30 + 60 * i for i in range(25)], dtype=float)
    mp = np.full(len(mt), 45_000.0)
    res = compare_with_market(imp, mt, mp)
    assert res["snapshots"] == 3 and res["spiked"] == 1


def test_last_live_trade_skips_dry_runs_and_tests(tmp_path):
    from tradem.executor import append_trade_log
    path = str(tmp_path / "trades.csv")
    assert last_live_trade(path) is None
    append_trade_log(path, "LIVE", "BUY", "BTC", 100000, 100000, 1e-5, "ok", "chunk 5/5")
    first = last_live_trade(path)
    append_trade_log(path, "DRY", "SELL", "BTC", 1, 1, 1, "skipped")
    append_trade_log(path, "TEST", "SELL", "BTC", 1, 1, 1, "ok", "selftest")
    assert last_live_trade(path) == first


def test_implied_prices_keep_the_last_record_per_time():
    stamp = "2026-12-05T08:50:09.000Z"
    recs = [{"createdAt": stamp, "snapshot": [{"id": "us", "latestBaseCurrencyBalance": str(500_000 + 10 * 45_080.87)}]},
            {"createdAt": stamp, "snapshot": [{"id": "us", "latestBaseCurrencyBalance": str(500_000 + 10 * 44_694.53)}]}]
    imp = implied_prices(recs, "us", 500_000, 10)
    assert len(imp) == 1 and round(imp[0][1], 2) == 44_694.53
