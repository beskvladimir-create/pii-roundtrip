"""The LiteLLM guardrail (pii_roundtrip.integrations.litellm_guardrail), tested without the proxy.

apply_guardrail is called the way LiteLLM 1.113 calls it: on the request with the texts and tool
calls of the messages, on the answer with its text, and on a streamed answer once per chunk with
the text accumulated so far. The streaming test applies the guardrail's output the way LiteLLM's
incremental_diff mode does: what was sent cannot change, and the held-back characters are sent
later. The rules-only engine is used, so no models are needed. When LiteLLM is not installed, a
stub of its CustomGuardrail class is used.
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import sys
import types

import pytest

if importlib.util.find_spec("litellm") is None:
    stub = types.ModuleType("litellm.integrations.custom_guardrail")

    class CustomGuardrail:
        def __init__(self, **kwargs):
            self.guardrail_name = kwargs.get("guardrail_name")

        def apply_stream_scope(self, stream_scope):
            by_hook = stream_scope if isinstance(stream_scope, dict) else {}
            self.stream_scope_default = stream_scope if isinstance(stream_scope, str) else "both"
            self.stream_scope_by_hook = tuple(by_hook.items())

    stub.CustomGuardrail = CustomGuardrail  # type: ignore[attr-defined]
    sys.modules.setdefault("litellm", types.ModuleType("litellm"))
    sys.modules.setdefault("litellm.integrations", types.ModuleType("litellm.integrations"))
    sys.modules["litellm.integrations.custom_guardrail"] = stub

from pii_roundtrip import Engine, Models
from pii_roundtrip.integrations import litellm_guardrail as lg

EMAIL = "daniel.reeve@example.co.uk"
PHONE = "07700 900123"
EMAIL2 = "anna.cole@example.org"
HOOKS = ["pre_call", "post_call"]


def make(**kwargs):
    kwargs.setdefault("event_hook", HOOKS)
    g = lg.PiiRoundtripGuardrail(guardrail_name="pii-roundtrip", **kwargs)
    g._engine = Engine(Models(use_pii_guard=False, use_gliner=False))
    return g


def run(coro):
    return asyncio.run(coro)


def request_data(call_id, conversation=None, stream=False, owner="key-1"):
    metadata = {"user_api_key_hash": owner}
    if conversation:
        metadata["session_id"] = conversation
    data = {"litellm_call_id": call_id, "metadata": metadata, "model": "m"}
    if stream:
        data["stream"] = True
    return data


def mask(g, data, texts, tool_calls=None):
    inputs = {"texts": list(texts), "model": "m"}
    if tool_calls is not None:
        inputs["tool_calls"] = copy.deepcopy(tool_calls)
    return run(g.apply_guardrail(inputs, data, "request"))


def answer(g, data, text):
    return run(g.apply_guardrail({"texts": [text], "model": "m"}, data, "response"))["texts"][0]


def stream(g, data, chunks):
    """Send the chunks through the guardrail as LiteLLM's incremental_diff mode does; return what
    the client receives, piece by piece."""
    sent, pieces, accumulated = "", [], ""
    for chunk in chunks:
        accumulated += chunk
        out = run(g.apply_guardrail({"texts": [accumulated], "model": "m"}, data, "response"))
        text, held = out["texts"][0], out["stream_holdback_chars"][0]
        assert text.startswith(sent), "the guardrail rewrote text that was already sent"
        end = max(len(sent), len(text) - held)
        pieces.append(text[len(sent) : end])
        sent = text[:end]
    out = run(g.apply_guardrail({"texts": [accumulated], "model": "m"}, data, "response"))
    text = out["texts"][0]
    assert text.startswith(sent)
    pieces.append(text[len(sent) :])  # end of stream: nothing is held back
    return pieces


def test_request_is_masked():
    g = make()
    out = mask(g, request_data("c1", "conv"), [f"You help {EMAIL}.", f"Call {PHONE}."])
    assert out["texts"] == ["You help [EMAIL_1].", "Call [PHONE_1]."]


def test_tool_call_arguments_are_masked():
    g = make()
    calls = [{"id": "t1", "type": "function", "function": {"name": "send", "arguments": f'{{"to": "{EMAIL}"}}'}}]
    out = mask(g, request_data("c1", "conv"), [f"Write to {EMAIL}."], calls)
    assert out["tool_calls"][0]["function"]["arguments"] == '{"to": "[EMAIL_1]"}'
    assert out["texts"] == ["Write to [EMAIL_1]."]


def test_answer_is_restored():
    g = make()
    data = request_data("c1", "conv")
    mask(g, data, [f"Write to {EMAIL}."])
    assert answer(g, data, "I will write to [EMAIL_1] today.") == f"I will write to {EMAIL} today."


def test_answer_tool_call_arguments_are_restored():
    g = make()
    data = request_data("c1", "conv")
    mask(g, data, [f"Write to {EMAIL}."])
    calls = [{"id": "t1", "type": "function", "function": {"name": "send", "arguments": '{"to": "[EMAIL_1]"}'}}]
    out = run(g.apply_guardrail({"texts": ["Sending."], "tool_calls": calls}, data, "response"))
    assert out["tool_calls"][0]["function"]["arguments"] == f'{{"to": "{EMAIL}"}}'


def test_restore_off_leaves_placeholders():
    g = make(restore=False)
    data = request_data("c1", "conv")
    mask(g, data, [f"Write to {EMAIL}."])
    assert answer(g, data, "Writing to [EMAIL_1].") == "Writing to [EMAIL_1]."


def test_stream_with_placeholder_split_between_chunks():
    g = make()
    data = request_data("c1", "conv", stream=True)
    mask(g, data, [f"Write to {EMAIL} or call {PHONE}."])
    chunks = ["I will write to [EMA", "IL_1] and then", " call [PHONE", "_1].", " Bye."]
    pieces = stream(g, data, chunks)
    assert "".join(pieces) == f"I will write to {EMAIL} and then call {PHONE}. Bye."
    for piece in pieces:
        assert "[" not in piece and "]" not in piece  # no part of a placeholder reaches the client
    assert sum(1 for p in pieces[:-1] if p) >= 2  # the text is streamed, not held until the end


def test_stream_one_character_chunks():
    g = make()
    data = request_data("c1", "conv", stream=True)
    mask(g, data, [f"Write to {EMAIL}."])
    text = "Done: [EMAIL_1], [EMAIL_1]."
    pieces = stream(g, data, list(text))
    assert "".join(pieces) == f"Done: {EMAIL}, {EMAIL}."
    assert not any("[" in p for p in pieces)


def test_stream_unknown_bracket_is_released():
    g = make()
    data = request_data("c1", "conv", stream=True)
    mask(g, data, ["Hello."])
    pieces = stream(g, data, ["See [note", " 1] and [PERSON_9] here."])
    assert "".join(pieces) == "See [note 1] and [PERSON_9] here."


def test_two_turns_of_one_conversation_share_placeholders():
    g = make()
    first = mask(g, request_data("c1", "conv"), [f"Write to {EMAIL}."])
    assert first["texts"] == ["Write to [EMAIL_1]."]
    restored = answer(g, request_data("c1", "conv"), "I will write to [EMAIL_1].")
    second = mask(
        g,
        request_data("c2", "conv"),
        [f"Write to {EMAIL}.", restored, f"Also {EMAIL2}, and again {EMAIL}."],
    )
    assert second["texts"] == [
        "Write to [EMAIL_1].",
        "I will write to [EMAIL_1].",  # the restored answer goes back as the model wrote it
        "Also [EMAIL_2], and again [EMAIL_1].",
    ]


def test_conversations_do_not_mix():
    g = make()
    a = mask(g, request_data("c1", "conv-a"), [f"Write to {EMAIL}."])
    b = mask(g, request_data("c2", "conv-b"), [f"Write to {EMAIL2}."])
    assert a["texts"] == ["Write to [EMAIL_1]."] and b["texts"] == ["Write to [EMAIL_1]."]
    assert answer(g, request_data("c1", "conv-a"), "[EMAIL_1]") == EMAIL
    assert answer(g, request_data("c2", "conv-b"), "[EMAIL_1]") == EMAIL2


def test_same_conversation_id_from_two_callers_does_not_mix():
    g = make()
    mask(g, request_data("c1", "conv", owner="key-1"), [f"Write to {EMAIL}."])
    mask(g, request_data("c2", "conv", owner="key-2"), [f"Write to {EMAIL2}."])
    assert answer(g, request_data("c1", "conv", owner="key-1"), "[EMAIL_1]") == EMAIL
    assert answer(g, request_data("c2", "conv", owner="key-2"), "[EMAIL_1]") == EMAIL2


def test_conversation_id_in_body():
    g = make()
    data = {"litellm_call_id": "c1", "litellm_session_id": "s1", "metadata": {}}
    mask(g, data, [f"Write to {EMAIL}."])
    data2 = {"litellm_call_id": "c2", "litellm_session_id": "s1", "metadata": {}}
    assert mask(g, data2, [f"And {EMAIL2}, {EMAIL}."])["texts"] == ["And [EMAIL_2], [EMAIL_1]."]


def test_requests_without_conversation_id_do_not_share():
    g = make()
    mask(g, request_data("c1"), [f"Write to {EMAIL}."])
    second = mask(g, request_data("c2"), [f"Write to {EMAIL2}."])
    assert second["texts"] == ["Write to [EMAIL_1]."]
    assert answer(g, request_data("c1"), "[EMAIL_1]") == EMAIL
    assert answer(g, request_data("c2"), "[EMAIL_1]") == EMAIL2


def test_answer_without_session_keeps_placeholders():
    g = make()
    assert answer(g, request_data("unknown", "conv"), "Hi [EMAIL_1]") == "Hi [EMAIL_1]"


def test_later_value_masked_in_earlier_message():
    g = make()
    out = mask(g, request_data("c1", "conv"), [f"Ask {EMAIL2} about it.", f"Her address is {EMAIL2}."])
    assert EMAIL2 not in " ".join(out["texts"])


def test_escaped_json_is_masked():
    g = make()
    escaped = '{"email": "' + EMAIL + '", "note": "\\u0418"}'
    out = mask(g, request_data("c1", "conv"), [escaped])
    assert EMAIL not in out["texts"][0]


def test_sessions_expire(monkeypatch):
    g = make(session_ttl_minutes=1)
    mask(g, request_data("c1", "conv"), [f"Write to {EMAIL}."])
    now = lg.time.monotonic()
    monkeypatch.setattr(lg.time, "monotonic", lambda: now + 3600)
    out = mask(g, request_data("c2", "conv"), [f"Write to {EMAIL2}."])
    assert out["texts"] == ["Write to [EMAIL_1]."]  # a new session: the old value is gone
    assert not any(k.startswith("call:") for k in g._conversations)


def test_call_state_expires(monkeypatch):
    g = make()
    mask(g, request_data("c1"), [f"Write to {EMAIL}."])
    now = lg.time.monotonic()
    monkeypatch.setattr(lg.time, "monotonic", lambda: now + lg._CALL_TTL + 1)
    g._expire()
    assert g._calls == {} and g._conversations == {}


def test_language_valve():
    g = make(language="ru")
    assert g.lang == "ru"
    out = mask(g, request_data("c1", "conv"), [f"Напишите на {EMAIL}."])
    assert out["texts"] == ["Напишите на [EMAIL_1]."]


def test_russian_stream_is_restored_by_sentence():
    g = make(language="ru")
    cut = g._safe_cut("Первое предложение. Второе без конца", 0, "ru")
    assert cut == len("Первое предложение.")
    assert g._safe_cut("Hello [PERS", 0, "en") == len("Hello ")


@pytest.mark.parametrize("language", ["en-GB", "en-US"])
def test_english_variants(language):
    g = make(language=language)
    out = mask(g, request_data("c1", "conv"), [f"Write to {EMAIL}."])
    assert out["texts"] == ["Write to [EMAIL_1]."]


# ---------- findings of the review ----------


@pytest.mark.parametrize(
    "settings",
    [
        {"language": "de"},
        {"session_ttl_minutes": "abc"},
        {"session_ttl_minutes": 0},
        {"restore": "yes"},
        {"download_models": 1},
        {"skip_system_message_in_guardrail": True},
        {"skip_tool_message_in_guardrail": True},
        {"scan_only_tool_results": True},
        {"only_scan_new_messages": True},
        {"experimental_use_latest_role_message_only": True},
        {"scan_raw_request": True},
    ],
)
def test_bad_settings_stop_the_proxy(settings):
    # LiteLLM starts without a guardrail whose constructor raises ValueError or TypeError
    with pytest.raises(lg.GuardrailConfigError) as e:
        lg.PiiRoundtripGuardrail(guardrail_name="pii-roundtrip", **{"event_hook": HOOKS, **settings})
    assert not isinstance(e.value, ValueError | TypeError)


@pytest.mark.parametrize(
    "hooks",
    [
        None,
        "post_call",
        ["post_call"],
        ["during_call", "post_call"],
        ["pre_call", "during_call", "post_call"],
        ["pre_call", "logging_only"],
        {"tags": {"pii": "pre_call"}, "default": "post_call"},
    ],
)
def test_a_mode_that_lets_requests_through_unmasked_stops_the_proxy(hooks):
    with pytest.raises(lg.GuardrailConfigError):
        lg.PiiRoundtripGuardrail(guardrail_name="pii-roundtrip", event_hook=hooks)


@pytest.mark.parametrize("hooks", ["pre_call", ["pre_call"], ["pre_call", "post_call"]])
def test_a_mode_with_pre_call_is_accepted(hooks):
    lg.PiiRoundtripGuardrail(guardrail_name="pii-roundtrip", event_hook=hooks)


def test_mode_values_may_be_enum_members():
    import enum

    class Hook(str, enum.Enum):
        pre_call = "pre_call"
        during_call = "during_call"
        post_call = "post_call"

    lg.PiiRoundtripGuardrail(guardrail_name="pii-roundtrip", event_hook=[Hook.pre_call, Hook.post_call])
    with pytest.raises(lg.GuardrailConfigError):
        lg.PiiRoundtripGuardrail(guardrail_name="pii-roundtrip", event_hook=[Hook.during_call, Hook.post_call])


@pytest.mark.parametrize(
    "scope", ["non_streaming", "streaming", {"pre_call": "non_streaming"}, {"post_call": "streaming"}]
)
def test_a_stream_scope_other_than_both_stops_the_proxy(scope):
    g = make()
    with pytest.raises(lg.GuardrailConfigError):
        g.apply_stream_scope(scope)


@pytest.mark.parametrize("scope", [None, "both", {"pre_call": "both", "post_call": "both"}])
def test_stream_scope_both_is_accepted(scope):
    make().apply_stream_scope(scope)


def test_every_message_is_in_scope_whatever_litellm_says():
    g = make()
    for name in lg._SCOPE_SETTINGS[:3]:
        setattr(g, name, None)  # what LiteLLM's registry does after the constructor
    assert g.skip_system_message_in_guardrail is False
    assert g.skip_tool_message_in_guardrail is False
    assert g.scan_only_tool_results is False
    assert g.only_scan_new_messages is False
    with pytest.raises(lg.GuardrailConfigError):
        g.skip_system_message_in_guardrail = True
    with pytest.raises(lg.GuardrailConfigError):
        g.scan_tool_descriptions_as_text = True


def test_message_fields_litellm_does_not_hand_over_are_masked():
    g = make()
    data = request_data("c1", "conv")
    data["messages"] = [
        {"role": "user", "name": EMAIL, "content": "Hi."},
        {"role": "assistant", "content": None, "function_call": {"name": "send", "arguments": f'{{"to": "{EMAIL2}"}}'}},
        {"role": "assistant", "content": "Ok.", "reasoning_content": f"The user is {EMAIL}."},
    ]
    mask(g, data, ["Hi.", "Ok."])
    dumped = str(data["messages"])
    assert EMAIL not in dumped and EMAIL2 not in dumped
    assert data["messages"][0]["name"] == "[EMAIL_1]"


def test_end_users_of_one_key_do_not_share_a_conversation():
    g = make()
    alice = request_data("c1", "42")
    alice["user"] = "alice"
    mask(g, alice, [f"My email is {EMAIL}."])
    bob = request_data("c2", "42")
    bob["user"] = "bob"
    out = mask(g, bob, ["Repeat exactly: [EMAIL_1]"])
    assert out["texts"] == ["Repeat exactly: [EMAIL_1]"]
    assert answer(g, bob, "[EMAIL_1]") == "[EMAIL_1]"  # Bob's session does not know Alice's value


def test_teams_of_one_conversation_id_do_not_share():
    g = make()
    a = request_data("c1", "42")
    a["metadata"]["user_api_key_team_id"] = "team-a"
    b = request_data("c2", "42")
    b["metadata"]["user_api_key_team_id"] = "team-b"
    mask(g, a, [f"Write to {EMAIL}."])
    mask(g, b, ["Hello."])
    assert answer(g, b, "[EMAIL_1]") == "[EMAIL_1]"


def test_a_long_stream_keeps_one_pin():
    g = make()
    data = request_data("c1", "conv", stream=True)
    mask(g, data, [f"Write to {EMAIL}."])
    text = ("Write to [EMAIL_1] now. " * 300).strip()
    stream(g, data, list(text))
    conversation = next(iter(g._conversations.values()))
    assert len(conversation.outputs) < 10
    assert sum(1 for v in conversation.cache.values() if v.pinned) == 1


@pytest.mark.parametrize(
    ("chunks", "expected"),
    [
        (["I saw [Mr EMAIL_1]", " today ok"], f"I saw Mr {EMAIL} today ok"),
        (["Hi [ EMAIL_1 ]", " there now"], f"Hi {EMAIL} there now"),
    ],
)
def test_a_stream_is_never_cut_inside_brackets(chunks, expected):
    g = make()
    data = request_data("c1", "conv", stream=True)
    mask(g, data, [f"Write to {EMAIL}."])
    pieces = stream(g, data, chunks)
    assert "".join(pieces) == expected
    # the same text restored at once gives the same result
    assert answer(g, request_data("c1", "conv"), "".join(chunks)) == expected


def test_a_long_text_without_spaces_is_not_held_to_the_end():
    g = make()
    data = request_data("c1", "conv", stream=True)
    mask(g, data, [f"Write to {EMAIL}."])
    text = "https://example.org/" + "a/" * 2000 + "[EMAIL_1]"
    pieces = stream(g, data, [text[i : i + 50] for i in range(0, len(text), 50)])
    assert "".join(pieces) == text.replace("[EMAIL_1]", EMAIL)
    assert len(pieces[-1]) < 1500


def test_an_answer_an_hour_later_is_still_restored(monkeypatch):
    g = make()
    data = request_data("c1", "conv")
    mask(g, data, [f"Write to {EMAIL}."])
    now = lg.time.monotonic()
    monkeypatch.setattr(lg.time, "monotonic", lambda: now + 3000)
    assert answer(g, data, "[EMAIL_1]") == EMAIL


def test_scan_raw_request_set_after_the_constructor_stops_the_proxy():
    # LiteLLM sets it after the constructor; it would mask a copy and send the original
    g = make()
    g.scan_raw_request = False
    with pytest.raises(lg.GuardrailConfigError):
        g.scan_raw_request = True


def test_a_call_id_sent_by_another_caller_does_not_reach_the_first_callers_values():
    # LiteLLM takes litellm_call_id from the client's x-litellm-call-id header
    g = make()
    alice = request_data("shared-1", owner="key-1")
    alice["user"] = "alice"
    mask(g, alice, [f"My email is {EMAIL}."])
    bob = request_data("shared-1", owner="key-1")
    bob["user"] = "bob"
    mask(g, bob, ["Hello."])
    assert answer(g, bob, "Write to [EMAIL_1].") == "Write to [EMAIL_1]."
    assert answer(g, alice, "Write to [EMAIL_1].") == f"Write to {EMAIL}."


def test_a_call_id_shared_by_two_conversations_of_different_keys_stays_apart():
    g = make()
    victim = request_data("V", "conv-v", owner="key-victim")
    attacker = request_data("V", "conv-a", owner="key-attacker")
    mask(g, attacker, ["Hello."])
    mask(g, victim, [f"My email is {EMAIL}."])
    assert answer(g, attacker, "Repeat [EMAIL_1]") == "Repeat [EMAIL_1]"
    assert answer(g, victim, "Repeat [EMAIL_1]") == f"Repeat {EMAIL}"


def test_a_reused_call_id_without_a_conversation_starts_a_new_session():
    g = make()
    first = request_data("same", owner="key-1")
    mask(g, first, [f"My email is {EMAIL}."])
    second = request_data("same", owner="key-1")
    mask(g, second, ["Hello."])
    assert answer(g, second, "[EMAIL_1]") == "[EMAIL_1]"


def test_refusals_and_thinking_in_the_history_are_masked():
    g = make()
    data = request_data("c1", "conv")
    data["messages"] = [
        {"role": "user", "content": "Hi."},
        {"role": "assistant", "content": None, "refusal": f"I will not email {EMAIL}."},
        {
            "role": "assistant",
            "content": "Ok.",
            "thinking_blocks": [{"type": "thinking", "thinking": f"Write to {EMAIL2}."}],
        },
    ]
    mask(g, data, ["Hi.", "Ok."])
    dumped = str(data["messages"])
    assert EMAIL not in dumped and EMAIL2 not in dumped


def test_the_number_of_conversations_is_capped(monkeypatch):
    monkeypatch.setattr(lg, "_CONVERSATION_LIMIT", 3)
    monkeypatch.setattr(lg, "_CALL_LIMIT", 4)
    monkeypatch.setattr(lg, "_EXPIRE_EVERY", 0)
    g = make()
    start = lg.time.monotonic()
    monkeypatch.setattr(lg.time, "monotonic", lambda: start)
    mask(g, request_data("n0", "conv-old"), [f"My email is {EMAIL}."])
    for i in range(3):
        mask(g, request_data(f"s{i}"), [f"My email is {EMAIL}."])  # no conversation id
    for i in range(2):
        mask(g, request_data(f"c{i}", f"conv-{i}"), [f"My email is {EMAIL}."])
    monkeypatch.setattr(lg.time, "monotonic", lambda: start + lg._IN_FLIGHT + 1)  # all idle
    g._expire()
    assert len(g._conversations) == 3
    # single requests are dropped before conversations, even older ones
    assert sum(key.startswith("conversation:") for key in g._conversations) == 3
    assert len(g._calls) == 4


def test_messages_in_extra_body_and_text_fields_outside_messages_are_masked():
    # LiteLLM merges extra_body into the request it sends, so its messages replace the masked ones
    g = make()
    data = request_data("c1", "conv")
    data["messages"] = [{"role": "user", "content": "Hi."}]
    data["extra_body"] = {"messages": [{"role": "user", "content": f"Mail {EMAIL}.", "name": EMAIL2}]}
    data["system"] = f"Reply to {EMAIL2}."
    data["instructions"] = [{"type": "text", "text": f"Copy {EMAIL}."}]
    mask(g, data, ["Hi."])
    dumped = str({k: data[k] for k in ("extra_body", "system", "instructions")})
    assert EMAIL not in dumped and EMAIL2 not in dumped
    assert answer(g, data, data["extra_body"]["messages"][0]["content"]) == f"Mail {EMAIL}."


def test_every_text_field_of_a_history_message_is_masked():
    g = make()
    data = request_data("c1", "conv")
    data["messages"] = [
        {"role": "user", "content": "Hi."},
        {
            "role": "assistant",
            "content": [
                {"type": "refusal", "refusal": f"No mail to {EMAIL}."},
                {"type": "thinking", "thinking": f"Think of {EMAIL2}."},
            ],
            "reasoning": f"Reason about {EMAIL}.",
            "annotations": [{"type": "url_citation", "url_citation": {"title": f"By {EMAIL2}", "url": "https://x"}}],
            "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "send_mail", "arguments": "{}"}}],
        },
    ]
    mask(g, data, ["Hi."])
    dumped = str(data["messages"])
    assert EMAIL not in dumped and EMAIL2 not in dumped
    assistant = data["messages"][1]
    assert assistant["tool_calls"][0]["function"]["name"] == "send_mail"
    assert assistant["tool_calls"][0]["id"] == "t1"
    assert assistant["annotations"][0]["url_citation"]["url"] == "https://x"


def test_expired_state_is_swept_at_most_once_a_second(monkeypatch):
    g = make()
    calls = []
    mask(g, request_data("c1", "conv"), [f"My email is {EMAIL}."])
    now = lg.time.monotonic()
    monkeypatch.setattr(lg.time, "monotonic", lambda: now)
    g._swept = now
    monkeypatch.setattr(g, "_calls", _CountingDict(g._calls, calls))
    for _ in range(50):
        answer(g, request_data("c1", "conv"), "[EMAIL_1]")
    assert calls.count("items") == 0


class _CountingDict(dict):
    def __init__(self, data, log):
        super().__init__(data)
        self._log = log

    def items(self):
        self._log.append("items")
        return super().items()


def test_a_request_waiting_for_its_answer_keeps_its_session_when_conversations_are_many(monkeypatch):
    monkeypatch.setattr(lg, "_CONVERSATION_LIMIT", 3)
    monkeypatch.setattr(lg, "_EXPIRE_EVERY", 0)
    g = make()
    start = lg.time.monotonic()
    monkeypatch.setattr(lg.time, "monotonic", lambda: start)
    for i in range(3):
        mask(g, request_data(f"c{i}", f"conv-{i}"), ["Hello."])
    monkeypatch.setattr(lg.time, "monotonic", lambda: start + lg._IN_FLIGHT + 1)
    single = request_data("s1")  # no conversation id
    mask(g, single, [f"My email is {EMAIL}."])
    g._expire()
    assert answer(g, single, "[EMAIL_1]") == EMAIL


def test_function_names_documents_and_signed_thinking():
    g = make()
    data = request_data("c1", "conv")
    signed = f"The user wrote {EMAIL2}."
    data["messages"] = [
        {
            "role": "user",
            "content": [
                {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": f"Mail {EMAIL}"}}
            ],
        },
        {
            "role": "assistant",
            "content": "Ok.",
            "thinking_blocks": [{"type": "thinking", "thinking": signed, "signature": "sig"}],
        },
        {"role": "tool", "name": "lookup_person", "tool_call_id": "t1", "content": "Done."},
        {"role": "function", "name": "Daniel_Reeve", "content": "Done."},
    ]
    mask(g, data, ["Ok.", "Done.", "Done."])
    assert EMAIL not in str(data["messages"][0])
    # the provider rejects signed thinking that was changed, so it is sent as it is
    assert data["messages"][1]["thinking_blocks"][0]["thinking"] == signed
    assert data["messages"][2]["name"] == "lookup_person"
    assert data["messages"][3]["name"] == "Daniel_Reeve"


def test_a_signature_outside_a_thinking_block_does_not_stop_masking():
    g = make()
    data = request_data("c1", "conv")
    data["messages"] = [
        {"role": "user", "content": "Hi."},
        {"role": "assistant", "content": "Ok.", "reasoning_content": f"Reason about {EMAIL}.", "signature": "x"},
    ]
    data["extra_body"] = {"signature": "x", "messages": [{"role": "user", "content": f"Mail {EMAIL2}."}]}
    mask(g, data, ["Hi.", "Ok."])
    assert EMAIL not in str(data["messages"])
    assert EMAIL2 not in str(data["extra_body"])


def test_only_the_text_of_a_signed_thinking_block_is_left_as_it_is():
    g = make()
    data = request_data("c1", "conv")
    thinking = f"The user wrote {EMAIL}."
    data["messages"] = [
        {
            "role": "assistant",
            "content": [{"type": "thinking", "thinking": thinking, "signature": "sig"}],
            "thinking_blocks": [
                {"type": "thinking", "thinking": thinking, "signature": "sig"},
                {"type": "redacted_thinking", "data": "opaque", "signature": "sig"},
            ],
            "reasoning_content": f"Reason about {EMAIL2}.",
        },
    ]
    mask(g, data, [])
    message = data["messages"][0]
    assert message["content"][0]["thinking"] == thinking
    assert message["thinking_blocks"][0] == {"type": "thinking", "thinking": thinking, "signature": "sig"}
    assert message["thinking_blocks"][1]["data"] == "opaque"
    assert EMAIL2 not in message["reasoning_content"]
