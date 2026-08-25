---
name: mantra-team-pick
description: "Given a Mantra fantasy team URL or ID (mantrafootball.org), build optimal starting XI and 9-player bench (1 GK + 8 outfield) for the next round by cross-referencing the team roster with FantasyFootballScout predicted lineups, fixtures (Next Match), and matchup difficulty. Outputs a single consolidated table with matchup column and fixture-concentration warnings. Examples: '/mantra-team-pick https://mantrafootball.org/api/teams/23.json', '/mantra-team-pick 23'"
---

# Mantra Team Pick

Build a starting XI + bench for the next round of a Mantra fantasy football team. The user provides a team URL (or just team id). You return a single table summarizing the lineup.

## Inputs

Accept any of:
- Full URL: `https://mantrafootball.org/api/teams/23.json`
- HTML URL: `https://mantrafootball.org/teams/23`
- Bare ID: `23`
- Optional `submit=1` — after computing the lineup, push it to Mantra via the shared `submit_lineup.py` (located in the sibling `mantra-team-pick-ua` skill directory). The script auto-detects whether to PATCH an existing lineup or POST a new one (CREATE flow) when no lineup record exists for the upcoming tour yet. Default is recommend-only.

Extract team id and use `https://mantrafootball.org/api/teams/{id}.json`.

## Procedure

### Step 1 — Fetch team & roster

Use `WebFetch` (or `Bash` + `curl`) for each:

1. `GET https://mantrafootball.org/api/teams/{id}.json` → returns `players: [ids]`, `league_id`.
2. `GET https://mantrafootball.org/api/leagues/{league_id}.json` → returns `min_avg_def_score`, `max_avg_def_score`, `round`, `mantra_format`.
3. `GET https://mantrafootball.org/api/players.json?filter[team_id][]={id}&filter[league_id]={league_id}&page[size]=50` → returns full roster with `position_ital_arr`, `club`, `average_total_score`, `appearances`, `appearances_max`.

If the count of returned players differs from `players.length`, fetch missing ones individually via `/api/players/{player_id}.json`.

### Step 2 — Fetch predicted lineups + fixtures (FFS)

`GET https://www.fantasyfootballscout.co.uk/team-news` via `WebFetch`. Ask the model to return for **every Premier League club**:
- The predicted starting XI (full list of 11 names).
- All players listed under "Out" / "Suspended".
- All players listed under "Doubts" with their percentages.
- The "Next Match" line — formatted like `Next Match: Brentford (A)` — capture opponent and (H)ome / (A)way.

If a club page on FFS is missing (some weeks), state which clubs you couldn't verify. Build a `{club → next_opponent, home/away}` map from this fetch — you'll use it in Steps 5 and 7.

### Step 3 — Tag each roster player

For each player from the roster, mark status:
- **STARTING** — name in their club's predicted XI.
- **DOUBTFUL X%** — listed under doubts.
- **OUT** — listed under out/suspended/not in squad.
- **BENCH** — not in XI, not in any list (likely matchday bench, may come on as sub).

Watch for name-collisions (e.g. multiple "Henderson"s — Brentford GK doubt vs Crystal Palace GK starter; Jadon vs Dean). Match by club.

If a roster player's club in the API differs from their real-life club (e.g. mid-season transfer not reflected), flag it explicitly and check FFS using the **API club**.

### Step 4 — Pick the best module

Mantra modules and slot composition (from `config/mantra/team_modules.yml`):

| Module | Slots (1–11) |
|---|---|
| 3-4-3 | Por, Dc, Dc, Dc, E, E, M/C, C, W/A, W/A, A/Pc |
| 3-4-1-2 | Por, Dc, Dc, Dc, E, E, M/C, C, T, A/Pc, A/Pc |
| 3-4-2-1 | Por, Dc, Dc, Dc, E, M, M/C, E/W, T, T/A, A/Pc |
| 3-5-2 | Por, Dc, Dc, Dc, E, M, M/C, C, E/W, A/Pc, A/Pc |
| 3-5-1-1 | Por, Dc, Dc, Dc, M, M, C, E/W, E/W, T/A, A/Pc |
| 4-3-3 | Por, Dd, Dc, Dc, Ds, M, M/C, C, W/A, W/A, A/Pc |
| 4-3-1-2 | Por, Dd, Dc, Dc, Ds, M, M/C, C, T, A/Pc, A/Pc |
| 4-4-2 | Por, Dd, Dc, Dc, Ds, E, M/C, C, E/W, A/Pc, A/Pc |
| 4-1-4-1 | Por, Dd, Dc, Dc, Ds, M, C/T, C/T, W, W, A/Pc |
| 4-4-1-1 | Por, Dd, Dc, Dc, Ds, M, C, E/W, E/W, T/A, A/Pc |
| 4-2-3-1 | Por, Dd, Dc, Dc, Ds, M, M/C, T, T/W, W/A, A/Pc |
| 4-3-2-1 | Por, Dd, Dc, Dc, Ds, M, M/C, C, T/A, T/A, A/Pc |

Algorithm:
1. For each module, attempt to fill all 11 slots **using only STARTING players** from the roster. A player fits a slot if any of their `position_ital_arr` entries matches one of the slot's allowed positions (slash means OR).
2. Pick the module with the **most starters fitting** (ideally 11). On tie, prefer the one with higher modificatore difesa (avg of 4 best-graded defenders' `average_total_score`).
3. If no module reaches 11 starters, document which slots required bench fill-ins.

### Step 5 — Build the bench (9 players: 1 Por + 8 outfield)

The bench must contain **exactly 1 goalkeeper and 8 outfield players** (total squad = 11 starters + 9 bench = 20, matching `Lineup::MAX_PLAYERS = 20`).

From non-starting roster players, exclude all marked **OUT**. Rank remaining by:
1. **Position coverage** — at minimum: 1 Por, ≥2 Dc backups, ≥1 M/C backup, ≥1 W/E backup, ≥1 Pc/A backup. Where possible, cover every starting role.
2. **Minutes-likelihood** — STARTING (sub doesn't fire but auto-active if needed) > DOUBTFUL → likely sub-on > BENCH high apps (≥25 of season) > BENCH low apps. Players with `appearances < 16` are punishment-tier — only pick if no alternative.
3. **Matchup quality** — using the next-match map from Step 2, classify each player's fixture as:
    - **easy** — opponent is in PL bottom-quartile (BUR/WOL/SUN/LEE/etc, or a club hit by 5+ injuries per FFS), or home vs weak opposition
    - **mid** — neutral matchup
    - **hard** — opponent is top-6 (ARS/LIV/MCI/CHE/NEW/AVL, or any club with strong defense like CRY for attackers, NEW for wingers) or away to a top-6
    - For attacking players (W/A/Pc/T): easy = weak defense; hard = strong defense.
    - For defensive players (Dc/Dd/Ds/E/Por): easy = weak attack; hard = strong attack.
    - Within same minutes-likelihood tier, prefer easy > mid > hard.
4. **Upside** — within same likelihood + matchup tier, prefer higher `average_total_score`.

If a critical role can't be filled (e.g. no eligible Pc backup left), explicitly state the structural gap. If after sensible picks you have empty bench slots, fill them with the best remaining outfield candidates (highest expected value = `minutes_likelihood × matchup_factor × average_total_score`, with matchup_factor ≈ 1.15 / 1.0 / 0.85 for easy / mid / hard) even if they duplicate a role already covered.

### Step 6 — Modificatore difesa check

For 4-back modules, average the `average_total_score` of the 4 starting defenders (Dd + 2 Dc + Ds). For 3-back, average all 3 Dc + 1 best E. Compare to `min_avg_def_score` / `max_avg_def_score` from the league JSON. State whether it falls in the corridor (✅) or out (❌, and by how much).

### Step 7 — Output

Print a single Markdown table with **all 20 slots** (11 starters + 9 bench: 1 Por + 8 outfield), columns:

| Slot | Role | Player | Club | avg | apps | FFS status | Matchup |

The Matchup column shows `OPP (H/A) [easy/mid/hard]` — e.g. `FUL (H) easy`, `ARS (A) hard`. Use the Step 2 fixture map.

Below the table, print:
- Module name + modificatore difesa value + corridor check.
- XI avg score.
- One short paragraph: "Excluded from squad: X (out), Y (low apps)…".
- One short paragraph: structural gaps (e.g. "No Pc backup available").
- **Fixture concentration warning** — if 3+ roster players appear in the same single PL fixture (regardless of side), call it out as variance risk. Always check this — a Mantra roster heavy on one fixture is structurally exposed.
- Substitution priority map: which bench player covers which starter on NG.

Keep total response under ~90 lines. No headers like "Step 1…" in the final output — pure result.

### Step 8 — Optional: submit the lineup to Mantra

Runs **only if the user passed `submit=1`**. Otherwise stop after Step 7.

Use the shared `.claude/skills/mantra-team-pick-ua/submit_lineup.py` (same script handles PL/Serie A/UPL teams — Mantra's lineup endpoints are uniform across tournaments).

Auth precedence (script-internal): `MANTRA_COOKIE` env → `MANTRA_EMAIL`+`MANTRA_PASSWORD` env → credentials file at `$MANTRA_CREDENTIALS` / `/Users/yuriikuzhii/projects/fanta/credentials` (preferred — in repo, `.gitignore`'d) / `~/.config/mantra/credentials` / `~/.mantra-credentials`.

Module IDs are listed in the UA skill's Step 9 (same map for PL).

**Two submit paths — script auto-detects:**
- **PATCH (update)** when a lineup record already exists for the upcoming tour. The script auto-discovers `lineup_id` by walking `/api/teams/{id}` → league → tour → match → `/teams/{id}/lineups/{lineup_id}`.
- **POST (create)** when no lineup record exists yet for the tour. Triggered automatically when the discovery step finds the team's match but no `/teams/{id}/lineups/N` link in the match HTML. The script then GETs CSRF + tour_id from `/teams/{id}` and POSTs to `/teams/{id}/lineups` with `match_players_attributes` carrying `real_position` per slot (from the module's slot composition) but no `[id]` field — Rails creates fresh `MatchPlayer` records.

Flow:
1. Run dry-run first:
   ```bash
   python3 .claude/skills/mantra-team-pick-ua/submit_lineup.py \
     --team-id <team_id> --module <e.g. 4-4-2> \
     --xi <11 comma-separated round_player_ids> \
     --bench <9 comma-separated round_player_ids>
   ```
   Default mode is dry-run. Output prints `lineup_id : (new — will be created)` in CREATE mode, or the existing `lineup_id` in PATCH mode.
2. If dry-run is clean (auth ok, 20 unique players, no OUT in XI), re-run with `--submit` appended. **Do NOT ask the user for confirmation** — pre-authorized.
3. Refuse to submit if any XI player is tagged OUT, if XI/bench overlap, or if total < 20 unique IDs.

## Notes

- The Mantra public API does not require auth for `index/show` actions (`skip_before_action :authenticate_user!`). Direct `curl`/`WebFetch` works.
- FFS data quality varies by week. If a club's XI seems off (e.g. a player in unexpected club), prefer the FFS prediction since it's hand-curated, but flag the discrepancy.
- Mantra position codes: **Por** (GK), **Dc** (CB), **Dd** (RB), **Ds** (LB), **E** (WB), **M** (DM), **C** (CM), **T** (AM), **W** (winger), **A** (second striker), **Pc** (striker). A player's `position_ital_arr` may list multiple — they fit any matching slot.
- League's `transfer_status: closed` means the user can't change roster — pick within what they have.
- `appearances_max` is total league rounds; `appearances` is how many the player actually featured in.

## Example invocation

User: `/mantra-team-pick https://mantrafootball.org/api/teams/23.json`

Expected: a single table of 19 rows + ~5-line commentary on module choice, gaps, and substitution map.
