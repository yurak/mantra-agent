"""Mantra lineup rules: the modules, their slots, and who may fill each slot.

The single copy. The unattended agent, the submitter, the MCP server and the
skills all import from here, so a rule fixed once is fixed everywhere.
Stdlib only and import-free, so scripts run from a bare clone can load it.
"""

MODULE_MAP = {
    "3-4-3": 1, "3-4-1-2": 2, "3-4-2-1": 3, "3-5-2": 4, "3-5-1-1": 5,
    "4-3-3": 6, "4-3-1-2": 7, "4-4-2": 8, "4-1-4-1": 9, "4-4-1-1": 10,
    "4-2-3-1": 11, "4-3-2-1": 12,
}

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

# Which real positions may fill a slot token. Full-backs (Dd, Ds) may play an
# E slot; the reverse does not hold, and Dd and Ds never cover each other.
SLOT_ACCEPT = {
    "Por": {"Por"}, "Dc": {"Dc"}, "Dd": {"Dd"}, "Ds": {"Ds"},
    "E": {"Dd", "Ds", "E"}, "M": {"M"}, "C": {"C"},
    "W": {"W"}, "T": {"T"}, "A": {"A"}, "Pc": {"Pc"},
    "W/A": {"W", "A"}, "A/Pc": {"A", "Pc"}, "E/W": {"Dd", "Ds", "E", "W"},
    "T/A": {"T", "A"}, "T/W": {"T", "W"}, "C/T": {"C", "T"},
    "M/C": {"M", "C"}, "T/W/A": {"T", "W", "A"},
}


def slot_accepts(token, positions):
    """True if a player with these real positions may fill this slot token."""
    return bool(SLOT_ACCEPT.get(token, {token}) & set(positions or ()))
