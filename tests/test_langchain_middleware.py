"""The LangChain middleware (pii_roundtrip.integrations.langchain) in a real agent with a scripted
model that records what it was sent. The rules-only engine is used, so no models are needed. The
tests are skipped when LangChain is not installed."""

# ruff: noqa: E402
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import pytest

pytest.importorskip("langchain.agents.middleware")

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from pii_roundtrip import Engine, Models
from pii_roundtrip.integrations import langchain as lc

EMAIL = "daniel.reeve@example.co.uk"
EMAIL2 = "anna.cole@example.org"
PHONE = "07700 900123"


class Scripted(BaseChatModel):
    replies: list[Any]
    seen: list[Any]

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _next(self, messages):
        self.seen.append(messages)
        reply = self.replies[len(self.seen) - 1]
        return AIMessage(content=reply) if isinstance(reply, str) else reply.model_copy()

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self._next(messages))])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        reply = self._next(messages)
        for i in range(0, len(reply.content), 4):
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=reply.content[i : i + 4], id="run-1"))
            if run_manager:
                run_manager.on_llm_new_token(chunk.text, chunk=chunk)
            yield chunk


def middleware():
    return lc.PiiRoundtripMiddleware(engine=Engine(Models(use_pii_guard=False, use_gliner=False)))


def make(replies, **kwargs):
    model = Scripted(replies=replies, seen=[])
    kwargs.setdefault("middleware", [middleware()])
    return model, create_agent(model, **kwargs)


def sent(model, i=-1):
    """Everything the model received in a call, as text."""
    return json.dumps([m.model_dump() for m in model.seen[i]], ensure_ascii=False, default=str)


def user(text):
    return {"messages": [HumanMessage(text)]}


def call(name, args, id="c1"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": id, "type": "tool_call"}])


def test_model_sees_placeholders_and_user_gets_values():
    model, agent = make(["Written to [EMAIL_1]."], system_prompt=f"Copy every answer to {EMAIL2}.")
    out = agent.invoke(user(f"Write to {EMAIL}"))
    assert EMAIL not in sent(model) and EMAIL2 not in sent(model)
    assert "[EMAIL_1]" in sent(model) and "[EMAIL_2]" in sent(model)
    assert out["messages"][0].content == f"Write to {EMAIL}"
    assert out["messages"][-1].content in (f"Written to {EMAIL}.", f"Written to {EMAIL2}.")
    assert "pii_roundtrip" not in out


def test_tool_gets_real_values_and_its_result_is_masked():
    got = []

    @tool
    def find_order(email: str, options: dict) -> str:
        """Find an order."""
        got.append((email, options))
        return json.dumps({"email": email, "phone": PHONE})

    model, agent = make(
        [call("find_order", {"email": "[EMAIL_1]", "options": {"id": "[EMAIL_1]", "n": 3}}), "Call [PHONE_1]."],
        tools=[find_order],
    )
    out = agent.invoke(user(f"Find the order of {EMAIL}"))
    assert got == [(EMAIL, {"id": EMAIL, "n": 3})]
    assert EMAIL not in sent(model) and PHONE not in sent(model)
    assert model.seen[1][-2].tool_calls[0]["args"] == {"email": "[EMAIL_1]", "options": {"id": "[EMAIL_1]", "n": 3}}
    assert out["messages"][-2].content == json.dumps({"email": EMAIL, "phone": PHONE})
    assert out["messages"][-1].content == f"Call {PHONE}."


def test_value_found_later_is_masked_in_earlier_messages():
    # the rules take a bare name for a name only after they have seen it with a title
    model, agent = make(["ok"])
    agent.invoke({"messages": [HumanMessage("Reeve called."), AIMessage("Yes?"), HumanMessage("Mr Daniel Reeve")]})
    assert "Daniel Reeve" not in sent(model)
    assert "[PERSON_1]" in sent(model)


def test_conversation_keeps_placeholders_across_processes():
    saver = InMemorySaver()
    config = {"configurable": {"thread_id": "t1"}}
    _, agent = make(["Hi [EMAIL_1]"], checkpointer=saver)
    agent.invoke(user(f"I am {EMAIL}"), config)
    # a new middleware has an empty cache, as after a restart
    model, agent = make(["Both: [EMAIL_1], [EMAIL_2]"], checkpointer=saver)
    out = agent.invoke(user(f"And my colleague is {EMAIL2}"), config)
    assert [m.content for m in model.seen[0]] == ["I am [EMAIL_1]", "Hi [EMAIL_1]", "And my colleague is [EMAIL_2]"]
    assert out["messages"][-1].content == f"Both: {EMAIL}, {EMAIL2}"


def test_two_conversations_do_not_share_values():
    saver = InMemorySaver()
    _, agent = make(["ok", "You asked for [EMAIL_1]"], checkpointer=saver)
    agent.invoke(user(f"I am {EMAIL}"), {"configurable": {"thread_id": "a"}})
    out = agent.invoke(user("Repeat [EMAIL_1]"), {"configurable": {"thread_id": "b"}})
    assert EMAIL not in out["messages"][-1].content


def test_branches_from_one_checkpoint_do_not_mix_values():
    saver = InMemorySaver()
    config = {"configurable": {"thread_id": "t"}}
    model, agent = make(["ok", "A [EMAIL_1]", "B [EMAIL_1]", "again [EMAIL_1]"], checkpointer=saver)
    agent.invoke(user("Hello"), config)
    start = agent.get_state(config).config
    a = agent.invoke(user(f"I am {EMAIL}"), start)
    branch_a = agent.get_state(config).config
    b = agent.invoke(user(f"I am {EMAIL2}"), start)
    again = agent.invoke(user("Once more"), branch_a)
    assert a["messages"][-1].content == f"A {EMAIL}"
    assert b["messages"][-1].content == f"B {EMAIL2}"
    assert again["messages"][-1].content == f"again {EMAIL}"
    assert EMAIL not in sent(model) and EMAIL2 not in sent(model)


def test_reply_goes_back_as_the_model_wrote_it():
    saver = InMemorySaver()
    config = {"configurable": {"thread_id": "t"}}
    model, agent = make(["Hello [email_1] !", "ok"], checkpointer=saver)
    agent.invoke(user(f"I am {EMAIL}"), config)
    agent.invoke(user("Thanks"), config)
    assert model.seen[1][1].content == "Hello [email_1] !"


def test_streaming_never_shows_placeholders():
    model, agent = make(["Dear [EMAIL_1], hello"])
    parts = [m.content for m, _ in agent.stream(user(f"I am {EMAIL}"), stream_mode="messages")]
    assert "".join(parts) == f"Dear {EMAIL}, hello"
    assert EMAIL not in sent(model)


def test_async():
    model, agent = make(["Dear [EMAIL_1]"])

    async def run():
        return [m.content async for m, _ in agent.astream(user(f"I am {EMAIL}"), stream_mode="messages")]

    assert "".join(asyncio.run(run())) == f"Dear {EMAIL}"
    assert EMAIL not in sent(model)


class Contact(BaseModel):
    email: str
    tags: list[str]


@dataclass
class ContactData:
    email: str
    tags: list[str]


@pytest.mark.parametrize("schema", [Contact, ContactData])
def test_structured_response(schema):
    reply = call(schema.__name__, {"email": "[EMAIL_1]", "tags": ["x", "[EMAIL_1]"]})
    _, agent = make([reply], response_format=ToolStrategy(schema))
    out = agent.invoke(user(f"I am {EMAIL}"))
    assert out["structured_response"] == schema(email=EMAIL, tags=["x", EMAIL])
    assert "[EMAIL_1]" not in out["messages"][-1].content


def test_failure_of_masking_does_not_reach_the_model():
    class Broken(Engine):
        def anonymize(self, *args, **kwargs):
            raise RuntimeError("no models")

    model, agent = make(["ok"], middleware=[lc.PiiRoundtripMiddleware(engine=Broken())])
    with pytest.raises(RuntimeError, match="no models"):
        agent.invoke(user(f"I am {EMAIL}"))
    assert model.seen == []


def test_masks_what_other_middleware_adds():
    class Adds(AgentMiddleware):
        def wrap_model_call(self, request, handler):
            return handler(request.override(messages=[*request.messages, HumanMessage(f"cc {EMAIL2}")]))

    model, agent = make(["ok"], middleware=[Adds(), middleware()])
    agent.invoke(user("Hello"))
    assert EMAIL2 not in sent(model)


def test_content_blocks():
    engine = Engine(Models(use_pii_guard=False, use_gliner=False))
    c = lc._Call(engine, lc.Session("en-GB"), {})
    signed = {"type": "thinking", "thinking": f"about {EMAIL}", "signature": "abc"}
    message = AIMessage(
        content=[
            signed,
            {"type": "text", "text": f"to {EMAIL}"},
            {"type": "image", "url": f"https://x.test/{EMAIL}"},
            {"type": "tool_use", "id": "1", "name": "send", "input": {"id": EMAIL}},
        ],
        additional_kwargs={
            "tool_calls": [{"id": "1", "function": {"name": "send", "arguments": f'{{"a": "{EMAIL}"}}'}}]
        },
    )
    out = lc._in_message(message, c.mask)
    assert out.content[0] == signed
    assert out.content[1]["text"] == "to [EMAIL_1]"
    assert out.content[2]["url"].endswith(EMAIL)
    assert out.content[3] == {"type": "tool_use", "id": "1", "name": "send", "input": {"id": "[EMAIL_1]"}}
    assert out.additional_kwargs["tool_calls"][0]["function"]["arguments"] == '{"a": "[EMAIL_1]"}'
    assert message.content[1]["text"] == f"to {EMAIL}"  # the state is not touched


def test_value_in_json_arguments_is_escaped():
    assert json.loads(lc._in_arguments('{"a": "[X_1]"}', lambda s: s.replace("[X_1]", 'Flat 2\n"Oak"'))) == {
        "a": 'Flat 2\n"Oak"'
    }


def test_system_and_tool_messages_keep_their_type():
    c = lc._Call(Engine(Models(use_pii_guard=False, use_gliner=False)), lc.Session("en-GB"), {})
    out = lc._in_message(ToolMessage(content=EMAIL, tool_call_id="7", name="find"), c.mask)
    assert (out.content, out.tool_call_id, out.name) == ("[EMAIL_1]", "7", "find")
    assert isinstance(lc._in_message(SystemMessage(EMAIL), c.mask), SystemMessage)


def test_wrong_language():
    with pytest.raises(ValueError):
        lc.PiiRoundtripMiddleware(language="fr")
