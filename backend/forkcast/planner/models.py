from __future__ import annotations

import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from ..contracts.interfaces import ExecResult
from ..security.redact import redact
from ..workers.adapters import (
    ADAPTERS,
    AdapterName,
    CliOptions,
    CliSpec,
    Invocation,
    ParsedOutput,
)
from ..workers.chat import ANTHROPIC_VERSION, ChatError, ChatModel, Conversation, Purse
from ..workers.process import run_process
from .planner import PlannerError

Resolve = Callable[[], Awaitable[CliOptions]]


class ChatPlanModel:
    """Plans with the same counted requests as the built-in coding agent, on the controller."""

    def __init__(self, model: ChatModel, *, requests_per_call: int = 4) -> None:
        self._model = model
        self._requests = requests_per_call
        self.metered = model.options.metered
        self.max_usd_per_call: float | None = model.worst_usd(60_000) or None
        self.model_id: str | None = model.options.model

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        talk = Conversation(self._model.options, system)
        talk.say(prompt)
        purse = Purse(self._requests, self.max_usd_per_call if self.metered else None)
        try:
            reply = await self._model.ask(talk, purse, time.monotonic() + timeout_s)
        except ChatError as exc:
            raise PlannerError(str(exc)) from exc
        if reply.cut_off:
            raise PlannerError("The model's plan was cut off at its length limit.")
        self.model_id = reply.model or self.model_id
        return reply.text


class CliPlanModel:
    """Asks the coding agent's own CLI for a plan, on the controller, with its tools off.

    On Fly.io that needs a second connection that admits the controller.
    """

    def __init__(
        self,
        adapter: AdapterName,
        options: CliOptions | None = None,
        *,
        max_usd_per_call: float | None = None,
        resolve: Resolve | None = None,
    ) -> None:
        """`resolve` gives the options at the first call, when an address has to be looked up."""
        self._resolve = resolve
        self._spec = ADAPTERS[adapter]
        self._options = options or CliOptions()
        self.metered = self._options.metered
        self.max_usd_per_call = max_usd_per_call
        self.model_id: str | None = self._options.model

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        spec = self._spec
        options = await self._resolve() if self._resolve else self._options
        argv, text = planning_command(spec, options, system, prompt, self.max_usd_per_call)
        with tempfile.TemporaryDirectory(prefix="forkcast-plan-") as empty:
            try:
                done = await run_process(
                    argv,
                    cwd=Path(empty),
                    env=spec.environment(options),
                    stdin=text,
                    timeout_s=timeout_s,
                )
            except FileNotFoundError as exc:
                raise PlannerError(f"The {spec.adapter} command is not installed.") from exc
        parsed = read_plan(spec, done)
        self.model_id = parsed.model or self.model_id
        return parsed.text


def planning_command(
    spec: CliSpec, options: CliOptions, system: str, prompt: str, max_usd: float | None
) -> tuple[list[str], bytes]:
    own = spec.takes_system_prompt
    call = Invocation(options=options, system=system if own else None, max_usd=max_usd)
    return spec.command(call), (prompt if own else f"{system}\n\n{prompt}").encode()


def read_plan(spec: CliSpec, done: ExecResult) -> ParsedOutput:
    if done.timed_out:
        raise TimeoutError
    parsed = spec.parse(done.stdout)
    if done.exit_code != 0 or parsed.error:
        detail = parsed.error or done.stderr.decode("utf-8", "replace")
        raise PlannerError(
            f"{spec.adapter} stopped with exit code {done.exit_code}: {redact(detail, 300)}"
        )
    return parsed


class MessagesPlanModel:
    """An Anthropic-compatible Messages endpoint, normally a connector gateway with no key here."""

    metered = True
    max_usd_per_call: float | None = None

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        headers: Mapping[str, str] | None = None,
        max_tokens: int = 16_000,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/v1/messages"
        self._requested = model
        self.model_id: str | None = model
        self._headers = {"anthropic-version": ANTHROPIC_VERSION, **(headers or {})}
        self._max_tokens = max_tokens
        self._transport = transport

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        body = {
            "model": self._requested,
            "max_tokens": self._max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=timeout_s, follow_redirects=False
            ) as client:
                response = await client.post(self._url, json=body, headers=self._headers)
        except httpx.TimeoutException as exc:
            raise TimeoutError from exc
        except httpx.HTTPError as exc:
            raise PlannerError(
                f"The model endpoint could not be reached ({type(exc).__name__})."
            ) from exc
        if response.status_code != 200:
            raise PlannerError(f"The model endpoint answered HTTP {response.status_code}.")
        try:
            answer: Any = response.json()
            blocks = answer["content"]
            text = "".join(b["text"] for b in blocks if b.get("type") == "text")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise PlannerError("The model endpoint answered in an unknown format.") from exc
        reason = answer.get("stop_reason")
        if reason != "end_turn":
            raise PlannerError(f"The model stopped early ({redact(str(reason), 60)}).")
        if isinstance(answer.get("model"), str):
            self.model_id = answer["model"]
        return text
