# Reliability Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every way a round can go without a lineup either fail loudly or alert somebody, and remove the rule drift that can produce lineups Mantra rejects.

**Architecture:** Slot rules move into one module that every entry point imports. Scraping invariants raise a typed `oracle.Broken` instead of returning a state that reads as "nothing to do". The model call handles `pause_turn` and bad JSON, and repairs with full context. `run.py` collects events and hands them to a small `notify` module (Telegram plus a healthchecks.io dead-man ping). Dry-runs stop overwriting live records, and the CI push rebases and retries.

**Tech Stack:** Python 3.9+ stdlib, `anthropic` SDK, pytest, GitHub Actions.

**Spec:** the architecture review in this session (items H1, H2, H4, M1, M2, M5). Agreed with the user: E slot accepts {Dd, Ds, E}.

## Global Constraints

- Stdlib only outside `pick.py` (no new dependencies).
- Tests run offline: no network, no real submitter, no real Anthropic client.
- `notify` never raises. A notification failure must not fail a run or block a submit.
- Telegram and healthcheck are optional. When their env vars are unset, they do nothing.

## Review Focus

1. Expired session: Mantra redirects to `/users/sign_in` with HTTP 200. Expected: `Broken` is raised and the league fails red. Test: `test_sign_in_redirect_is_broken` (Task 2).
2. Countdown markup changes while the form is still open. Expected: `Broken`, not "round not opened yet". Test: `test_open_form_without_countdown_is_broken` (Task 2).
3. Model turn ends in `pause_turn`. Expected: the turn continues, and no repair attempt is spent on it. Test: `test_pause_turn_is_continued` (Task 3).
4. A dry-run on a tour that already has a live submitted record. Expected: the live record is unchanged. Test: `test_dry_run_does_not_touch_live_record` (Task 5).
5. Telegram API is down. Expected: the run result is unaffected. Test: `test_notify_swallows_network_errors` (Task 4).

---

### Task 1: One source of slot rules

**Files:**
- Create: `mantra/rules.py`
- Modify: `mantra/submit_lineup.py` (MODULE_MAP / MODULE_SLOTS become imports), `mantra/validate.py`, `mcp/mantra_mcp.py`, `skills/_mantra-shared/max_profit.py`
- Test: `tests/test_rules.py`

**Interfaces:**
- Produces: `mantra.rules.MODULE_MAP: dict[str,int]`, `MODULE_SLOTS: dict[str,list[str]]`, `SLOT_ACCEPT: dict[str,set[str]]`, `slot_accepts(token: str, positions) -> bool`

- [ ] Test: every module has 11 tokens and each token is a key of SLOT_ACCEPT; `slot_accepts("E", ["Dd"])` is true; `slot_accepts("Ds", ["Dd", "E"])` is false; `validate.SLOT_ACCEPT is rules.SLOT_ACCEPT`; MCP and max_profit use `rules.slot_accepts`.
- [ ] Move the tables, then have the four call sites import them. `max_profit.py` adds the repo root to `sys.path`.
- [ ] Run `pytest -q`. Everything passes. Commit.

### Task 2: Scraping failures raise instead of no-op

**Files:** Modify `mantra/oracle.py`, `mantra/discover.py`, `run.py`. Test: `tests/test_gate.py`

**Interfaces:**
- Produces: `oracle.Broken(RuntimeError)`, `oracle.fetch(sess, path) -> (final_url, html)` (raises Broken on non-200 or a sign-in redirect), and `first_actionable(...)` adding `state["fixture_missing"] = True` when neither candidate tour holds our fixture.

- [ ] Tests, using a fake session that maps a path to (status, final, html):
  - `test_http_error_is_broken`
  - `test_sign_in_redirect_is_broken`
  - `test_open_form_without_countdown_is_broken`: no countdown and `/lineups/new` reachable means Broken.
  - `test_unopened_round_still_reads_not_started`: no countdown and the form redirects means not_started.
  - `test_no_owned_teams_is_broken`
  - `test_fixture_missing_on_both_tours_is_flagged`
- [ ] Implement the following:
  - `tour_state` uses `fetch`.
  - When there is no countdown, `tour_state` probes the form. An open form raises Broken.
  - `get_json` uses `fetch`.
  - `discover.my_team_ids` raises Broken on an empty list.
  - `run.handle` reports `fixture_missing` as a warning event (Task 4).
- [ ] Run `pytest -q` and commit.

### Task 3: Model call survives pause_turn, bad JSON, and repairs with context

**Files:** Modify `mantra/pick.py`. Test: `tests/test_pick.py`, with a fake client that returns scripted responses.

**Interfaces:**
- Produces: `pick(...)` returns `(result, usage)` as before; `MAX_CONTINUATIONS = 3`.

- [ ] Tests:
  - `test_pause_turn_is_continued`: the second request ends with an assistant message carrying the paused content, and no user message is added.
  - `test_bad_json_gets_a_repair_round`
  - `test_repair_keeps_full_assistant_content`: the repair request includes the earlier tool-result blocks.
  - `test_requests_use_automatic_caching`: `cache_control == {"type": "ephemeral"}`.
  - `test_refusal_raises`
- [ ] Implement the following:
  - Loop on `pause_turn` up to `MAX_CONTINUATIONS`, merging into the last assistant message.
  - Treat `max_tokens`, non-JSON and validation errors as repairable.
  - Raise on `refusal`.
  - Read the JSON from the text blocks after the last non-text block.
  - Log `stop_reason`.
- [ ] Run `pytest -q` and commit.

### Task 4: Alerts and dead-man's switch

**Files:** Create `mantra/notify.py`. Modify `run.py` and `.github/workflows/lineups.yml`. Test: `tests/test_notify.py`

**Interfaces:**
- Produces:
  - `notify.telegram(text: str) -> bool`, which uses `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
  - `notify.heartbeat(ok: bool) -> bool`, which uses `HEALTHCHECK_URL`. A failed run pings `<url>/fail`.
  - `notify.summary(events: list[tuple[str, str, str]]) -> str`. Each event is `(league_key, level, text)`, with level one of `submitted|warning|failed`.

- [ ] Tests:
  - `test_noop_without_env`
  - `test_heartbeat_hits_fail_endpoint`
  - `test_summary_groups_by_league`
  - `test_notify_swallows_network_errors`
- [ ] Implement the following:
  - `run.handle` takes an `events` list and appends submits, failures, model warnings, bench gaps and fixture_missing to it.
  - `main` sends one Telegram summary when there are events, then always calls the heartbeat.
  - The workflow passes the three new secrets.
- [ ] Run `pytest -q` and commit.

### Task 5: State records and CI push

**Files:** Modify `run.py` and `.github/workflows/lineups.yml`. Test: `tests/test_state.py`

**Interfaces:**
- Produces: `record(league_key, payload, dry_run: bool) -> Path`. A dry-run writes `state/dry-run/<key>.json`. `_decision` adds `model_calls`, `input_tokens`, `output_tokens`, `cache_read_tokens`.

- [ ] Tests:
  - `test_dry_run_does_not_touch_live_record`
  - `test_ledger_ignores_dry_runs`
  - `test_decision_records_token_usage`
- [ ] Implement the following:
  - In the workflow, retry the push up to 3 times, running `git pull --rebase` before each attempt.
  - Add `state/dry-run/` to `.gitignore`. Dry-runs are local and do not belong in history.
- [ ] Run `pytest -q` and commit.

## Out of scope (next plan)

- H3: fallback lineups.
- M3: per-club limits.
- M4: the submitter as a library.
- M6: round fixtures.
- Low-priority items.
