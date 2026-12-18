"""Tell a person what happened, and tell a watchdog that anything happened at all.

Two channels, both optional and both configured from the environment:

- Telegram (TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID): one message per run that
  submitted, failed or warned about something.
- A dead-man's switch (HEALTHCHECK_URL, healthchecks.io-style): pinged at the
  end of every run, at <url>/fail when the run failed. The watchdog alerts when
  the pings stop, which is the one failure no run can report itself.

Nothing here raises: an alert that cannot be sent must never fail a run or
stand between a lineup and its submit.
"""

import os
import urllib.parse
from urllib.request import Request, urlopen

TIMEOUT = 10
TELEGRAM_LIMIT = 4000  # the API's cap is 4096 characters
ICONS = {"submitted": "✅", "warning": "⚠️", "failed": "❌"}


def _send(req):
    try:
        urlopen(req, timeout=TIMEOUT)
        return True
    except Exception as exc:  # noqa: BLE001 - alerts are best effort by design
        print(f"notify: could not reach {urllib.parse.urlsplit(req.full_url).netloc}: {exc}")
        return False


def telegram(text):
    """Send text to the configured chat. Returns whether it was sent."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not (token and chat):
        return False
    body = urllib.parse.urlencode({
        "chat_id": chat, "text": text[:TELEGRAM_LIMIT],
        "disable_web_page_preview": "true",
    }).encode()
    return _send(Request(f"https://api.telegram.org/bot{token}/sendMessage",
                         data=body, method="POST"))


def heartbeat(ok):
    """Ping the dead-man's switch. Returns whether it was reached."""
    url = os.environ.get("HEALTHCHECK_URL", "").strip().rstrip("/")
    if not url:
        return False
    return _send(Request(url if ok else url + "/fail", method="GET"))


def summary(events):
    """One message from (league_key, level, text) events, grouped by league."""
    by_league = {}
    for key, level, text in events:
        by_league.setdefault(key, []).append(f"{ICONS.get(level, '•')} {text}")
    blocks = [key + "\n" + "\n".join(lines) for key, lines in by_league.items()]
    return "mantra-agent\n\n" + "\n\n".join(blocks)
