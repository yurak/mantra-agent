"""Alerts, offline: urlopen is replaced, so nothing leaves the machine."""

import pathlib
import sys
import urllib.parse

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mantra import notify  # noqa: E402


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req)

        class R:
            status = 200

            def read(self):
                return b"{}"
        return R()
    monkeypatch.setattr(notify, "urlopen", fake_urlopen)
    for var in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "HEALTHCHECK_URL"):
        monkeypatch.delenv(var, raising=False)
    return calls


def test_noop_without_env(sent):
    assert notify.telegram("hi") is False
    assert notify.heartbeat(True) is False
    assert sent == []


def test_telegram_posts_to_the_chat(sent, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    assert notify.telegram("lineup set") is True
    req = sent[0]
    assert req.full_url == "https://api.telegram.org/bot123:abc/sendMessage"
    body = urllib.parse.parse_qs(req.data.decode())
    assert body["chat_id"] == ["42"] and body["text"] == ["lineup set"]


def test_heartbeat_hits_success_and_fail_endpoints(sent, monkeypatch):
    monkeypatch.setenv("HEALTHCHECK_URL", "https://hc-ping.com/uuid/")
    notify.heartbeat(True)
    notify.heartbeat(False)
    assert [r.full_url for r in sent] == ["https://hc-ping.com/uuid",
                                         "https://hc-ping.com/uuid/fail"]


def test_summary_groups_by_league():
    text = notify.summary([
        ("ipswich-785", "submitted", "round 12: 3-4-3, confirmed"),
        ("bologna-748", "failed", "SUBMIT FAILED"),
        ("ipswich-785", "warning", "FFS page stale"),
    ])
    lines = text.splitlines()
    assert lines.index("ipswich-785") < lines.index("bologna-748")
    assert "✅ round 12: 3-4-3, confirmed" in text
    assert "⚠️ FFS page stale" in text
    assert "❌ SUBMIT FAILED" in text


def test_notify_swallows_network_errors(monkeypatch):
    def boom(req, timeout=None):
        raise OSError("network down")
    monkeypatch.setattr(notify, "urlopen", boom)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "c")
    monkeypatch.setenv("HEALTHCHECK_URL", "https://hc-ping.com/x")
    assert notify.telegram("x") is False
    assert notify.heartbeat(True) is False
