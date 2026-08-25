---
name: mantra-fanta-cup
description: "Build and submit a Mantra fantasy lineup for fanta-cup format tours (Champions League, Europa League, Conference League, Euro, Nations League, World Cup, Africa Cup — any tournament where league.mantra_format=false). Pool is restricted to clubs participating in the given tour. Lineup is 11 XI + 5 bench (vs 9 in classic Mantra). Examples: '/mantra-fanta-cup team=69 tour=17287', '/mantra-fanta-cup 69 17287 submit=1'."
---

# Mantra Team Pick — Fanta Cup (Eurocups, Euro, Nations League, World Cup)

Build a starting XI + 5-player bench for a Mantra **fanta-cup** tour. This format is used for non-domestic tournaments where `league.mantra_format = false` and Mantra restricts the player pool to clubs playing in the given tour.

Compared to `mantra-team-pick` / `-it` / `-ua` (classic Mantra, league play, 11+9=20):
- **Bench size: 5** (not 9). Total lineup = 11 + 5 = 16 slots.
- **Player pool**: only players of clubs participating in the specified tour. Pool is fetched per-tour, not per-roster (the user's "team" record may have empty `players[]`).
- **No fixed roster**: pick freely from all eligible pool players (subject to budget rules of the league).
- **Multiple source leagues**: a single fanta-cup tour can mix clubs from PL, Serie A, Bundesliga, La Liga, Liga Portugal, etc. Predicted XIs must come from the appropriate domestic source per club.

## Inputs

Accept any of:
- `/mantra-fanta-cup team=<team_id> tour=<tour_id>`
- `/mantra-fanta-cup <team_id> <tour_id>`
- Optional `submit=1` — push lineup to Mantra after computing. Default: recommend-only.
- Optional `module=<3-4-3|4-3-3|...>` — override the module (default `3-4-3`, which is what Mantra pre-fills on the new-form for fanta-cup).

## Procedure

### Step 1 — Sanity check

1. `GET /api/teams/{team_id}.json` → confirm `league_id`.
2. `GET /api/leagues/{league_id}.json` → confirm `mantra_format == false` (otherwise this is the wrong skill — use `mantra-team-pick` for PL, `-it` for Serie A, `-ua` for UPL). Note `tournament_id` (8=Europe CL, 7=Euro, 9=Nations League A, 10=World Cup, 17=US Play-off, 22=Africa Cup).
3. Optional: `GET /api/tournaments.json` to label the tournament for output.

### Step 2 — Identify participating clubs in the tour

Fetch `/tours/{tour_id}` HTML and look at fixtures. The page is React-rendered, but the HTML still contains `clubs/{club_id}` references (and SVG/image references that hint at clubs). Two complementary methods:

1. Regex `clubs/(\d+)` from the tour HTML — collect unique club IDs participating in the tour.
2. Cross-check by fetching `/api/players.json?filter[club_id][]={cid}&filter[tour_id]={tour_id}&page[size]=1` for each candidate `cid` — clubs with `meta.size > 0` are confirmed participants.

State the matched fixtures (e.g. "Aston Villa vs Nottingham Forest, Freiburg vs Braga"). If unsure, confirm with the user before continuing.

### Step 3 — Fetch player pool

For each participating club, fetch:

```
GET /api/players.json?filter[club_id][]={cid}&filter[tour_id]={tour_id}&page[size]=50
```

Combine into a single pool. Each entry includes: `id` (round_player_id used at submit), `name`, `first_name`, `club.name`, `club.tournament_id`, `position_ital_arr`, `appearances`, `appearances_max`, `average_total_score`, `average_base_score`.

### Step 4 — Get predicted XI per club (per-tournament source)

For each participating club, look up its predicted XI from the appropriate domestic source. The relevant tournament_ids and sources:

| tournament_id | League | Source |
|---|---|---|
| 1 | Italy (Serie A) | `https://www.fantacalcio.it/probabili-formazioni-serie-a` |
| 2 | England (Premier League) | `https://www.fantasyfootballscout.co.uk/team-news` |
| 3 | Germany (Bundesliga) | `https://www.kicker.de/bundesliga/aufstellung` (or WebSearch fallback) |
| 4 | France (Ligue 1) | `https://www.lequipe.fr/Football/Ligue-1` (or WebSearch) |
| 5 | Spain (La Liga) | `https://www.marca.com/en/football/laliga.html` (or WebSearch) |
| 11 | England 2nd Div (Championship) | WebSearch `Championship predicted lineups <gw>` |
| 12 | Netherlands (Eredivisie) | WebSearch `Eredivisie probable lineups round` |
| 13 | Belgium (Pro League) | WebSearch |
| 14 | Portugal (Primeira Liga) | `https://www.zerozero.pt/competicao/liga-portugal-betclic/edicao` (or WebSearch) |
| 15 | Ukraine (UPL) | No probable-lineups source — infer from last 3 starts (see `mantra-team-pick-ua` Step 3) |
| 18 | Poland (Ekstraklasa) | WebSearch |
| 19 | Brazil (Série A) | WebSearch `Brasileirão escalações provável` |
| 21 | Turkey (Süper Lig) | WebSearch |

Tag each pool player **STARTING / DOUBT / OUT / BENCH** using the same conventions as the per-league skills.

If a club's domestic source is locked behind a paywall or JS-rendered, fall back to a WebSearch query in the local language.

**For NATIONAL-TEAM tours (World Cup / Euro / Nations League) the fixtures are a fictional sim draw, so there is no per-match predicted XI to fetch.** Instead verify each player's **current availability + starter role for his national team** (injured? suspended? nailed starter vs fringe?), which transfers regardless of the sim pairing. World-Cup availability sources (from mantrafootball.org/links → "World Cup" tab, plus general):
- Rotowire predicted lineups (WC): `https://www.rotowire.com/soccer/lineups.php?league=WOC`
- FutbolFantasy per-nation squads: `https://www.futbolfantasy.com/world-cup/equipos/{nation}`
- **FotMob** (`fotmob.com`) and **Sofascore** (`sofascore.com`) — lineups + injuries; reach via WebSearch (anti-bot on direct fetch)
- Transfermarkt national-team injury/suspension pages; FPL Ukraine `https://fplukraine.com/wc-market`
- NOT web-fetchable: Telegram channels (`t.me/fotmops`, `t.me/FanteziFutbolAnaliz`) — skip in automated checks.
Base availability on these web sources ONLY. Do NOT use Mantra's per-player `appearances`/`average_*` — those are CLUB-competition stats and are irrelevant to (and misleading for) a national-team tour. The Mantra sim mirrors real availability (R2: Davies didn't play — real ACL; R5: De Arrascaeta OUT post-surgery despite healthy club apps), so real injury/lineup news is the genuine signal.

### Step 5 — Pick the best module + XI

Mantra fanta-cup defaults to **3-4-3** (`team_module_id = 1`) but the form lets you change it. Slot composition per module is identical to classic Mantra (see `mantra-team-pick-ua` Step 5 table).

**Weight by opponent strength (mandatory for national tours).** First rank the tour's matches by favourite vs underdog using the web (FIFA ranking, bookmaker odds, or the previews from the Step-4 sources — e.g. "Spain vs Cape Verde" = crush, "Iran vs New Zealand" = even). Then:
- **Attackers/wingers**: prefer those of a heavy FAVOURITE vs a weak defence (high goal/assist ceiling — e.g. Spain attackers vs Cape Verde).
- **GK + defenders (clean-sheet points)**: take from the team most likely to keep a clean sheet — a strong side vs a weak attack. Pick your XI GK from the biggest favourite-vs-weakest-attack matchup.
- **Avoid**: a team's DEFENCE/GK against a strong attacking opponent, and an underdog's attackers against a strong defence.
- For the forced weak-team filler slots, prefer players from the most EVEN weak-vs-weak match (best clean-sheet chance) over those facing a favourite (who'll get hammered).

Algorithm:
1. For each module, count how many STARTING pool players fit each slot (matching `position_ital_arr`).
2. Pick the module with the highest fit count. On tie, prefer higher modificatore difesa (avg of 4 best-graded defenders).
3. Build the 11 XI by picking the highest-value STARTING player per slot, weighted by the opponent-strength rules above.

If a slot can only be filled from BENCH/DOUBT, document the gap and fill with the highest expected-value DOUBT/BENCH candidate.

### Step 6 — Build the bench (5 players)

Bench = exactly 5 players (no goalkeeper requirement is enforced by the form, but include 1 GK as auto-sub safety). Rank candidates by:
1. **Position coverage** — at minimum: 1 Por, ≥1 Dc backup, ≥1 mid backup, ≥1 attacker backup. With only 5 slots this is tight.
2. **Likelihood** — STARTING (auto-active if XI player NG) > DOUBTFUL > BENCH high apps > BENCH low apps.
3. **Matchup** — easier opponent → higher matchup_factor.
4. **Upside** — `average_total_score`.

**Bench-GK matchup rule (HARD — national multi-fixture tours).** The bench GK must be the **nailed #1 of a team facing a WEAK attack** (the best clean-sheet matchup you can spare a slot for). NEVER bench the GK of a minnow that faces a tournament favourite — if your XI GK gets NG, the auto-sub fields that keeper in his real match, he ships 4-6, and it tanks the whole score into deep negative. Rank the tour's matches by opponent attack strength and source the bench GK from a favourite-vs-weak-attack side (e.g. a 1-XI favourite whose 2nd slot you spend on its GK). Also confirm the bench GK is the team's *actual* starter — benching a backup keeper who won't play is a wasted slot. Flagged by the user twice (R5, R10). See [[feedback-mantra-gk-pair]].

### Step 7 — Modificatore difesa check

Same as classic skills. 4-back: avg of 4 starting defenders (Dd + 2 Dc + Ds). 3-back: 3 Dc + 1 best E. Compare to `min_avg_def_score` / `max_avg_def_score`.

### Step 8 — Output

Print a single Markdown table with **all 16 slots**, columns:

| Slot | Role | Player | Club | League | avg | apps | Status | Matchup |

`Status` per league convention. `Matchup` shows the opponent + H/A + difficulty for that club's match in this tour.

Below the table, print:
- Module + modificatore difesa value + corridor check + XI avg.
- Fixture concentration: in fanta-cup with only 4–8 clubs in the tour, concentration is structurally high; flag any single match with 3+ of your players.
- Substitution priority map (5 bench → 11 XI).
- Excluded from squad / structural gaps.

### Step 8.5 — Independent verification (MANDATORY before submit)

Split responsibilities into two roles. The agent that built the lineup (BUILDER) must NOT self-approve — dispatch a **separate VERIFIER subagent** (`Agent` tool, `general-purpose`) that independently audits the candidate. This exists because R2 finished LAST: the builder skipped the availability check and started Davies/St Clair/Bombito, who didn't play. See [[mantra-verify-starters]].

Builder hands the verifier: the candidate (XI+bench with ids, module, per-pick rationale), the tour id, the per-team rule, the fixtures/matchups, and the pool file path. The verifier independently re-fetches data (does NOT trust builder reasoning) and returns:
1. **Availability** — **web check only.** For each XI starter, confirm current national-team availability/role via the World-Cup sources in Step 4 (Rotowire WOC, FutbolFantasy, FotMob/Sofascore via WebSearch, Transfermarkt injuries). Verdict ok|risky|likely-out per player, citing the source. **Do NOT use Mantra's `/api/players` `appearances`/`average_*` stats for this** — they are CLUB-competition numbers and are meaningless for a national-team tour (R5: De Arrascaeta's club apps looked fine but he was OUT for his country after surgery). The sim mirrors real availability and exposes NO pre-match flag (admin `Played minutes`/`In squad` are 0/blank until scored), so the external web check is the only valid "will-play" signal — do it, don't skip it.
2. **Strongest-pick challenge** — per slot, is there a better available player (≤2/team, fits the slot's position, weighted by OPPONENT STRENGTH per Step 5 — favourite's attackers, clean-sheet defence vs weak attack)? Explicitly evaluate the benched/unpicked premiums. Consider whether a different (freely-changeable) module fields more value.
3. **Rule/position compliance** — exactly N-per-team, positions fit the module's slots, bench size, no duplicates/empties.
4. **Verdict** — APPROVE_AS_IS | APPROVE_WITH_SWAPS (concrete out→in list) | NEEDS_REBUILD.

Builder applies accepted swaps, submits, then runs the **authoritative post-submit check (MANDATORY)**: GET `/teams/{tid}/lineups/{lid}/edit?team_module_id={N}` and assert that EVERY one of the 16 slots has a non-empty `round_player_id` value (regex each `match_players_attributes][n][round_player_id]`). Do NOT eyeball the SHOW page — it renders a ⚠️ icon and still *displays a name* for a slot the server actually REJECTED, so it reads as filled when it is empty. A ⚠️ next to any player = that slot was rejected/empty → hard error, fix before done.

**Position fit must be EXACT, especially flank slots.** A slot's token must literally appear in the player's `position_arr`. Critically, **`Ds` (left-back) and `Dd` (right-back) are NOT interchangeable** — a `Dd/E` player is REJECTED from a `Ds` slot (and vice-versa) even though both carry the `E` tag; the shared `E` does NOT bridge flanks. For a `Ds` slot pick a player whose array contains `Ds` (e.g. Iran's Hajsafi/Mohammadi `Ds/E`), for `Dd` one containing `Dd`. (This cost an empty LB slot in R5 — builder and verifier both wrongly assumed `Dd/E` covered `Ds`.) Prefer few high-confidence swaps over churn.

### Step 9 — Optional: submit

Runs only if `submit=1`. Use the shared `.claude/skills/mantra-team-pick-ua/submit_lineup.py` with **two flags specific to fanta-cup**:

```bash
python3 .claude/skills/mantra-team-pick-ua/submit_lineup.py \
  --team-id <team_id> \
  --tour-id <tour_id> \
  --module <e.g. 3-4-3> \
  --xi <11 round_player_ids> \
  --bench <5 round_player_ids>
```

Key differences vs classic submit:
- **`--tour-id` is required for fanta-cup** because `league.link` points at the league's "current" tour, not necessarily the fanta-cup tour the user is targeting. Without `--tour-id`, the script auto-discovers from league.link, which may be wrong tour.
- **`--bench` length is 5**, not 9. The script auto-detects the slot count from the new-form (`/teams/{tid}/lineups/new?tour_id=X`) and validates `len(bench)` matches.
- The script's CREATE flow handles fanta-cup natively: it parses the new-form for slot positions (which is also a sanity check on the chosen module) and POSTs to `/teams/{tid}/lineups`.

Default mode is dry-run. If clean (auth ok, slot count matches, no OUT in XI), re-run with `--submit` immediately. **Do NOT ask for confirmation** — pre-authorized.

## Notes

- The Mantra player pool API for a specific tour: `GET /api/players.json?filter[club_id][]={cid}&filter[tour_id]={tid}` returns only round_players that exist for that tour. Use `meta.size` to verify before iterating.
- `round_player_id` for fanta-cup is the same id as `player.id` returned by the API (Mantra reuses ids across formats).
- The new-form (`/teams/{tid}/lineups/new?tour_id={tid}`) is the canonical source for slot count and pre-filled module. If Mantra changes bench size for a future format, the script's auto-detection will catch it.
- If `tournament_id` corresponds to an international team competition (Euro, World Cup, Nations League), "clubs" are national teams — predicted XI sources are different (BBC Sport, ESPN, official federation pages). Pool comes from `GET /slots?tour_id={tid}&position={Pos}` (JSON key `eurocup_players`, grouped by national team; `player.id` = round_player_id), NOT `players.json`.
- **Per-team selection limit scales with tour size.** National tours enforce a fixed count from EACH participating team: `per_team = 16 / number_of_teams_in_tour`. 4-team tour → exactly 4 each; **8-team tour → exactly 2 each**. The live rule is printed in the new-form's "Special conditions" ("at least N / no more than N from each team") — read it before building; do NOT assume 4. Violating it makes the POST silently 200-redirect back to `/lineups/new` with no error and no lineup created.
- **CREATE always lands as default 3-4-3; switch module via a follow-up PATCH.** `POST /teams/{tid}/lineups` ignores a non-default `team_module_id` and saves 3-4-3 (filling only slots whose players fit 3-4-3, leaving misfits empty). To use another module, do a 2-step flow: (1) create a valid 3-4-3, (2) `GET /teams/{tid}/lineups/{lid}/edit?team_module_id={N}` — this re-renders for module N (fitting players carry over, misfit slots render EMPTY), then PATCH `POST /teams/{tid}/lineups/{lid}` with `_method=patch`, `lineup[team_module_id]={N}`, per XI slot `[real_position]` (as rendered) + `[round_player_id]` + `[id]`, bench `[round_player_id]`+`[id]`. This is exactly what the UI "Change module" link does. **This SAVES the new module** — earlier notes claiming it can't are wrong.
- **Verify the saved module on the SHOW page, NOT the edit page.** `/teams/{tid}/lineups/{lid}` shows "Module: X-Y-Z" + all players by role — authoritative. The `lineup[team_module_id]` hidden field on `/edit` reflects the TEAM's default module, not the lineup's saved module (this mismatch caused a false "module reverted to 3-4-3" diagnosis).
- **Module choice matters under the per-team cap.** With only 2 players allowed per team, a module with T / T/A slots (e.g. 3-4-2-1) lets you field a pure-T star (e.g. Musiala) and pack more 15+ assets than a 3-4-3 (which has no T slot and only one A/Pc, forcing pure-T players and a 2nd elite striker out of the XI entirely).
- League's `transfer_status: closed` means the user can't change roster — this matters less for fanta-cup since the pool is set by the tour, not the roster.

## Example invocation

User: `/mantra-fanta-cup 69 17287 submit=1`

Expected: a single table of 16 rows + 5–10 lines of commentary, then a dry-run preview, then auto-submit since dry-run is clean.
