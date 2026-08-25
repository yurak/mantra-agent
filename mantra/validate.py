"""Local validation — runs before anything is POSTed to Mantra.

The model proposes; this decides. Every rule here is one Mantra would reject on
anyway, so catching it locally turns a failed submit into a retry.
"""

from collections import Counter

from .submit_lineup import MODULE_SLOTS

# Which real positions may fill a module slot token.
SLOT_ACCEPT = {
    "Por": {"Por"},
    "Dc": {"Dc"}, "Dd": {"Dd"}, "Ds": {"Ds"},
    "E": {"E"}, "M": {"M"}, "C": {"C"},
    "W": {"W"}, "T": {"T"}, "A": {"A"}, "Pc": {"Pc"},
    "W/A": {"W", "A"}, "A/Pc": {"A", "Pc"}, "E/W": {"Dd", "Ds", "E", "W"},
    "T/A": {"T", "A"}, "T/W": {"T", "W"}, "C/T": {"C", "T"},
    "M/C": {"M", "C"}, "T/W/A": {"T", "W", "A"},
}

XI_SIZE = 11
BENCH_SIZE = 9  # classic Mantra; Lineup::MAX_PLAYERS = 20


def validate(module, xi, bench, players):
    """Return a list of human-readable errors; empty means good to submit."""
    errors = []

    slots = MODULE_SLOTS.get(module)
    if slots is None:
        return [f"unknown module {module!r}"]

    xi = [int(x) for x in xi]
    bench = [int(x) for x in bench]
    by_id = {p["id"]: p for p in players}

    if len(xi) != XI_SIZE:
        errors.append(f"XI must be {XI_SIZE} players, got {len(xi)}")
    if len(bench) != BENCH_SIZE:
        errors.append(f"bench must be {BENCH_SIZE} players, got {len(bench)}")

    everyone = xi + bench
    dupes = [pid for pid, n in Counter(everyone).items() if n > 1]
    if dupes:
        errors.append(f"player(s) listed twice: {dupes}")

    for pid in everyone:
        if pid not in by_id:
            errors.append(f"player {pid} is not in this team's squad")

    for i, pid in enumerate(xi[:len(slots)]):
        player = by_id.get(pid)
        if not player:
            continue
        token = slots[i]
        accepted = SLOT_ACCEPT.get(token, {token})
        actual = set(player.get("position_ital_arr") or [])
        if not (accepted & actual):
            name = player.get("name")
            errors.append(
                f"slot {i + 1} of {module} wants {token}, "
                f"but {name} plays {sorted(actual) or '?'}"
            )

    # A bench with no keeper is the classic silent own-goal: if the starting GK
    # is a late scratch there is nobody to auto-sub in.
    bench_gks = [pid for pid in bench
                 if "Por" in set((by_id.get(pid) or {}).get("position_ital_arr") or [])]
    if not bench_gks:
        errors.append("bench has no goalkeeper")
    elif len(bench_gks) > 1:
        errors.append(f"bench has {len(bench_gks)} goalkeepers, expected 1")

    return errors


def bench_shape(bench, players):
    """Non-fatal advice: a bench that can't cover every line is a wasted bench."""
    by_id = {p["id"]: p for p in players}
    lines = {"GK": {"Por"}, "CB": {"Dc"}, "FB": {"Dd", "Ds", "E"},
             "MID": {"M", "C", "T"}, "ATT": {"W", "A", "Pc"}}
    covered = set()
    for pid in bench:
        actual = set((by_id.get(pid) or {}).get("position_ital_arr") or [])
        for line, tokens in lines.items():
            if actual & tokens:
                covered.add(line)
    return sorted(set(lines) - covered)
