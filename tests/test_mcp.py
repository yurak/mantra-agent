"""MCP server, offline: the tool list and the validate-before-submit gate.

Nothing here touches the network or runs the submitter: the player pool and
subprocess.run are replaced, so a test that slips past the gate fails loudly
instead of posting a lineup.
"""

import importlib.util
import io
import json
import pathlib
import subprocess

import pytest

SERVER = pathlib.Path(__file__).resolve().parent.parent / "mcp" / "mantra_mcp.py"


def _load_server():
    # Loaded by path: the folder is named "mcp", which would shadow (or be
    # shadowed by) the PyPI package of the same name.
    spec = importlib.util.spec_from_file_location("mantra_mcp", SERVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


srv = _load_server()

TOUR = 900
TEAM = 42
MODULE = "3-4-3"  # Por, Dc, Dc, Dc, E, E, M/C, C, W/A, W/A, A/Pc

# Two national teams, so the per-team rule is exactly 16 // 2 = 8 each.
POOL = [
    {"id": 1, "name": "A-gk", "team": "Alpha", "position_arr": ["Por"]},
    {"id": 2, "name": "A-cb1", "team": "Alpha", "position_arr": ["Dc"]},
    {"id": 3, "name": "A-cb2", "team": "Alpha", "position_arr": ["Dc"]},
    {"id": 4, "name": "A-cb3", "team": "Alpha", "position_arr": ["Dc"]},
    {"id": 5, "name": "A-w1", "team": "Alpha", "position_arr": ["W"]},
    {"id": 6, "name": "A-w2", "team": "Alpha", "position_arr": ["W"]},
    {"id": 7, "name": "A-gk2", "team": "Alpha", "position_arr": ["Por"]},
    {"id": 8, "name": "A-m", "team": "Alpha", "position_arr": ["M"]},
    {"id": 9, "name": "B-wb1", "team": "Beta", "position_arr": ["E"]},
    {"id": 10, "name": "B-wb2", "team": "Beta", "position_arr": ["E"]},
    {"id": 11, "name": "B-m", "team": "Beta", "position_arr": ["M"]},
    {"id": 12, "name": "B-c", "team": "Beta", "position_arr": ["C"]},
    {"id": 13, "name": "B-st", "team": "Beta", "position_arr": ["A"]},
    {"id": 14, "name": "B-cb", "team": "Beta", "position_arr": ["Dc"]},
    {"id": 15, "name": "B-c2", "team": "Beta", "position_arr": ["C"]},
    {"id": 16, "name": "B-pc", "team": "Beta", "position_arr": ["Pc"]},
]
XI = [1, 2, 3, 4, 9, 10, 11, 12, 5, 6, 13]
BENCH = [7, 8, 14, 15, 16]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No network, no real submitter, and a clean gate for every test."""
    monkeypatch.setattr(srv, "_validated", set())
    monkeypatch.setattr(srv, "fetch_pool", lambda tour_id, positions=None: list(POOL))

    def no_session():
        raise AssertionError("test tried to open a Mantra session")
    monkeypatch.setattr(srv, "session", no_session)

    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="✓ submitted.\n", stderr="")
    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    return calls


def rpc(*requests):
    """Feed JSON-RPC lines through main() and return the decoded replies."""
    stdin = io.StringIO("".join(json.dumps(r) + "\n" for r in requests))
    stdout = io.StringIO()
    orig_in, orig_out = srv.sys.stdin, srv.sys.stdout
    srv.sys.stdin, srv.sys.stdout = stdin, stdout
    try:
        srv.main()
    finally:
        srv.sys.stdin, srv.sys.stdout = orig_in, orig_out
    return [json.loads(line) for line in stdout.getvalue().splitlines()]


def call(name, **arguments):
    (reply,) = rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": name, "arguments": arguments}})
    return json.loads(reply["result"]["content"][0]["text"])


def submit_live(xi=XI, bench=BENCH):
    return call("submit_lineup", team_id=TEAM, tour_id=TOUR, module=MODULE,
                xi=xi, bench=bench, dry_run=False)


def test_tools_list_returns_the_six_tools():
    init, listing = rpc(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert init["result"]["serverInfo"]["name"] == "mantra"
    names = [t["name"] for t in listing["result"]["tools"]]
    assert sorted(names) == sorted([
        "find_tour", "get_pool", "get_fixtures",
        "validate_lineup", "submit_lineup", "get_lineup",
    ])


def test_live_submit_without_validation_is_blocked(offline):
    result = submit_live()
    assert result["ok"] is False
    assert result["errorCategory"] == "validation"
    assert offline == [], "the submitter must not run"


def test_failed_validation_does_not_unlock_submit(offline):
    wrong_slot = [2, 1] + XI[2:]  # keeper and centre-back swapped
    check = call("validate_lineup", tour_id=TOUR, module=MODULE, xi=wrong_slot, bench=BENCH)
    assert check["ok"] is False
    assert submit_live(xi=wrong_slot)["ok"] is False
    assert offline == []


def test_validated_lineup_goes_through_live(offline):
    check = call("validate_lineup", tour_id=TOUR, module=MODULE, xi=XI, bench=BENCH)
    assert check["ok"] is True, check["errors"]

    result = submit_live()
    assert result["ok"] is True
    assert len(offline) == 1
    assert "--submit" in offline[0]


def test_only_the_exact_validated_lineup_goes_through(offline):
    assert call("validate_lineup", tour_id=TOUR, module=MODULE, xi=XI, bench=BENCH)["ok"]

    reordered_bench = [BENCH[1], BENCH[0]] + BENCH[2:]
    other_tour = call("submit_lineup", team_id=TEAM, tour_id=TOUR + 1, module=MODULE,
                      xi=XI, bench=BENCH, dry_run=False)

    assert submit_live(bench=reordered_bench)["ok"] is False
    assert other_tour["ok"] is False
    assert offline == []


def test_dry_run_needs_no_validation(offline):
    result = call("submit_lineup", team_id=TEAM, tour_id=TOUR, module=MODULE,
                  xi=XI, bench=BENCH, dry_run=True)
    assert len(offline) == 1
    assert "--dry-run" in offline[0]
    assert result["dry_run"] is True
