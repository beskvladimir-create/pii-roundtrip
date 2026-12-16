"""The Open WebUI filter (integrations/openwebui), tested without Open WebUI.

The hooks are called the way Open WebUI 0.14 calls them: inlet and request with the chat
body and __metadata__/__chat_id__, outlet with the messages of the chat and the reply id.
The rules-only engine is used, so no models are needed.
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("pydantic")

import re  # noqa: E402

from pii_roundtrip import Engine, Models  # noqa: E402
from pii_roundtrip.detect import Span  # noqa: E402

PATH = Path(__file__).resolve().parents[1] / "integrations" / "openwebui" / "pii_roundtrip_filter.py"

EMAIL = "daniel.reeve@example.co.uk"
PHONE = "07700 900123"
EMAIL2 = "anna.cole@example.org"


def load_filter():
    spec = importlib.util.spec_from_file_location("pii_roundtrip_filter", PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    f = module.Filter()
    f._engine = Engine(Models(use_pii_guard=False, use_gliner=False))
    f._engine_offline = not f.valves.download_models
    return f


def run(coro):
    return asyncio.run(coro)


def user(text, mid="u1"):
    return {"id": mid, "role": "user", "content": text}


def turn(f, chat_id, messages):
    """One turn as Open WebUI runs it: inlet, then request, both on the same body."""
    meta = {"chat_id": chat_id, "message_id": "m"}
    body = {"model": "m", "messages": copy.deepcopy(messages)}
    body = run(f.inlet(body, __metadata__=meta, __chat_id__=chat_id))
    body = run(f.request(body, __metadata__=meta, __chat_id__=chat_id))
    return body


def reply(f, chat_id, history, text, rid="a1"):
    msg = {
        "id": rid,
        "role": "assistant",
        "content": text,
        "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
    }
    body = {"model": "m", "chat_id": chat_id, "id": rid, "messages": [*copy.deepcopy(history), msg]}
    out = run(f.outlet(body, __metadata__={"chat_id": chat_id, "message_id": rid}))
    return out["messages"][-1]


def all_text(body):
    return " ".join(str(m.get("content")) for m in body["messages"])


def test_inlet_and_request_mask():
    f = load_filter()
    body = turn(f, "c1", [user(f"Write to {EMAIL} or call {PHONE}.")])
    text = all_text(body)
    assert EMAIL not in text and PHONE not in text
    assert "[EMAIL_1]" in text and "[PHONE_1]" in text


def test_outlet_restores_content_and_output():
    f = load_filter()
    history = [user(f"Write to {EMAIL}.")]
    turn(f, "c1", history)
    msg = reply(f, "c1", history, "I will write to [EMAIL_1] today.")
    assert msg["content"] == f"I will write to {EMAIL} today."
    assert msg["output"][0]["content"][0]["text"] == f"I will write to {EMAIL} today."


def test_restore_off_keeps_placeholders():
    f = load_filter()
    f.valves.restore = False
    history = [user(f"Write to {EMAIL}.")]
    turn(f, "c1", history)
    msg = reply(f, "c1", history, "I will write to [EMAIL_1].")
    assert msg["content"] == "I will write to [EMAIL_1]."


def test_two_turns_of_one_chat_keep_placeholders():
    f = load_filter()
    first = [user(f"Write to {EMAIL}.", "u1")]
    turn(f, "c1", first)
    answer = reply(f, "c1", first, "Done, I wrote to [EMAIL_1].")
    assert EMAIL in answer["content"]
    # the second turn carries the restored answer and the first message again
    second = [*first, answer, user(f"Also copy {EMAIL2} and {EMAIL} again.", "u2")]
    body = turn(f, "c1", second)
    text = all_text(body)
    assert EMAIL not in text and EMAIL2 not in text
    assert body["messages"][0]["content"] == "Write to [EMAIL_1]."
    assert body["messages"][1]["content"] == "Done, I wrote to [EMAIL_1]."
    assert body["messages"][2]["content"] == "Also copy [EMAIL_2] and [EMAIL_1] again."
    msg = reply(f, "c1", second, "Sent to [EMAIL_1] and [EMAIL_2].", "a2")
    assert msg["content"] == f"Sent to {EMAIL} and {EMAIL2}."


def test_chats_do_not_mix():
    f = load_filter()
    turn(f, "c1", [user(f"Write to {EMAIL}.")])
    body = turn(f, "c2", [user(f"Write to {EMAIL2}.")])
    assert body["messages"][0]["content"] == "Write to [EMAIL_1]."
    # [EMAIL_1] means a different person in each chat
    assert reply(f, "c1", [], "[EMAIL_1]")["content"] == EMAIL
    assert reply(f, "c2", [], "[EMAIL_1]")["content"] == EMAIL2


def test_request_masks_retrieved_text_system_and_tool_messages():
    f = load_filter()
    meta = {"chat_id": "c1"}
    body = {
        "messages": [
            {"role": "system", "content": f"<source>Contact: {PHONE}</source>"},
            {"role": "user", "content": [{"type": "text", "text": f"Mail {EMAIL}"}, {"type": "image_url"}]},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": {"name": "send", "arguments": f'{{"to": "{EMAIL}"}}'}}],
            },
            {"role": "tool", "content": f"Delivered to {EMAIL}"},
        ]
    }
    body = run(f.request(body, __metadata__=meta, __chat_id__="c1"))
    flat = str(body)
    assert EMAIL not in flat and PHONE not in flat


def test_masking_is_idempotent_across_hooks():
    f = load_filter()
    body = turn(f, "c1", [user(f"Write to {EMAIL}.")])
    again = run(f.request(copy.deepcopy(body), __metadata__={"chat_id": "c1"}, __chat_id__="c1"))
    assert again["messages"] == body["messages"]


def test_api_call_without_chat_id_uses_one_session_per_request():
    f = load_filter()
    meta: dict = {"chat_id": None}
    body = {"messages": [user(f"Write to {EMAIL}.")]}
    body = run(f.inlet(body, __metadata__=meta, __chat_id__=None))
    assert "[EMAIL_1]" in body["messages"][0]["content"]
    out = run(
        f.outlet(
            {"id": "a1", "messages": [{"id": "a1", "role": "assistant", "content": "[EMAIL_1]"}]},
            __metadata__=meta,
        )
    )
    assert out["messages"][0]["content"] == EMAIL
    # Open WebUI returns the original reply to an API client, so the session is dropped at once
    assert not [k for k in f._chats if k.startswith("request:")]
    # another request without a chat id does not see this session
    other = run(
        f.outlet({"id": "a1", "messages": [{"id": "a1", "role": "assistant", "content": "[EMAIL_1]"}]}, __metadata__={})
    )
    assert other["messages"][0]["content"] == "[EMAIL_1]"


def test_sessions_expire():
    f = load_filter()
    turn(f, "c1", [user(f"Write to {EMAIL}.")])
    f._chats["chat::c1"].used -= f.valves.session_ttl_minutes * 60 + 1
    assert reply(f, "c1", [], "[EMAIL_1]")["content"] == "[EMAIL_1]"


def test_language_valve_starts_a_new_session():
    f = load_filter()
    turn(f, "c1", [user(f"Write to {EMAIL}.")])
    f.valves.language = "ru"
    assert reply(f, "c1", [], "[EMAIL_1]")["content"] == "[EMAIL_1]"


def test_header_metadata():
    head = PATH.read_text(encoding="utf-8").split('"""')[1]
    for line in (
        "title: pii-roundtrip",
        "author: Vladimir Beskorovainyi",
        "license: Apache-2.0",
        "requirements: pii-roundtrip[gliner]>=1.4.0",
        "https://github.com/beskvladimir-create/pii-roundtrip",
    ):
        assert line in head


def test_restored_answer_goes_back_to_the_model_as_written():
    f = load_filter()
    history = [user("Close account number 12345678 and sort code 12-34-56 please.")]
    first = turn(f, "c1", history)
    assert "12345678" not in all_text(first)
    masked_reply = first["messages"][0]["content"].replace("Close account number ", "Done: ").replace(" please", "")
    shown = reply(f, "c1", history, masked_reply)
    assert "12345678" in shown["content"]
    # the next turn carries the restored reply, rebuilt by Open WebUI from content or from output
    for restored in (shown["content"], shown["output"][0]["content"][0]["text"]):
        msg = {"id": "a1", "role": "assistant", "content": restored}
        body = turn(f, "c1", [*history, msg, user("Thanks.", "u2")])
        assert body["messages"][1]["content"] == masked_reply
        assert "12345678" not in all_text(body) and "12-34-56" not in all_text(body)


def test_known_values_are_masked_in_any_text():
    f = load_filter()
    f._engine = Engine(FullNameOnly())
    turn(f, "c1", [user("Daniel Reeve called.")])
    f._engine = Engine(NoDetection())  # a later message the detector misses
    body = turn(f, "c1", [user("Daniel Reeve called."), user("Reply to Daniel Reeve, (Daniel Reeve).", "u2")])
    assert body["messages"][1]["content"] == "Reply to [PERSON_1], ([PERSON_1])."


class FullNameOnly(Models):
    """An NER that finds only the full name, as a model may on short mentions."""

    def __init__(self):
        super().__init__(use_pii_guard=False, use_gliner=False)

    def detect(self, text, lang):
        return [Span("PERSON", m.start(), m.end(), "stub") for m in re.finditer(r"Daniel Reeve", text)]


class NoDetection(Models):
    def __init__(self):
        super().__init__(use_pii_guard=False, use_gliner=False)

    def detect(self, text, lang):
        return []


def test_a_value_found_later_is_masked_in_earlier_messages():
    f = load_filter()
    f._engine = Engine(FullNameOnly())
    turn(f, "c1", [user("Ask Reeve about the contract.")])
    history = [
        user("Ask Reeve about the contract."),
        {"role": "assistant", "content": "Sure."},
        user("Daniel Reeve phoned again.", "u2"),
    ]
    body = turn(f, "c1", history)
    assert body["messages"][0]["content"] == "Ask [PERSON_1] about the contract."
    assert body["messages"][2]["content"] == "[PERSON_1] phoned again."


def test_stopped_reply_is_restored_by_a_later_outlet():
    f = load_filter()
    meta = {"chat_id": "c1", "message_id": "a1"}
    body = {"messages": [user(f"Write to {EMAIL}.")]}
    run(f.inlet(body, __metadata__=meta, __chat_id__="c1"))
    stopped = {"id": "a1", "role": "assistant", "content": "Writing to [EMAIL_1]"}  # no outlet: stopped
    turn(f, "c1", [user(f"Write to {EMAIL}."), stopped, user("Go on.", "u2")])
    out = run(
        f.outlet(
            {
                "id": "a2",
                "chat_id": "c1",
                "messages": [stopped, {"id": "a2", "role": "assistant", "content": "Done."}],
            },
            __metadata__={"chat_id": "c1", "message_id": "a2"},
        )
    )
    assert out["messages"][0]["content"] == f"Writing to {EMAIL}"


def test_placeholders_in_merged_system_messages_still_restore():
    f = load_filter()
    body = turn(f, "c1", [user(f"Write to {EMAIL}.")])
    # Open WebUI merges system messages and wraps retrieved text, so masked text comes back inside new text
    merged = {"messages": [{"role": "system", "content": "Context:\n" + body["messages"][0]["content"]}]}
    run(f.request(merged, __metadata__={"chat_id": "c1"}, __chat_id__="c1"))
    assert reply(f, "c1", [], "EMAIL_1 and [EMAIL_1]")["content"] == f"{EMAIL} and {EMAIL}"


def test_escaped_json_from_tools_is_masked():
    f = load_filter()
    escaped = '{"to": "' + EMAIL + '", "note": "\\u041f\\u0440\\u0438\\u0432\\u0435\\u0442"}'
    body = {"messages": [{"role": "tool", "content": escaped}]}
    body = run(f.request(body, __metadata__={"chat_id": "c1"}, __chat_id__="c1"))
    assert EMAIL not in body["messages"][0]["content"] and "Привет" in body["messages"][0]["content"]


def test_user_language_valve_and_users_do_not_share_sessions():
    f = load_filter()
    alice = {"id": "alice", "valves": f.UserValves(language="en-US")}
    bob = {"id": "bob", "valves": {"language": "default"}}
    meta = {"chat_id": "c1"}
    run(f.inlet({"messages": [user(f"Write to {EMAIL}.")]}, __metadata__=meta, __chat_id__="c1", __user__=alice))
    run(f.inlet({"messages": [user(f"Write to {EMAIL2}.")]}, __metadata__=meta, __chat_id__="c1", __user__=bob))
    assert f._chats["chat:alice:c1"].session.mapping["[EMAIL_1]"] == EMAIL
    assert f._chats["chat:bob:c1"].session.mapping["[EMAIL_1]"] == EMAIL2


def test_a_value_learned_from_a_document_is_masked_in_the_question():
    f = load_filter()
    f._engine = Engine(FullNameOnly())
    meta = {"chat_id": "c1"}
    body = {"messages": [user("Ask Reeve about it.")]}
    body = run(f.inlet(body, __metadata__=meta, __chat_id__="c1"))
    # retrieval adds a chunk that names the person in full, after inlet
    body["messages"].insert(0, {"role": "system", "content": "<source>Daniel Reeve signed the lease.</source>"})
    body = run(f.request(body, __metadata__=meta, __chat_id__="c1"))
    assert body["messages"][0]["content"] == "<source>[PERSON_1] signed the lease.</source>"
    assert body["messages"][1]["content"] == "Ask [PERSON_1] about it."


def test_short_known_values_are_not_replaced_literally():
    f = load_filter()
    chat = f._get_chat("chat::c1", "en-GB", create=True)
    chat.session.mapping.update({"[PERSON_1]": "Will", "[ID_1]": "123", "[ID_2]": "12345678"})
    out = f._mask_known(chat, "Will it rain? It costs 123 pounds. Account 12345678.")
    assert out == "Will it rain? It costs 123 pounds. Account [ID_2]."


def test_api_sessions_expire_sooner():
    f = load_filter()
    meta: dict = {}
    run(f.inlet({"messages": [user(f"Write to {EMAIL}.")]}, __metadata__=meta, __chat_id__=None))
    key = meta["pii_roundtrip_session_key"]
    f._chats[key].used -= 601
    f._expire()
    assert key not in f._chats
