"""Roster fetch. Public Mantra API — no auth, no admin."""

import json
import urllib.parse
import urllib.request

from .submit_lineup import BASE, UA

KEEP = (
    "id", "name", "first_name", "position_ital_arr", "position_classic_arr",
    "average_total_score", "average_base_score", "appearances", "appearances_max",
    "league_price",
)


def _get(path):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def roster(team_id, league_id):
    """Full squad, trimmed to what a lineup decision actually needs."""
    qs = urllib.parse.urlencode({
        "filter[team_id][]": team_id,
        "filter[league_id]": league_id,
        "page[size]": 50,
    })
    payload = _get(f"/api/players.json?{qs}")
    rows = payload["data"] if isinstance(payload, dict) else payload

    expected = _get(f"/api/teams/{team_id}.json")["data"].get("players") or []
    got = {r["id"] for r in rows}
    for pid in expected:
        if pid not in got:
            try:
                extra = _get(f"/api/players/{pid}.json")
                rows.append(extra["data"] if isinstance(extra, dict) else extra)
            except Exception:  # noqa: BLE001 - a missing player is a warning, not a failure
                pass

    out = []
    for r in rows:
        p = {k: r.get(k) for k in KEEP}
        p["club"] = (r.get("club") or {}).get("name")
        p["club_code"] = (r.get("club") or {}).get("code")
        out.append(p)
    return out


def as_table(players):
    """Compact text table — cheaper and less ambiguous than raw JSON in a prompt."""
    header = "id | player | club | pos | avg | apps"
    lines = [header, "-" * len(header)]
    for p in sorted(players, key=lambda x: (x["club"] or "", x["name"] or "")):
        name = " ".join(filter(None, [p.get("first_name"), p.get("name")]))
        pos = "/".join(p.get("position_ital_arr") or [])
        apps = f"{p.get('appearances')}/{p.get('appearances_max')}"
        lines.append(
            f"{p['id']} | {name} | {p.get('club_code') or p.get('club')} | "
            f"{pos} | {p.get('average_total_score')} | {apps}"
        )
    return "\n".join(lines)
