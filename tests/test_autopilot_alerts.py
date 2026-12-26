import pytest

import bot

from tests.fakes import FakeResponse, FakeSession
from tradem.alerts import Alerter
from tradem.autopilot import Settings, decide, sleep_seconds
from tradem.tournament import Allocation

ETH = Allocation("ETH 100%", 0.0, 1.0)
SHORT = Allocation("Short ETH 50%", 0.0, -0.5)
AUTO = Settings(auto=True, allow_short=True)


def test_midnight_guard_comes_first():
    assert decide(ETH, 0.5, True, 15, 999, AUTO).kind == "cover"
    assert decide(ETH, 0.5, True, 15, 999, Settings()).kind == "alert"           # advice only: warn
    assert decide(ETH, 0.5, True, 15, 999, Settings(auto_cover=True)).kind == "cover"


@pytest.mark.parametrize("best,gain,has_loan,mins,since,expected", [
    (ETH, 0.02, False, 600, 999, "none"),                 # not enough edge
    (ETH, 0.10, False, 600, 10, "none"),                  # cooldown
    (ETH, 0.10, False, 600, 999, "rebalance"),
    (ETH, 0.10, True, 600, 999, "cover_then_rebalance"),
    (SHORT, 0.10, False, 600, 999, "open_short"),
    (SHORT, 0.10, False, 60, 999, "none"),                # too close to midnight for a new short
    (SHORT, 0.10, True, 600, 999, "none"),                # one loan at a time
])
def test_decide(best, gain, has_loan, mins, since, expected):
    assert decide(best, gain, has_loan, mins, since, AUTO).kind == expected


def test_no_shorts_unless_allowed():
    assert decide(SHORT, 0.5, False, 600, 999, Settings(auto=True)).kind == "none"


def test_sleep_wakes_up_for_the_guard():
    assert sleep_seconds(600, False, 30, 20) == 600
    assert sleep_seconds(600, True, 25, 20) == pytest.approx(305)    # wake 5 min from now
    assert sleep_seconds(600, True, 10, 20) == 60                    # inside the window: retry each minute
    assert sleep_seconds(600, True, 300, 20) == 600


def test_alerter_posts_and_dedupes():
    t = [0.0]
    session = FakeSession(lambda m, u, k: FakeResponse(204, None))
    alerter = Alerter("https://discord.example/webhook", session=session, clock=lambda: t[0])
    assert alerter.send("hello", key="k", cooldown_s=60)
    assert not alerter.send("hello again", key="k", cooldown_s=60)
    t[0] = 61
    assert alerter.send("later", key="k", cooldown_s=60)
    assert len(session.calls) == 2
    assert session.calls[0][2]["json"]["content"].endswith("hello")


def test_alerter_is_silent_without_url_and_never_raises():
    assert not Alerter("").send("x")

    def boom(m, u, k):
        raise ConnectionError("down")
    assert not Alerter("https://x", session=FakeSession(boom)).send("x")


def test_already_in_position_is_not_a_trade():
    plan = Allocation("ETH until $1,002,500, then cash", 0.0, 1.0, lock_at=1_002_500.0)
    act = decide(plan, 0.3, False, 600, 999, AUTO, current=Allocation("Hold (current)", 0.0, 0.995))
    assert act.kind == "none" and "plan" in act.reason


def test_urgent_gain_skips_the_cooldown():
    assert decide(Allocation("Cash", 0.0, 0.0), 0.40, False, 600, 5, AUTO).kind == "rebalance"
    assert decide(Allocation("Cash", 0.0, 0.0), 0.08, False, 600, 5, AUTO).kind == "none"


SECRET = "https://discord.example/api/webhooks/123/very-secret-token"


def test_a_failed_alert_is_logged_without_the_secret_address(caplog):
    """The webhook address is a password: anyone who has it can post. Consoles get pasted into chats."""
    def refused(m, u, k):
        raise ConnectionError(f"Max retries exceeded with url: {u}")
    assert not Alerter(SECRET, session=FakeSession(refused)).send("x")
    assert not Alerter(SECRET, session=FakeSession(lambda m, u, k: FakeResponse(404, None))).send("x")
    assert "ConnectionError" in caplog.text and "404" in caplog.text
    assert "secret-token" not in caplog.text


@pytest.mark.parametrize("alerter, warning", [
    (Alerter(""), "DISCORD IS OFF"),
    (Alerter(SECRET, session=FakeSession(lambda m, u, k: FakeResponse(404, None))), "DISCORD DOES NOT WORK"),
    (Alerter(SECRET, session=FakeSession(lambda m, u, k: FakeResponse(204, None))), None),
])
def test_start_warns_when_nobody_will_get_the_alerts(alerter, warning, capsys):
    bot._announce_start(alerter, "Watch started.")
    out = capsys.readouterr().out
    assert (warning in out and "DISCORD_WEBHOOK_URL" in out) if warning else out == ""
    assert "secret-token" not in out


@pytest.mark.parametrize("strategy", ["bellman", "lockin", "optimizer"])
def test_every_watch_mode_warns_at_start_without_a_webhook(strategy, monkeypatch, tmp_path, capsys):
    from tests.test_bellman import IdleField
    from tests.test_watch import run_cycles
    monkeypatch.setattr(bot, "Alerter", lambda *a, **k: Alerter(""))
    monkeypatch.setattr(bot, "_context", lambda cb: bot.engine.fallback_context())
    monkeypatch.setattr(bot, "_advise_once", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("not under test")))
    run_cycles(monkeypatch, tmp_path, IdleField(fee=0.001), [lambda p: None], argv_extra=["--strategy", strategy])
    assert capsys.readouterr().out.count("DISCORD IS OFF") == 1
