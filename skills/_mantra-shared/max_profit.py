#!/usr/bin/env python3
"""
Compute the maximum starting-XI score a Mantra team could have achieved in a
past round, given the actual per-player scores from the Mantra public API.

Considers all 12 Mantra modules; for each, finds the max-weight assignment of
roster players to slots respecting position eligibility (slash = OR). The
best module wins.

Bench is intentionally NOT modeled — this answers "what was the ceiling of my
starting XI", not "what would auto-substitutions have given me".

Usage:
    max_profit.py --team-id 7 --round 36

The Mantra public API is unauthenticated for index/show actions, so no
credentials are needed.
"""

import argparse
import json
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "https://mantrafootball.org"
UA = "Mozilla/5.0 (max-profit.py)"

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


def fetch_json(path):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_round_stat(player_id, round_number):
    """Return per-round stat for a player, or a 'did-not-play' marker.

    Includes substitutes — anyone with played_minutes > 0 counts. Score returned
    is total_score (base grade + bonuses − maluses), the same value Mantra credits
    to the lineup.
    """
    try:
        stats = fetch_json(f"/api/players/{player_id}/stats.json")["data"]
    except Exception as e:
        return {"player_id": player_id, "total": None, "base": None, "minutes": None, "err": str(e)}
    rs = next((r for r in stats["round_stats"]
               if r.get("tournament_round_number") == round_number), None)
    if not rs:
        return {"player_id": player_id, "total": None, "base": None, "minutes": None, "err": "no round entry"}
    minutes = rs.get("played_minutes") or 0
    if minutes <= 0:
        return {"player_id": player_id, "total": None, "base": None, "minutes": 0, "err": "0 minutes"}
    return {
        "player_id": player_id,
        "total": float(rs["total_score"]),
        "base": float(rs["base_score"]),
        "minutes": int(minutes),
        "err": None,
    }


def slot_accepts(slot, positions):
    """Slot like 'M/C' accepts a player whose positions_arr contains any of M, C."""
    return bool(set(slot.split("/")) & set(positions))


def best_assignment(slots, candidates):
    """
    Find max-sum assignment of one candidate per slot, respecting position eligibility.
    candidates: list[dict] each with at least {"positions": [str], "score": float, "idx": int}.
    Returns (best_sum, [cand_idx_or_None per slot]).
    """
    n = len(slots)
    valid_per_slot = [
        [c for c in candidates if slot_accepts(slots[s], c["positions"])]
        for s in range(n)
    ]
    # Order slots by num_options ascending (most constrained first) — better pruning.
    order = sorted(range(n), key=lambda s: len(valid_per_slot[s]))

    best = {"score": -float("inf"), "assign": [None] * n}

    def upper_bound(idx, used):
        # Loose UB: each remaining slot gets its best-available candidate (may collide).
        total = 0.0
        for k in range(idx, n):
            s = order[k]
            best_s = 0.0
            for c in valid_per_slot[s]:
                if c["idx"] not in used and c["score"] > best_s:
                    best_s = c["score"]
            total += best_s
        return total

    def recurse(idx, used, current_sum, assign):
        if idx == n:
            if current_sum > best["score"]:
                best["score"] = current_sum
                best["assign"] = list(assign)
            return
        if current_sum + upper_bound(idx, used) <= best["score"]:
            return
        s = order[idx]
        # Try unfilled (slot stays empty if no valid candidate available — XI incomplete).
        opts = sorted(
            (c for c in valid_per_slot[s] if c["idx"] not in used),
            key=lambda c: -c["score"],
        )
        if not opts:
            assign[s] = None
            recurse(idx + 1, used, current_sum, assign)
            return
        for c in opts:
            used.add(c["idx"])
            assign[s] = c["idx"]
            recurse(idx + 1, used, current_sum + c["score"], assign)
            used.discard(c["idx"])
            assign[s] = None

    recurse(0, set(), 0.0, [None] * n)
    return best["score"], best["assign"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--team-id", type=int, required=True)
    ap.add_argument("--round", type=int, required=True,
                    help="tournament_round_number (e.g. 36 for round 36)")
    args = ap.parse_args()

    team = fetch_json(f"/api/teams/{args.team_id}.json")["data"]
    league_id = team["league_id"]
    league = fetch_json(f"/api/leagues/{league_id}.json")["data"]
    qs = urllib.parse.urlencode([
        ("filter[team_id][]", args.team_id),
        ("filter[league_id]", league_id),
        ("page[size]", 50),
    ])
    roster = fetch_json(f"/api/players.json?{qs}")["data"]

    print(f"Team {args.team_id} · League '{league['name']}' (id={league_id}, "
          f"tournament_id={league['tournament_id']})")
    print(f"Round {args.round} · roster size {len(roster)}")

    # Fetch round_stats in parallel.
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda p: fetch_round_stat(p["id"], args.round), roster))
    by_id = {r["player_id"]: r for r in results}

    candidates, did_not_play = [], []
    for i, p in enumerate(roster):
        r = by_id[p["id"]]
        full = f"{p.get('first_name') or ''} {p['name']}".strip()
        positions = p.get("position_ital_arr") or []
        club = (p.get("club") or {}).get("code", "?")
        row = {"idx": i, "id": p["id"], "name": full, "club": club,
               "positions": positions, "score": r["total"], "base": r["base"],
               "minutes": r["minutes"]}
        # Include anyone who played > 0 minutes (subs included). total_score may be
        # 0 for a brief sub appearance — still legitimate; the optimizer simply
        # won't pick them if they don't beat alternatives.
        if r["minutes"] is None or r["minutes"] <= 0:
            row["err"] = r["err"] or "did not play"
            did_not_play.append(row)
        else:
            candidates.append(row)

    print(f"Played: {len(candidates)} · Did not play / 0 score: {len(did_not_play)}\n")

    if not candidates:
        sys.exit("No players with scores — nothing to optimize.")

    best_overall = {"module": None, "score": -float("inf"), "assign": None}
    per_module = []
    for module, slots in MODULE_SLOTS.items():
        score, assign = best_assignment(slots, candidates)
        per_module.append((module, score))
        if score > best_overall["score"]:
            best_overall = {"module": module, "score": score, "assign": assign}

    print(f"{'Module':<10} {'Max XI':>8}")
    for module, score in sorted(per_module, key=lambda x: -x[1]):
        flag = " ★" if module == best_overall["module"] else ""
        print(f"{module:<10} {score:>8.2f}{flag}")

    print(f"\n★ Best module: {best_overall['module']} → max XI total = {best_overall['score']:.2f}\n")

    slots = MODULE_SLOTS[best_overall["module"]]
    by_idx = {c["idx"]: c for c in candidates}
    print(f"{'Slot':<5} {'Role':<6} {'Player':<22} {'Club':<5} {'Pos':<10} "
          f"{'Mins':>5} {'Base':>6} {'Total':>6}")
    print("-" * 76)
    for s in range(11):
        cand_idx = best_overall["assign"][s]
        if cand_idx is None:
            print(f"{s+1:<5} {slots[s]:<6} {'(unfilled)':<22} {'-':<5} {'-':<10} "
                  f"{'-':>5} {'-':>6} {'-':>6}")
            continue
        c = by_idx[cand_idx]
        print(f"{s+1:<5} {slots[s]:<6} {c['name'][:21]:<22} {c['club']:<5} "
              f"{'/'.join(c['positions']):<10} {c['minutes']:>5} "
              f"{c['base']:>6.2f} {c['score']:>6.2f}")

    if did_not_play:
        print(f"\nDid not play / 0 score ({len(did_not_play)}):")
        for r in did_not_play:
            print(f"  - {r['name']} ({r['club']}) — {r.get('err','?')}")


if __name__ == "__main__":
    sys.exit(main())
