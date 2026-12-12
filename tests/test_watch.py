"""The lock-in watch loop end to end, against the fake platform from the self-test tests."""
from datetime import datetime

import pytest

import bot
from tests.test_selftest import FakePlatform
from tradem.config import CET

# The loop moves on to the next round once a round has ended, so the tests run at a fixed time in
# the middle of the elimination instead of today's date.
IN_ROUND = datetime(2026, 12, 9, 12, 0, tzinfo=CET)


def run_cycles(monkeypatch, tmp_path, platform, steps, market=None, direction=None, argv_extra=()):
    """Run watch --auto --live; steps[i](platform) is applied after cycle i; stop after the last."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TRADEM_ACCOUNT_ID", raising=False)
    monkeypatch.setattr(bot.engine, "make_client", lambda: platform)

    class FakeCoinbase:
        def __init__(self, timeout=5):
            pass

        def spot(self, coin):
            return (market or platform.prices)[coin]
    monkeypatch.setattr(bot, "Coinbase", FakeCoinbase)
    monkeypatch.setattr(bot, "_MARKET", None)          # do not reuse a market price source from another test
    if getattr(bot._now, "__name__", "") == "_now":    # a test that set its own clock keeps it
        monkeypatch.setattr(bot, "_now", lambda: IN_ROUND)
    done = {"n": 0}

    def after_cycle(seconds, recorder, alerter=None):
        if done["n"] >= len(steps):
            raise KeyboardInterrupt
        steps[done["n"]](platform)
        done["n"] += 1
    monkeypatch.setattr(bot, "_sleep_recording", after_cycle)
    with pytest.raises(KeyboardInterrupt):
        strategy = [] if "--strategy" in argv_extra else ["--strategy", "lockin"]
        argv = ["watch", "--auto", "--live"] + strategy + (["--direction", direction] if direction else []) \
            + list(argv_extra)
        bot.cmd_watch(bot.build_parser().parse_args(argv))


def test_buys_eth_at_the_start_then_locks_in_above_one_million(monkeypatch, tmp_path):
    p = FakePlatform(fee=0.001)

    def eth_up(pl):
        pl.prices["ETH"] *= 1.006
    run_cycles(monkeypatch, tmp_path, p, [eth_up, lambda pl: None], direction="long")
    assert p.bal["ETH"] < 0.001                       # sold everything
    assert p.bal["USD"] > 1_000_000                   # locked in above the idle teams' wall


def test_a_platform_spike_does_not_trigger_the_lock(monkeypatch, tmp_path):
    p = FakePlatform(fee=0.001)
    market = dict(p.prices)                           # Coinbase stays put

    def spike(pl):
        pl.prices["ETH"] = market["ETH"] * 1.0105      # platform alone jumps 1.05%
    run_cycles(monkeypatch, tmp_path, p, [spike], market=market, direction="long")
    assert p.bal["ETH"] > 700                         # still holding: the spike was ignored
