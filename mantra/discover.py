"""Work out which leagues to play from the account itself.

A hand-maintained league list goes stale silently: a league gets added, the
config does not, and the agent simply never sets that lineup. Nothing announces
the gap. So the teams come from the logged-in profile, and configuration is
reduced to per-tournament sources — which change far less often than leagues do.
"""

import re

from .oracle import Broken, fetch, get_json

_PROFILE = re.compile(r'href="/users/(\d+)"')
_OWNED_TEAM = re.compile(r'href="/teams/(\d+)/edit"')


def _slug(league_name, league_id):
    """Stable per-league key. The id is part of it because two leagues can share
    a name, and state files must not collide."""
    name = re.sub(r"[^a-z0-9]+", "-", (league_name or "league").lower()).strip("-")
    return f"{name or 'league'}-{league_id}"


def my_user_id(sess):
    _, html = fetch(sess, "/")
    m = _PROFILE.search(html)
    if not m:
        raise Broken("could not find the profile link — is the session logged in?")
    return int(m.group(1))


def my_team_ids(sess, user_id=None):
    """Teams this account owns. The profile renders an edit link per owned team,
    which is exactly the ownership test the server applies on submit."""
    user_id = user_id or my_user_id(sess)
    _, html = fetch(sess, f"/users/{user_id}")
    teams = sorted({int(t) for t in _OWNED_TEAM.findall(html)})
    if not teams:
        # An account with no teams is not a state this agent runs in; a profile
        # whose markup moved is. Either way, an empty run must not look green.
        raise Broken(f"no owned teams found on /users/{user_id} — profile markup changed?")
    return teams


def my_leagues(sess, sources, exclude_teams=()):
    """Active, classic-Mantra leagues we own a team in, joined to their sources.

    Returns (playable, skipped) so a league without a configured source is
    reported rather than quietly dropped.
    """
    playable, skipped = [], []
    for team_id in my_team_ids(sess):
        if team_id in exclude_teams:
            continue
        team = get_json(sess, f"/api/teams/{team_id}.json")["data"]
        league = get_json(sess, f"/api/leagues/{team['league_id']}.json")["data"]

        if league.get("status") != "active":
            continue
        entry = {
            "team_id": team_id,
            "team_name": team.get("human_name"),
            "league_id": team["league_id"],
            "league_name": league.get("name"),
            "tournament_id": league.get("tournament_id"),
            "key": _slug(league.get("name"), team["league_id"]),
        }
        entry["name"] = f"{entry['league_name']} / {entry['team_name']}"

        source = sources.get(str(entry["tournament_id"]))
        if not source:
            entry["reason"] = (
                f"no source configured for tournament {entry['tournament_id']}"
            )
            skipped.append(entry)
            continue
        if not league.get("mantra_format"):
            # Cup formats draw their pool from the tour rather than a fixed
            # squad, which this picker does not model.
            entry["reason"] = "not a classic Mantra league"
            skipped.append(entry)
            continue
        playable.append({**source, **entry})
    return playable, skipped
