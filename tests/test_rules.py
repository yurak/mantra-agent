"""One set of slot rules, shared by every entry point.

Four copies of these tables had drifted apart (the E slot accepted full-backs in
the MCP server and the skills, but not in the unattended agent). The tests pin
the agreed rule and that every caller reads the same table.
"""

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mantra import rules, submit_lineup, validate  # noqa: E402


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_module_has_eleven_known_tokens():
    assert set(rules.MODULE_SLOTS) == set(rules.MODULE_MAP)
    for module, slots in rules.MODULE_SLOTS.items():
        assert len(slots) == 11, module
        assert all(tok in rules.SLOT_ACCEPT for tok in slots), module


def test_full_backs_may_fill_an_e_slot():
    assert rules.slot_accepts("E", ["Dd"])
    assert rules.slot_accepts("E", ["Ds"])
    assert rules.slot_accepts("E/W", ["W"])


def test_flanks_do_not_bridge():
    # A Dd/E player is rejected from a Ds slot: the shared E tag is no bridge.
    assert not rules.slot_accepts("Ds", ["Dd", "E"])
    assert not rules.slot_accepts("Dc", ["Dd"])


def test_every_caller_reads_the_shared_tables():
    assert validate.SLOT_ACCEPT is rules.SLOT_ACCEPT
    assert submit_lineup.MODULE_SLOTS is rules.MODULE_SLOTS
    assert submit_lineup.MODULE_MAP is rules.MODULE_MAP
    mcp = _load(ROOT / "mcp" / "mantra_mcp.py", "mantra_mcp_rules")
    assert mcp.SLOT_ACCEPT is rules.SLOT_ACCEPT
    mp = _load(ROOT / "skills" / "_mantra-shared" / "max_profit.py", "max_profit_rules")
    assert mp.MODULE_SLOTS is rules.MODULE_SLOTS
    assert mp.slot_accepts("E", ["Dd"])


class _FakeSession:
    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def request(self, method, path, data=None):
        self.asked.append(path)
        return (200, path, self.pages[path]) if path in self.pages else (404, path, "")


def test_existing_lineup_is_found_through_the_fixture_not_a_neighbour():
    from mantra import submit_lineup as SL
    # Match 11 is a neighbour whose window also reaches team 7; only match 12
    # carries a lineup link for team 7.
    tour = ('<a href="/matches/11"></a><a href="/teams/3"></a><a href="/teams/4"></a>'
            '<a href="/matches/12"></a><a href="/teams/7"></a><a href="/teams/70"></a>')
    sess = _FakeSession({
        "/tours/5": tour,
        "/matches/11": '<a href="/teams/3/lineups/900/edit">',
        "/matches/12": '<a href="/teams/70/lineups/901/edit"><a href="/teams/7/lineups/902/edit">',
    })
    assert SL.lineup_id_on_tour(sess, 7, 5) == "902"


def test_no_lineup_on_the_fixture_means_create():
    from mantra import submit_lineup as SL
    sess = _FakeSession({"/tours/5": '<a href="/matches/12"></a><a href="/teams/7"></a>',
                         "/matches/12": "<p>no lineups yet</p>"})
    assert SL.lineup_id_on_tour(sess, 7, 5) is None
