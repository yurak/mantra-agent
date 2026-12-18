"""run.py wiring: every exit reaches the watchdog, and with the right verdict."""

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import run  # noqa: E402
from mantra import notify, oracle  # noqa: E402


@pytest.fixture
def alerts(monkeypatch, tmp_path):
    sent = {"telegram": [], "heartbeat": []}
    monkeypatch.setattr(notify, "telegram", lambda t: sent["telegram"].append(t) or True)
    monkeypatch.setattr(notify, "heartbeat", lambda ok: sent["heartbeat"].append(ok) or True)
    monkeypatch.setattr(run, "STATE_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["run.py"])
    return sent


def test_failed_login_fails_red_and_alerts(alerts, monkeypatch):
    def no_login():
        raise SystemExit("no Mantra credentials")
    monkeypatch.setattr(oracle, "login", no_login)
    with pytest.raises(SystemExit) as exc:
        run.main()
    assert exc.value.code and "login" in str(exc.value.code)
    assert alerts["heartbeat"] == [False]
    assert len(alerts["telegram"]) == 1


def test_crash_outside_a_league_is_not_a_healthy_heartbeat(alerts, monkeypatch):
    monkeypatch.setattr(oracle, "login", lambda: object())
    monkeypatch.setattr(run, "load_leagues", lambda s, o: [{"key": "k"}])

    def interrupted(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(run, "handle", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run.main()
    assert alerts["heartbeat"] == [False]


def test_clean_run_pings_healthy_and_stays_quiet(alerts, monkeypatch):
    monkeypatch.setattr(oracle, "login", lambda: object())
    monkeypatch.setattr(run, "load_leagues", lambda s, o: [{"key": "k"}])
    monkeypatch.setattr(run, "handle", lambda *a: True)
    run.main()
    assert alerts["heartbeat"] == [True] and alerts["telegram"] == []


def test_missing_fixture_is_warned_once_per_tour(alerts):
    assert run.first_time("k", "fixture_missing", 100) is True
    assert run.first_time("k", "fixture_missing", 100) is False
    assert run.first_time("k", "fixture_missing", 101) is True
