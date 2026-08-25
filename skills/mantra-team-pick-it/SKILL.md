---
name: mantra-team-pick-it
description: "Italian Serie A version of mantra-team-pick. Given a Mantra fantasy team URL or ID for an Italian league (mantrafootball.org), build optimal starting XI and 9-player bench (1 GK + 8 outfield) for the next round by cross-referencing the team roster with probabili formazioni (predicted lineups) for Serie A. Outputs a single consolidated table with matchup column and fixture-concentration warnings. Examples: '/mantra-team-pick-it https://mantrafootball.org/api/teams/123.json', '/mantra-team-pick-it 123', '/mantra-team-pick-it 123 source=https://www.sosfanta.com/probabili-formazioni'"
---

# Mantra Team Pick — Italy (Serie A)

Build a starting XI + bench for the next round of a Mantra fantasy football team competing in **Serie A** (Italian league). Same data flow as `mantra-team-pick` but uses Italian probabili-formazioni source instead of FantasyFootballScout.

## Inputs

Accept any of:
- Full URL: `https://mantrafootball.org/api/teams/123.json`
- HTML URL: `https://mantrafootball.org/teams/123`
- Bare ID: `123`
- Optional source override: `source=<URL>` — defaults to `https://www.fantacalcio.it/probabili-formazioni-serie-a` if not provided.

Extract team id and use `https://mantrafootball.org/api/teams/{id}.json`.

## Procedure

### Step 1 — Fetch team & roster

Same as `mantra-team-pick`:

1. `GET https://mantrafootball.org/api/teams/{id}.json` → returns `players: [ids]`, `league_id`.
2. `GET https://mantrafootball.org/api/leagues/{league_id}.json` → returns `min_avg_def_score`, `max_avg_def_score`, `round`, `mantra_format`, `tournament_id`.
3. `GET https://mantrafootball.org/api/players.json?filter[team_id][]={id}&filter[league_id]={league_id}&page[size]=50` → returns full roster with `position_ital_arr`, `club`, `average_total_score`, `appearances`, `appearances_max`.

**Sanity check:** verify `tournament_id == 1` (Serie A in Mantra). If it's 2 (Premier League) — wrong skill, suggest `/mantra-team-pick` instead. Other tournament_ids (La Liga, Bundesliga, etc.) — flag and proceed best-effort.

If the count of returned players differs from `players.length`, fetch missing ones individually via `/api/players/{player_id}.json`.

### Step 2 — Fetch probabili formazioni + fixtures

`GET <source_url>` via `WebFetch`. Default: `https://www.fantacalcio.it/probabili-formazioni-serie-a`. Other commonly-used Italian sources:
- `https://www.sosfanta.com/probabili-formazioni` — SosFanta
- `https://www.fantacampione.com/probabili-formazioni` — FantaCampione
- `https://www.gazzetta.it/calcio/fantanews/probabili-formazioni/` — Gazzetta

Ask the model to return for **every Serie A club**:
- The predicted starting XI (full list of 11 names) — Italian sources call this `Titolare` or `Probabile titolare`.
- All players listed under `Indisponibili` / `Infortunati` / `Squalificati` (out / injured / suspended).
- All players listed under `Ballottaggio` / `In dubbio` with their percentages (e.g. `Ballottaggio 60%-40%` means the higher-% player likely starts).
- The next match — Italian sources usually show fixture lists for the upcoming `giornata` (matchday). Format: `HOME-AWAY` or `HOME vs AWAY`. Capture each club's opponent and (C) casa = home / (T) trasferta = away. Translate to (H)/(A) for output.

Build a `{club → next_opponent, home/away}` map. If a club is missing on the source, state which clubs you couldn't verify.

### Step 3 — Tag each roster player

For each roster player, mark status:
- **STARTING** — name in their club's predicted XI (`titolare`).
- **DOUBTFUL X%** — listed under `ballottaggio` with their probability (NB: in Italian sources % usually means "% chance to play", **higher = more likely to start** — opposite of FFS convention). If `Ballottaggio 60-40` and our player is on the 60% side, treat as likely-starting.
- **OUT** — listed under `indisponibili` / `infortunati` / `squalificati` / `non convocato`.
- **BENCH** — not in XI, not in any list (likely matchday bench).

Watch for name-collisions — Italian rosters have many shared surnames (multiple "Rodriguez", "Martinez", "Pereira"). Match by club + first name where ambiguous.

If a roster player's `club` in the API differs from their real-life Serie A club (mid-season transfer not reflected): flag explicitly and use the **API club** for matchup classification.

### Step 4 — Pick the best module

Mantra modules and slot composition (from `config/mantra/team_modules.yml` — same for both Serie A and Premier League):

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

**Note for Serie A:** Italian football traditionally favors 3-back schemes (3-5-2, 3-4-2-1, 3-4-1-2 are very common). You may find more 3-CB starters and fewer Dd/Ds in Serie A rosters than PL. The algorithm is the same — pick the module that fits the most starters.

Algorithm:
1. For each module, attempt to fill all 11 slots **using only STARTING players** from the roster. A player fits a slot if any of their `position_ital_arr` entries matches one of the slot's allowed positions (slash means OR).
2. Pick the module with the **most starters fitting** (ideally 11). On tie, prefer the one with higher modificatore difesa.
3. If no module reaches 11 starters, document which slots required bench fill-ins.

### Step 5 — Build the bench (9 players: 1 Por + 8 outfield)

The bench must contain **exactly 1 goalkeeper and 8 outfield players** (total squad = 11 starters + 9 bench = 20).

From non-starting roster players, exclude all marked **OUT**. Rank remaining by:
1. **Position coverage** — at minimum: 1 Por, ≥2 Dc backups, ≥1 M/C backup, ≥1 W/E backup, ≥1 Pc/A backup. Cover every starting role where possible.
2. **Minutes-likelihood** — STARTING > DOUBTFUL ≥50% likely > BENCH high apps (≥25 of season) > BENCH low apps. Players with `appearances < 16` are punishment-tier.
3. **Matchup quality** — using next-match map from Step 2:
    - **easy** — opponent is in Serie A bottom-quartile (typically: VEN/EMP/MON/COM/PAR/CRE/LEC depending on season), or club hit by 5+ injuries
    - **mid** — neutral
    - **hard** — opponent is top-6 (typically: INT/JUV/MIL/NAP/ATA/ROM/LAZ/FIO depending on season) or away to a top-6
    - For attacking players (W/A/Pc/T): easy = weak defense; hard = strong defense.
    - For defensive players (Dc/Dd/Ds/E/Por): easy = weak attack; hard = strong attack.
    - Within same likelihood tier, prefer easy > mid > hard.
4. **Upside** — within same likelihood + matchup tier, prefer higher `average_total_score`.

If a critical role can't be filled, state the structural gap. Fill remaining bench slots by `likelihood × matchup_factor × avg` (matchup_factor ≈ 1.15 / 1.0 / 0.85 for easy / mid / hard).

### Step 6 — Modificatore difesa check

For 4-back modules: avg of 4 starting defenders (Dd + 2 Dc + Ds).
For 3-back modules: avg of 3 Dc + 1 best E.
Compare to `min_avg_def_score` / `max_avg_def_score` from the league JSON. State whether it falls in the corridor (✅) or out (❌, by how much).

### Step 7 — Output

Print a single Markdown table with **all 20 slots**, columns:

| Slot | Role | Player | Club | avg | apps | Status | Matchup |

Status uses Italian-aware tags: `titolare ✅` / `ballottaggio X%` / `panchina` / `OUT — infortunato/squalificato`.
Matchup column: `OPP (H/A) [easy/mid/hard]` — e.g. `EMP (H) easy`, `INT (A) hard`.

Below the table, print:
- Module name + modificatore difesa value + corridor check + XI avg.
- Excluded from squad: X (out), Y (low apps)…
- Structural gaps (e.g. "No Pc backup available").
- **Fixture concentration warning** — if 3+ roster players appear in the same single Serie A fixture, call it out as variance risk.
- Substitution priority map: which bench player covers which starter on NG.

Keep total response under ~90 lines. No headers like "Step 1…" in the final output — pure result.

## Notes

- Mantra Italian league `tournament_id` is typically `1`; PL is `2`. Verify before continuing.
- Mantra position codes (same as PL): **Por**, **Dc**, **Dd**, **Ds**, **E**, **M**, **C**, **T**, **W**, **A**, **Pc**.
- Italian sources often list players under multiple sections (`titolare` + `ballottaggio`). If both, prefer `ballottaggio %` as the more specific signal.
- Serie A has 38 rounds (`appearances_max` ≈ 38, vs 35 typical for tracked rounds in PL Mantra config).
- League `transfer_status: closed` means user can't change roster — pick within what they have.
- If the source URL fails (404, paywall, JS-rendered content not extracted), try fallback sources in order: sosfanta.com → fantacampione.com → gazzetta.it.
- When the same player appears in multiple sources with conflicting status, prefer the **most recently updated** source (probabili are refined throughout the week, with last update typically Friday/Saturday morning before Sunday matchday).

## Example invocation

User: `/mantra-team-pick-it 123`

Expected: a single table of 20 rows + ~5–10 lines of commentary on module choice, gaps, fixture concentration, and substitution map. Default source is fantacalcio.it; user can override with `source=<url>`.
