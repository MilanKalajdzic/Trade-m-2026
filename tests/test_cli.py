import pytest

import bot


@pytest.fixture(autouse=True)
def no_round_env(monkeypatch):
    monkeypatch.delenv("TRADEM_ROUND", raising=False)


@pytest.mark.parametrize("argv,expected", [
    (["backtest"], "elimination"),
    (["backtest", "--round", "final"], "final"),
    (["--round", "final", "backtest"], "final"),
    (["--round", "final", "advise", "--round", "elimination"], "elimination"),
    (["watch", "--round", "final", "--auto"], "final"),
    (["signal", "--round", "final"], "final"),
])
def test_round_works_before_or_after_the_command(argv, expected):
    assert bot.build_parser().parse_args(argv).round == expected


@pytest.mark.parametrize("argv", [
    ["demo"], ["demo", "--optimizer"], ["postmortem"], ["signal"], ["backtest"], ["selftest"], ["selftest", "--live", "--short"], ["pricecheck"], ["record"], ["leaderboard"], ["valuationcheck"], ["loans"], ["discover"], ["status"], ["field"], ["advise"],
    ["rebalance", "--eth", "1"], ["short", "--coin", "ETH", "--weight", "0.5"], ["cover"], ["watch"],
    ["watch", "--strategy", "optimizer", "--auto"],
])
def test_every_command_parses(argv):
    args = bot.build_parser().parse_args(argv)
    assert callable(args.fn) and args.round == "elimination"


def test_bad_round_is_rejected():
    with pytest.raises(SystemExit):
        bot.build_parser().parse_args(["backtest", "--round", "semifinal"])


def test_watch_defaults_to_the_bellman_controller(monkeypatch):
    monkeypatch.delenv("TRADEM_STRATEGY", raising=False)
    args = bot.build_parser().parse_args(["watch"])
    assert args.strategy == "bellman" and args.interval is None and args.goal_rank is None
    assert bot.build_parser().parse_args(["watch", "--strategy", "lockin"]).strategy == "lockin"
    monkeypatch.delenv("TRADEM_LOAN_CORRECTION", raising=False)
    assert bot.build_parser().parse_args(["watch"]).loan_correction == "on"
    assert bot.build_parser().parse_args(["watch", "--loan-correction", "off"]).loan_correction == "off"


def test_roll_test_option():
    args = bot.build_parser().parse_args(["watch", "--direction", "short", "--roll-test"])
    assert args.roll_test == 22.0 and args.direction == "short"
    assert bot.build_parser().parse_args(["watch"]).roll_test is None


def test_watch_defaults_to_short(monkeypatch):
    monkeypatch.delenv("TRADEM_DIRECTION", raising=False)
    assert bot.build_parser().parse_args(["watch"]).direction == "short"
    monkeypatch.setenv("TRADEM_DIRECTION", "long")
    assert bot.build_parser().parse_args(["watch"]).direction == "long"


def test_status_message():
    msg = bot._status_message(1_012_345.678, -0.95, "short", 0.913, 20, 2, 59, "elimination", 50.4)
    assert msg == ("Status: $1,012,345.68 (+1.23%), short (ETH -95%), chance of the top 20 91.3%, "
                   "leaderboard #2/59 (shown with our short's cash, not its debt), 50h left in the elimination.")
    msg = bot._status_message(1_000_000.0, 0.0, "cash", float("nan"), 1, None, None, "final", -1.0)
    assert "chance of 1st place n/a" in msg and "rank unknown" in msg and "the final is over" in msg
    assert bot.build_parser().parse_args(["watch"]).status_every == 4.0
