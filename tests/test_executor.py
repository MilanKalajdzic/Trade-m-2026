import pytest

from tradem.executor import Executor, Holdings, min_rate, plan_rebalance

PRICES = {"BTC": 52_000.0, "ETH": 2_450.0}
WALLETS = {"USD": {"id": "W_USD"}, "BTC": {"id": "W_BTC"}, "ETH": {"id": "W_ETH"}}


def test_all_cash_to_all_eth_is_one_buy_of_everything():
    orders = plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1)
    assert len(orders) == 1
    o = orders[0]
    assert (o.side, o.coin, o.amount_from_source) == ("BUY", "ETH", 1_000_000.0)
    assert o.min_rate == pytest.approx(1 / (2450 * 1.0025) * 0.995)


def test_switching_coins_sells_first_then_buys_with_the_proceeds():
    eth = 1_000_000 / 2450
    orders = plan_rebalance(Holdings(0, 0, eth), PRICES, 1, 0)
    assert [(o.side, o.coin) for o in orders] == [("SELL", "ETH"), ("BUY", "BTC")]
    sold = 408.1632                                   # rounded down to the platform's 0.0001 ETH step
    assert orders[0].amount_from_source == sold
    assert orders[1].amount_from_source == pytest.approx(sold * 2450 * 0.9975, abs=0.01)


def test_small_drift_inside_the_band_does_nothing():
    v = 1_000_000
    h = Holdings(v * 0.51, v * 0.49 / PRICES["BTC"], 0)
    assert plan_rebalance(h, PRICES, 0.5, 0, band=0.02) == []


def test_target_zero_sells_the_whole_balance():
    h = Holdings(500_000, 3.0, 0)
    orders = plan_rebalance(h, PRICES, 0, 0)
    assert len(orders) == 1 and orders[0].side == "SELL" and orders[0].amount_from_source == 3.0


def test_partial_target_buys_only_the_difference():
    orders = plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0.25, 0.25)
    assert sorted(o.amount_from_source for o in orders) == [250_000.0, 250_000.0]


@pytest.mark.parametrize("btc,eth", [(-0.1, 0), (0.7, 0.5), (0, 1.5)])
def test_shorts_and_leverage_are_refused(btc, eth):
    with pytest.raises(ValueError):
        plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, btc, eth)


def test_min_rate_directions():
    assert min_rate("SELL", 100.0, fee=0.0025, slippage=0.01) == pytest.approx(100 * 0.9975 * 0.99)
    assert min_rate("BUY", 100.0, fee=0.0025, slippage=0.01) == pytest.approx(0.99 / (100 * 1.0025))
    with pytest.raises(ValueError):
        min_rate("HOLD", 100.0)


class SpyClient:
    def __init__(self):
        self.sent = []

    def rate(self, coin):
        return PRICES[coin]

    def create_transaction(self, src, dst, amount, rate):
        self.sent.append((src, dst, amount, rate))
        return {"transaction": {"state": "done"}}


def test_dry_run_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = SpyClient()
    orders = plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1)
    Executor(client, WALLETS, live=False).execute(orders)
    assert client.sent == []
    assert (tmp_path / "logs" / "trades.csv").exists()


def test_live_sends_to_the_right_wallets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = SpyClient()
    eth = 1_000_000 / 2450
    orders = plan_rebalance(Holdings(0, 0, eth), PRICES, 1, 0)
    Executor(client, WALLETS, live=True, max_chunk_usd=1e12).execute(orders)
    assert [(s, d) for s, d, _, _ in client.sent] == [("W_ETH", "W_USD"), ("W_USD", "W_BTC")]


def test_live_buy_is_capped_by_the_real_usd_balance(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = SpyClient()
    orders = plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1)
    Executor(client, WALLETS, live=True, usd_balance=lambda: 900_000.0, max_chunk_usd=1e12).execute(orders)
    assert client.sent[0][2] == pytest.approx(899_100.0)


def test_kill_switch_blocks_everything(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "STOP").write_text("")
    client = SpyClient()
    with pytest.raises(RuntimeError, match="kill switch"):
        Executor(client, WALLETS, live=True).execute(plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1))
    assert client.sent == []


def test_daily_trade_budget(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = SpyClient()
    ex = Executor(client, WALLETS, live=True, max_trades_per_day=1, max_chunk_usd=1e12)
    ex.execute(plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1))
    with pytest.raises(RuntimeError, match="budget"):
        ex.execute(plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 1, 0))
    assert len(client.sent) == 1


def test_sell_amounts_respect_the_platform_steps():
    h = Holdings(0, 1.234567891, 3.98765432)
    orders = plan_rebalance(h, PRICES, 0.0, 0.0)
    amounts = {o.coin: o.amount_from_source for o in orders}
    assert amounts == {"BTC": 1.23456, "ETH": 3.9876}


def test_big_orders_are_split_but_count_as_one_trade(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = SpyClient()
    ex = Executor(client, WALLETS, live=True, max_chunk_usd=100_000)
    ex.execute(plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1))
    amounts = [a for _, _, a, _ in client.sent]
    assert len(amounts) == 10 and sum(amounts) == pytest.approx(1_000_000) and max(amounts) <= 100_000
    assert ex.trades_today() == 1


class Guard:
    def __init__(self, ok):
        self.ok, self.reference, self.calls = ok, (lambda coin: 2450.0), 0

    def wait(self, coin, side):
        self.calls += 1
        return self.ok


def test_guard_blocks_trading_into_a_spike(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    client = SpyClient()
    with pytest.raises(RuntimeError, match="stayed away from the market"):
        Executor(client, WALLETS, live=True, guard=Guard(False)).execute(plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1))
    assert client.sent == []


def test_guard_checks_every_chunk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    guard = Guard(True)
    Executor(SpyClient(), WALLETS, live=True, guard=guard, max_chunk_usd=250_000).execute(
        plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0, 1))
    assert guard.calls == 4


def test_budget_ignores_selftests_and_loans_and_counts_split_orders_once(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from tradem.executor import append_trade_log
    for _ in range(12):   # this morning's self-tests and short test
        append_trade_log("logs/trades.csv", "LIVE", "BUY", "BTC", 1000, 1000, 1e-5, "ok", "selftest")
        append_trade_log("logs/trades.csv", "TEST", "SELL", "BTC", 0.02, 1000, 4e4, "ok", "selftest")
    append_trade_log("logs/trades.csv", "LIVE", "LOAN", "ETH", 0.0141, 20, 0, "ok", "")
    append_trade_log("logs/trades.csv", "LIVE", "REPAY", "ETH", 0.0141, 0, 0, "ok", "")
    client = SpyClient()
    ex = Executor(client, WALLETS, live=True, max_trades_per_day=2, max_chunk_usd=100_000)
    ex.execute(plan_rebalance(Holdings(1_000_000, 0, 0), PRICES, 0.5, 0))     # 5 chunks, 1 order
    assert len(client.sent) == 5
    fresh = Executor(client, WALLETS, live=True, max_trades_per_day=2)
    assert fresh.trades_today() == 1
