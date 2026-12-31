"""Asks a chat model over HTTP, counts every request and never waits without an end."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx

from ..security.redact import redact

log = logging.getLogger("lastfix.model")

Wire = Literal["openai", "anthropic"]
Json = dict[str, Any]
ANTHROPIC_VERSION = "2026-10-21"
MAX_ANSWER_BYTES = 2_000_000
MAX_TRIES = 5
LONGEST_PAUSE_S = 90.0
DAY_S = 86_400.0
_DAILY = re.compile(r"per[-_ ]?day|daily", re.IGNORECASE)
_DELAY = re.compile(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"')


class ChatError(Exception):
    """The model could not be used. The message is safe to show and says what to do."""


class LimitReached(ChatError):
    """A limit of ours or of the provider. Asking again now would not help."""


class PaidByMistake(ChatError):
    pass


@dataclass(frozen=True, slots=True)
class Price:
    """US dollars for a million tokens, as the operator read them on the provider's page."""

    read: float
    written: float

    @classmethod
    def parse(cls, text: str) -> Price:
        read, _, written = text.partition("/")
        price = cls(float(read), float(written))
        if not all(math.isfinite(p) and p > 0 for p in (price.read, price.written)):
            raise ValueError("a price has to be above zero")
        return price

    def of(self, read: float, written: float) -> float:
        # A quarter more, because writing a prompt cache costs that much extra.
        return (1.25 * read * self.read + written * self.written) / 1_000_000


@dataclass(frozen=True, slots=True)
class ChatOptions:
    model: str
    wire: Wire = "openai"
    path: str = "v1/chat/completions"
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    price: Price | None = None
    # Only OpenRouter has a switch that refuses every provider that charges.
    refuse_paid: bool = False
    metered: bool = True
    max_tokens: int = 16_000
    timeout_s: float = 180.0


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    parameters: Mapping[str, str]

    @property
    def schema(self) -> Json:
        return {
            "type": "object",
            "properties": {
                name: {"type": "string", "description": about}
                for name, about in self.parameters.items()
            },
            "required": list(self.parameters),
            "additionalProperties": False,
        }


@dataclass(frozen=True, slots=True)
class ToolCall:
    call_id: str
    name: str
    arguments: Mapping[str, str]
    problem: str | None = None


@dataclass(frozen=True, slots=True)
class ToolResult:
    call: ToolCall
    text: str
    failed: bool = False


@dataclass(frozen=True, slots=True)
class Reply:
    """`raw` goes back to the provider unchanged, because it may hold signatures."""

    text: str
    calls: tuple[ToolCall, ...]
    raw: Json
    cut_off: bool = False
    model: str | None = None
    read: int | None = None
    written: int | None = None
    cost_usd: float | None = None


class RequestLog:
    """Every request of this installation, kept on disk so that a restart does not forget them.

    The day is any 24 hours, which is right whatever time zone the provider counts in.
    """

    def __init__(
        self,
        path: Path | None = None,
        *,
        per_minute: int | None = None,
        per_day: int | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.per_minute = per_minute
        self.per_day = per_day
        self._path = path
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._sent: list[float] = []
        if path is not None and path.exists():
            try:
                self._sent = [float(t) for t in json.loads(path.read_text())]
            except (ValueError, TypeError) as exc:
                raise ChatError(f"{path} is damaged. Delete it to start counting again.") from exc

    @property
    def used_today(self) -> int:
        self._forget()
        return len(self._sent)

    @property
    def left_today(self) -> int | None:
        return None if self.per_day is None else max(0, self.per_day - self.used_today)

    async def admit(self, deadline: float) -> None:
        """Waits for the minute limit, refuses at the day limit, then writes the request down."""
        async with self._lock:
            if self.left_today == 0:
                raise LimitReached(
                    f"All {self.per_day} model requests of the last 24 hours are used. "
                    "Wait, or raise LASTFIX_MODEL_RPD if the provider allows more."
                )
            if self.per_minute:
                recent = [t for t in self._sent if t > self._clock() - 61]
                if len(recent) >= self.per_minute:
                    wait = recent[-self.per_minute] + 61 - self._clock()
                    if time.monotonic() + wait > deadline:
                        raise LimitReached("The time ran out while waiting for the minute limit.")
                    await self._sleep(max(0.0, wait))
            self._sent.append(self._clock())
            self._save()

    def _forget(self) -> None:
        self._sent = [t for t in self._sent if t > self._clock() - DAY_S]

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        staged = self._path.with_suffix(".tmp")
        staged.write_text(json.dumps(self._sent))
        staged.replace(self._path)


class Purse:
    """What one piece of work may use. A repeated request counts like any other."""

    def __init__(self, requests: int, max_usd: float | None = None) -> None:
        self.allowed = requests
        self.max_usd = max_usd
        self.used = 0
        self.spent_usd = 0.0

    @property
    def left(self) -> int:
        return self.allowed - self.used

    def take(self, worst_usd: float) -> None:
        if self.left <= 0:
            raise LimitReached(f"All {self.allowed} requests for this task are used.")
        if self.max_usd is not None and self.spent_usd + worst_usd > self.max_usd + 1e-9:
            raise LimitReached(
                f"The next request could cost ${worst_usd:.3f}, and ${self.spent_usd:.3f} of the "
                f"${self.max_usd:.3f} for this task is used."
            )
        self.used += 1


class Conversation:
    """Only ever grows. Editing earlier turns would break a provider's cache and signatures."""

    def __init__(self, options: ChatOptions, system: str, tools: Sequence[Tool] = ()) -> None:
        self._options = options
        self._system = system
        self._tools = tools
        self._messages: list[Json] = []

    def say(self, text: str) -> None:
        self._messages.append({"role": "user", "content": text})

    def heard(self, reply: Reply) -> None:
        self._messages.append(reply.raw)

    def answer(self, results: Sequence[ToolResult]) -> None:
        if self._options.wire == "anthropic":
            blocks = [
                {
                    "type": "tool_result",
                    "tool_use_id": r.call.call_id,
                    "content": r.text,
                    "is_error": r.failed,
                }
                for r in results
            ]
            self._messages.append({"role": "user", "content": blocks})
            return
        self._messages += [
            {"role": "tool", "tool_call_id": r.call.call_id, "content": r.text} for r in results
        ]

    def body(self) -> Json:
        chosen = self._options
        body: Json = {"model": chosen.model, "max_tokens": chosen.max_tokens}
        if chosen.wire == "anthropic":
            body |= {
                "system": self._system,
                "messages": self._messages,
                "cache_control": {"type": "ephemeral"},
            }
            if self._tools:
                body["tools"] = [
                    {"name": t.name, "description": t.description, "input_schema": t.schema}
                    for t in self._tools
                ]
            return body
        body["messages"] = [{"role": "system", "content": self._system}, *self._messages]
        if self._tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.schema,
                    },
                }
                for t in self._tools
            ]
            body["tool_choice"] = "auto"
        if chosen.refuse_paid:
            body["provider"] = {"max_price": {"prompt": 0, "completion": 0}}
            if self._tools:
                body["provider"]["require_parameters"] = True
        return body


Locate = Callable[[], Awaitable[str]]
# Told the HTTP status and the bytes of each answer, for a receipt.
Receipt = Callable[[int, bytes], None]


class ChatModel:
    """One model behind one address. `locate` is asked before the first request, not at start."""

    def __init__(
        self,
        options: ChatOptions,
        requests: RequestLog,
        locate: Locate,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        trust_env: bool = False,
        receipt: Receipt | None = None,
    ) -> None:
        self.options = options
        self._receipt = receipt
        self.requests = requests
        self._locate = locate
        self._transport = transport
        self._sleep = sleep
        self._trust_env = trust_env
        self._charged = False

    def worst_usd(self, characters: int) -> float:
        """An upper bound, because text here averages more than two characters for a token."""
        price = self.options.price
        return price.of(characters / 2, self.options.max_tokens) if price else 0.0

    async def ask(self, talk: Conversation, purse: Purse, deadline: float) -> Reply:
        """`deadline` is a time.monotonic value. Nothing is sent or awaited beyond it."""
        body = json.dumps(talk.body()).encode()
        worst = self.worst_usd(len(body))
        for attempt in range(MAX_TRIES):
            if self._charged:
                raise PaidByMistake("The model charged earlier, so nothing more is asked.")
            left = deadline - time.monotonic()
            if left <= 1:
                raise LimitReached("The time for this task is over.")
            purse.take(worst)
            await self.requests.admit(deadline)
            status, headers, raw = await self._post(body, min(left, self.options.timeout_s))
            if self._receipt is not None and status:
                self._receipt(status, raw)
            failure = _failure(status, raw)
            if failure is None:
                return self._accept(raw, purse, worst)
            if not failure.again:
                raise ChatError(failure.text)
            pause = _asked_pause(headers, raw)
            if pause is None:
                pause = min(2.0 * 2**attempt, 30.0)
            if failure.daily:
                raise LimitReached(f"{failure.text} It is not a limit that passes in minutes.")
            if pause > LONGEST_PAUSE_S or time.monotonic() + pause >= deadline:
                raise LimitReached(f"{failure.text} It asks to wait {pause:.0f} s, too long here.")
            if attempt + 1 == MAX_TRIES or purse.left <= 0:
                raise LimitReached(f"{failure.text} It was asked {attempt + 1} times.")
            log.info("%s Waiting %.0f s, %d requests left", failure.text, pause, purse.left)
            await self._sleep(pause)
        raise AssertionError("unreachable")

    async def _post(self, body: bytes, timeout_s: float) -> tuple[int, httpx.Headers, bytes]:
        """Status 0 stands for an answer that never came."""
        url = f"{(await self._locate()).rstrip('/')}/{self.options.path}"
        headers = {"content-type": "application/json", **self.options.headers}
        if self.options.wire == "anthropic":
            headers["anthropic-version"] = ANTHROPIC_VERSION
        try:
            async with (
                asyncio.timeout(timeout_s),
                httpx.AsyncClient(
                    transport=self._transport,
                    timeout=timeout_s,
                    follow_redirects=False,
                    trust_env=self._trust_env,
                ) as client,
                client.stream("POST", url, content=body, headers=headers) as response,
            ):
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw += chunk
                    if len(raw) > MAX_ANSWER_BYTES:
                        raise ChatError("The model's answer is larger than 2 MB.")
                return response.status_code, response.headers, bytes(raw)
        except (TimeoutError, httpx.HTTPError) as exc:
            return 0, httpx.Headers(), type(exc).__name__.encode()

    def _accept(self, raw: bytes, purse: Purse, worst: float) -> Reply:
        try:
            answer = json.loads(raw)
            wire = self.options.wire
            reply = _read_anthropic(answer) if wire == "anthropic" else _read_openai(answer)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
            purse.spent_usd += worst
            raise ChatError("The model answered in an unknown format.") from exc
        price = self.options.price
        if reply.cost_usd is not None:
            purse.spent_usd += reply.cost_usd
        elif price and reply.read is not None and reply.written is not None:
            purse.spent_usd += price.of(reply.read, reply.written)
        else:
            purse.spent_usd += worst
        if reply.cost_usd and not self.options.metered:
            self._charged = True
            raise PaidByMistake(
                f"{self.options.model} is on the free list but this request cost "
                f"${reply.cost_usd:.4f}. Everything stops here. Check the provider's page."
            )
        return reply


@dataclass(frozen=True, slots=True)
class _Failure:
    text: str
    again: bool = False
    daily: bool = False


_REASONS = {
    400: "The model endpoint refused the request.",
    401: "The model endpoint did not accept the sign-in. Connect it again in the Fly.io dashboard.",
    402: "The model account has no credit left, or the key's own limit is reached.",
    403: "The connector does not admit this Sprite, or it does not allow this route. "
    "Look at its access configuration.",
    404: "The model or the route does not exist. Check LASTFIX_MODEL and LASTFIX_MODEL_PATH.",
    408: "The model took too long.",
    413: "The request is too long for the model.",
    429: "The model's rate limit was reached.",
}


def _failure(status: int, raw: bytes) -> _Failure | None:
    if status == 0:
        kind = raw.decode()
        return _Failure(f"The model endpoint gave no answer ({kind}).", again=True)
    error: Any = None
    try:
        answer = json.loads(raw)
        # Gemini wraps its errors in a list, and OpenRouter can send one with status 200.
        first = answer[0] if isinstance(answer, list) and answer else answer
        if isinstance(first, dict):
            error = first.get("error")
            if error is None and isinstance(first.get("choices"), list) and first["choices"]:
                error = first["choices"][0].get("error")
    except (ValueError, AttributeError, RecursionError):
        pass
    if status == 200 and not error:
        return None
    detail = error.get("message") if isinstance(error, dict) else error
    code = error.get("code") if isinstance(error, dict) else None
    known = code if status == 200 and isinstance(code, int) else status
    if known == 200:
        known = 502
    said = " ".join(redact(str(detail), 300).split()) if detail else ""
    text = _REASONS.get(known, f"The model endpoint answered HTTP {known}.")
    if said:
        text += f" It said: {said}"
    whole = raw[:20_000].decode(errors="replace")
    long = bool(_DAILY.search(said)) or any(
        mark in whole for mark in ("PerDay", "enforced_spend_limit", "API usage limits")
    )
    again = known in {408, 429} or known >= 500
    return _Failure(text, again, known == 429 and long)


def _asked_pause(headers: httpx.Headers, raw: bytes) -> float | None:
    if after := headers.get("retry-after"):
        try:
            return max(1.0, float(after))
        except ValueError:
            return None
    if found := _DELAY.search(raw.decode(errors="replace")):
        return max(1.0, float(found.group(1)) + 1)
    if reset := headers.get("x-ratelimit-reset"):
        try:
            return max(1.0, float(reset) / 1000 - time.time())
        except ValueError:
            return None
    return None


def _count(usage: Any, *names: str) -> int | None:
    found = [usage.get(n) for n in names] if isinstance(usage, dict) else []
    known = [n for n in found if isinstance(n, int) and not isinstance(n, bool)]
    return sum(known) if known else None


def _arguments(value: Any) -> tuple[Mapping[str, str], str | None]:
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except (ValueError, RecursionError):
            return {}, "the arguments are not valid JSON"
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        return {}, "the arguments have to be an object that holds only strings"
    return value, None


def _read_openai(answer: Json) -> Reply:
    choice = answer["choices"][0]
    message = choice["message"]
    calls = []
    for item in message.get("tool_calls") or []:
        arguments, problem = _arguments(item["function"].get("arguments"))
        calls.append(ToolCall(str(item["id"]), str(item["function"]["name"]), arguments, problem))
    kept = ("role", "content", "tool_calls", "reasoning_details", "extra_content")
    raw = {"role": "assistant", "content": ""} | {
        k: message[k] for k in kept if message.get(k) is not None
    }
    usage = answer.get("usage")
    cost = usage.get("cost") if isinstance(usage, dict) else None
    text = message.get("content")
    return Reply(
        text=text if isinstance(text, str) else "",
        calls=tuple(calls),
        raw=raw,
        cut_off=choice.get("finish_reason") == "length",
        model=answer["model"] if isinstance(answer.get("model"), str) else None,
        read=_count(usage, "prompt_tokens"),
        written=_count(usage, "completion_tokens"),
        cost_usd=float(cost)
        if isinstance(cost, int | float) and not isinstance(cost, bool)
        else None,
    )


def _read_anthropic(answer: Json) -> Reply:
    reason = answer.get("stop_reason")
    if reason not in {"end_turn", "tool_use", "max_tokens"}:
        raise ChatError(f"The model stopped early ({redact(str(reason), 60)}).")
    blocks = answer["content"]
    if reason == "max_tokens":
        # Only finished text goes back. Claude refuses a call that gets no result.
        blocks = [b for b in blocks if b.get("type") == "text" and b["text"].strip()]
        blocks = blocks or [{"type": "text", "text": "(cut off)"}]
    calls = []
    for block in blocks if reason == "tool_use" else []:
        if block.get("type") == "tool_use":
            arguments, problem = _arguments(block.get("input"))
            calls.append(ToolCall(str(block["id"]), str(block["name"]), arguments, problem))
    usage = answer.get("usage")
    return Reply(
        text="".join(b["text"] for b in blocks if b.get("type") == "text"),
        calls=tuple(calls),
        raw={"role": "assistant", "content": blocks},
        cut_off=reason == "max_tokens",
        model=answer["model"] if isinstance(answer.get("model"), str) else None,
        read=_count(
            usage, "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"
        ),
        written=_count(usage, "output_tokens"),
    )
