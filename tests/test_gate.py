"""Gate and validation logic, offline.

The window is the part that decides whether a round gets a lineup at all, so it
is worth pinning down without waiting for a real deadline to come around.
"""

import datetime as dt
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mantra import oracle  # noqa: E402
from mantra.validate import validate, bench_shape  # noqa: E402

NOW = dt.datetime(2026, 8, 25, 12, 0, tzinfo=dt.timezone.utc)

OPEN_TOUR_HTML = """
<div class="round-deadline">
<div class="round-deadline-text">Deadline:</div>
<div class="round-deadline-value">
Fri, Aug 28 at 20:30
</div>
<div class="round-deadline-countdown">
2d 22h 48m left
</div>
</div>
"""


def test_parses_countdown_not_printed_time():
    deadline, label = oracle.parse_deadline(OPEN_TOUR_HTML, now=NOW)
    assert label == "Fri, Aug 28 at 20:30"
    # The printed value carries no offset; the countdown is absolute.
    assert deadline == NOW + dt.timedelta(days=2, hours=22, minutes=48)


def test_no_deadline_block_means_not_open():
    assert oracle.parse_deadline("<div>nothing here</div>") == (None, None)


def _state(**over):
    base = {"open": True, "locked": False, "not_started": False,
            "belongs_to_team": True, "already_set": False,
            "deadline": NOW + dt.timedelta(hours=3)}
    base.update(over)
    return base


def test_fires_inside_the_window():
    ok, _ = oracle.due(_state(), now=NOW)
    assert ok


def test_silent_when_deadline_is_far_off():
    ok, why = oracle.due(_state(deadline=NOW + dt.timedelta(hours=30)), now=NOW)
    assert not ok and "too early" in why


def test_stands_down_when_too_close_to_lock():
    ok, why = oracle.due(_state(deadline=NOW + dt.timedelta(minutes=10)), now=NOW)
    assert not ok and "too late" in why


def test_leaves_an_existing_lineup_alone():
    ok, why = oracle.due(_state(already_set=True), now=NOW)
    assert not ok and "already set" in why


def test_ignores_a_tour_that_is_not_ours():
    ok, why = oracle.due(_state(belongs_to_team=False), now=NOW)
    assert not ok and "not on this tour" in why


# Host side set, guest side not — the shape the tour page actually renders.
ROW_HOST_SET = """
<div class="round-match-item round-match-unlocked">
  <div class="round-match-status"><div class="round-lineup-set">Set</div></div>
  <div class="round-match-team"><a href="/teams/7">SX District</a></div>
  <div class="round-match-vs round-match-vs-set_lineup"><a href="/matches/1">vs</a></div>
  <div class="round-match-team"><a href="/teams/138">Gadyach</a></div>
  <div class="round-match-status round-match-status-guest">
    <div class="round-lineup-not-set">Not set</div></div>
</div>
"""

# Host side unset: instead of a flag the page offers create/clone buttons, and
# one of them is classed round-lineup-set-squad.
ROW_HOST_UNSET = """
<div class="round-match-item round-match-unlocked">
  <div class="round-match-status"><div class="round-lineup-actions">
    <a href="/teams/7/lineups/new?tour_id=23520">
      <div class="blue-btn round-lineup-set-squad" title="Create lineup"></div></a>
    <a href="/teams/7/lineups/clone?tour_id=23520">
      <div class="grey-btn round-lineup-clone"></div></a>
  </div></div>
  <div class="round-match-team"><a href="/teams/7">SX</a></div>
  <div class="round-match-vs round-match-vs-set_lineup"><a href="/matches/2">vs</a></div>
  <div class="round-match-team"><a href="/teams/138">Conte parrucca</a></div>
  <div class="round-match-status round-match-status-guest">
    <div class="round-lineup-not-set">Not set</div></div>
</div>
"""


def test_reads_our_own_side_of_the_fixture():
    assert oracle.lineup_is_set(ROW_HOST_SET, 7) is True
    assert oracle.lineup_is_set(ROW_HOST_SET, 138) is False


def test_create_lineup_button_does_not_read_as_a_set_lineup():
    # round-lineup-set-squad is the create button — the opposite of "set".
    assert oracle.lineup_is_set(ROW_HOST_UNSET, 7) is False


def test_returns_none_when_our_fixture_is_absent():
    assert oracle.lineup_is_set(ROW_HOST_SET, 999) is None


def test_checks_the_live_round_before_the_one_after_it():
    # league.link points at the live round; +1 is only the handover fallback.
    assert oracle.candidate_tours({"active_tour_id": 23520}) == [23520, 23521]


# --- validation -------------------------------------------------------------

def squad():
    def p(pid, name, pos):
        return {"id": pid, "name": name, "position_ital_arr": pos}
    return (
        [p(1, "Keeper", ["Por"]), p(2, "Spare Keeper", ["Por"])] +
        [p(10 + i, f"CB{i}", ["Dc"]) for i in range(5)] +
        [p(20 + i, f"FB{i}", ["Dd"]) for i in range(3)] +
        [p(25 + i, f"WB{i}", ["E"]) for i in range(3)] +
        [p(30 + i, f"MID{i}", ["M"]) for i in range(3)] +
        [p(35 + i, f"CM{i}", ["C"]) for i in range(3)] +
        [p(40 + i, f"WNG{i}", ["W"]) for i in range(3)] +
        [p(45 + i, f"ST{i}", ["Pc"]) for i in range(3)]
    )


def good_lineup():
    # 3-4-3: Por, Dc, Dc, Dc, E, E, M/C, C, W/A, W/A, A/Pc
    xi = [1, 10, 11, 12, 25, 26, 30, 35, 40, 41, 45]
    bench = [2, 13, 20, 21, 31, 36, 42, 46, 27]
    return xi, bench


def test_accepts_a_correct_lineup():
    xi, bench = good_lineup()
    assert validate("3-4-3", xi, bench, squad()) == []


def test_rejects_a_player_in_the_wrong_slot():
    xi, bench = good_lineup()
    xi[1] = 45  # a striker in a centre-back slot
    errors = validate("3-4-3", xi, bench, squad())
    assert any("slot 2" in e for e in errors)


def test_rejects_a_bench_with_no_keeper():
    xi, bench = good_lineup()
    bench[0] = 14
    errors = validate("3-4-3", xi, bench, squad())
    assert any("no goalkeeper" in e for e in errors)


def test_rejects_the_same_player_twice():
    xi, bench = good_lineup()
    bench[1] = xi[0]
    errors = validate("3-4-3", xi, bench, squad())
    assert any("twice" in e for e in errors)


def test_flags_a_bench_that_cannot_cover_a_line():
    all_cbs = [2, 13, 14, 10, 11, 12, 10, 11, 12]
    assert "ATT" in bench_shape(all_cbs, squad())


# --- league discovery -------------------------------------------------------

from mantra import discover  # noqa: E402


def test_league_key_includes_the_id_so_two_leagues_cannot_collide():
    assert discover._slug("Ipswich", 785) == "ipswich-785"
    assert discover._slug("Ipswich", 786) == "ipswich-786"


def test_league_key_survives_punctuation_and_a_missing_name():
    assert discover._slug("Serie A / Bologna", 748) == "serie-a-bologna-748"
    assert discover._slug(None, 593) == "league-593"


def test_finds_owned_teams_from_the_profile_markup():
    # The profile renders an edit link per owned team, and only for owned teams.
    html = ('<a href="/teams/23/edit">Edit team</a>'
            '<a href="/teams/5008/edit">Edit team</a>'
            '<a href="/teams/4619">someone else\'s team</a>')
    assert discover._OWNED_TEAM.findall(html) == ["23", "5008"]


# --- scraping failures must be loud -----------------------------------------

import pytest  # noqa: E402

TEAM = 7
TOUR = 23520


class FakeSession:
    """Maps a path to (status, final_url, html). Unmapped paths are a test bug."""

    def __init__(self, pages):
        self.pages = pages
        self.seen = []

    def request(self, method, path, data=None):
        self.seen.append(path)
        return self.pages[path]


def _tour(html, status=200, final=None):
    return (status, final or f"https://mantrafootball.org/tours/{TOUR}", html)


FORM = f"/teams/{TEAM}/lineups/new?tour_id={TOUR}"


def test_http_error_is_broken():
    sess = FakeSession({f"/tours/{TOUR}": _tour("", status=502)})
    with pytest.raises(oracle.Broken, match="502"):
        oracle.tour_state(sess, TOUR, TEAM, now=NOW)


def test_sign_in_redirect_is_broken():
    # An expired session follows the redirect to the sign-in page and gets a 200.
    sess = FakeSession({f"/tours/{TOUR}": _tour(
        "<form>sign in</form>", final="https://mantrafootball.org/users/sign_in")})
    with pytest.raises(oracle.Broken, match="sign"):
        oracle.tour_state(sess, TOUR, TEAM, now=NOW)


def test_open_form_without_countdown_is_broken():
    # The form accepts a lineup, yet no countdown parsed: the markup changed.
    sess = FakeSession({
        f"/tours/{TOUR}": _tour(ROW_HOST_UNSET),
        FORM: (200, "https://mantrafootball.org" + FORM, "<form></form>"),
    })
    with pytest.raises(oracle.Broken, match="countdown"):
        oracle.tour_state(sess, TOUR, TEAM, now=NOW)


def test_unopened_round_still_reads_not_started():
    sess = FakeSession({
        f"/tours/{TOUR}": _tour(ROW_HOST_UNSET),
        FORM: (200, f"https://mantrafootball.org/tours/{TOUR}", ""),
    })
    state = oracle.tour_state(sess, TOUR, TEAM, now=NOW)
    assert state["not_started"] and not state["open"]


def test_get_json_on_sign_in_redirect_is_broken():
    sess = FakeSession({"/api/leagues/1.json": (
        200, "https://mantrafootball.org/users/sign_in", "<html>")})
    with pytest.raises(oracle.Broken):
        oracle.get_json(sess, "/api/leagues/1.json")


def test_no_owned_teams_is_broken():
    sess = FakeSession({"/users/5": (200, "https://mantrafootball.org/users/5",
                                     "<div>no edit links</div>")})
    with pytest.raises(oracle.Broken, match="no owned teams"):
        discover.my_team_ids(sess, user_id=5)


def test_fixture_missing_on_both_tours_is_flagged():
    other = ROW_HOST_SET.replace('href="/teams/7"', 'href="/teams/8"')
    sess = FakeSession({
        f"/tours/{TOUR}": _tour(OPEN_TOUR_HTML + other),
        f"/tours/{TOUR + 1}": _tour(other),
    })
    state, is_due, _ = oracle.first_actionable(
        sess, {"active_tour_id": TOUR}, TEAM, now=NOW)
    assert not is_due
    assert state["fixture_missing"] is True


def test_fixture_present_is_not_flagged():
    sess = FakeSession({f"/tours/{TOUR}": _tour(OPEN_TOUR_HTML + ROW_HOST_SET),
                        f"/tours/{TOUR + 1}": _tour(ROW_HOST_SET)})
    state, _, _ = oracle.first_actionable(sess, {"active_tour_id": TOUR}, TEAM, now=NOW)
    assert not state.get("fixture_missing")


def test_next_tour_not_created_yet_is_not_broken():
    # Last round of a season: tour N+1 does not exist, and that is not an error.
    sess = FakeSession({f"/tours/{TOUR}": _tour(ROW_HOST_SET),
                        f"/tours/{TOUR + 1}": _tour("", status=404)})
    state, is_due, _ = oracle.first_actionable(sess, {"active_tour_id": TOUR}, TEAM, now=NOW)
    assert not is_due and state["tour_id"] == TOUR


def test_active_tour_404_is_still_broken():
    sess = FakeSession({f"/tours/{TOUR}": _tour("", status=404)})
    with pytest.raises(oracle.Broken):
        oracle.first_actionable(sess, {"active_tour_id": TOUR}, TEAM, now=NOW)


def test_zero_countdown_reads_as_about_to_lock():
    html = '<div class="round-deadline-countdown">0m left</div>'
    deadline, _ = oracle.parse_deadline(html, now=NOW)
    assert deadline == NOW
