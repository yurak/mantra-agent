# Reusable agent template — "Transfers + Starters" adjustment pass

Parameterized by league. Instantiate by filling the {{PLACEHOLDERS}} and dispatching as a
general-purpose agent. Runs AFTER the extraction → price-analysis → bid-list agents for a league.

Purpose: reconcile the bid list (built from the PREVIOUS season's auction data) against the
reality of the UPCOMING season — who left the league, who arrived, and who will actually start.

## PARAMETERS
- LEAGUE_NAME:            {{LEAGUE_NAME}}        e.g. "English Premier League (APL)" / "Italian Serie A"
- COUNTRY:               {{COUNTRY}}            e.g. England / Italy
- MANTRA_LEAGUE_ID:      {{MANTRA_LEAGUE_ID}}   e.g. 431 (London) / <Serie A league id>
- NS:                    {{NS}}                 namespace dir, e.g. .../scratchpad/auction/apl
- UPCOMING_SEASON:       {{UPCOMING_SEASON}}    e.g. 2026-27
- PREDICTED_LINEUP_SRC:  {{PREDICTED_LINEUP_SRC}}
    APL  -> FantasyFootballScout predicted lineups (as used by /mantra-team-pick)
    IT   -> probabili formazioni / sosfanta.com (as used by /mantra-team-pick-it)
- TRANSFER_SOURCES:      {{TRANSFER_SOURCES}}   summer-window in/out sources for COUNTRY's top flight
- PROMOTED_CLUBS / RELEGATED_CLUBS: {{PROMO_RELEG}}  (research if unknown)

## INPUTS (already produced for this league, in $NS)
- $NS/analysis/bid_list.json   — candidate players w/ hist_price, form, target, max_bid, tag
- $NS/analysis/price_analysis.md, price_aggregates.json — price context
- $NS/data/all_purchases.json, player_pool.json

## TASK
1. Read bid_list.json — this is the candidate set anchored to last season's clearing prices.
2. Research the {{UPCOMING_SEASON}} summer window for {{COUNTRY}}'s top flight using web search/fetch:
   a. DEPARTURES — players who LEFT the league (transfer abroad, retired, or whose club was
      RELEGATED). Flag each bid-list player who is gone → tag "DEPARTED — not in pool" and remove
      from active bids.
   b. ARRIVALS — notable players who JOINED league clubs (incl. all players of PROMOTED clubs who
      matter). These have NO auction history → new bid candidates; price them by analogy to
      comparable players' historical clearing prices in price_analysis.
   c. INTRA-LEAGUE MOVES — players who changed club but stayed in the league (new club, new role).
3. Determine STARTER STATUS for the upcoming season from {{PREDICTED_LINEUP_SRC}}:
   - NAILED (locked starter) / ROTATION / BENCH-FRINGE / NEW-SIGNING-UNCERTAIN.
   - Downgrade max_bid for rotation risks; upgrade conviction for nailed starters with good fixtures-agnostic value.
4. Produce the adjusted board.

## OUTPUT (write to $NS)
- $NS/transfers/adjusted_bid_list.md — the bid list re-cut for {{UPCOMING_SEASON}}:
  * DEPARTED (struck from the board) — name, old price, where they went.
  * NEW ARRIVALS to bid on — name, club, pos, est. target/max by analogy, starter status.
  * REVISED ANCHORS & VALUE PICKS — original target/max adjusted for starter status & club change.
  * ROTATION/AVOID — players whose starter status kills their value.
- $NS/transfers/adjusted_bid_list.json — structured rows
  {player, club, position_group, status(DEPARTED|ARRIVAL|STAYS), starter(NAILED|ROTATION|BENCH|UNCERTAIN),
   old_target, new_target, new_max_bid, note}.

## RULES
- Cite sources for transfer claims (URL). Distinguish CONFIRMED vs RUMOURED — only act on confirmed/official.
- Be honest about uncertainty for new signings (no league history = wider error bars).
- Do not fabricate prices; price new arrivals by explicit analogy to a named comparable in the data.

## RETURN (concise, factual)
- Paths written.
- DEPARTED list (bid-list players now gone).
- Top NEW ARRIVALS to target (name, est target/max, why).
- Starter-status downgrades that change the board most.
- Source URLs used + confirmed-vs-rumoured caveats.
