"""The one model call, against a scripted client: no network, no API key.

Covers the ways a turn ends badly — paused by a server tool, cut off, not
JSON, refused — and that a repair round keeps what the model already read.
"""

import copy
import json
import pathlib
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mantra import pick  # noqa: E402
from test_gate import good_lineup, squad  # noqa: E402

LEAGUE = {"name": "Test", "source": "https://example.com/lineups",
          "allowed_domains": ["example.com"]}


def text(s):
    return NS(type="text", text=s)


def fetch_blocks():
    return [NS(type="server_tool_use", id="srv_1", name="web_fetch", input={}),
            NS(type="web_fetch_tool_result", tool_use_id="srv_1", content={})]


def reply(content, stop="end_turn"):
    usage = NS(input_tokens=100, output_tokens=10,
               cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return NS(content=content, stop_reason=stop, usage=usage)


def lineup_json(module="3-4-3"):
    xi, bench = good_lineup()
    return json.dumps({"module": module, "xi": xi, "bench": bench,
                       "reasoning": "r", "warnings": []})


class Client:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        return self.replies.pop(0)


def run(client):
    return pick.pick(LEAGUE, squad(), "table", 1, "soon", client=client)


def test_valid_first_answer_is_returned():
    client = Client(reply(fetch_blocks() + [text(lineup_json())]))
    result, usage = run(client)
    assert result["module"] == "3-4-3" and len(usage) == 1


def test_pause_turn_is_continued():
    client = Client(reply(fetch_blocks(), stop="pause_turn"),
                    reply([text(lineup_json())]))
    result, usage = run(client)
    assert result["module"] == "3-4-3"
    assert len(client.calls) == 2 and len(usage) == 2
    second = client.calls[1]["messages"]
    # Continued as-is: the paused content is the last turn, no user message added.
    assert [m["role"] for m in second] == ["user", "assistant"]
    assert [b.type for b in second[-1]["content"]] == \
        ["server_tool_use", "web_fetch_tool_result"]


def test_bad_json_gets_a_repair_round():
    client = Client(reply([text("Here is the lineup: {")]),
                    reply([text(lineup_json())]))
    result, _ = run(client)
    assert result["module"] == "3-4-3"
    repair = client.calls[1]["messages"][-1]
    assert repair["role"] == "user" and "JSON" in repair["content"]


def test_cut_off_answer_gets_a_repair_round():
    client = Client(reply([text('{"module": "3-4')], stop="max_tokens"),
                    reply([text(lineup_json())]))
    result, _ = run(client)
    assert result["module"] == "3-4-3"
    assert "max_tokens" in client.calls[1]["messages"][-1]["content"]


def test_repair_keeps_full_assistant_content():
    xi, bench = good_lineup()
    xi[1] = 45  # a striker in a centre-back slot
    bad = json.dumps({"module": "3-4-3", "xi": xi, "bench": bench,
                      "reasoning": "r", "warnings": []})
    client = Client(reply(fetch_blocks() + [text(bad)]),
                    reply([text(lineup_json())]))
    run(client)
    assistant = client.calls[1]["messages"][-2]
    assert assistant["role"] == "assistant"
    # What the model fetched is still in front of it when it repairs.
    assert [b.type for b in assistant["content"]] == \
        ["server_tool_use", "web_fetch_tool_result", "text"]


def test_requests_use_automatic_caching():
    client = Client(reply([text(lineup_json())]))
    run(client)
    assert client.calls[0]["cache_control"] == {"type": "ephemeral"}


def test_refusal_raises():
    client = Client(reply([], stop="refusal"))
    with pytest.raises(RuntimeError, match="refus"):
        run(client)


def test_second_failure_raises():
    client = Client(reply([text("nope")]), reply([text("still nope")]))
    with pytest.raises(RuntimeError, match="JSON"):
        run(client)


def test_endless_pause_raises():
    client = Client(*[reply(fetch_blocks(), stop="pause_turn")] * (pick.MAX_CONTINUATIONS + 1))
    with pytest.raises(RuntimeError, match="pause"):
        run(client)


def test_cut_off_turn_is_not_resent():
    # A truncated turn can end mid-tool-call or mid-thinking; resending it is a 400.
    client = Client(reply(fetch_blocks()[:1], stop="max_tokens"),
                    reply([text(lineup_json())]))
    run(client)
    roles = [m["role"] for m in client.calls[1]["messages"]]
    assert "assistant" not in roles
