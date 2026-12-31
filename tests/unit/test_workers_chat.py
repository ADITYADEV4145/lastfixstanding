from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from lastfix.workers.chat import (
    ChatError,
    ChatModel,
    ChatOptions,
    Conversation,
    LimitReached,
    PaidByMistake,
    Price,
    Purse,
    RequestLog,
    Tool,
    ToolResult,
)

READ = Tool("read_file", "Read one file.", {"path": "Where it is"})


def openai_text(text: str = "ok", **usage: Any) -> dict[str, Any]:
    return {
        "model": "served/model",
        "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 10, **usage},
    }


def openai_calls(*calls: tuple[str, dict[str, Any] | str]) -> dict[str, Any]:
    items = [
        {
            "id": f"call_{n}",
            "type": "function",
            "function": {
                "name": name,
                "arguments": given if isinstance(given, str) else json.dumps(given),
            },
        }
        for n, (name, given) in enumerate(calls)
    ]
    answer = openai_text("")
    answer["choices"][0]["message"] |= {"content": None, "tool_calls": items}
    return answer


class Endpoint:
    """A scripted double of a chat endpoint. It repeats its last answer."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.bodies: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.waits: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.bodies.append(json.loads(request.content))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json=answer)

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)

    def model(self, log: RequestLog | None = None, **options: Any) -> ChatModel:
        async def locate() -> str:
            return "http://sprite.internal/v1/gateway/openrouter/c1"

        chosen = {"model": "some/model:free", "metered": False} | options
        return ChatModel(
            ChatOptions(**chosen),
            log or RequestLog(),
            locate,
            transport=httpx.MockTransport(self),
            sleep=self.sleep,
        )


def soon() -> float:
    return time.monotonic() + 60


async def ask(end: Endpoint, purse: Purse | None = None, **options: Any) -> Any:
    model = end.model(**options)
    talk = Conversation(model.options, "Be brief.", [READ])
    talk.say("Hello")
    return await model.ask(talk, purse or Purse(5), soon())


async def test_an_openai_answer_with_tools_goes_back_as_it_came() -> None:
    first = openai_calls(("read_file", {"path": "app/main.py"}))
    signed = {"google": {"thought_signature": "opaque"}}
    first["choices"][0]["message"]["tool_calls"][0]["extra_content"] = signed
    end = Endpoint(first, openai_text("done", cost=0))
    model = end.model(refuse_paid=True)
    talk = Conversation(model.options, "Be brief.", [READ])
    talk.say("Hello")
    reply = await model.ask(talk, Purse(5), soon())
    assert [(c.name, dict(c.arguments)) for c in reply.calls] == [
        ("read_file", {"path": "app/main.py"})
    ]
    talk.heard(reply)
    talk.answer([ToolResult(reply.calls[0], "text of the file")])
    last = await model.ask(talk, Purse(5), soon())
    assert (last.text, last.model, last.read, last.written) == ("done", "served/model", 100, 10)

    sent = end.bodies[1]
    assert sent["messages"][:2] == end.bodies[0]["messages"], "earlier turns stay as they were"
    assert sent["messages"][2]["tool_calls"][0]["extra_content"] == signed
    answer = {"role": "tool", "tool_call_id": "call_0", "content": "text of the file"}
    assert sent["messages"][3] == answer
    assert sent["provider"]["max_price"] == {"prompt": 0, "completion": 0}
    assert sent["tools"][0]["function"]["parameters"]["required"] == ["path"]
    assert str(end.requests[0].url).endswith("/openrouter/c1/v1/chat/completions")
    assert "authorization" not in end.requests[0].headers


async def test_a_claude_answer_with_tools() -> None:
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "opaque"},
        {"type": "tool_use", "id": "tu_1", "name": "read_file", "input": {"path": "a.py"}},
    ]
    usage = {"input_tokens": 7, "cache_read_input_tokens": 90, "output_tokens": 5}
    base = {"model": "claude-x", "usage": usage}
    end = Endpoint(
        {**base, "stop_reason": "tool_use", "content": blocks},
        {**base, "stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]},
    )
    model = end.model(wire="anthropic", path="v1/messages", price=Price(1, 5), metered=True)
    talk = Conversation(model.options, "Be brief.", [READ])
    talk.say("Hello")
    purse = Purse(5, max_usd=1)
    reply = await model.ask(talk, purse, soon())
    talk.heard(reply)
    talk.answer([ToolResult(reply.calls[0], "no", failed=True)])
    last = await model.ask(talk, purse, soon())
    assert (last.text, last.read, last.cost_usd) == ("done", 97, None)
    assert purse.spent_usd == pytest.approx(2 * (1.25 * 97 + 5 * 5) / 1e6)
    sent = end.bodies[1]
    assert sent["messages"][1]["content"] == blocks
    assert sent["messages"][2]["content"][0]["is_error"] is True
    assert not {"temperature", "tool_choice", "thinking"} & set(sent)
    assert end.requests[0].headers["anthropic-version"] == "2026-10-21"
    refused = Endpoint({**base, "stop_reason": "refusal", "content": []})
    with pytest.raises(ChatError, match="refusal"):
        await ask(refused, wire="anthropic")


@pytest.mark.parametrize("text", ["I will", ""])
async def test_a_claude_call_that_was_cut_off_is_not_sent_back(text: str) -> None:
    said = [{"type": "text", "text": text}] if text else []
    call = {"type": "tool_use", "id": "tu_1", "name": "read_file", "input": {}}
    cut = {"model": "claude-x", "stop_reason": "max_tokens", "content": [*said, call]}
    done = {**cut, "stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}
    end = Endpoint(cut, done)
    model = end.model(wire="anthropic", path="v1/messages")
    talk = Conversation(model.options, "Be brief.", [READ])
    talk.say("Hello")
    reply = await model.ask(talk, Purse(5), soon())
    assert reply.cut_off and not reply.calls
    talk.heard(reply)
    talk.say("Go on.")
    await model.ask(talk, Purse(5), soon())
    assert end.bodies[1]["messages"][1]["content"] == [
        {"type": "text", "text": text or "(cut off)"}
    ]


@pytest.mark.parametrize(
    ("busy", "wait"),
    [
        (httpx.Response(429, headers={"retry-after": "7"}, json={}), 7),
        (httpx.Response(429, json=[{"error": {"details": [{"retryDelay": "11.5s"}]}}]), 12.5),
        (httpx.Response(503, text="<html>"), 2),
        (httpx.Response(200, json={"error": {"code": 502, "message": "upstream"}}), 2),
        (httpx.ConnectTimeout("slow"), 2),
    ],
)
async def test_a_busy_provider_is_asked_again_and_each_try_counts(busy: Any, wait: float) -> None:
    end, purse = Endpoint(busy, openai_text()), Purse(5)
    assert (await ask(end, purse)).text == "ok"
    assert end.waits == [wait]
    assert purse.used == 2


async def test_each_answer_leaves_a_receipt_and_silence_leaves_none() -> None:
    end = Endpoint(httpx.ConnectError("gone"), httpx.Response(429, json={}), openai_text())
    model, seen = end.model(), []
    model._receipt = lambda status, body: seen.append((status, len(body) > 0))
    talk = Conversation(model.options, "", [])
    await model.ask(talk, Purse(5), soon())
    assert seen == [(429, True), (200, True)]


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (httpx.Response(429, json={"error": {"message": "free-models-per-day"}}), "in minutes"),
        (
            httpx.Response(429, json=[{"error": {"details": [{"quotaId": "RequestsPerDay"}]}}]),
            "in minutes",
        ),
        (httpx.Response(429, headers={"retry-after": "4000"}, json={}), "4000 s"),
        (httpx.Response(402, json={"error": {"message": "no credits"}}), "no credit left"),
        (httpx.Response(403, json={"error": "endpoint not allowed"}), "access configuration"),
        (httpx.Response(404, json={}), "LASTFIX_MODEL"),
        (httpx.Response(200, text="<html>"), "unknown format"),
    ],
)
async def test_what_cannot_be_repeated_stops_at_once(answer: httpx.Response, says: str) -> None:
    end = Endpoint(answer)
    with pytest.raises(ChatError, match=says):
        await ask(end)
    assert len(end.requests) == 1 and end.waits == []


async def test_a_provider_that_stays_busy_ends_with_the_purse() -> None:
    end = Endpoint(httpx.Response(429, json={}))
    with pytest.raises(LimitReached, match="asked 3 times"):
        await ask(end, Purse(3))
    assert len(end.requests) == 3


async def test_a_free_model_that_charges_stops_everything() -> None:
    end = Endpoint(openai_text(cost=0.002))
    model = end.model()
    talk = Conversation(model.options, "", [])
    for _ in range(2):
        with pytest.raises(PaidByMistake):
            await model.ask(talk, Purse(5), soon())
    assert len(end.requests) == 1


async def test_the_dollar_limit_is_checked_before_a_request() -> None:
    end = Endpoint(openai_text())
    price = Price.parse("1/10")
    with pytest.raises(LimitReached, match="could cost"):
        await ask(end, Purse(5, max_usd=0.1), price=price, metered=True)
    assert end.requests == []
    for wrong in ("0/1", "1", "nan/1"):
        with pytest.raises(ValueError):
            Price.parse(wrong)


async def test_the_day_and_the_minute_are_kept_on_disk(tmp_path: Path) -> None:
    now = [1_000_000.0]
    waits = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    def log() -> RequestLog:
        def clock() -> float:
            return now[0]

        path = tmp_path / "requests.json"
        return RequestLog(path, per_minute=2, per_day=3, clock=clock, sleep=sleep)

    first = log()
    await first.admit(soon())
    await first.admit(soon())
    again = log()
    assert again.left_today == 1
    await again.admit(time.monotonic() + 100)
    assert waits == [61]
    with pytest.raises(LimitReached, match="24 hours"):
        await again.admit(soon())
    now[0] += 86_400
    assert again.left_today == 3
    (tmp_path / "requests.json").write_text("{")
    with pytest.raises(ChatError, match="Delete it"):
        log()


async def test_broken_arguments_are_reported_and_not_run() -> None:
    end = Endpoint(openai_calls(("read_file", "{oops"), ("read_file", {"path": 3})))
    reply = await ask(end)
    assert [bool(c.problem) for c in reply.calls] == [True, True]
