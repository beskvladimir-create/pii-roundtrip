"""pii-roundtrip middleware for LangChain agents.

The model sees placeholders such as [PERSON_1] instead of names, contacts, addresses and ID numbers.
The agent's state, its tools and the user keep the real values:

    from langchain.agents import create_agent
    from pii_roundtrip.integrations.langchain import PiiRoundtripMiddleware

    agent = create_agent(model, tools=[...], middleware=[PiiRoundtripMiddleware(language="en-GB")])

Before every model call the middleware masks a copy of the request: the system prompt, the messages,
the results of tools and the arguments of earlier tool calls. In the reply it puts the real values
back, in the text, in the arguments of tool calls and in the structured response, so a tool is called
with the real email and not with [EMAIL_1]. If masking fails, the model is not called.

The mapping between placeholders and values is a private field of the agent's state. With a
checkpointer it is saved together with the messages, so a conversation keeps its placeholders after a
restart and in another process, and two conversations never share them.

Put this middleware last in the list, so that it also masks what other middleware adds to a request.
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
import re
import threading
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, fields, is_dataclass, replace
from typing import Annotated, Any, NotRequired

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain.agents.middleware.types import ExtendedModelResponse, PrivateStateAttr
from langchain_core.callbacks import CallbackManager
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables.config import ensure_config, patch_config, var_child_runnable_config
from langgraph.constants import TAG_NOSTREAM
from langgraph.types import Command

from pii_roundtrip.core import Engine, Session
from pii_roundtrip.detect import Models
from pii_roundtrip.langs import canonical

_STATE_KEY = "pii_roundtrip"
_PASSES = 5  # a value found in a later message is masked in the earlier ones on the next pass
_CACHED_CALLS = 256  # model calls whose masked texts are kept in memory; the rest are detected again
_MIN_KNOWN = 5  # shorter known values are left to detection, so that common words keep their meaning
# keys of a content block whose strings are not text for the model: ids, types, media
_STRUCTURAL_KEYS = frozenset(
    {
        "type", "role", "id", "name", "index", "tool_call_id", "tool_use_id", "call_id", "status",
        "url", "image_url", "input_audio", "file", "file_id", "file_data", "data", "base64", "format",
        "detail", "mime_type", "media_type", "cache_control", "encrypted_content", "encrypted_index", "extras",
    }
)  # fmt: skip
_ARGUMENT_KEYS = frozenset({"args", "arguments", "input", "partial_json"})  # arguments of a tool call
_THINKING_TYPES = frozenset({"thinking", "redacted_thinking", "reasoning"})

Change = Callable[[str], str]


@dataclass(frozen=True)
class _Masked:
    text: str
    known: int  # how many values the session knew when the text was masked
    pinned: bool = False  # a restored reply: always sent back exactly as the model wrote it


class PiiRoundtripState(AgentState[Any]):
    """The agent's state with the mapping of the conversation, which is not part of its input or output."""

    pii_roundtrip: NotRequired[Annotated[dict[str, Any], PrivateStateAttr]]  # type: ignore[valid-type,unused-ignore]


# ---------- walking over messages ----------


def _in_values(obj: Any, change: Change) -> Any:
    """A copy of a JSON-like value with every string changed; the keys of objects stay."""
    if type(obj) is str:
        return change(obj)
    if isinstance(obj, dict):
        return {k: _in_values(v, change) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_in_values(v, change) for v in obj]
    return obj


def _in_arguments(obj: Any, change: Change) -> Any:
    """Arguments of a tool call: an object, or JSON in a string. A value put into JSON has to be
    escaped, so the JSON is parsed first; text that is not valid JSON is changed as text."""
    if type(obj) is not str:
        return _in_values(obj, change)
    try:
        parsed = json.loads(obj)
    except ValueError:
        return change(obj)
    if not isinstance(parsed, dict | list):
        return change(obj)
    changed = _in_values(parsed, change)
    return obj if changed == parsed else json.dumps(changed, ensure_ascii=False)


def _is_signed(block: Mapping[str, Any]) -> bool:
    """A provider rejects a signed thinking block whose text was changed."""
    if block.get("type") not in _THINKING_TYPES:
        return False
    extras = block.get("extras")
    return any("signature" in k and v for d in (block, extras) if isinstance(d, dict) for k, v in d.items())


def _in_content(obj: Any, change: Change) -> Any:
    """A copy of a message's content, or of its additional fields, with the text for the model changed."""
    if type(obj) is str:
        return change(obj)
    if isinstance(obj, list):
        return [_in_content(v, change) for v in obj]
    if not isinstance(obj, dict) or _is_signed(obj):
        return obj
    out = {}
    for key, value in obj.items():
        if key in _ARGUMENT_KEYS:
            out[key] = _in_arguments(value, change)
        elif key == "data" and obj.get("type") == "text":  # a plain-text document
            out[key] = change(value) if type(value) is str else value
        elif key in _STRUCTURAL_KEYS or "signature" in str(key):
            out[key] = value
        else:
            out[key] = _in_content(value, change)
    return out


def _in_message(message: Any, change: Change) -> Any:
    """A copy of a message with its text changed; the message itself stays as it is."""
    update: dict[str, Any] = {
        "content": _in_content(message.content, change),
        "additional_kwargs": _in_content(message.additional_kwargs, change),
    }
    if isinstance(message, HumanMessage) and message.name:
        update["name"] = change(message.name)
    if isinstance(message, AIMessage):
        for name in ("tool_calls", "invalid_tool_calls"):
            calls = getattr(message, name)
            update[name] = [{**call, "args": _in_arguments(call.get("args"), change)} for call in calls]
    return message.model_copy(update=update)


def _in_structured(obj: Any, change: Change) -> Any:
    """A copy of a structured response (pydantic model, dataclass, dict) with every string changed."""
    if hasattr(type(obj), "model_fields") and hasattr(obj, "model_copy"):
        update = {name: _in_structured(getattr(obj, name), change) for name in type(obj).model_fields}
        return obj.model_copy(update=update)
    if is_dataclass(obj) and not isinstance(obj, type):
        return replace(obj, **{f.name: _in_structured(getattr(obj, f.name), change) for f in fields(obj) if f.init})
    if isinstance(obj, dict):
        return {k: _in_structured(v, change) for k, v in obj.items()}
    if type(obj) in (list, tuple, set):
        return type(obj)(_in_structured(v, change) for v in obj)
    return change(obj) if type(obj) is str else obj


@contextmanager
def _hidden_from_stream() -> Iterator[None]:
    """Keep the tokens of the model call out of the "messages" stream, because they hold placeholders.
    The restored reply is then streamed as one message. LangChain's own PIIMiddleware does the same."""
    config = ensure_config()
    callbacks = CallbackManager.configure(config.get("callbacks"), inheritable_tags=[TAG_NOSTREAM])
    token = var_child_runnable_config.set(patch_config(config, callbacks=callbacks))
    try:
        yield
    finally:
        var_child_runnable_config.reset(token)


# ---------- one model call ----------


class _Call:
    """Masking of one request and restoration of its reply."""

    def __init__(self, engine: Engine, session: Session, cache: dict[str, _Masked]) -> None:
        self.engine = engine
        self.session = session
        self.cache = cache  # text as it is in the state -> text as the model sees it
        self.used: dict[str, _Masked] = {}  # the part of the cache this call needed

    def mask(self, text: str) -> str:
        if not text.strip():
            return text
        entry = self.used.get(text) or self.cache.get(text)
        if entry is None:
            entry = self._detect(text, text)
        elif not entry.pinned and entry.known != len(self.session.mapping):
            # the session has learned new values since: look for them in the masked text
            entry = self._detect(entry.text, entry.text)
        self.used[text] = entry
        return entry.text

    def _detect(self, text: str, unchanged: str) -> _Masked:
        prepared = text
        if "\\u" in text and text.lstrip()[:1] in ("{", "["):
            # JSON from tools may escape non-ASCII letters (\\u0418); detection needs the letters
            with suppress(ValueError):
                prepared = json.dumps(json.loads(text), ensure_ascii=False)
        out, _ = self.engine.anonymize(prepared, self.session.lang, self.session)
        for label, value in sorted(self.session.mapping.items(), key=lambda kv: -len(kv[1])):
            if len(value) >= _MIN_KNOWN:
                out = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", label, out)  # a label has no backslashes
        return _Masked(unchanged if out == prepared else out, len(self.session.mapping))

    def restore(self, text: str) -> str:
        restored = self.engine.deanonymize(text, self.session) if text else text
        if restored != text:
            self.used[restored] = _Masked(text, 0, pinned=True)
        return restored

    def mask_request(self, request: ModelRequest[Any]) -> ModelRequest[Any]:
        for _ in range(_PASSES):
            known = len(self.session.mapping)
            system = request.system_message
            masked = request.override(
                system_message=_in_message(system, self.mask) if system is not None else None,
                messages=[_in_message(m, self.mask) for m in request.messages],
            )
            if len(self.session.mapping) == known:
                break
        return masked

    def restore_response(self, response: ModelResponse[Any]) -> ModelResponse[Any]:
        result: list[BaseMessage] = [_in_message(m, self.restore) for m in response.result]
        return replace(
            response, result=result, structured_response=_in_structured(response.structured_response, self.restore)
        )


class PiiRoundtripMiddleware(AgentMiddleware[PiiRoundtripState, Any, Any]):
    """Hides personal data from the model and puts it back into the reply.

    ``language`` is "en-GB", "en-US" or "ru". ``download_models=False`` uses only the models that are
    already in the Hugging Face cache. ``engine`` replaces the default engine, for example with one
    that runs the rules only: ``Engine(Models(use_pii_guard=False, use_gliner=False))``.
    """

    state_schema = PiiRoundtripState

    def __init__(self, language: str = "en-GB", *, download_models: bool = True, engine: Engine | None = None) -> None:
        super().__init__()
        self.language = canonical(language)
        self.download_models = download_models
        self._engine = engine
        self._lock = threading.Lock()
        self._caches: OrderedDict[str, dict[str, _Masked]] = OrderedDict()

    def _get_engine(self) -> Engine:
        with self._lock:
            if self._engine is None:
                use_pii_guard = importlib.util.find_spec("pii_guard") is not None
                models = Models(use_pii_guard=use_pii_guard, offline=not self.download_models)
                self._engine = Engine(models, strict_inflection=False)
            return self._engine

    def _open(self, request: ModelRequest[Any]) -> tuple[_Call, ModelRequest[Any]]:
        saved: Any = request.state.get(_STATE_KEY)
        if saved and saved["session"]["lang"] == self.language:
            session = Session.from_dict(copy.deepcopy(saved["session"]))
            with self._lock:
                cache = self._caches.get(saved["call"], {})
        else:
            session, cache = Session(self.language), {}
        call = _Call(self._get_engine(), session, cache)
        return call, call.mask_request(request)

    def _close(self, call: _Call, response: ModelResponse[Any]) -> ExtendedModelResponse[Any]:
        restored = call.restore_response(response)
        # The cache belongs to this call, not to the conversation: a run that starts again from an
        # earlier checkpoint gives the same placeholder to another value.
        call_id = uuid.uuid4().hex
        with self._lock:
            self._caches[call_id] = call.used
            while len(self._caches) > _CACHED_CALLS:
                self._caches.popitem(last=False)
        state = {"call": call_id, "session": copy.deepcopy(call.session.to_dict())}
        return ExtendedModelResponse(model_response=restored, command=Command(update={_STATE_KEY: state}))

    def wrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], ModelResponse[Any]]
    ) -> ExtendedModelResponse[Any]:
        call, masked = self._open(request)
        with _hidden_from_stream():
            response = handler(masked)
        return self._close(call, response)

    async def awrap_model_call(
        self, request: ModelRequest[Any], handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]]
    ) -> ExtendedModelResponse[Any]:
        # detection is CPU work: keep it off the event loop
        call, masked = await asyncio.to_thread(self._open, request)
        with _hidden_from_stream():
            response = await handler(masked)
        return await asyncio.to_thread(self._close, call, response)


__all__ = ["PiiRoundtripMiddleware", "PiiRoundtripState"]
