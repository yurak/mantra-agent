#!/usr/bin/env python3
"""Poll all configured leagues; build and submit a lineup for any round that is due.

Designed to be run on a schedule and do nothing most of the time. A run that
finds no open deadline costs no model tokens at all — the gate is pure HTTP.

    ./run.py --check                 what would happen, no model, no submit
    ./run.py --dry-run               pick a lineup, print it, do not submit
    ./run.py                         pick and submit anything inside its window
    ./run.py --league <key> --force  ignore the window (testing / manual catch-up)
"""

import argparse
import datetime as dt
import json
import pathlib
import subprocess
import sys

from mantra import data, discover, notify, oracle
from mantra.validate import bench_shape

ROOT = pathlib.Path(__file__).resolve().parent
STATE_DIR = ROOT / "state"
SUBMITTER = ROOT / "mantra" / "submit_lineup.py"
ALERTS_FILE = "alerts.json"  # under STATE_DIR; not a decision record


def ledger():
    """What this pipeline has spent, by month, from the committed decision records.

    An estimate that lives next to the decisions it paid for. The Console is the
    authority on the actual bill.
    """
    rows = []
    for path in sorted(STATE_DIR.glob("*.json")):
        if path.name == ALERTS_FILE:
            continue
        saved = json.loads(path.read_text())
        when = str(saved.get("checked_at") or "")[:7]
        rows.append((when, path.stem, saved.get("round"),
                     saved.get("cost_usd") or 0.0, saved.get("submitted")))
    if not rows:
        print("no decisions recorded yet")
        return
    by_month = {}
    for when, *_rest, cost, _ in [(r[0], r[1], r[2], r[3], r[4]) for r in rows]:
        by_month[when] = by_month.get(when, 0.0) + cost
    print(f"{'month':8} {'league':20} {'round':>5} {'cost':>8}  submitted")
    for when, league, rnd, cost, submitted in rows:
        print(f"{when:8} {league:20} {str(rnd):>5} {cost:>8.2f}  {submitted}")
    print()
    for month, total in sorted(by_month.items()):
        print(f"{month}: ${total:.2f} across "
              f"{sum(1 for r in rows if r[0] == month)} lineups")


def load_leagues(sess, only=None):
    cfg = json.loads((ROOT / "sources.json").read_text())
    leagues, skipped = discover.my_leagues(
        sess, cfg["tournaments"], set(cfg.get("exclude_teams") or []))
    for entry in skipped:
        print(f"[{entry['key']}] skipped: {entry['reason']}")
    if only:
        leagues = [lg for lg in leagues
                   if lg["key"] in only or str(lg["team_id"]) in only]
        if not leagues:
            sys.exit(f"no league matches {only}")
    return leagues


def first_time(league_key, kind, marker):
    """True the first time (league, kind) is seen with this marker, then False.

    Keeps a condition that persists across hourly runs to one alert, instead of
    twenty-four a day. The memory is committed with the other state.
    """
    path = STATE_DIR / ALERTS_FILE
    seen = json.loads(path.read_text()) if path.is_file() else {}
    if seen.get(league_key, {}).get(kind) == marker:
        return False
    seen.setdefault(league_key, {})[kind] = marker
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(seen, indent=2, sort_keys=True) + "\n")
    return True


def replayable(league_key, tour_id):
    """A previously computed pick for this exact tour, if we have one."""
    path = STATE_DIR / f"{league_key}.json"
    if not path.is_file():
        return None
    saved = json.loads(path.read_text())
    if saved.get("tour_id") != tour_id:
        return None
    if not all(saved.get(k) for k in ("module", "xi", "bench")):
        return None
    return saved


def record(league_key, payload, dry_run):
    """Write a decision. A dry run goes to state/dry-run/, never over the live
    record: that file is what --replay resubmits and what the ledger bills."""
    folder = STATE_DIR / "dry-run" if dry_run else STATE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{league_key}.json"
    path.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    return path


def submit(team_id, tour_id, module, xi, bench, live):
    args = [
        sys.executable, str(SUBMITTER),
        "--team-id", str(team_id),
        "--tour-id", str(tour_id),
        "--module", module,
        "--xi", ",".join(str(x) for x in xi),
        "--bench", ",".join(str(x) for x in bench),
        "--submit" if live else "--dry-run",
    ]
    proc = subprocess.run(args, capture_output=True, text=True)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def can_post(state, overwrite, now=None):
    """Whether there is a lineup form to post to.

    tour_state only probes the form when our fixture has no lineup yet, so for
    a lineup that is already set "open" stays False even while the round takes
    edits. --overwrite goes through the edit page instead; the countdown is the
    clock for that, and the submitter fails loudly if the edit is refused.
    """
    if state.get("open"):
        return True
    if overwrite and state.get("already_set") and state.get("deadline"):
        return state["deadline"] > (now or dt.datetime.now(dt.timezone.utc))
    return False


def _decision(state, tour_id, round_number, result, spend, submitted, dry_run, usage=()):
    tokens = lambda field: sum(getattr(u, field, 0) or 0 for u in usage)  # noqa: E731
    return {
        "checked_at": dt.datetime.now(dt.timezone.utc),
        "tour_id": tour_id, "round": round_number,
        "deadline": state["deadline"], "module": result["module"],
        "xi": result["xi"], "bench": result["bench"],
        "reasoning": result["reasoning"], "warnings": result["warnings"],
        "submitted": submitted, "dry_run": dry_run,
        "cost_usd": round(spend, 4),
        # Enough to explain an expensive round after the fact: a repair round
        # or a resumed pause shows up as extra calls, a fallback fetch as input.
        "model_calls": len(usage),
        "input_tokens": tokens("input_tokens"),
        "output_tokens": tokens("output_tokens"),
        "cache_read_tokens": tokens("cache_read_input_tokens"),
        "cache_write_tokens": tokens("cache_creation_input_tokens"),
    }


def handle(sess, league, args, events):
    key, team_id = league["key"], league["team_id"]
    meta = oracle.league_meta(sess, league["league_id"])
    league = {**league, **{k: meta[k] for k in ("min_avg_def_score", "max_avg_def_score")}}

    if meta["status"] != "active":
        print(f"[{key}] league is {meta['status']} — skipping")
        return True

    state, is_due, why = oracle.first_actionable(sess, meta, team_id)
    tour_id = state["tour_id"]
    round_number = meta["last_scored_round"] + (tour_id - meta["active_tour_id"])

    when = f", deadline {state['deadline_label']}" if state["deadline_label"] else ""
    print(f"[{key}] round {round_number} tour {tour_id}{when}: {why}")
    if state.get("fixture_missing"):
        msg = (f"our fixture is on neither tour {meta['active_tour_id']} "
               f"nor {meta['active_tour_id'] + 1}")
        print(f"[{key}] ⚠ {msg}")
        if first_time(key, "fixture_missing", meta["active_tour_id"]):
            events.append((key, "warning", msg))

    if state.get("already_set") and not args.overwrite:
        # --force is about ignoring the clock, not about overwriting a lineup
        # that is already in place. Without this, forcing one league re-runs the
        # model and replaces a lineup that may have been set by hand.
        return True
    if not is_due and not args.force:
        return True
    if args.check:
        print(f"[{key}] --check: would build a lineup now")
        return True

    roster_rows = data.roster(team_id, league["league_id"])
    table = data.as_table(roster_rows)
    print(f"[{key}] squad: {len(roster_rows)} players")

    saved = replayable(key, tour_id) if args.replay else None
    if saved:
        # Re-running the model to recover from a failed POST means paying twice
        # for the same decision. The stored pick is the same lineup.
        print(f"[{key}] replaying the stored pick for tour {tour_id} — no model call")
        result, usage = saved, []
    else:
        if args.replay:
            print(f"[{key}] no stored pick for tour {tour_id}; picking fresh")
        from mantra import pick as picker  # imported late: --check must not need the SDK
        result, usage = picker.pick(
            league, roster_rows, table, round_number,
            state["deadline_label"] or state["deadline"],
        )

    by_id = {p["id"]: p for p in roster_rows}
    names = lambda ids: ", ".join(  # noqa: E731
        (by_id.get(i) or {}).get("name", str(i)) for i in ids)
    print(f"[{key}] {result['module']}")
    print(f"[{key}] XI:    {names(result['xi'])}")
    print(f"[{key}] bench: {names(result['bench'])}")
    print(f"[{key}] {result['reasoning']}")
    for w in result["warnings"]:
        print(f"[{key}] ⚠ {w}")
        events.append((key, "warning", w))
    gaps = bench_shape(result["bench"], roster_rows)
    if gaps:
        print(f"[{key}] ⚠ bench does not cover: {', '.join(gaps)}")
        events.append((key, "warning", f"bench does not cover: {', '.join(gaps)}"))

    from mantra.pick import cost_of
    spend = cost_of(usage)
    print(f"[{key}] model calls: {len(usage)}, ≈${spend:.2f}")

    replacing = bool(state.get("already_set"))
    if not can_post(state, args.overwrite):
        # Only reachable via --force: there is no lineup form on a closed tour,
        # so there is nothing to post to. The pick itself is still recorded.
        print(f"[{key}] tour is not open — pick recorded, nothing submitted")
        record(key, _decision(state, tour_id, round_number, result, spend,
                              submitted=False, dry_run=True, usage=usage),
               dry_run=True)
        return True

    code, output = submit(team_id, tour_id, result["module"],
                          result["xi"], result["bench"], live=not args.dry_run)
    ok = code == 0
    if args.dry_run:
        print(f"[{key}] dry run: {output.splitlines()[-1] if output else ''}")
    else:
        # A successful create redirects to the tour page with no lineup id in the
        # URL, which the submitter reads as failure. The fixture row is the
        # authority on whether the lineup is actually there.
        # When replacing, the old lineup already shows there, so only the
        # submitter's own verdict on the edit POST says whether it took.
        _, html = oracle.fetch(sess, f"/tours/{tour_id}")
        ok = oracle.lineup_is_set(html, team_id) is True
        if replacing:
            ok = ok and code == 0
        if ok:
            print(f"[{key}] submitted — lineup confirmed on the tour page")
            events.append((key, "submitted",
                           f"round {round_number}: {result['module']}, confirmed on the tour page"))
        else:
            last = output.splitlines()[-1] if output else ""
            print(f"[{key}] SUBMIT FAILED: {last}")
            events.append((key, "failed", f"round {round_number}: submit failed: {last}"))

    record(key, _decision(state, tour_id, round_number, result, spend,
                          submitted=ok and not args.dry_run, dry_run=args.dry_run,
                          usage=usage),
           dry_run=args.dry_run)
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true",
                    help="gate only: no model call, no submit")
    ap.add_argument("--dry-run", action="store_true",
                    help="build the lineup but stop short of submitting")
    ap.add_argument("--league", action="append",
                    help="restrict to these league keys (repeatable)")
    ap.add_argument("--force", action="store_true",
                    help="act even outside the deadline window")
    ap.add_argument("--overwrite", action="store_true",
                    help="replace a lineup that is already set (implies a model call)")
    ap.add_argument("--replay", action="store_true",
                    help="reuse the stored pick for this tour instead of calling the model")
    ap.add_argument("--costs", action="store_true",
                    help="print what this pipeline has spent, by month, and exit")
    args = ap.parse_args()

    if args.costs:
        ledger()
        return

    # CI interleaves stdout and stderr by buffer, not by time — without this the
    # error from a failed league appears above the lines that led to it.
    sys.stdout.reconfigure(line_buffering=True)

    events, failures = [], []
    ok = False  # stays False if poll() is cut short by anything at all
    try:
        poll(args, events, failures)
        ok = not failures
    finally:
        # Reached on every exit, a failed login included: the watchdog must hear
        # about a run that broke, and the person about what it did or could not do.
        if events:
            notify.telegram(notify.summary(events))
        notify.heartbeat(ok=ok)

    if failures:
        sys.exit(f"failed: {', '.join(failures)}")


def poll(args, events, failures):
    try:
        sess = oracle.login()
        leagues = load_leagues(sess, args.league)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - login exits on bad credentials
        print(f"ERROR: {exc}", file=sys.stderr)
        events.append(("run", "failed", f"could not log in or list leagues: {exc}"))
        failures.append("login")
        return
    for league in leagues:
        try:
            if not handle(sess, league, args, events):
                failures.append(league["key"])
        except Exception as exc:  # noqa: BLE001 - one bad league must not stop the rest
            print(f"[{league['key']}] ERROR: {exc}", file=sys.stderr)
            events.append((league["key"], "failed", str(exc)))
            failures.append(league["key"])


if __name__ == "__main__":
    main()
