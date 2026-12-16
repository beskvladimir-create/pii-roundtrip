"""pii-roundtrip guardrail for the LiteLLM proxy.

Before a request goes to the model, the guardrail replaces personal data in its messages (system,
user, assistant and tool messages, text parts and the arguments of tool calls) with placeholders
such as [PERSON_1]. In the answer it puts the real values back, in streamed answers too.

config.yaml of the proxy:

    guardrails:
      - guardrail_name: pii-roundtrip
        litellm_params:
          guardrail: pii_roundtrip.integrations.litellm_guardrail.PiiRoundtripGuardrail
          mode: [pre_call, post_call]
          default_on: true
          language: en-GB          # en-GB, en-US or ru
          restore: true            # put the real values back into answers
          session_ttl_minutes: 1440
          download_models: true    # download the detection models from Hugging Face on first use

A conversation keeps one session, so the same person gets the same placeholder in every turn, when
the client sends a conversation id: "litellm_session_id" in the request body, or "session_id" in
"metadata". Without it every request has a session of its own. Sessions live in the memory of the
proxy process.

Tested with LiteLLM 1.113.5 on /v1/chat/completions.
"""

import asyncio
import importlib.util
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from litellm.integrations.custom_guardrail import CustomGuardrail

log = logging.getLogger(__name__)

_CALL_TTL = 3600  # seconds; a request without a conversation id, and the state of one answer
_CACHE_LIMIT = 4000
_BRACKET_LIMIT = 80  # a "[" without a "]" this far away does not start a placeholder
_LONG_TAIL = 1000  # an unrestored stream tail this long is cut at any non-word character
_SENTENCE_END = re.compile(r"[.!?…](?=\s)|\n")
_SPACE = re.compile(r"\s")
_NON_WORD = re.compile(r"\W")
_BRACKETS = re.compile(r"\[[^\[\]\n]{0,%d}\]" % _BRACKET_LIMIT)
# LiteLLM settings that would leave messages out of this guardrail
_SCOPE_SETTINGS = (
    "skip_system_message_in_guardrail",
    "skip_tool_message_in_guardrail",
    "scan_only_tool_results",
    "only_scan_new_messages",
    "experimental_use_latest_role_message_only",
)
# LiteLLM settings this guardrail does not support
_UNSUPPORTED_SETTINGS = ("scan_tool_descriptions_as_text", "scan_tool_calls_as_text")
# LiteLLM settings under which this guardrail's changes to the request are thrown away
_UNMASKED_SETTINGS = ("scan_raw_request",)
_CONVERSATION_LIMIT = 10000  # conversations kept at most; the least recently used go first
_CALL_LIMIT = 20000  # calls kept at most, the same way
_EXPIRE_EVERY = 1.0  # seconds between sweeps of expired conversations and calls
_IN_FLIGHT = 600  # seconds; a session used this recently is evicted only when all others are
# keys of a request whose string values are not text for the model: ids, types, signatures, media
_STRUCTURAL_KEYS = frozenset(
    {
        "role",
        "type",
        "id",
        "tool_call_id",
        "call_id",
        "signature",
        "url",
        "image_url",
        "input_audio",
        "file",
        "data",
        "file_data",
        "file_id",
        "format",
        "detail",
        "mime_type",
        "media_type",
        "cache_control",
        "index",
        "encrypted_content",
    }
)
# request fields outside "messages" that providers read as text; extra_body is merged into the
# request LiteLLM sends, so it can carry messages of its own
_TEXT_FIELDS = ("system", "instructions", "extra_body")


class GuardrailConfigError(RuntimeError):
    """A wrong setting of the guardrail. It is not a ValueError on purpose: LiteLLM starts the proxy
    without a guardrail whose constructor raises ValueError or TypeError, and requests would then
    reach the model unmasked."""


@dataclass
class _Masked:
    text: str
    known: int  # how many values the session knew when the text was masked
    pinned: bool  # a restored answer: always sent back exactly as the model wrote it


@dataclass
class _Conversation:
    session: Any
    lang: str
    ttl: float
    used: float = field(default_factory=time.monotonic)
    cache: dict[str, _Masked] = field(default_factory=dict)  # original text -> masked text
    outputs: dict[str, int] = field(default_factory=dict)  # masked texts -> values known then
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass
class _Answer:
    """Restoration of one answer text that arrives in growing pieces (a stream)."""

    masked: str = ""  # the masked text seen last
    done: int = 0  # characters of the masked text restored for good
    restored: str = ""  # the restored text of masked[:done]
    pinned: tuple[str, str] | None = None  # (restored, masked) pinned last


@dataclass
class _Call:
    conversation: str
    used: float = field(default_factory=time.monotonic)
    answers: dict[int, _Answer] = field(default_factory=dict)


class PiiRoundtripGuardrail(CustomGuardrail):
    # rewrite streamed answers as they arrive; the restored text is held back where a placeholder
    # may still be incomplete
    streaming_transform_mode = "incremental_diff"
    streaming_sampling_rate = 1

    def __setattr__(self, name: str, value: Any) -> None:
        # Every message is masked, whatever the global or per-guardrail LiteLLM settings say. LiteLLM
        # sets these attributes after the constructor (None means "use the global setting"), so they are
        # kept False here, and an attempt to switch one on stops the proxy.
        if name in _SCOPE_SETTINGS:
            if value:
                raise GuardrailConfigError(f"pii-roundtrip: {name} would leave messages unmasked; remove it")
            value = False
        elif name in _UNMASKED_SETTINGS and value:
            # LiteLLM would scan a copy of the request and send the original to the model
            raise GuardrailConfigError(f"pii-roundtrip: {name} would send requests unmasked; remove it")
        elif name in _UNSUPPORTED_SETTINGS and value:
            # LiteLLM would reject it with a ValueError and start the proxy without this guardrail
            raise GuardrailConfigError(f"pii-roundtrip: {name} is not supported; remove it")
        super().__setattr__(name, value)

    def __init__(
        self,
        language: str = "en-GB",
        restore: bool = True,
        session_ttl_minutes: int = 1440,
        download_models: bool = True,
        **kwargs: Any,
    ) -> None:
        from pii_roundtrip.langs import canonical

        try:
            self.lang = canonical(language)
        except Exception as e:
            raise GuardrailConfigError(f"pii-roundtrip: language must be en-GB, en-US or ru, not {language!r}") from e
        for name, value in (("restore", restore), ("download_models", download_models)):
            if not isinstance(value, bool):
                raise GuardrailConfigError(f"pii-roundtrip: {name} must be true or false, not {value!r}")
        if isinstance(session_ttl_minutes, bool) or not isinstance(session_ttl_minutes, int) or session_ttl_minutes < 1:
            raise GuardrailConfigError(
                f"pii-roundtrip: session_ttl_minutes must be a whole number of minutes, not {session_ttl_minutes!r}"
            )
        for name in (*_SCOPE_SETTINGS, *_UNMASKED_SETTINGS):
            if kwargs.get(name):
                raise GuardrailConfigError(f"pii-roundtrip: {name} would leave messages unmasked; remove it")
        hooks = kwargs.get("event_hook")
        hooks = [hooks] if isinstance(hooks, str) or not isinstance(hooks, list) else hooks
        hook_names = {str(getattr(hook, "value", hook)) for hook in hooks}
        if "pre_call" not in hook_names or hook_names & {"during_call", "logging_only"}:
            # without pre_call, or with during_call next to it, the request reaches the model unmasked
            raise GuardrailConfigError("pii-roundtrip: mode must be [pre_call, post_call] (a list of hooks, no tags)")
        self.restore = restore
        self.session_ttl = session_ttl_minutes * 60
        self.download_models = download_models
        self._conversations: dict[str, _Conversation] = {}
        self._calls: dict[str, _Call] = {}
        self._swept = 0.0
        self._lock = threading.Lock()
        self._engine: Any = None
        super().__init__(**kwargs)
        for name in _SCOPE_SETTINGS:
            setattr(self, name, getattr(self, name, None))  # kept False by __setattr__

    def apply_stream_scope(self, stream_scope: object) -> None:
        super().apply_stream_scope(stream_scope)
        scopes = {self.stream_scope_default, *(scope for _, scope in self.stream_scope_by_hook)}
        if scopes != {"both"}:
            # streaming or non_streaming would let the other kind of request through unmasked
            raise GuardrailConfigError("pii-roundtrip: stream_scope must be both; remove it")

    # ---------- engine, conversations, calls ----------

    def _get_engine(self) -> Any:
        from pii_roundtrip import Engine, Models

        with self._lock:
            if self._engine is None:
                use_pii_guard = importlib.util.find_spec("pii_guard") is not None
                models = Models(use_pii_guard=use_pii_guard, offline=not self.download_models)
                self._engine = Engine(models, strict_inflection=False)
            return self._engine

    @staticmethod
    def _call_id(request_data: Mapping[str, Any]) -> str | None:
        call_id = request_data.get("litellm_call_id")
        return str(call_id) if call_id else None

    @staticmethod
    def _owner(request_data: Mapping[str, Any]) -> tuple[str, Any]:
        """(the caller's scope, the conversation id the request names). The scope is the API key, its
        user and team, and the end user named in the request. Conversation ids and call ids come from
        the client (a call id from the x-litellm-call-id header), so both are kept within the scope:
        two callers who send the same id do not share placeholders."""
        conversation_id = request_data.get("litellm_session_id")
        owner = {"end_user": request_data.get("user")}
        for name in ("metadata", "litellm_metadata"):
            metadata = request_data.get(name)
            if not isinstance(metadata, dict):
                continue
            conversation_id = conversation_id or metadata.get("session_id")
            for field_name in (
                "user_api_key_hash",
                "user_api_key_user_id",
                "user_api_key_team_id",
                "user_api_key_end_user_id",
            ):
                owner.setdefault(field_name, metadata.get(field_name))
                owner[field_name] = owner[field_name] or metadata.get(field_name)
        return json.dumps({k: str(v) for k, v in owner.items() if v}, sort_keys=True), conversation_id

    @classmethod
    def _conversation_key(cls, request_data: Mapping[str, Any], call_id: str | None) -> tuple[str, bool]:
        """(key, whether the key names a conversation)."""
        scope, conversation_id = cls._owner(request_data)
        if conversation_id:
            return f"conversation:{scope}:{conversation_id}", True
        return f"call:{scope}:{call_id}", False

    @classmethod
    def _call_key(cls, request_data: Mapping[str, Any], call_id: str) -> str:
        return f"{cls._owner(request_data)[0]}:{call_id}"

    def _expire(self) -> None:
        now = time.monotonic()
        with self._lock:
            if now - self._swept < _EXPIRE_EVERY:
                return
            self._swept = now
            for key in [k for k, c in self._conversations.items() if c.used < now - c.ttl]:
                del self._conversations[key]
            for key in [k for k, c in self._calls.items() if c.used < now - _CALL_TTL]:
                del self._calls[key]
            if len(self._conversations) > _CONVERSATION_LIMIT:
                # idle sessions go first, and of those the sessions of single requests; a request
                # still waiting for its answer keeps its session
                recent = now - _IN_FLIGHT
                by_use = sorted(
                    self._conversations,
                    key=lambda k: (
                        self._conversations[k].used > recent,
                        k.startswith("conversation:"),
                        self._conversations[k].used,
                    ),
                )
                for key in by_use[: len(by_use) - _CONVERSATION_LIMIT]:
                    del self._conversations[key]
            if len(self._calls) > _CALL_LIMIT:
                by_use = sorted(self._calls, key=lambda k: self._calls[k].used)
                for key in by_use[: len(by_use) - _CALL_LIMIT]:
                    del self._calls[key]

    def _open(self, request_data: Mapping[str, Any]) -> _Conversation:
        """The conversation of a request; created on the request side."""
        from pii_roundtrip import Session

        self._expire()
        call_id = self._call_id(request_data)
        key, named = self._conversation_key(request_data, call_id)
        if not named and call_id is None:
            log.warning("pii-roundtrip: a request without litellm_call_id; it is masked with a session of its own")
        with self._lock:
            # a request without a conversation id never continues an earlier one, even when the client
            # sends the call id of an earlier request
            conversation = self._conversations.get(key) if named else None
            if conversation is None or call_id is None:
                conversation = _Conversation(Session(self.lang), self.lang, self.session_ttl if named else _CALL_TTL)
                if call_id is not None:
                    self._conversations[key] = conversation
            conversation.used = time.monotonic()
            if call_id is not None:
                self._calls[self._call_key(request_data, call_id)] = _Call(key)
            return conversation

    def _find(self, request_data: Mapping[str, Any]) -> tuple[_Conversation, _Call] | None:
        """The conversation and call of an answer, made on the request side."""
        self._expire()
        call_id = self._call_id(request_data)
        with self._lock:
            call = self._calls.get(self._call_key(request_data, call_id)) if call_id else None
            conversation = self._conversations.get(call.conversation) if call else None
            if call is None or conversation is None:
                return None
            call.used = conversation.used = time.monotonic()
            return conversation, call

    # ---------- masking ----------

    @staticmethod
    def _unescape_json(text: str) -> str:
        """JSON from tools may escape non-ASCII letters (\\u0418); detection needs the letters."""
        if "\\u" not in text or text.lstrip()[:1] not in ("{", "["):
            return text
        try:
            return json.dumps(json.loads(text), ensure_ascii=False)
        except ValueError:
            return text

    @staticmethod
    def _mask_known(conversation: _Conversation, text: str) -> str:
        """Replace every value the session knows, wherever it occurs, with its placeholder.
        Very short values are left to detection, so that common words and numbers keep their meaning."""
        for label, value in sorted(conversation.session.mapping.items(), key=lambda kv: -len(kv[1])):
            if len(value) >= 5:
                text = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", label, text)
        return text

    def _detect(self, conversation: _Conversation, text: str) -> str:
        session = conversation.session
        prepared = self._unescape_json(text)
        out, _ = self._get_engine().anonymize(prepared, conversation.lang, session)
        out = self._mask_known(conversation, out)
        if out == prepared:
            out = text  # nothing found: keep the text byte for byte
        conversation.outputs[out] = len(session.mapping)
        return out

    def _mask(self, conversation: _Conversation, text: str) -> str:
        """Mask a text. A text masked before the session learned new values is masked again, so a
        value found in one message is masked in all of them."""
        if not text.strip():
            return text
        known = len(conversation.session.mapping)
        entry = conversation.cache.get(text)
        if entry is not None:
            if entry.pinned or entry.known == known:
                return entry.text
            entry.text = self._detect(conversation, entry.text)
            entry.known = len(conversation.session.mapping)
            return entry.text
        if conversation.outputs.get(text) == known:
            return text  # produced by this guardrail with everything the session knows now
        out = self._detect(conversation, text)
        if text not in conversation.outputs:
            conversation.cache[text] = _Masked(out, len(conversation.session.mapping), False)
        self._trim(conversation)
        return out

    @staticmethod
    def _trim(conversation: _Conversation) -> None:
        if len(conversation.cache) > _CACHE_LIMIT:
            unpinned = [k for k, v in conversation.cache.items() if not v.pinned]
            for key in unpinned[: len(conversation.cache) - _CACHE_LIMIT * 3 // 4]:
                del conversation.cache[key]
        if len(conversation.outputs) > 2 * _CACHE_LIMIT:
            for key in list(conversation.outputs)[:_CACHE_LIMIT]:
                del conversation.outputs[key]

    @staticmethod
    def _request_slots(
        inputs: dict[str, Any], request_data: Mapping[str, Any]
    ) -> list[tuple[str, Callable[[str], None]]]:
        """Every text of the request that reaches the model, with a setter for it: the texts and tool
        calls LiteLLM hands over, and every other string in the messages (participant names,
        refusals, reasoning, legacy function calls), in "system", "instructions" and "extra_body".
        Ids, types, signatures and media are left alone, and so are the name of a function (a "name"
        outside a message or in a tool message) and signed thinking, which the provider rejects
        when it is changed."""
        slots: list[tuple[str, Callable[[str], None]]] = []

        def put(obj: Any, key: Any) -> Callable[[str], None]:
            return lambda value: obj.__setitem__(key, value)

        def walk(obj: Any) -> None:
            if isinstance(obj, dict):
                participant = "role" in obj and obj["role"] not in ("tool", "function")
                text_source = obj.get("type") == "text"  # a plain-text document block keeps its text in "data"
                # the provider rejects a signed thinking block once its text is changed
                signed = obj.get("signature") and obj.get("type") in ("thinking", "redacted_thinking")
                items: Any = [
                    (k, v)
                    for k, v in obj.items()
                    if (k not in _STRUCTURAL_KEYS or (k == "data" and text_source))
                    and not (signed and k in ("thinking", "data"))
                ]
                items = [(k, v) for k, v in items if k != "name" or participant]
            elif isinstance(obj, list):
                items = list(enumerate(obj))
            else:
                return
            for key, value in items:
                if isinstance(value, str):
                    slots.append((value, put(obj, key)))
                else:
                    walk(value)

        walk(request_data.get("messages"))
        for name in _TEXT_FIELDS:
            if isinstance(request_data, dict) and isinstance(request_data.get(name), str):
                slots.append((request_data[name], put(request_data, name)))
            else:
                walk(request_data.get(name))
        texts = inputs.get("texts")
        if isinstance(texts, list):
            texts = inputs["texts"] = list(texts)

            def put_text(i: int) -> Callable[[str], None]:
                return lambda value: texts.__setitem__(i, value)

            slots += [(t, put_text(i)) for i, t in enumerate(texts) if isinstance(t, str)]

        for call in inputs.get("tool_calls") or []:
            fn = call.get("function") if isinstance(call, dict) else None
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                slots.append((fn["arguments"], put(fn, "arguments")))
        return slots

    def _mask_request(
        self, inputs: dict[str, Any], request_data: Mapping[str, Any], conversation: _Conversation
    ) -> None:
        slots = self._request_slots(inputs, request_data)
        with conversation.lock:
            # a value found in a later message is masked in the earlier ones too
            for _ in range(3):
                known = len(conversation.session.mapping)
                for original, put in slots:
                    put(self._mask(conversation, original))
                if len(conversation.session.mapping) == known:
                    break

    # ---------- restoring ----------

    def _deanonymize(self, conversation: _Conversation, text: str) -> str:
        if not self.restore or not text:
            return text
        return str(self._get_engine().deanonymize(text, conversation.session))

    def _pin(self, conversation: _Conversation, restored: str, masked: str) -> None:
        """The restored answer comes back in the next turn: send the model what it wrote."""
        if restored != masked:
            known = len(conversation.session.mapping)
            conversation.cache[restored] = _Masked(masked, known, True)
            conversation.outputs[masked] = known

    @staticmethod
    def _safe_cut(masked: str, start: int, lang: str) -> int:
        """The end of the part of a growing masked text that can be restored for good. It is never
        inside square brackets, closed or not, so that a placeholder is restored whole, and in Russian
        it ends a sentence, so that names are inflected in context."""
        limit = len(masked)
        bracket = masked.rfind("[")
        if bracket >= start and "]" not in masked[bracket:] and limit - bracket <= _BRACKET_LIMIT:
            limit = bracket
        inside = [(m.start(), m.end()) for m in _BRACKETS.finditer(masked, max(0, start - _BRACKET_LIMIT), limit)]

        def last_cut(pattern: re.Pattern[str]) -> int:
            cut = start
            for m in pattern.finditer(masked, start, limit):
                if not any(a < m.end() < b for a, b in inside):
                    cut = m.end()
            return cut

        cut = last_cut(_SENTENCE_END if lang == "ru" else _SPACE)
        if cut == start and limit - start > (400 if lang == "ru" else _LONG_TAIL):
            # a very long sentence, or text without spaces (code, a long URL): do not hold it all back
            cut = last_cut(_SPACE)
            if cut == start:
                cut = last_cut(_NON_WORD)
        return cut

    def _restore_answer(self, conversation: _Conversation, answer: _Answer, masked: str) -> tuple[str, int]:
        """(restored text, characters at its end to hold back) for the masked answer text so far."""
        if not masked.startswith(answer.masked[: answer.done]):
            answer.done, answer.restored = 0, ""  # not a continuation: start again
        answer.masked = masked
        cut = self._safe_cut(masked, answer.done, conversation.lang)
        if cut > answer.done:
            answer.restored += self._deanonymize(conversation, masked[answer.done : cut])
            answer.done = cut
        tail = self._deanonymize(conversation, masked[answer.done :])
        restored = answer.restored + tail
        # one pin per answer: the text so far replaces the pin of the previous piece
        if answer.pinned is not None and answer.pinned != (restored, masked):
            old_restored, old_masked = answer.pinned
            entry = conversation.cache.get(old_restored)
            if entry is not None and entry.pinned:
                del conversation.cache[old_restored]
            conversation.outputs.pop(old_masked, None)
        self._pin(conversation, restored, masked)
        answer.pinned = (restored, masked)
        return restored, len(tail)

    def _restore_response(
        self, inputs: dict[str, Any], conversation: _Conversation, call: _Call, streaming: bool
    ) -> None:
        with conversation.lock:
            texts = inputs.get("texts")
            if isinstance(texts, list):
                restored_texts: list[str] = []
                holdback: list[int] = []
                for i, text in enumerate(texts):
                    if not isinstance(text, str):
                        restored_texts.append(text)
                        holdback.append(0)
                        continue
                    if streaming:
                        restored, held = self._restore_answer(conversation, call.answers.setdefault(i, _Answer()), text)
                    else:
                        restored, held = self._deanonymize(conversation, text), 0
                        self._pin(conversation, restored, text)
                    restored_texts.append(restored)
                    holdback.append(held)
                inputs["texts"] = restored_texts
                if streaming:
                    inputs["stream_holdback_chars"] = holdback
            for tool_call in inputs.get("tool_calls") or []:
                fn = tool_call.get("function") if isinstance(tool_call, dict) else None
                if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                    fn["arguments"] = self._deanonymize(conversation, fn["arguments"])

    # ---------- LiteLLM hook ----------

    async def apply_guardrail(
        self,
        inputs: Any,
        request_data: dict,
        input_type: str,
        logging_obj: Any = None,
    ) -> Any:
        if input_type == "request":
            conversation = self._open(request_data)
            # detection is CPU work: keep it off the event loop
            await asyncio.to_thread(self._mask_request, inputs, request_data, conversation)
            return inputs
        found = self._find(request_data)
        if found is None:
            log.warning("pii-roundtrip: no session for this answer; it is left with placeholders")
            return inputs
        conversation, call = found
        streaming = bool(request_data.get("stream"))
        await asyncio.to_thread(self._restore_response, inputs, conversation, call, streaming)
        return inputs
