---
name: mantra-auction
description: "Analyze a Mantra classic-league AUCTION and produce a slot/budget-aware bid sheet for the initial (squad-building) auction. Reads the league's historical auction clearing prices, reconciles them against the upcoming season's confirmed transfers (departures/arrivals) and predicted starters, then builds a full 26-man squad bid that respects slot counts (GK/DEF/MID/ATT), budget, the staged auction (stage 1 = the 11 XI slots), and a chosen module. Parameterized per league (England/APL→FantasyFootballScout; Italy/Serie A→probabili formazioni). Runs as 4 separable agents writing to an isolated namespace. Examples: '/mantra-auction team=23', '/mantra-auction league=431 aggressive=1', '/mantra-auction team=7 country=Italy'."
---

# Mantra Auction — price analysis + bid sheet (classic leagues)

Analyze how a Mantra **classic** league's (`mantra_format=true`) auction cleared, and build a **bid sheet** for the next initial/squad-building auction. Unlike `mantra-team-pick*` (which sets a weekly lineup from an existing roster), this skill works the **auction market**: what every player cost, what they should cost next season, and exactly which players to bid on for which slots within budget.

## Inputs

Accept any of:
- Team id / URL: `team=23` or `https://mantrafootball.org/teams/23` → resolves `league_id`, `budget`.
- League id: `league=431`.
- `country=England|Italy` (default: infer from `tournament_id` — 2=England, 1=Italy).
- `aggressive=1` — load the XI / push higher MAX bids (see Step 6). Default = balanced.
- `module=4-2-3-1` — preferred formation for the stage-1 XI (default: pick best-fit).

**Run it as 4 separable agents** (the user prefers this), each writing to an isolated namespace
`<scratchpad>/auction/<league_slug>/` with subdirs `data/ analysis/ transfers/ recon/`. This keeps
the repo clean and lets the same pipeline be re-run for another league by swapping the config.

## Auth

All HTTP uses the proven session from the UA skill's helper:

```python
import sys, json, re
sys.path.insert(0, "/Users/yuriikuzhii/projects/fanta/.claude/skills/mantra-team-pick-ua")
import submit_lineup as S
sess = S.Session(); sess.login(*S.load_credentials())
st, final_url, html = sess.request("GET", "/leagues/431/auctions")
```

## Procedure

### Step 0 — League parameters (always do first)
1. `GET /api/teams/{id}.json` → `league_id`, **`budget`** (e.g. 260 = per-manager budget in M).
2. `GET /api/leagues/{league_id}.json` → `name`, **`teams_count`**, `mantra_format` (must be `true`), `tournament_id`, `status`, `round`.
3. **Squad size** = `initial_auction_in_count / teams_count` (e.g. 208 / 8 = **26**).
4. **Slot structure** (classic 26-man): **3 GK / 8 DEF / 8 MID / 7 ATT**. (Matchday = 11 XI + 9 bench = 20; the other 6 are squad reserves.)

### Step 1 — AGENT 1: extract auction data
Discover and scrape every auction for the league.
- Index: `GET /leagues/{league_id}/auctions` → parse all `/leagues/{league_id}/auctions/{auction_id}` links + their label ("Auction #1 Initial", "Intermediate", "Dropping Phase") and date range.
- Per auction, fetch **both** `…/auctions/{id}/transfers?type=in` (purchases — has PRICE) and `?type=out` (releases).
  - Pages are **div-based and paginated 30 rows/page** (`?page=N`); loop until a short page / clamped repeat. Columns: PLAYER · POSITIONS · TEAM · STATUS · **PRICE** · CLUB. The CLUB column (`transfer-player-club` logo slug) is the player's real club; the separate `transfer-team-image` is the fantasy-team logo — ignore it.
  - `.json` on auction/transfer URLs returns 406 — scrape HTML.
- Player pool + current value: `GET /api/players.json?filter[league_id]={id}` (paged 100/page) → `name`, `position_arr`, `club`, `average_total_score` (FORM — the usable value signal), `stats_price` (1–20 tier, **quantized to {1,5,10,15,20}** — use only as a marquee flag, NOT a granular price). `average_price`/`league_price` are 0/null — unusable.
- Write `data/auctions_raw.json`, `data/all_purchases.json` (flat in-rows tagged auction_id), `data/player_pool.json`.
- **Validate:** the Initial auction row-count must ≈ squad_size × teams_count (e.g. 208). Spot-check top prices.

### Step 2 — AGENT 2: price analysis
From `data/`, write `analysis/price_analysis.md` + `analysis/price_aggregates.json`:
- Initial-auction shape: total spend (≈ budget × teams), median/mean, **bucket counts** (floor-1M / 2-5 / 6-15 / 16-40 / 40M+). Expect a steep curve — typically ~30% clear at the 1M floor.
- By position group (GK/DEF/MID/ATT) and by granular token: where premiums sit (usually ST/AM/W) and where value is (usually GK/DEF/DM/WB).
- Elite anchors & dropoff curve; top-spend clubs; intermediate-vs-initial price behaviour.
- Join purchases↔pool **on `player_id`** (cleaner than name; ~90% match). Bargains (cheap + high form) vs overpays (dear + low form/apps).

### Step 3 — AGENT 3: base bid list
From `analysis/` + `data/`, write `analysis/bid_list.md` + `analysis/bid_list.json` (rows: player, club, position_group, positions, hist_price, form, target, max_bid, tag ∈ ELITE/VALUE/BARGAIN/OVERPAY). `target` ≈ historical clearing price nudged by form; `max_bid` = walk-away ceiling. New/unsold high-value pool players are candidates too.

### Step 4 — AGENT 4: transfers + starters adjustment (per-league, REUSABLE)
Use the template `transfers_starters_agent.md` (in this skill dir). It reconciles the bid list against the **upcoming** season:
- DEPARTURES — players who left the league (sold abroad, retired, **relegated** clubs) → strike off.
- ARRIVALS — new signings + **promoted**-club players → new candidates, priced **by named analogy** (no league history).
- STARTER STATUS — NAILED / ROTATION / BENCH / UNCERTAIN from the country's predicted-lineup source:
  - **England/APL** → FantasyFootballScout (as `mantra-team-pick`).
  - **Italy/Serie A** → probabili formazioni / sosfanta (as `mantra-team-pick-it`).
- Web research only; **CONFIRMED vs RUMOURED** — act on confirmed, flag rumours PROVISIONAL, cite source URLs. Window may be mid-flight → mark unresolved moves PROVISIONAL.
- Write `transfers/adjusted_bid_list.md` + `.json`.

### Step 5 — granular positions & module
Map every squad player to Mantra granular codes and pick a module from `submit_lineup.MODULE_SLOTS`.

| Pool label | Mantra code | | Pool label | Mantra code |
|---|---|---|---|---|
| GK | `Por` | | DM | `M` |
| CB | `Dc` | | CM | `C` |
| RB | `Dd` | | AM | `T` |
| LB | `Ds` | | W | `W` |
| WB | `E` | | FW | `A` |
| | | | ST | `Pc` |

Slot tokens accept groups (e.g. `E`←{Dd,Ds,E}; `M/C`←{M,C}; `W/A`←{W,A}; `A/Pc`←{A,Pc}; `T/W`←{T,W}; `E/W`←{Dd,Ds,E,W}). Pick the module that fits the squad's real shape — e.g. one elite `Pc` + AM-heavy → **4-2-3-1**; two playmakers behind a lone striker → **3-4-2-1**; two strikers → 3-5-2/4-4-2 (needs a 2nd `A/Pc`).

### Step 6 — build the bid sheet (slot/budget/stage-aware)
The auction is **staged**: **stage 1 = the 11 XI slots**; later stages fill the 15 bench/reserve slots. With N managers all bidding, premium players clear high in stage 1.
- **Budget split:** load stage 1 (the XI) — typically ~90% of budget (e.g. ~240 of 260M) — and floor the 15 later-stage slots (≈1–2M each; the floor tail is deep, so cheap fillers are gettable).
- Each XI slot: `target` (likely clearing) + `MAX` (walk-away vs rivals). `aggressive=1` → fewer/bigger anchors, higher MAX, accept a floor bench and more fixture/keystone risk.
- **Always validate with a script:** counts == 3/8/8/7, total `target` ≤ budget, XI slot tokens == chosen module's `MODULE_SLOTS`. Write `transfers/round1_auction_bid.json`.
- Output: position breakdown of all 26, the module XI table (slot · player · target · MAX), the floored bench (cover every line — GK+CB+FB+mid+att per the bench-diversity rule), reserves, and the "if you win/lose an anchor" lever (overspend on one anchor ⇒ downgrade a pivot).

## Output
A consolidated bid sheet: how the auction cleared (Step 2 headline numbers) → adjusted candidate board (Step 4) → the full 26-man slot-aware bid for the chosen module (Step 6), with a balanced and an aggressive variant when useful.

## Re-running for another league (e.g. Italy)
Swap the config: `league_id`, `country=Italy`, predicted-lineup source = probabili formazioni/sosfanta, namespace `auction/it/`. Everything else (endpoints, slot math, module logic) is identical. `tournament_id`: 1=Italy, 2=England.

## Notes / gotchas
- `mantra_format` must be `true` (classic). For `false` (eurocups/national) there is no squad auction — use `mantra-fanta-cup`/`mantra-national-cup`.
- `budget` comes from the **team** record; `teams_count` from the **league** record.
- Promoted/relegated sets reshape the pool — always confirm them in Step 4 (relegated-club players leave; promoted-club players enter).
- Bench in classic = 9 (1 GK + 8); fanta-cup = 5. Squad owned = 26.
