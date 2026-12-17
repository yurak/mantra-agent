#!/usr/bin/env python3
"""
Submit a Mantra Football lineup via the authenticated form endpoint.

Usage (called from the mantra-team-pick-ua skill):

    submit_lineup.py --team-id 874 \\
                     --module 3-5-1-1 \\
                     --xi 14443,8222,14299,14266,12620,8203,2249,4582,7125,10771,4016 \\
                     --bench 11232,14726,14297,8205,10772,5004,8198,9533,8217 \\
                     [--lineup-id 139114] \\
                     [--dry-run | --submit]

Auth precedence (first one found wins):
  1. MANTRA_COOKIE env var — full Cookie header (skip login)
  2. MANTRA_EMAIL + MANTRA_PASSWORD env vars (login flow)
  3. Credentials file. Default search order:
        $MANTRA_CREDENTIALS (if set)
        /Users/yuriikuzhii/projects/fanta/credentials   (preferred — in repo, .gitignore'd)
        ~/.config/mantra/credentials
        ~/.mantra-credentials
     Format (KEY=VALUE, # comments allowed):
        email=you@example.com
        password=secret
     File mode must be 0600 (chmod 600 <path>).

Default mode is --dry-run: prints exactly what would be POSTed and exits 0
without sending. Pass --submit to actually push.
"""

import argparse
import http.cookiejar
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from urllib.error import HTTPError

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36")
BASE = "https://mantrafootball.org"

MODULE_MAP = {
    "3-4-3": 1, "3-4-1-2": 2, "3-4-2-1": 3, "3-5-2": 4, "3-5-1-1": 5,
    "4-3-3": 6, "4-3-1-2": 7, "4-4-2": 8, "4-1-4-1": 9, "4-4-1-1": 10,
    "4-2-3-1": 11, "4-3-2-1": 12,
}

MODULE_SLOTS = {
    "3-4-3":   ["Por", "Dc", "Dc", "Dc", "E", "E", "M/C", "C", "W/A", "W/A", "A/Pc"],
    "3-4-1-2": ["Por", "Dc", "Dc", "Dc", "E", "E", "M/C", "C", "T", "A/Pc", "A/Pc"],
    "3-4-2-1": ["Por", "Dc", "Dc", "Dc", "E", "M", "M/C", "E/W", "T", "T/A", "A/Pc"],
    "3-5-2":   ["Por", "Dc", "Dc", "Dc", "E", "M", "M/C", "C", "E/W", "A/Pc", "A/Pc"],
    "3-5-1-1": ["Por", "Dc", "Dc", "Dc", "M", "M", "C", "E/W", "E/W", "T/A", "A/Pc"],
    "4-3-3":   ["Por", "Dd", "Dc", "Dc", "Ds", "M", "M/C", "C", "W/A", "W/A", "A/Pc"],
    "4-3-1-2": ["Por", "Dd", "Dc", "Dc", "Ds", "M", "M/C", "C", "T", "A/Pc", "A/Pc"],
    "4-4-2":   ["Por", "Dd", "Dc", "Dc", "Ds", "E", "M/C", "C", "E/W", "A/Pc", "A/Pc"],
    "4-1-4-1": ["Por", "Dd", "Dc", "Dc", "Ds", "M", "C/T", "C/T", "W", "W", "A/Pc"],
    "4-4-1-1": ["Por", "Dd", "Dc", "Dc", "Ds", "M", "C", "E/W", "E/W", "T/A", "A/Pc"],
    "4-2-3-1": ["Por", "Dd", "Dc", "Dc", "Ds", "M", "M/C", "T", "T/W", "W/A", "A/Pc"],
    "4-3-2-1": ["Por", "Dd", "Dc", "Dc", "Ds", "M", "M/C", "C", "T/A", "T/A", "A/Pc"],
}

DEFAULT_CRED_PATHS = [
    Path.home() / ".config" / "mantra" / "credentials",
    Path.home() / ".mantra-credentials",
]


def load_credentials():
    """Return (email, password) or None. Order: env vars → MANTRA_CREDENTIALS file → defaults."""
    e, p = os.environ.get("MANTRA_EMAIL"), os.environ.get("MANTRA_PASSWORD")
    if e and p:
        return e, p
    paths = []
    if (env := os.environ.get("MANTRA_CREDENTIALS")):
        paths.append(Path(env).expanduser())
    paths += DEFAULT_CRED_PATHS
    for path in paths:
        if not path.is_file():
            continue
        mode = path.stat().st_mode & 0o777
        if mode & 0o077:
            print(f"⚠ {path} mode is {oct(mode)} — recommend `chmod 600 {path}` "
                  f"(continuing anyway).", file=sys.stderr)
        kv = {}
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            kv[k.strip().lower()] = v.strip().strip('"').strip("'")
        # Accept common aliases — Mantra logs in by email, but the file may use login/user/etc.
        e = kv.get("email") or kv.get("user_login") or kv.get("login") or kv.get("user") or kv.get("username")
        p = kv.get("password") or kv.get("user_password") or kv.get("pass") or kv.get("pwd")
        if e and p:
            return e, p
    return None


class Session:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def use_cookie_header(self, header):
        """Inject a raw Cookie header value (semicolon-separated key=value pairs)."""
        # urllib lets us set Cookie directly per-request; simpler than synthesizing CookieJar entries.
        self._raw_cookie = header
        # Disable jar to avoid mixing
        self.opener = urllib.request.build_opener()

    def request(self, method, path, data=None):
        url = path if path.startswith("http") else BASE + path
        headers = {"User-Agent": UA, "Accept": "text/html"}
        if hasattr(self, "_raw_cookie"):
            headers["Cookie"] = self._raw_cookie
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Origin"] = BASE
            body = data.encode() if isinstance(data, str) else data
        else:
            body = None
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            resp = self.opener.open(req, timeout=30)
            return resp.status, resp.geturl(), resp.read().decode("utf-8", errors="replace")
        except HTTPError as e:
            return e.code, getattr(e, "url", url), e.read().decode("utf-8", errors="replace")

    def login(self, email, password):
        """Devise login: GET form → scrape CSRF → POST credentials."""
        status, _, html = self.request("GET", "/users/sign_in")
        if status != 200:
            sys.exit(f"login: GET /users/sign_in → HTTP {status}")
        m = re.search(r'name="authenticity_token"\s+value="([^"]+)"', html) or \
            re.search(r'value="([^"]+)"\s+name="authenticity_token"', html)
        if not m:
            sys.exit("login: authenticity_token not found on sign_in form")
        token = m.group(1)
        body = urllib.parse.urlencode([
            ("utf8", "✓"),
            ("authenticity_token", token),
            ("user[email]", email),
            ("user[password]", password),
            ("user[remember_me]", "1"),
            ("commit", "Log in"),
        ])
        status, final_url, html = self.request("POST", "/users/sign_in", data=body)
        # On success, Devise 302→/, on failure renders /users/sign_in 200 with "Invalid Email or password"
        if status == 200 and "/users/sign_in" in final_url:
            sys.exit("login: invalid credentials (got rendered sign-in page back).")
        if status >= 400:
            sys.exit(f"login: HTTP {status} on POST /users/sign_in")
        # Verify session cookie present
        names = {c.name for c in self.jar}
        if "_fanta_session" not in names:
            sys.exit("login: no _fanta_session cookie after POST. Devise behaviour changed?")


def discover_lineup_id(sess, team_id):
    """
    Walk: /api/teams/{tid}.json → league_id;
          /api/leagues/{lid}.json → link=/tours/{tour_id};
          /tours/{tour_id} (HTML) → find /matches/N near /teams/{tid};
          /matches/{mid} → /teams/{tid}/lineups/{lineup_id}/edit.
    """
    import json
    status, _, body = sess.request("GET", f"/api/teams/{team_id}.json")
    if status != 200:
        sys.exit(f"discover: /api/teams/{team_id}.json → HTTP {status}")
    league_id = json.loads(body)["data"]["league_id"]

    status, _, body = sess.request("GET", f"/api/leagues/{league_id}.json")
    if status != 200:
        sys.exit(f"discover: /api/leagues/{league_id}.json → HTTP {status}")
    link = json.loads(body)["data"].get("link", "")
    m = re.match(r"/tours/(\d+)", link)
    if not m:
        sys.exit(f"discover: league {league_id} has no /tours/N link (got {link!r})")
    tour_id = m.group(1)

    status, _, html = sess.request("GET", f"/tours/{tour_id}")
    if status != 200:
        sys.exit(f"discover: /tours/{tour_id} → HTTP {status}")
    # Each match block contains team links — find match whose block mentions our team_id.
    match_id = None
    for mid in sorted(set(re.findall(r"/matches/(\d+)", html))):
        # Look 1500 chars in either direction of /matches/{mid} for /teams/{team_id}
        for chunk in re.findall(rf".{{0,1500}}/matches/{mid}.{{0,1500}}", html, re.S):
            if re.search(rf"/teams/{team_id}\b", chunk):
                match_id = mid
                break
        if match_id:
            break
    if not match_id:
        sys.exit(f"discover: no match in tour {tour_id} found for team {team_id}. Pass --lineup-id.")

    status, _, html = sess.request("GET", f"/matches/{match_id}")
    if status != 200:
        sys.exit(f"discover: /matches/{match_id} → HTTP {status}")
    m = re.search(rf"/teams/{team_id}/lineups/(\d+)", html)
    if not m:
        # Lineup not yet created — caller should branch into create flow.
        return None
    return m.group(1)


def get_csrf_and_tour(sess, team_id):
    """Fetch a CSRF token + current tour_id when no edit page exists yet (create flow)."""
    import json
    status, _, html = sess.request("GET", f"/teams/{team_id}")
    if status != 200:
        sys.exit(f"create: GET /teams/{team_id} → HTTP {status}")
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
    if not m:
        sys.exit("create: csrf-token meta missing on team page (auth issue?).")
    csrf = m.group(1)
    status, _, body = sess.request("GET", f"/api/teams/{team_id}.json")
    league_id = json.loads(body)["data"]["league_id"]
    status, _, body = sess.request("GET", f"/api/leagues/{league_id}.json")
    link = json.loads(body)["data"].get("link", "")
    m = re.match(r"/tours/(\d+)", link)
    if not m:
        sys.exit(f"create: league {league_id} has no /tours/N link.")
    return csrf, m.group(1)


def get_new_form_for_tour(sess, team_id, tour_id, module_id=None):
    """
    Fetch the create-lineup form for a specific tour and parse: CSRF (form-level),
    XI slot positions (real_position values), and total slot count (XI + bench).

    Used for fanta-cup (eurocup, Euro, Nations League — `mantra_format: false`)
    where bench size differs from classic Mantra (e.g. 5 vs 9). Passing
    `module_id` re-renders the form for that module (slot positions differ
    between modules — e.g. 3-4-3 vs 3-4-2-1).
    """
    edit_url = f"/teams/{team_id}/lineups/new?tour_id={tour_id}"
    if module_id is not None:
        edit_url += f"&team_module_id={module_id}"
    status, _, html = sess.request("GET", edit_url)
    if status != 200:
        sys.exit(f"create-fanta: GET {edit_url} → HTTP {status}")
    # Slot count: scan match_players_attributes indices.
    slot_indices = sorted({int(i) for i in re.findall(
        r'lineup\[match_players_attributes\]\[(\d+)\]\[round_player_id\]', html)})
    if not slot_indices:
        # No new-form rendered — Mantra redirected because a lineup already exists for this tour.
        existing = re.search(rf'/teams/{team_id}/lineups/(\d+)', html)
        if existing:
            return {"existing_lineup_id": existing.group(1)}
        sys.exit(f"create-fanta: GET {edit_url} returned no slot fields and no existing lineup link.")
    if slot_indices != list(range(len(slot_indices))):
        sys.exit(f"create-fanta: unexpected slot indices {slot_indices[:5]}…")
    csrf_meta = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
    auth = (re.search(r'name="authenticity_token"\s+value="([^"]+)"', html)
            or re.search(r'value="([^"]+)"\s+name="authenticity_token"', html))
    if not (csrf_meta and auth):
        sys.exit("create-fanta: csrf/auth_token missing on new-form page.")
    # XI = slots with a real_position; bench = slots without.
    slot_positions = []
    for n in slot_indices:
        m = (re.search(rf'value="([^"]+)"[^>]*name="lineup\[match_players_attributes\]\[{n}\]\[real_position\]"', html)
             or re.search(rf'name="lineup\[match_players_attributes\]\[{n}\]\[real_position\]"[^>]*value="([^"]+)"', html))
        slot_positions.append(m.group(1) if m else None)
    return {
        "auth_token": auth.group(1),
        "tour_id": str(tour_id),
        "slot_positions": slot_positions,  # list[Optional[str]]; None = bench slot
    }


def build_create_payload(csrf, tour_id, module_id, module_name, xi, bench):
    """Build POST body for creating a new Lineup. No slot ids — Rails creates fresh records."""
    if module_name not in MODULE_SLOTS:
        sys.exit(f"create: no slot map for module {module_name}")
    slot_positions = MODULE_SLOTS[module_name]
    fields = [
        ("commit", "Confirm squad"),
        ("utf8", "✓"),
        ("authenticity_token", csrf),
        ("lineup[team_module_id]", str(module_id)),
        ("lineup[tour_id]", str(tour_id)),
    ]
    for i, pid in enumerate(xi):
        fields += [
            (f"lineup[match_players_attributes][{i}][real_position]", slot_positions[i]),
            (f"lineup[match_players_attributes][{i}][round_player_id]", str(pid)),
        ]
    for j, pid in enumerate(bench):
        n = 11 + j
        fields += [
            (f"lineup[match_players_attributes][{n}][round_player_id]", str(pid)),
        ]
    return urllib.parse.urlencode(fields)


def parse_edit_page(html):
    """Extract csrf-meta, form authenticity_token, tour_id, and all slot IDs from the edit HTML.

    Slot count is detected from the form (20 for classic Mantra, 16 for fanta-cup, etc.).
    """
    csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
    auth = (re.search(r'name="authenticity_token"\s+value="([^"]+)"', html)
            or re.search(r'value="([^"]+)"\s+name="authenticity_token"', html))
    tour = re.search(r'value="(\d+)"[^>]*name="lineup\[tour_id\]"', html)
    if not (csrf and auth and tour):
        sys.exit("Failed to parse edit page (csrf/auth_token/tour_id missing). Session expired?")
    slot_indices = sorted({int(i) for i in re.findall(
        r'lineup\[match_players_attributes\]\[(\d+)\]\[id\]', html)})
    if not slot_indices or slot_indices != list(range(len(slot_indices))):
        sys.exit(f"Edit page has unexpected slot indices {slot_indices[:5]}…")
    slots = []
    for n in slot_indices:
        sid = re.search(rf'value="(\d+)"[^>]*name="lineup\[match_players_attributes\]\[{n}\]\[id\]"', html)
        pos = re.search(rf'value="([^"]*)"[^>]*name="lineup\[match_players_attributes\]\[{n}\]\[real_position\]"', html)
        if not sid:
            sys.exit(f"Slot {n} match_player id missing from edit page.")
        slots.append({"slot_id": sid.group(1), "real_position": pos.group(1) if pos else None})
    return {
        "csrf_meta": csrf.group(1),
        "auth_token": auth.group(1),
        "tour_id": tour.group(1),
        "slots": slots,
    }


def build_payload(parsed, module_id, xi, bench):
    if len(xi) != 11:
        sys.exit(f"XI must have 11 players, got {len(xi)}")
    expected_bench = len(parsed["slots"]) - 11
    if len(bench) != expected_bench:
        sys.exit(f"Bench must have {expected_bench} players (form has {len(parsed['slots'])} slots), got {len(bench)}.")
    fields = [
        ("commit", "Confirm squad"),
        ("utf8", "✓"),
        ("_method", "patch"),
        ("authenticity_token", parsed["auth_token"]),
        ("lineup[team_module_id]", str(module_id)),
        ("lineup[tour_id]", parsed["tour_id"]),
    ]
    for i, pid in enumerate(xi):
        slot = parsed["slots"][i]
        if not slot["real_position"]:
            sys.exit(f"Slot {i} has no real_position — module mismatch?")
        fields += [
            (f"lineup[match_players_attributes][{i}][real_position]", slot["real_position"]),
            (f"lineup[match_players_attributes][{i}][round_player_id]", str(pid)),
            (f"lineup[match_players_attributes][{i}][id]", slot["slot_id"]),
        ]
    for j, pid in enumerate(bench):
        n = 11 + j
        slot = parsed["slots"][n]
        fields += [
            (f"lineup[match_players_attributes][{n}][round_player_id]", str(pid)),
            (f"lineup[match_players_attributes][{n}][id]", slot["slot_id"]),
        ]
    return urllib.parse.urlencode(fields)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--team-id", required=True, type=int)
    ap.add_argument("--lineup-id", type=int, help="If omitted, auto-discovered from /teams/{id}")
    ap.add_argument("--tour-id", type=int,
                    help="Override tour discovery (used in CREATE flow for fanta-cup formats "
                         "where league.link points at a different tour than the one being submitted).")
    ap.add_argument("--module", required=True, help="e.g. 3-5-1-1")
    ap.add_argument("--xi", required=True, help="comma-separated 11 round_player_ids")
    ap.add_argument("--bench", required=True,
                    help="comma-separated round_player_ids — 9 for classic Mantra, "
                         "5 for fanta-cup (eurocups). Length is validated against the form.")
    grp = ap.add_mutually_exclusive_group()
    grp.add_argument("--dry-run", action="store_true", default=True)
    grp.add_argument("--submit", action="store_true")
    args = ap.parse_args()

    if args.module not in MODULE_MAP:
        sys.exit(f"Unknown module {args.module}. Valid: {sorted(MODULE_MAP)}")
    module_id = MODULE_MAP[args.module]

    xi = [int(x) for x in args.xi.split(",") if x]
    bench = [int(x) for x in args.bench.split(",") if x]
    if len(xi) != 11:
        sys.exit(f"XI must be 11 players, got {len(xi)}.")
    if set(xi) & set(bench):
        sys.exit(f"Player IDs in both XI and bench: {set(xi) & set(bench)}")
    expected_total = 11 + len(bench)
    if len(set(xi + bench)) != expected_total:
        sys.exit(f"XI + bench must be {expected_total} unique players (have duplicates).")

    sess = Session()
    cookie = os.environ.get("MANTRA_COOKIE", "").strip()
    if cookie:
        sess.use_cookie_header(cookie)
        print("auth        : MANTRA_COOKIE env var")
    else:
        creds = load_credentials()
        if not creds:
            sys.exit("No auth available. Set MANTRA_COOKIE, or MANTRA_EMAIL+MANTRA_PASSWORD, "
                     "or create /Users/yuriikuzhii/projects/fanta/credentials (chmod 600) "
                     "with email=…/password=…")
        sess.login(*creds)
        # The account email stays out of the output: it ends up in CI logs.
        print("auth        : logged in with email + password")

    # If --tour-id is provided, probe the new-form for that tour first.
    # The new-form either renders the create form (if no lineup yet) or redirects to
    # the existing lineup's edit page (Mantra allows one lineup per (team, tour)).
    parsed_new_form = None
    if args.tour_id and not args.lineup_id:
        parsed_new_form = get_new_form_for_tour(sess, args.team_id, args.tour_id, module_id=module_id)
        if "existing_lineup_id" in parsed_new_form:
            lineup_id = parsed_new_form["existing_lineup_id"]
            print(f"note        : lineup already exists for tour {args.tour_id} — switching to PATCH (lineup_id={lineup_id}).")
            parsed_new_form = None  # not in CREATE mode anymore
        else:
            lineup_id = None
    else:
        lineup_id = args.lineup_id or discover_lineup_id(sess, args.team_id)

    if lineup_id is None:
        # CREATE flow — no existing lineup record for this tour yet.
        if parsed_new_form is not None:
            parsed = parsed_new_form
            csrf = parsed["auth_token"]
            tour_id = parsed["tour_id"]
            slot_positions_form = parsed["slot_positions"]
            xi_slot_count = sum(1 for p in slot_positions_form if p)
            bench_slot_count = len(slot_positions_form) - xi_slot_count
            if xi_slot_count != 11:
                sys.exit(f"create-fanta: form has {xi_slot_count} XI slots (expected 11). Mantra changed the format?")
            if len(bench) != bench_slot_count:
                sys.exit(f"create-fanta: form expects {bench_slot_count} bench slots, got {len(bench)} from --bench.")
            # Use form's slot_positions for XI (authoritative) — falls back to MODULE_SLOTS if mismatched.
            module_positions = MODULE_SLOTS.get(args.module, [])
            xi_positions = [slot_positions_form[i] for i in range(11)]
            if module_positions and xi_positions != module_positions:
                print(f"⚠ form positions {xi_positions} differ from MODULE_SLOTS[{args.module}] {module_positions} — using form's.")
        else:
            csrf, tour_id = get_csrf_and_tour(sess, args.team_id)
            xi_positions = MODULE_SLOTS[args.module][:11]
        # Build payload using xi_positions (authoritative slot positions).
        fields = [
            ("commit", "Confirm squad"),
            ("utf8", "✓"),
            ("authenticity_token", csrf),
            ("lineup[team_module_id]", str(module_id)),
            ("lineup[tour_id]", str(tour_id)),
        ]
        for i, pid in enumerate(xi):
            fields += [
                (f"lineup[match_players_attributes][{i}][real_position]", xi_positions[i]),
                (f"lineup[match_players_attributes][{i}][round_player_id]", str(pid)),
            ]
        for j, pid in enumerate(bench):
            n = 11 + j
            fields += [
                (f"lineup[match_players_attributes][{n}][round_player_id]", str(pid)),
            ]
        body = urllib.parse.urlencode(fields)
        print(f"team_id     : {args.team_id}")
        print(f"lineup_id   : (new — will be created)")
        print(f"module      : {args.module} (id={module_id})")
        print(f"tour_id     : {tour_id}")
        print(f"XI slots    : {[(xi_positions[i], xi[i]) for i in range(11)]}")
        print(f"Bench ({len(bench)}): {bench}")
        print(f"payload size: {len(body)} bytes")

        if not args.submit:
            print("\n[DRY RUN] (CREATE mode) not submitting. Re-run with --submit to push.")
            return 0

        submit_url = f"/teams/{args.team_id}/lineups"
        status, final_url, resp = sess.request("POST", submit_url, data=body)
        print(f"\nPOST {submit_url} → HTTP {status}, landed: {final_url}")
        if status >= 400 or "/users/sign_in" in final_url:
            print(resp[:500])
            return 1
        if "alert-danger" in resp or "field_with_errors" in resp:
            print("⚠ response contains error markers — verify in browser.")
            m = re.search(r'class="[^"]*alert[^"]*"[^>]*>([^<]+)', resp)
            if m:
                print(m.group(1).strip())
            return 1
        m = re.search(rf"/teams/{args.team_id}/lineups/(\d+)", final_url or "")
        if m:
            print(f"✓ created lineup {m.group(1)}.")
            return 0
        # No numeric lineup id in the landing URL ⇒ the POST was SILENTLY REJECTED:
        # Mantra 200-redirects to …/lineups/new with no lineup created (e.g. a per-team
        # rule violation — at-least/no-more-than from "Special conditions" — or a slot
        # position misfit). This is a FAILURE, not success — do not report "created".
        print(f"✗ NOT created — POST landed back on the new-form (no lineup id in landing "
              f"URL: {final_url}). Likely a per-team rule violation (check the at-least / "
              "no-more-than counts in Special conditions) or a position misfit.")
        return 1

    edit_url = f"/teams/{args.team_id}/lineups/{lineup_id}/edit?team_module_id={module_id}"
    status, _, html = sess.request("GET", edit_url)
    if status != 200 or "csrf-token" not in html:
        sys.exit(f"GET {edit_url} → HTTP {status}; auth likely failed.")

    parsed = parse_edit_page(html)
    body = build_payload(parsed, module_id, xi, bench)

    print(f"team_id     : {args.team_id}")
    print(f"lineup_id   : {lineup_id}")
    print(f"module      : {args.module} (id={module_id})")
    print(f"tour_id     : {parsed['tour_id']}")
    print(f"XI slots    : {[(s['real_position'], xi[i]) for i, s in enumerate(parsed['slots'][:11])]}")
    print(f"Bench       : {bench}")
    print(f"payload size: {len(body)} bytes")

    if not args.submit:
        print("\n[DRY RUN] not submitting. Re-run with --submit to push.")
        return 0

    submit_url = f"/teams/{args.team_id}/lineups/{lineup_id}"
    status, final_url, resp = sess.request("POST", submit_url, data=body)
    print(f"\nPOST {submit_url} → HTTP {status}, landed: {final_url}")
    if status >= 400 or "/users/sign_in" in final_url:
        print(resp[:500])
        return 1
    if "alert-danger" in resp or "field_with_errors" in resp:
        print("⚠ response contains error markers — verify in browser.")
        m = re.search(r'class="[^"]*alert[^"]*"[^>]*>([^<]+)', resp)
        if m:
            print(m.group(1).strip())
        return 1
    print("✓ submitted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
