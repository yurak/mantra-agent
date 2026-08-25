---
name: mantra-national-cup
description: "Build and submit a Mantra fantasy lineup for NATIONAL-TEAM tournament tours (World Cup, Euro, Nations League, Africa Cup — any mantra_format=false tour whose participants are countries, not clubs; tournament_id 7=Euro, 9=Nations League, 10=World Cup, 22=Africa Cup). Pool comes from /slots (NOT /api/players), has no avg/price, and fixtures are a fictional sim draw — so player selection is driven by real-world availability + opponent strength, never Mantra club stats. Lineup is 11 XI + 5 bench, default module 3-4-3. Examples: '/mantra-national-cup team=426 tour=17347', '/mantra-national-cup 426 17347 submit=1', '/mantra-national-cup team=426 round=12'."
---

# Mantra Team Pick — National-Team Cup (World Cup / Euro / Nations League / Africa Cup)

Forked from [[mantra-fanta-cup]] for the **national-team** subset of fanta-cup tours, where the club-based half of that skill (club discovery, `/api/players` pool, domestic predicted-XI sources, modificatore-difesa corridor) does NOT apply. Use this skill whenever the tour's participants are **countries**.

**When this skill vs `mantra-fanta-cup`:** `league.mantra_format == false` AND the tour participants are national teams (`tournament_id` ∈ {7 Euro, 9 Nations League, 10 World Cup, 17 US Play-off, 22 Africa Cup}). For CLUB eurocups (CL=8, EL, Conference — actual clubs participate) use `mantra-fanta-cup` instead. For domestic leagues use `mantra-team-pick` (PL) / `-it` (Serie A) / `-ua` (UPL).

## What makes national tours different (the whole reason this skill exists)

1. **Pool comes from `/slots`, not `/api/players`.** `GET /slots?tour_id={tid}&position={Pos}` → JSON key `eurocup_players`, grouped by national team. Each entry: `id` (= round_player_id for submit), `name`, `position_arr`. **No `average_*`, `price`, or `appearances`** — Mantra exposes only club-competition stats elsewhere and they are MEANINGLESS for a national tour. Do not fetch or rank by them.
2. **Fixtures are a fictional sim draw** — there is no real match, so no per-match predicted XI to scrape. Selection is driven by (a) each player's **real-world national-team availability + nailed-starter role**, and (b) the **sim pairing's opponent strength** (for clean-sheet vs attacking-ceiling weighting). The sim mirrors real availability (a player injured/suspended/benched for his country won't score).
3. **Lineup = 11 XI + 5 bench = 16.** Per-team selection is a **min AND a max**, derived from the team count `N`: `min = floor(16/N)`, `max = ceil(16/N)`, with exactly `16 mod N` teams at the max and the rest at the min (the sum is always 16). Examples: 2 teams → 8 each; 4 → 4 each; **6 → min 2 / max 3** (4 teams give 3, 2 give 2); 8 → 2 each; **12 → min 1 / max 2**. Only when `N` divides 16 is it "exactly N each" — do NOT assume that. **Always grep the live rule from the new-form "Special conditions" (Step 2), BOTH lines** — missing the max silently rejects the POST.

## Inputs

- `/mantra-national-cup team=<team_id> tour=<tour_id>` (or positional `<team_id> <tour_id>`)
- `/mantra-national-cup team=<team_id> round=<N>` — derive the tour id (see Step 1).
- Optional `submit=1` — push after computing (default: recommend-only, but per saved feedback for the active WC team, submit is pre-authorized — see [[feedback-mantra-submit]]).
- Optional `module=<3-4-3|...>` — default `3-4-3` (what Mantra pre-fills). Only the default is exercised in practice; other modules need the PATCH flow (see Notes).

## Procedure

### Step 1 — Sanity check + find the tour

1. `GET /api/teams/{team_id}.json` → `league_id` (national-tour team records usually have empty `players[]` — that's normal).
2. `GET /api/leagues/{league_id}.json` → confirm `mantra_format == false`; note `tournament_id` (10=WC etc.) and `round` (the last *scored* round — it LAGS the settable upcoming tours). `link` points at the active tour, also lagging.
3. **Tour id:** tours are sequential per round. If given `round=N` and you know one anchor (e.g. WC league 571: R6=17343 ⇒ R10=17347, R11=17348, R12=17349), compute it; otherwise pass `tour=` explicitly. Confirm by loading the new-form (Step 2) — if it **redirects** to `/tours/{tid}`, that tour is **locked/past** (deadline gone, can't submit); stop and tell the user.

### Step 2 — Read the new-form (per-team rule, slot count, module)

`GET /teams/{team_id}/lineups/new?tour_id={tid}` (needs auth — uses the same creds as the submit script). From the HTML:
- **Per-team rule — grep BOTH lines:** `at least N player(s) from each team` AND `cannot select more than M player(s) from one team` (the max line is easy to miss; the form prints "cannot select more than", NOT "no more than" — match both). `N = floor(16/#teams)`, `M = ceil(16/#teams)`. E.g. 6 teams ⇒ at least 2 / no more than 3 ⇒ 4 teams give 3 + 2 give 2; 8 teams ⇒ 2 each. A POST that violates the max silently 200-redirects to `/lineups/new` with no lineup created (caught in Step 9).
- **Slot tokens** (default 3-4-3): the form renders `slot-position-{Token}` pairs (each appears twice). Deduped XI slots for 3-4-3 are: `Por / Dc Dc Dc / E E MC C / WA WA APc`.
- A 200 that stays on `…/lineups/new` = open; a redirect to `/tours/{tid}` = locked.

### Step 3 — Fetch the player pool (per position, via /slots)

For each position in `Por,Dc,Dd,Ds,E,M,C,W,T,A,Pc`:
```
GET /slots?tour_id={tid}&position={Pos}
```
Parse `data["eurocup_players"]` (dict keyed by national team → list of `{id,name,position_arr,...}`). Dedup by `id` into one pool; collect the set of participating national teams. (Reference helper pattern: import `submit_lineup` for an authed `Session`, then loop positions and dump a `pool.json` of `{id,name,team,position_arr}`.)

### Step 4 — Identify fixtures (sim pairings)

There are `#teams / 2` pairings (2 teams → 1, 6 → 3, 8 → 4). Read them in order:
```
[A, B, C, D, …] ⇒ A vs B, C vs D, …
```
Try `GET /tours/{tid}` (HTML) and collapse consecutive duplicate **national-team** names. **Fallback (often needed):** this page frequently renders the *manager-league* table (manager team names, not countries) — if you don't see the national teams there, derive the pairings from the pool's team set + opponent-strength research instead (the sim pairs strong-vs-weak; for a 2-team tour the pool's two teams ARE the single fixture). State all `#teams/2` pairings explicitly.

### Step 5 — Verify availability (WEB ONLY) + rank opponent strength

**Availability** — for every candidate, web-check current (in-tournament) national-team status: nailed starter / rotation / injured / suspended / late-arrival. Sources:
- Rotowire WC lineups `https://www.rotowire.com/soccer/lineups.php?league=WOC`
- **Sports Mole / SI / FourFourTwo / Goal predicted XIs** (per nation, per real fixture) — best for nailed-starter calls.
- **FotMob / Sofascore** (via WebSearch — anti-bot on direct fetch), Transfermarkt injury pages, FutbolFantasy per-nation squads.
- **Never** use Mantra `appearances`/`average_*` (club stats; the `/slots` pool doesn't even return them).

**Opponent strength** — rank all `#teams/2` pairings favourite-vs-underdog (FIFA ranking / bookmaker odds / the predicted-XI previews). This drives slotting in Step 6.

### Step 6 — Build XI + bench (default 3-4-3, exactly N per team)

3-4-3 slots and position fit (token must literally be in the player's `position_arr`; **`Ds`≠`Dd`** — the shared `E` tag does NOT bridge flanks; pure-`T` players fit NO 3-4-3 slot):

| Slot | Accepts |
|---|---|
| Por | Por |
| Dc ×3 | Dc |
| E ×2 | Ds / Dd / E (wingbacks) |
| MC | M or C |
| C | C |
| WA ×2 | W or A |
| APc | A or Pc |

**Slotting by opponent strength:**
- **Clean-sheet core (GK + 3 CBs):** take from FAVOURITES facing WEAK attacks. The biggest mismatch is your best clean-sheet bet — anchor GK + ≥1 CB there (a same-team GK+CB block is ideal). Never put a CB/GK against a strong attacking opponent.
- **Premium attackers (2×WA + APc):** the highest-ceiling wingers/striker of heavy favourites vs weak defences. Only one striker slot (APc) and two winger slots (WA) — pick the best 3 attackers, mind position fit.
- **Forced filler slots (the 2 E wingbacks + the 2 mids):** under the 2-per-team cap, some slots must come from underdogs. Put underdog players in **midfield (MC/C)** and, if unavoidable, wingbacks — NOT in CB/GK slots (where they bleed clean-sheet points vs a favourite).
- **Squad shape under the per-team min/max:** first satisfy the `min` from every team, then spend the spare slots (`16 − min×#teams`) on the strongest teams up to `max`. Push the **weakest / worst-matchup teams to the bench**. Examples: **2-team tour (8 each)** → favourite gives GK+CBs+striker in XI, underdog fills mids/wings + the opposing-GK bench hedge; **6-team (min2/max3)** → 4 teams at 3 + 2 at 2, put the 3s on the best matchups, the two weakest at 2 (1 XI + 1 bench, since 6 bench candidates > 5 bench slots ⇒ exactly 1 weak-team player starts); **8-team (2 each)** → split each team across XI/bench by value. Always keep a safe bench GK (below).

**Bench (5)** — coverage target: 1 GK + ≥1 Dc + ≥1 mid + ≥1 attacker. And:

> **Bench-GK rule (HARD).** The bench GK must be the **nailed #1 of a team facing a WEAK attack**. NEVER bench a minnow's GK that faces a tournament favourite — if your XI GK gets NG the auto-sub fields that keeper in his real match, he ships 4-6, and it tanks the whole score. Rank matches by opponent attack strength and spend a favourite's (or a 1-XI side's) 2nd slot on its #1 keeper facing the weakest attack. Confirm he's the *actual* starter (a benched backup scores nothing). User flagged this twice (R5, R10). See [[feedback-mantra-gk-pair]].

### Step 7 — Independent verification (MANDATORY before submit)

The builder must NOT self-approve. Dispatch a **separate VERIFIER subagent** (`Agent`, `general-purpose`). **Instruct it to do the web checks INLINE and NOT spawn its own sub-agents** (a delegating verifier once hung mid-run and returned no verdict). Hand it: the candidate (XI+bench with ids, module, rationale), tour id, the per-team rule (min AND max), all `#teams/2` pairings, and the `pool.json` path. It independently returns:
1. **Availability** (web only) — `ok | risky | likely-out` per XI starter, with source. Resolve specific doubts (injured stars, late arrivals, fringe vs nailed). Do NOT use Mantra stats.
2. **Strongest-pick challenge** — per slot, a better AVAILABLE player given the 2-per-team cap + opponent strength? Flag wrongly-benched premiums and note pure-`T` players can't play 3-4-3.
3. **Bench-GK check** — confirm the bench GK faces a weak attack AND is the real #1 (give the correct id if wrong).
4. **Rule/position compliance** — every team's count is within `[min, max]` and the 16 sum is correct; every slot's token fits (`Ds`≠`Dd`); no duplicates; correct ids for same-surname players (verify each id maps to the intended player).
5. **Verdict** — `APPROVE_AS_IS | APPROVE_WITH_SWAPS (out→in with ids) | NEEDS_REBUILD`.

Apply accepted swaps before submitting.

### Step 8 — Submit (shared script)

Default dry-run, then `--submit` if clean. **Do NOT ask for confirmation** (pre-authorized — [[feedback-mantra-submit]]). `--tour-id` is REQUIRED (league.link lags); `--bench` is **5** (the script auto-detects slot count from the new-form and validates).
```bash
python3 .claude/skills/mantra-team-pick-ua/submit_lineup.py \
  --team-id <team_id> --tour-id <tid> --module 3-4-3 \
  --xi  <11 round_player_ids, in slot order Por,Dc,Dc,Dc,E,E,MC,C,WA,WA,APc> \
  --bench <5 round_player_ids>            # add --submit on the second run
```
CREATE flow is native (parses new-form slots, POSTs to `/teams/{tid}/lineups`).

### Step 9 — Post-submit check (MANDATORY) — use the SHOW page, NOT the edit page

The `/edit` page is **React-rendered**: a regex for `round_player_id` returns **0 matches** even on a correct lineup — it is NOT a reliable check. Instead `GET /teams/{team_id}/lineups/{lid}` (SHOW) and assert:
- all 16 picked surnames are present in the HTML,
- `Module: 3-4-3` is shown,
- **zero** `warning` / `⚠` tokens (a ⚠ next to a player = that slot was rejected/empty → hard error; fix the offending position fit and re-submit).

### Step 10 — Output

One Markdown table of all 16 slots — columns: `# | Slot | Player | Team | Match` (no `avg`/`apps` — they don't exist here). Below it: all `#teams/2` pairings with favourite/underdog read, the clean-sheet + attack rationale, the bench-GK matchup, any forced-filler caveats, and the lineup id.

## Notes
- `round_player_id` = the `id` returned by `/slots`. Order the `--xi` list to match the 3-4-3 slot sequence; the script maps by position.
- **CREATE always lands as 3-4-3, and national tours stay on 3-4-3 in practice** — so this skill never changes module. (Edge case only: to field a pure-`T` star via e.g. 3-4-2-1, the full PATCH/edit mechanics live in [[feedback-mantra-national-tours]] — create a valid 3-4-3 first, then `GET …/lineups/{lid}/edit?team_module_id=N` → fill misfit slots → PATCH, and verify the module on the SHOW page.)
- A failed POST (e.g. per-team rule violated) silently 200-redirects to `/lineups/new` with no lineup created — the Step 9 SHOW check catches it.
- Auth/creds: the shared `submit_lineup.py` handles login (env `MANTRA_COOKIE`, or `MANTRA_EMAIL`+`MANTRA_PASSWORD`, or a `KEY=VALUE` credentials file at `/Users/yuriikuzhii/projects/fanta/credentials`). Reuse its `Session` for the read-only `/slots`, new-form, and SHOW fetches too.

## Related memory
- [[project-mantra-active-league]] — unqualified "set lineup for round N" = WC league 571 / team 426.
- [[feedback-mantra-gk-pair]] — bench-GK matchup rule (national multi-fixture variant).
- [[feedback-mantra-verify-starters]] — why the verifier exists (price ≠ will-play).
- [[feedback-mantra-national-tours]] — per-team cap scaling + /slots pool + module-change mechanics.
- [[feedback-mantra-submit]] — submit without confirmation.
