"""Deadline oracle + submission gate.

Everything here runs on an ordinary user account. Mantra exposes the tour
deadline as a server-rendered countdown on /tours/{id}; the block only exists
while the tour accepts lineups, so its presence *is* the open/closed signal.
No admin credentials anywhere in this path.
"""

import datetime as dt
import json
import re

from . import submit_lineup as SL

# "2d 22h 48m left" / "3h 12m left" / "47m left"
_COUNTDOWN = re.compile(
    r'round-deadline-countdown"[^>]*>\s*'
    r'(?:(\d+)\s*d\s*)?(?:(\d+)\s*h\s*)?(?:(\d+)\s*m\s*)?\s*left',
    re.I | re.S,
)
_DDL_VALUE = re.compile(r'round-deadline-value"[^>]*>\s*([^<]+?)\s*<', re.S)
_MATCH_ITEM = re.compile(
    r'<div class="round-match-item.*?(?=<div class="round-match-item|\Z)', re.S)
# The class token must end here: "round-lineup-set-squad" is the *create lineup*
# button, i.e. proof of the opposite, and a prefix match reads it as "set".
_LINEUP_SET = re.compile(r'round-lineup-set(?=["\s>])')


class Broken(RuntimeError):
    """The site did not look the way this code expects.

    Raised instead of returning a state, because every such state reads as
    "nothing to do" further down, and a quiet no-op is how a round gets missed.
    """

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def fetch(sess, path):
    """GET a page, or raise Broken. Returns (final_url, body).

    An expired session does not error: it follows the redirect to the sign-in
    page and gets a 200, so the final URL is checked as well as the status.
    """
    status, final, body = sess.request("GET", path)
    if "/users/sign_in" in (final or ""):
        raise Broken(f"GET {path} landed on the sign-in page — session expired or login failed")
    if status != 200:
        raise Broken(f"GET {path} -> HTTP {status}", status=status)
    return final, body


def lineup_is_set(html, team_id):
    """Read our own lineup status straight off the tour page's fixture row.

    Far steadier than inferring from where the lineup form redirects: that lands
    on the same URL whether a lineup already exists, the round is locked, or the
    team belongs to a different account.

    Each row is host-side, a "vs" divider, then guest-side, and each side carries
    its own status block. Returns True, False, or None when our fixture is absent.
    """
    for item in _MATCH_ITEM.findall(html):
        if not re.search(rf'href="/teams/{team_id}"', item):
            continue
        host, _, guest = item.partition('class="round-match-vs')
        ours = host if re.search(rf'href="/teams/{team_id}"', host) else guest
        return bool(_LINEUP_SET.search(ours))
    return None


def login():
    creds = SL.load_credentials()
    if not creds:
        raise SystemExit(
            "no Mantra credentials — set MANTRA_EMAIL + MANTRA_PASSWORD "
            "(or MANTRA_CREDENTIALS pointing at a credentials file)"
        )
    sess = SL.Session()
    sess.login(*creds)
    return sess


def get_json(sess, path):
    _, body = fetch(sess, path)
    return json.loads(body)


def league_meta(sess, league_id):
    lg = get_json(sess, f"/api/leagues/{league_id}.json")["data"]
    m = re.match(r"/tours/(\d+)", lg.get("link") or "")
    if not m:
        raise RuntimeError(f"league {league_id}: no /tours/N link (got {lg.get('link')!r})")
    return {
        "league_id": league_id,
        "name": lg.get("name"),
        "status": lg.get("status"),
        "mantra_format": lg.get("mantra_format"),
        "last_scored_round": lg.get("round"),
        "active_tour_id": int(m.group(1)),
        # scoring context, not a constraint: defenders averaging >= max earn +5
        "min_avg_def_score": lg.get("min_avg_def_score"),
        "max_avg_def_score": lg.get("max_avg_def_score"),
    }


def candidate_tours(meta):
    """Tours worth examining, nearest first.

    league.link points at the round that is *currently* live, which is usually
    the one still accepting lineups — not the one after it. Guessing +1 skips
    the open round entirely, so both are checked and the first actionable one
    wins. Tours are created sequentially per league, so +1 covers the handover
    window right after a round locks.
    """
    return [meta["active_tour_id"], meta["active_tour_id"] + 1]


def parse_deadline(html, now=None):
    """Return (deadline_utc, human_string) or (None, None).

    Reads the countdown rather than the printed timestamp: the printed value is
    rendered in the viewer's timezone with no offset, the countdown is absolute.
    """
    m = _COUNTDOWN.search(html)
    if not m:
        return None, None
    days, hours, mins = (int(g or 0) for g in m.groups())
    # "0m left" is a round about to lock, not a missing countdown: reading it as
    # missing would make an open form look like broken markup.
    now = now or dt.datetime.now(dt.timezone.utc)
    deadline = now + dt.timedelta(days=days, hours=hours, minutes=mins)
    label = _DDL_VALUE.search(html)
    return deadline, (label.group(1) if label else None)


def tour_state(sess, tour_id, team_id, now=None):
    """Open/locked + deadline + whether our lineup already exists.

    Mirrors the site's own notifier: a team that already has a lineup for the
    tour is left alone.
    """
    state = {
        "tour_id": tour_id,
        "open": False,
        "locked": False,
        "not_started": False,
        "deadline": None,
        "deadline_label": None,
        "already_set": None,
        "belongs_to_team": False,
    }

    _, html = fetch(sess, f"/tours/{tour_id}")
    state["deadline"], state["deadline_label"] = parse_deadline(html, now=now)
    state["already_set"] = lineup_is_set(html, team_id)
    state["belongs_to_team"] = state["already_set"] is not None

    if not state["belongs_to_team"] or state["already_set"]:
        # Nothing to probe: the fixture is not ours, or the lineup is in place.
        state["not_started"] = state["deadline"] is None
        return state

    # Our fixture is here and unset. The lineup form renders when the round
    # accepts lineups AND the team is ours; a redirect means one of those is
    # false, and since no lineup exists, it is a lock or an ownership problem.
    final, _ = fetch(sess, f"/teams/{team_id}/lineups/new?tour_id={tour_id}")
    form_open = "/lineups/new" in final

    if state["deadline"] is None:
        if form_open:
            # The countdown is the only clock we have. A form that accepts a
            # lineup with no countdown on the page means the markup moved, and
            # "round not opened yet" would be repeated until the round is lost.
            raise Broken(f"tour {tour_id}: lineup form is open but no countdown "
                         "was parsed — has the tour page markup changed?")
        state["not_started"] = True
        return state

    if form_open:
        state["open"] = True
    else:
        state["locked"] = True
    return state


def first_actionable(sess, meta, team_id, now=None):
    """Walk the candidate tours and return the first one worth acting on.

    Falls back to the nearest examined tour so the caller always has something
    to report, even when nothing is due.
    """
    seen = []
    for i, tour_id in enumerate(candidate_tours(meta)):
        try:
            state = tour_state(sess, tour_id, team_id, now=now)
        except Broken as exc:
            # The next tour may simply not exist yet (the last round of a
            # season, or a league whose tours are created late). The live
            # tour must exist, so a 404 there is still a failure.
            if i > 0 and exc.status == 404:
                break
            raise
        seen.append(state)
        is_due, why = due(state, now=now)
        if is_due:
            return state, is_due, why
        # A round that is open but simply too early still outranks the next one.
        if state["open"]:
            return state, is_due, why
    state = seen[0]
    if not any(st["belongs_to_team"] for st in seen):
        # Neither tour carries our fixture. Either the round handover is not
        # where candidate_tours expects, or the fixture-row markup changed;
        # both leave this league without a lineup, so it is surfaced.
        state["fixture_missing"] = True
    return state, *due(state, now=now)


def due(state, lead_hours=3.25, floor_minutes=40, now=None):
    """Should we build and submit a lineup for this tour right now?

    A window, not an instant: an hourly poller gets two or three attempts, so a
    single missed or delayed run is self-healing. The floor keeps us from racing
    the lock when a run fires late.
    """
    if state.get("not_started"):
        return False, "round not opened yet"
    if not state.get("belongs_to_team"):
        return False, "our fixture is not on this tour"
    if state.get("already_set"):
        return False, "lineup already set"
    if state.get("locked"):
        return False, "round is locked, or this team is not on our account"
    if not state.get("open"):
        return False, "lineup form unavailable"
    if not state.get("deadline"):
        return False, "no deadline published yet"
    now = now or dt.datetime.now(dt.timezone.utc)
    remaining = (state["deadline"] - now).total_seconds() / 3600
    if remaining > lead_hours:
        return False, f"too early ({remaining:.1f}h left)"
    if remaining < floor_minutes / 60:
        return False, f"too late ({remaining * 60:.0f}m left)"
    return True, f"{remaining:.1f}h to deadline"
