"""
title: pii-roundtrip
author: Vladimir Beskorovainyi
author_url: https://github.com/beskvladimir-create/pii-roundtrip
git_url: https://github.com/beskvladimir-create/pii-roundtrip
description: Replaces names, ID numbers, addresses and other personal data with placeholders before the model sees the chat, and puts the real values back into the answer. Runs on your server. Russian and English.
version: 1.0.1
license: Apache-2.0
required_open_webui_version: 0.12.0
requirements: pii-roundtrip[gliner]>=1.4.0
"""

# Source and documentation: https://github.com/beskvladimir-create/pii-roundtrip
#
# What the filter does
#   inlet    masks every message of the chat once per turn, so that the queries Open WebUI
#            generates for web search and retrieval are built from the masked text;
#   request  masks every message again right before each call to the model, including the text
#            of attached documents, retrieved chunks and tool results, which are added after inlet;
#   outlet   puts the real values back into the finished answer.
# One session per chat keeps [PERSON_1] the same person in every turn. Sessions live in the
# memory of the Open WebUI process and expire after session_ttl_minutes without use.
# A restored answer is sent back to the model in the form the model wrote it, with placeholders,
# and every value the session knows is masked again wherever it occurs.
#
# Not covered, because Open WebUI runs no filter on these calls: chat titles, tags, follow-up
# suggestions, autocomplete and context compaction are generated from the chat with the real
# values by the system model. Point the system model at a local model or switch these features
# off in Settings > System Model (admin section).

import asyncio
import importlib.util
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

_META_KEY = "pii_roundtrip_session_key"
_CACHE_LIMIT = 4000
_REPLY_LIMIT = 500
_REQUEST_TTL = 600  # seconds; sessions of API calls without a chat


@dataclass
class _Masked:
    text: str
    known: int  # how many values the session knew when the text was masked
    pinned: bool  # a restored answer: always sent back exactly as the model wrote it


@dataclass
class _Chat:
    session: Any
    lang: str
    used: float = field(default_factory=time.monotonic)
    cache: dict[str, _Masked] = field(default_factory=dict)  # original text -> masked text
    outputs: dict[str, int] = field(default_factory=dict)  # masked texts -> values known then
    reply_ids: dict[str, None] = field(default_factory=dict)  # replies generated in this session
    lock: threading.Lock = field(default_factory=threading.Lock)


class Filter:
    class Valves(BaseModel):
        priority: int = Field(default=0, description="Filters run in ascending order of priority.")
        language: Literal["en-GB", "en-US", "ru"] = Field(
            default="en-GB", description="Language of the chats. en-GB and en-US use one English engine."
        )
        restore: bool = Field(default=True, description="Put the real values back into the answer.")
        session_ttl_minutes: int = Field(
            default=1440, ge=1, description="Forget the placeholders of a chat after this many minutes without use."
        )
        download_models: bool = Field(
            default=True, description="Download the detection models from Hugging Face on first use."
        )

    class UserValves(BaseModel):
        language: Literal["default", "en-GB", "en-US", "ru"] = Field(
            default="default", description="Language of your chats; default uses the language set by the admin."
        )

    def __init__(self) -> None:
        self.valves = self.Valves()
        self._chats: dict[str, _Chat] = {}
        self._lock = threading.Lock()
        self._engine: Any = None
        self._engine_offline: bool | None = None

    # ---------- engine and sessions ----------

    def _get_engine(self) -> Any:
        from pii_roundtrip import Engine, Models

        offline = not self.valves.download_models
        with self._lock:
            if self._engine is None or self._engine_offline != offline:
                use_pii_guard = importlib.util.find_spec("pii_guard") is not None
                self._engine = Engine(Models(use_pii_guard=use_pii_guard, offline=offline), strict_inflection=False)
                self._engine_offline = offline
            return self._engine

    def _lang(self, user: dict | None) -> str:
        from pii_roundtrip.langs import canonical

        lang = self.valves.language
        valves = (user or {}).get("valves")
        chosen = getattr(valves, "language", None) or (valves.get("language") if isinstance(valves, dict) else None)
        if chosen and chosen != "default":
            lang = chosen
        return canonical(lang)

    @staticmethod
    def _chat_key(body: dict, metadata: dict | None, chat_id: str | None, user: dict | None) -> str:
        metadata = metadata if isinstance(metadata, dict) else {}
        cid = chat_id or metadata.get("chat_id") or (body or {}).get("chat_id")
        if cid:
            return f"chat:{(user or {}).get('id', '')}:{cid}"
        # A plain API call has no chat id: the session lives for this request only. __metadata__ is
        # the same dict in every hook of one request.
        key = metadata.get(_META_KEY)
        if not key:
            key = f"request:{uuid.uuid4().hex}"
            metadata[_META_KEY] = key
        return key

    def _expire(self) -> None:
        now = time.monotonic()
        ttl = self.valves.session_ttl_minutes * 60
        with self._lock:
            for key in [
                k
                for k, c in self._chats.items()
                if c.used < now - (min(ttl, _REQUEST_TTL) if k.startswith("request:") else ttl)
            ]:
                del self._chats[key]

    def _get_chat(self, key: str, lang: str, create: bool) -> _Chat | None:
        from pii_roundtrip import Session

        self._expire()
        with self._lock:
            chat = self._chats.get(key)
            if chat is not None and chat.lang != lang:
                chat = None  # the language was changed: start a new session
            if chat is None and create:
                chat = _Chat(Session(lang), lang)
            if chat is not None:
                chat.used = time.monotonic()
                self._chats[key] = chat
            return chat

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
    def _mask_known(chat: _Chat, text: str) -> str:
        """Replace every value the session knows, wherever it occurs, with its placeholder.
        Very short values are left to detection, so that common words and numbers keep their meaning."""
        for label, value in sorted(chat.session.mapping.items(), key=lambda kv: -len(kv[1])):
            if len(value) >= 5:
                text = re.sub(r"(?<!\w)" + re.escape(value) + r"(?!\w)", label, text)
        return text

    def _detect(self, chat: _Chat, text: str) -> str:
        prepared = self._unescape_json(text)
        out, _ = self._get_engine().anonymize(prepared, chat.lang, chat.session)
        out = self._mask_known(chat, out)
        # the chat's own placeholders seen in a masked text are not words of the source text
        chat.session.reserved -= {label.strip("[]") for label in chat.session.mapping}
        if out == prepared:
            out = text  # nothing found: keep the text byte for byte
        chat.outputs[out] = len(chat.session.mapping)
        return out

    def _mask(self, chat: _Chat, text: str) -> str:
        """Mask a text. A text masked before the session learned new values is masked again, so a
        value found in one message is masked in all of them."""
        if not text.strip():
            return text
        known = len(chat.session.mapping)
        entry = chat.cache.get(text)
        if entry is not None:
            if entry.pinned or entry.known == known:
                return entry.text
            entry.text, entry.known = self._detect(chat, entry.text), len(chat.session.mapping)
            return entry.text
        if chat.outputs.get(text) == known:
            return text  # produced by this filter with everything the session knows now
        out = self._detect(chat, text)
        if text not in chat.outputs:
            chat.cache[text] = _Masked(out, len(chat.session.mapping), False)
        self._trim(chat)
        return out

    @staticmethod
    def _trim(chat: _Chat) -> None:
        if len(chat.cache) > _CACHE_LIMIT:
            unpinned = [k for k, v in chat.cache.items() if not v.pinned]
            for key in unpinned[: len(chat.cache) - _CACHE_LIMIT * 3 // 4]:
                del chat.cache[key]
        if len(chat.outputs) > 2 * _CACHE_LIMIT:
            for key in list(chat.outputs)[:_CACHE_LIMIT]:
                del chat.outputs[key]

    def _pin(self, chat: _Chat, restored: str, masked: str) -> None:
        """The restored reply comes back next turn: send the model what it wrote."""
        if restored != masked:
            chat.cache[restored] = _Masked(masked, len(chat.session.mapping), True)
            chat.outputs[masked] = len(chat.session.mapping)

    @staticmethod
    def _slots(body: dict) -> list[tuple[str, Callable[[str], None]]]:
        """Every text of the request that reaches the model, with a setter for it."""
        slots: list[tuple[str, Callable[[str], None]]] = []

        def setter(obj: dict, key: str) -> Callable[[str], None]:
            return lambda value: obj.__setitem__(key, value)

        for message in body.get("messages") or []:
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if isinstance(content, str):
                slots.append((content, setter(message, "content")))
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        slots.append((part["text"], setter(part, "text")))
            for call in message.get("tool_calls") or []:
                fn = call.get("function") if isinstance(call, dict) else None
                if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                    slots.append((fn["arguments"], setter(fn, "arguments")))
        return slots

    def _mask_messages(self, body: dict, chat: _Chat) -> None:
        slots = self._slots(body)
        with chat.lock:
            # a value found in a later message is masked in the earlier ones too
            for _ in range(3):
                known = len(chat.session.mapping)
                for original, put in slots:
                    put(self._mask(chat, original))
                if len(chat.session.mapping) == known:
                    break

    async def _mask_body(self, body: dict, metadata: dict | None, chat_id: str | None, user: dict | None) -> dict:
        key = self._chat_key(body, metadata, chat_id, user)
        chat = self._get_chat(key, self._lang(user), create=True)
        assert chat is not None
        reply_id = (metadata or {}).get("message_id")
        if reply_id:
            chat.reply_ids[reply_id] = None
            while len(chat.reply_ids) > _REPLY_LIMIT:
                del chat.reply_ids[next(iter(chat.reply_ids))]
        # detection is CPU work: keep it off the event loop
        await asyncio.to_thread(self._mask_messages, body, chat)
        return body

    # ---------- hooks ----------

    async def inlet(
        self,
        body: dict,
        __metadata__: dict | None = None,
        __chat_id__: str | None = None,
        __user__: dict | None = None,
    ) -> dict:
        return await self._mask_body(body, __metadata__, __chat_id__, __user__)

    async def request(
        self,
        body: dict,
        __metadata__: dict | None = None,
        __chat_id__: str | None = None,
        __user__: dict | None = None,
    ) -> dict:
        return await self._mask_body(body, __metadata__, __chat_id__, __user__)

    async def outlet(self, body: dict, __metadata__: dict | None = None, __user__: dict | None = None) -> dict:
        key = self._chat_key(body, __metadata__, None, __user__)
        chat = self._get_chat(key, self._lang(__user__), create=False)
        if chat is None:
            log.warning("pii-roundtrip: no session for this chat; the answer is left with placeholders")
            return body
        reply_id = body.get("id")
        for message in body.get("messages") or []:
            if not isinstance(message, dict) or message.get("role") != "assistant":
                continue
            # the finished reply, and earlier replies of this session that were stopped before outlet
            if message.get("id") != reply_id and message.get("id") not in chat.reply_ids:
                continue
            await asyncio.to_thread(self._restore_message, message, chat)
        if key.startswith("request:"):
            # an API call without a chat: Open WebUI returns the original reply to the client
            with self._lock:
                self._chats.pop(key, None)
        return body

    def _restore_message(self, message: dict, chat: _Chat) -> None:
        engine = self._get_engine()

        def restore(text: str) -> str:
            restored = engine.deanonymize(text, chat.session) if self.valves.restore else text
            self._pin(chat, restored, text)
            return restored

        with chat.lock:
            if isinstance(message.get("content"), str):
                message["content"] = restore(message["content"])
            # the chat renders from output, so it is restored too; the next turn rebuilds the
            # reply from it, joining the text parts of an item and the items with newlines
            items_masked, items_restored = [], []
            for item in message.get("output") or []:
                if not isinstance(item, dict) or item.get("type") != "message":
                    continue
                parts_masked, parts_restored = [], []
                for part in item.get("content") or []:
                    if (
                        isinstance(part, dict)
                        and part.get("type") == "output_text"
                        and isinstance(part.get("text"), str)
                    ):
                        parts_masked.append(part["text"])
                        part["text"] = restore(part["text"])
                        parts_restored.append(part["text"])
                items_masked.append("".join(parts_masked))
                items_restored.append("".join(parts_restored))
                self._pin(chat, items_restored[-1], items_masked[-1])
            if items_masked:
                self._pin(chat, "\n".join(items_restored), "\n".join(items_masked))
