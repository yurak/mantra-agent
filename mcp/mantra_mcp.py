#!/usr/bin/env python3
"""
mantra_mcp.py — stdlib-only MCP server (stdio JSON-RPC) for Mantra Football.

Zero dependencies, Python 3.9+. Reuses submit_lineup.py for auth + the proven
CREATE/PATCH submit path. Read tools use Mantra's JSON endpoints where available
(/api/*, /slots) and minimal HTML scraping elsewhere (fixtures, SHOW verify, the
CSRF-bearing new-form needed for submit).

Tools: find_tour, get_pool, get_fixtures, validate_lineup, submit_lineup, get_lineup.
"""
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

# Resolved from this file, so the server runs from any clone without setup.
REPO_ROOT = Path(__file__).resolve().parent.parent
SUBMITTER = REPO_ROOT / "mantra" / "submit_lineup.py"
sys.path.insert(0, str(REPO_ROOT))
from mantra import submit_lineup as SL  # noqa: E402  (auth + submit logic live here)

ALL_POSITIONS = ["Por", "Dc", "Dd", "Ds", "E", "M", "C", "W", "T", "A", "Pc"]

# Which player position tags satisfy a given lineup slot token.
SLOT_ACCEPT = {
    "Por": {"Por"}, "Dc": {"Dc"}, "Dd": {"Dd"}, "Ds": {"Ds"},
    "E": {"Dd", "Ds", "E"}, "M": {"M"}, "C": {"C"}, "M/C": {"M", "C"},
    "W": {"W"}, "T": {"T"}, "A": {"A"}, "Pc": {"Pc"},
    "W/A": {"W", "A"}, "A/Pc": {"A", "Pc"}, "E/W": {"Dd", "Ds", "E", "W"},
    "T/A": {"T", "A"}, "T/W": {"T", "W"}, "C/T": {"C", "T"}, "T/W/A": {"T", "W", "A"},
}

# ---------------------------------------------------------------- auth + http
_sess = None

# Lineups that passed validate_lineup this session, keyed by fingerprint. A live
# submit (dry_run=False) is blocked unless its EXACT lineup is in here — a
# programmatic prerequisite gate, not a prompt-level "please validate first".
_validated = set()


def _fingerprint(tour_id, module, xi, bench):
    return (int(tour_id), str(module),
            tuple(int(x) for x in xi), tuple(int(x) for x in bench))


def session():
    global _sess
    if _sess is None:
        s = SL.Session()
        cookie = os.environ.get("MANTRA_COOKIE", "").strip()
        if cookie:
            s.use_cookie_header(cookie)
        else:
            creds = SL.load_credentials()
            if not creds:
                raise RuntimeError(
                    "No Mantra credentials. Set MANTRA_COOKIE, or MANTRA_EMAIL+"
                    "MANTRA_PASSWORD, or a credentials file.")
            s.login(*creds)
        _sess = s
    return _sess


def get_json(path):
    st, _, body = session().request("GET", path)
    if st != 200:
        raise RuntimeError(f"GET {path} -> HTTP {st}")
    return json.loads(body)


def fetch_pool(tour_id, positions=None):
    positions = positions or ALL_POSITIONS
    pool = {}
    for p in positions:
        st, _, body = session().request("GET", f"/slots?tour_id={tour_id}&position={p}")
        try:
            data = json.loads(body)
        except Exception:
            continue
        for team, plist in (data.get("eurocup_players") or {}).items():
            for pl in plist:
                pid = pl["id"]
                if pid not in pool:
                    pool[pid] = {"id": pid, "name": pl["name"], "team": team,
                                 "position_arr": pl.get("position_arr") or []}
    return list(pool.values())


# ----------------------------------------------------------------- tool impls
def t_find_tour(team_id, round=None, tour_id=None):
    team = get_json(f"/api/teams/{team_id}.json")["data"]
    league_id = team["league_id"]
    lg = get_json(f"/api/leagues/{league_id}.json")["data"]
    m = re.match(r"/tours/(\d+)", lg.get("link", "") or "")
    link_tour = int(m.group(1)) if m else None
    last_round = lg.get("round")
    target = int(tour_id) if tour_id is not None else None
    if target is None and round is not None and link_tour is not None and last_round is not None:
        # tours are sequential; link points at the active tour (== last scored round)
        target = link_tour + (int(round) - int(last_round))
    out = {
        "league_id": league_id, "league_name": lg.get("name"),
        "mantra_format": lg.get("mantra_format"), "tournament_id": lg.get("tournament_id"),
        "last_scored_round": last_round, "link_tour_id": link_tour, "tour_id": target,
    }
    if target is not None:
        url = f"/teams/{team_id}/lineups/new?tour_id={target}"
        st, final, html = session().request("GET", url)
        if "/lineups/new" in final:
            out["status"], out["locked"] = "open", False
        else:
            # redirect: either a lineup already exists (editable) or the tour is locked
            ex = re.search(rf"/teams/{team_id}/lineups/(\d+)", final) or \
                re.search(rf"/teams/{team_id}/lineups/(\d+)", html)
            if ex:
                out["status"], out["locked"], out["lineup_id"] = "lineup_exists", False, int(ex.group(1))
            else:
                out["status"], out["locked"] = "locked", True
        if out["status"] == "open":
            rule = re.search(r"at least\s+(\d+)\s+player", html, re.I)
            out["per_team_min"] = int(rule.group(1)) if rule else None
            idx = sorted({int(i) for i in re.findall(
                r"lineup\[match_players_attributes\]\[(\d+)\]\[round_player_id\]", html)})
            pos = []
            for n in idx:
                mm = (re.search(rf'value="([^"]+)"[^>]*name="lineup\[match_players_attributes\]\[{n}\]\[real_position\]"', html)
                      or re.search(rf'name="lineup\[match_players_attributes\]\[{n}\]\[real_position\]"[^>]*value="([^"]+)"', html))
                pos.append(mm.group(1) if mm else None)
            out["num_slots"] = len(idx)
            out["xi_slot_positions"] = [p for p in pos if p]
            out["bench_slots"] = sum(1 for p in pos if not p)
    return out


def t_get_pool(tour_id, positions=None):
    pool = fetch_pool(tour_id, positions)
    teams = sorted({p["team"] for p in pool})
    return {"tour_id": int(tour_id), "teams": teams,
            "per_team_limit": (16 // len(teams)) if teams else None,
            "count": len(pool), "players": pool}


def t_get_fixtures(tour_id):
    st, _, body = session().request("GET", f"/slots?tour_id={tour_id}&position=Por")
    teams = list((json.loads(body).get("eurocup_players") or {}).keys())
    if not teams:
        return {"tour_id": int(tour_id), "fixtures": [], "note": "no teams from /slots"}
    _, _, html = session().request("GET", f"/tours/{tour_id}")
    pat = r">\s*(" + "|".join(re.escape(t) for t in teams) + r")\s*<"
    seq = []
    for m in re.finditer(pat, html):
        n = m.group(1)
        if not seq or seq[-1] != n:
            seq.append(n)
    seq = seq[:len(teams)]
    pairs = [{"home": seq[i], "away": seq[i + 1]} for i in range(0, len(seq) - 1, 2)]
    return {"tour_id": int(tour_id), "fixtures": pairs}


def t_validate_lineup(tour_id, module, xi, bench):
    errors = []
    if module not in SL.MODULE_SLOTS:
        return {"ok": False, "errors": [f"unknown module {module}"]}
    slots = SL.MODULE_SLOTS[module]
    xi = [int(x) for x in xi]
    bench = [int(x) for x in bench]
    if len(xi) != 11:
        errors.append(f"XI must be 11, got {len(xi)}")
    pool = {p["id"]: p for p in fetch_pool(tour_id)}
    teams = sorted({p["team"] for p in pool.values()})
    per_team = (16 // len(teams)) if teams else None
    allids = xi + bench
    if len(set(allids)) != len(allids):
        errors.append("duplicate ids across xi+bench")
    for pid in allids:
        if pid not in pool:
            errors.append(f"id {pid} not in tour {tour_id} pool")
    for i, pid in enumerate(xi):
        if pid in pool and i < len(slots):
            tok = slots[i]
            acc = SLOT_ACCEPT.get(tok, {tok})
            parr = set(pool[pid]["position_arr"])
            if not (acc & parr):
                errors.append(f"slot {i} ({tok}) <- {pool[pid]['name']} {sorted(parr)}: position mismatch")
    cnt = Counter(pool[pid]["team"] for pid in allids if pid in pool)
    if per_team is not None:
        for t, c in sorted(cnt.items()):
            if c != per_team:
                errors.append(f"team {t}: {c} (must be exactly {per_team})")
    ok = not errors
    if ok:
        _validated.add(_fingerprint(tour_id, module, xi, bench))
    return {"ok": ok, "errors": errors,
            "per_team_limit": per_team, "team_counts": dict(cnt)}


def t_submit_lineup(team_id, tour_id, module, xi, bench, dry_run=True):
    # Programmatic prerequisite gate: a live submit requires that THIS exact
    # lineup (same tour_id/module/xi/bench, bench order included) passed
    # validate_lineup earlier this session. Prompt guidance has a non-zero skip
    # rate; this makes the precondition deterministic.
    if not dry_run and _fingerprint(tour_id, module, xi, bench) not in _validated:
        return {"ok": False, "submitted": False, "dry_run": dry_run,
                "errorCategory": "validation", "isRetryable": True,
                "message": ("blocked: call validate_lineup with this exact "
                            "tour_id/module/xi/bench and get ok=true before "
                            "submitting live (dry_run=false)")}
    args = [sys.executable, str(SUBMITTER),
            "--team-id", str(team_id), "--tour-id", str(tour_id), "--module", module,
            "--xi", ",".join(str(x) for x in xi),
            "--bench", ",".join(str(x) for x in bench),
            "--dry-run" if dry_run else "--submit"]
    proc = subprocess.run(args, capture_output=True, text=True, env=os.environ.copy())
    out = (proc.stdout + proc.stderr).strip()
    m = re.search(r"lineup (\d+)", out) or re.search(r"/lineups/(\d+)", out)
    success = any(s in out for s in ("✓ created", "✓ submitted", "[DRY RUN]"))
    return {"dry_run": dry_run, "ok": proc.returncode == 0 and success,
            "lineup_id": int(m.group(1)) if m else None,
            "exit_code": proc.returncode, "output": out}


def t_get_lineup(team_id, lineup_id, expect_surnames=None):
    st, _, html = session().request("GET", f"/teams/{team_id}/lineups/{lineup_id}")
    if st != 200:
        return {"ok": False, "error": f"HTTP {st}"}
    mod = re.search(r"Module[^0-9]{0,10}(\d-\d-\d(?:-\d)?)", html) or re.search(r"(\d-\d-\d(?:-\d)?)", html)
    res = {"ok": True, "module": mod.group(1) if mod else None,
           "warnings": len(re.findall(r"warning|⚠", html))}
    res["ok"] = res["warnings"] == 0
    if expect_surnames:
        missing = [s for s in expect_surnames if s.lower() not in html.lower()]
        res["missing_surnames"] = missing
        res["ok"] = res["ok"] and not missing
    return res


# ------------------------------------------------------------- tool registry
def _arr(desc):
    return {"type": "array", "items": {"type": "integer"}, "description": desc}


TOOLS = {
    "find_tour": {"fn": t_find_tour, "schema": {
        "name": "find_tour",
        "description": "Resolve a team's league + the tour id for a round, and read the new-form (per-team rule, slot count, module slots, locked?). Pass round OR tour_id.",
        "inputSchema": {"type": "object", "properties": {
            "team_id": {"type": "integer"},
            "round": {"type": "integer", "description": "target round; tour id derived from league.link"},
            "tour_id": {"type": "integer", "description": "explicit tour id (overrides round)"}},
            "required": ["team_id"]}}},
    "get_pool": {"fn": t_get_pool, "schema": {
        "name": "get_pool",
        "description": "Player pool for a tour via /slots (national-cup eurocup_players), deduped. Returns players [{id,name,team,position_arr}], teams, per_team_limit.",
        "inputSchema": {"type": "object", "properties": {
            "tour_id": {"type": "integer"},
            "positions": {"type": "array", "items": {"type": "string"}, "description": "subset of Por,Dc,Dd,Ds,E,M,C,W,T,A,Pc (default all)"}},
            "required": ["tour_id"]}}},
    "get_fixtures": {"fn": t_get_fixtures, "schema": {
        "name": "get_fixtures",
        "description": "Sim fixture pairings for a tour as [{home,away}].",
        "inputSchema": {"type": "object", "properties": {"tour_id": {"type": "integer"}}, "required": ["tour_id"]}}},
    "validate_lineup": {"fn": t_validate_lineup, "schema": {
        "name": "validate_lineup",
        "description": "Validate XI(11)+bench against tour rules BEFORE submit: exactly per_team (16/#teams) per team, position-token fit (Ds!=Dd), no duplicate ids, all ids in pool.",
        "inputSchema": {"type": "object", "properties": {
            "tour_id": {"type": "integer"}, "module": {"type": "string", "description": "e.g. 3-4-3"},
            "xi": _arr("11 round_player_ids in slot order"), "bench": _arr("bench round_player_ids")},
            "required": ["tour_id", "module", "xi", "bench"]}}},
    "submit_lineup": {"fn": t_submit_lineup, "schema": {
        "name": "submit_lineup",
        "description": "Submit a lineup (auto CREATE or PATCH) via the proven submit_lineup.py. dry_run=true (default) does not push. A live submit (dry_run=false) is REJECTED unless this exact lineup passed validate_lineup (ok=true) this session — validate first.",
        "inputSchema": {"type": "object", "properties": {
            "team_id": {"type": "integer"}, "tour_id": {"type": "integer"},
            "module": {"type": "string"}, "xi": _arr("11 round_player_ids in slot order"),
            "bench": _arr("bench round_player_ids"),
            "dry_run": {"type": "boolean", "description": "default true; set false to actually submit"}},
            "required": ["team_id", "tour_id", "module", "xi", "bench"]}}},
    "get_lineup": {"fn": t_get_lineup, "schema": {
        "name": "get_lineup",
        "description": "Post-submit verification via the SHOW page: returns module, warning count (must be 0), and (if expect_surnames given) any missing players.",
        "inputSchema": {"type": "object", "properties": {
            "team_id": {"type": "integer"}, "lineup_id": {"type": "integer"},
            "expect_surnames": {"type": "array", "items": {"type": "string"}}},
            "required": ["team_id", "lineup_id"]}}},
}


# -------------------------------------------------------------- stdio JSON-RPC
def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def reply(mid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": mid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    send(msg)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        mid = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        if method == "initialize":
            reply(mid, {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "mantra", "version": "0.1.0"}})
        elif method == "tools/list":
            reply(mid, {"tools": [t["schema"] for t in TOOLS.values()]})
        elif method == "tools/call":
            t = TOOLS.get(params.get("name"))
            if not t:
                reply(mid, error={"code": -32601, "message": f"unknown tool {params.get('name')}"})
                continue
            try:
                result = t["fn"](**(params.get("arguments") or {}))
                reply(mid, {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]})
            except Exception as e:
                reply(mid, {"content": [{"type": "text", "text": f"ERROR: {e}"}], "isError": True})
        elif method == "ping":
            reply(mid, {})
        elif mid is not None:
            # unknown request (notifications have no id -> ignored)
            reply(mid, error={"code": -32601, "message": f"method not found: {method}"})


if __name__ == "__main__":
    main()
