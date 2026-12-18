"""Decision records: a dry run must never replace what was actually submitted."""

import json
import pathlib
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import run  # noqa: E402


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "STATE_DIR", tmp_path)
    return tmp_path


def test_dry_run_does_not_touch_live_record(state_dir):
    run.record("ipswich-785", {"tour_id": 1, "submitted": True}, dry_run=False)
    path = run.record("ipswich-785", {"tour_id": 1, "submitted": False}, dry_run=True)
    live = json.loads((state_dir / "ipswich-785.json").read_text())
    assert live["submitted"] is True
    assert path == state_dir / "dry-run" / "ipswich-785.json"


def test_replay_reads_only_the_live_record(state_dir):
    run.record("k", {"tour_id": 9, "module": "3-4-3", "xi": [1], "bench": [2]},
               dry_run=True)
    assert run.replayable("k", 9) is None


def test_ledger_ignores_dry_runs(state_dir, capsys):
    run.record("k", {"checked_at": "2026-12-01", "round": 1, "cost_usd": 1.0,
                     "submitted": True}, dry_run=False)
    run.record("k", {"checked_at": "2026-12-01", "round": 1, "cost_usd": 5.0,
                     "submitted": False}, dry_run=True)
    run.ledger()
    assert "$1.00 across 1 lineups" in capsys.readouterr().out


def test_decision_records_token_usage():
    usage = [NS(input_tokens=100, output_tokens=10, cache_read_input_tokens=50,
                cache_creation_input_tokens=0),
             NS(input_tokens=20, output_tokens=5, cache_read_input_tokens=900,
                cache_creation_input_tokens=0)]
    state = {"deadline": None}
    result = {"module": "3-4-3", "xi": [], "bench": [], "reasoning": "", "warnings": []}
    d = run._decision(state, 1, 1, result, 0.5, submitted=True, dry_run=False, usage=usage)
    assert d["model_calls"] == 2
    assert d["input_tokens"] == 120 and d["output_tokens"] == 15
    assert d["cache_read_tokens"] == 950


def test_ledger_ignores_the_alert_memory(state_dir, capsys):
    run.first_time("k", "fixture_missing", 100)
    run.ledger()
    assert "no decisions recorded yet" in capsys.readouterr().out
