"""The one LLM call per lineup.

Deliberately not an agent loop: the data a lineup decision needs is one squad
table plus one predicted-lineups page, so the model gets both up front and
answers once — at most twice, if the first answer fails validation.
"""

import json

import anthropic

from .rules import MODULE_SLOTS
from .validate import validate

MODEL = "claude-opus-5"
MAX_ATTEMPTS = 2
# A server tool (web_fetch) can end a turn with stop_reason "pause_turn"; the
# turn is resumed by sending it back as-is. Each resume can pause again.
MAX_CONTINUATIONS = 3

# USD per million tokens for MODEL, with the cache multipliers applied.
RATE_IN = 5.0
RATE_OUT = 25.0
RATE_CACHE_READ = RATE_IN * 0.1
RATE_CACHE_WRITE = RATE_IN * 1.25


def cost_of(usage):
    """Estimate the dollar cost of one or more responses.

    An estimate, not a bill: server-side tool iterations are folded into
    input_tokens, and the Console is the authority. Close enough to spot a
    league quietly costing five times the others.
    """
    total = 0.0
    for u in usage:
        total += (getattr(u, "input_tokens", 0) or 0) * RATE_IN
        total += (getattr(u, "output_tokens", 0) or 0) * RATE_OUT
        total += (getattr(u, "cache_read_input_tokens", 0) or 0) * RATE_CACHE_READ
        total += (getattr(u, "cache_creation_input_tokens", 0) or 0) * RATE_CACHE_WRITE
    return total / 1e6

LINEUP_SCHEMA = {
    "type": "object",
    "properties": {
        "module": {"type": "string", "enum": sorted(MODULE_SLOTS)},
        # Structured outputs reject minItems/maxItems above 1, so the counts
        # live in the descriptions and are enforced by validate() instead.
        "xi": {
            "type": "array", "items": {"type": "integer"},
            "description": "Exactly 11 player ids, in module slot order, slot 1 first.",
        },
        "bench": {
            "type": "array", "items": {"type": "integer"},
            "description": "Exactly 9 player ids in substitution priority order, "
                           "containing exactly one goalkeeper.",
        },
        "reasoning": {
            "type": "string",
            "description": "Two or three sentences: why this module, and the calls that were close.",
        },
        "warnings": {
            "type": "array", "items": {"type": "string"},
            "description": "Anything the manager should know — unverified starters, fixture pile-ups, missing data.",
        },
    },
    "required": ["module", "xi", "bench", "reasoning", "warnings"],
    "additionalProperties": False,
}

SYSTEM = """\
You pick Mantra fantasy football lineups. You are given a squad and a source for \
real-world predicted lineups; you return one starting XI and one bench.

Rules that are not negotiable:
- The XI is 11 players listed in module slot order. Every player must be able to \
play the slot token they are placed in.
- The bench is exactly 9 players in substitution-priority order, containing \
exactly one goalkeeper.
- A player who will not start the real match scores nothing. A cheap nailed \
starter beats an expensive rotation risk every time. Verify starters against the \
source; never assume price or average implies selection.
- Spread the bench across the lines — keeper, centre-back, full-back, midfield, \
attack. A bench of five centre-backs cannot cover a scratched winger.
- Do not stack the whole defence from one club against a strong attack.

Scoring context: defenders' average score earns a team bonus — reaching the \
league's max_avg_def_score is worth +5, so a solid back line has value beyond \
its own points.

Module slot compositions:
{modules}

If the source is unreachable or does not cover a club, say so in warnings and \
pick on the squad data alone. Never invent a predicted lineup.
"""

USER = """\
League: {league_name} (round {round_number}, deadline {deadline})
Defence bonus band: min_avg_def_score={min_def}, max_avg_def_score={max_def}

Fetch {source_url} and read the availability, injuries, suspensions and next \
fixture for every club represented in the squad below.
{extra_sources}{fallbacks}

{guidance}

Squad (id | player | club | positions | avg score | appearances):
{roster}

Return the best XI and bench for this round.
"""


def _modules_block():
    return "\n".join(f"  {name}: {', '.join(slots)}"
                     for name, slots in sorted(MODULE_SLOTS.items()))


def pick(league, roster_rows, roster_table, round_number, deadline, client=None):
    """Return (result_dict, usage_list). Raises RuntimeError if it cannot produce a valid lineup."""
    client = client or anthropic.Anthropic()

    # Two different roles, and conflating them is expensive: an "also check"
    # is a guaranteed second fetch, a fallback is one that usually never happens.
    extra = league.get("extra_sources") or []
    extra_block = ""
    if extra:
        extra_block = "\nAlso read, for data the first source does not carry:\n" + \
            "\n".join(f"- {u}" for u in extra)

    backups = league.get("fallbacks") or []
    fallback_block = ""
    if backups:
        fallback_block = (
            "\nDo not fetch anything else unless the source above is unreachable, "
            "paywalled or carries no lineups. Only then try, in order:\n" +
            "\n".join(f"- {u}" for u in backups))

    messages = [{
        "role": "user",
        "content": USER.format(
            league_name=league["name"],
            round_number=round_number,
            deadline=deadline,
            min_def=league.get("min_avg_def_score"),
            max_def=league.get("max_avg_def_score"),
            source_url=league["source"],
            extra_sources=extra_block,
            fallbacks=fallback_block,
            guidance=league.get("guidance", ""),
            roster=roster_table,
        ),
    }]

    tools = [{
        "type": "web_fetch_20260209",
        "name": "web_fetch",
        # One page is the normal case. Three fetches of 40k was budget for a
        # search, not for reading one predicted-lineups table.
        "max_uses": 2,
        "max_content_tokens": 20000,
        "allowed_domains": league["allowed_domains"],
    }]

    request = dict(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM.format(modules=_modules_block()),
        tools=tools,
        thinking={"type": "adaptive"},
        output_config={
            "effort": "high",
            "format": {"type": "json_schema", "schema": LINEUP_SCHEMA},
        },
        # The repair round resends everything the first answer read; caching
        # makes that a cache read instead of a second full-price prompt.
        cache_control={"type": "ephemeral"},
    )

    usage = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        response = _turn(client, messages, request, usage)
        result, errors = _check(response, roster_rows)
        if not errors:
            return result, usage

        if attempt == MAX_ATTEMPTS:
            raise RuntimeError("lineup failed validation: " + "; ".join(errors))

        # One repair round. Cheap, and almost always a slot-order slip rather
        # than a bad selection — so keep the analysis and fix the arrangement.
        # The whole assistant turn is already in messages, fetched pages
        # included, so the repair is made with the evidence in front of it.
        messages.append({"role": "user", "content":
            "That lineup is invalid:\n- " + "\n- ".join(errors) +
            "\n\nFix it and return the corrected lineup. Keep your player "
            "selection where you can; reorder or swap only what the errors require."})

    raise RuntimeError("unreachable")


def _turn(client, messages, request, usage):
    """One assistant turn, resumed through pause_turn. Appends it to messages."""
    for _ in range(MAX_CONTINUATIONS + 1):
        response = client.messages.create(messages=messages, **request)
        usage.append(response.usage)
        u = response.usage
        print(f"    stop={response.stop_reason} tokens: in={u.input_tokens} "
              f"out={u.output_tokens} cache_read={getattr(u, 'cache_read_input_tokens', 0)}")
        if messages[-1]["role"] == "assistant":
            # A continuation extends the paused turn rather than starting one.
            messages[-1]["content"] = list(messages[-1]["content"]) + list(response.content)
        else:
            messages.append({"role": "assistant", "content": list(response.content)})
        if response.stop_reason == "refusal":
            raise RuntimeError("model refused to pick a lineup")
        if response.stop_reason == "max_tokens":
            # A cut-off turn can end mid-tool-call or mid-thinking, and sending
            # that back is rejected. The repair starts the turn over instead.
            messages.pop()
            return response
        if response.stop_reason != "pause_turn":
            return response
    raise RuntimeError(f"turn still paused after {MAX_CONTINUATIONS} continuations")


def _final_text(content):
    """The answer: the text after the last tool block, not narration before it."""
    tail = []
    for block in content:
        if block.type == "text":
            tail.append(block.text)
        else:
            tail = []
    return "".join(tail)


def _check(response, roster_rows):
    """(result, errors). Errors are things a repair round can fix."""
    text = _final_text(response.content)
    if response.stop_reason == "max_tokens":
        return None, ["the answer was cut off at max_tokens before it was complete; "
                      "return only the lineup JSON, with shorter reasoning"]
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        return None, [f"the answer was not valid JSON (got {text[:200]!r}); "
                      "return only the lineup JSON object"]
    if not isinstance(result, dict) or not all(
            k in result for k in ("module", "xi", "bench", "reasoning", "warnings")):
        return None, ["the JSON is missing module, xi, bench, reasoning or warnings"]
    return result, validate(result["module"], result["xi"], result["bench"], roster_rows)
