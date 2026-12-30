from __future__ import annotations

import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from ..security.redact import redact
from ..workers.adapters import ADAPTERS, AdapterName, CliOptions, Invocation
from ..workers.process import run_process
from .planner import PlannerError

ANTHROPIC_VERSION = "2026-10-21"


class CliPlanModel:
    """Asks the coding agent's own CLI for a plan, on the controller, with its tools off."""

    def __init__(
        self,
        adapter: AdapterName,
        options: CliOptions | None = None,
        *,
        max_usd_per_call: float | None = None,
    ) -> None:
        self._spec = ADAPTERS[adapter]
        self._options = options or CliOptions()
        self.metered = self._options.metered
        self.max_usd_per_call = max_usd_per_call
        self.model_id: str | None = self._options.model

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        spec = self._spec
        call = Invocation(
            options=self._options,
            system=system if spec.takes_system_prompt else None,
            max_usd=self.max_usd_per_call,
        )
        text = prompt if spec.takes_system_prompt else f"{system}\n\n{prompt}"
        with tempfile.TemporaryDirectory(prefix="forkcast-plan-") as empty:
            try:
                done = await run_process(
                    spec.command(call),
                    cwd=Path(empty),
                    env=spec.environment(self._options),
                    stdin=text.encode(),
                    timeout_s=timeout_s,
                )
            except FileNotFoundError as exc:
                raise PlannerError(f"The {spec.adapter} command is not installed.") from exc
        if done.timed_out:
            raise TimeoutError
        parsed = spec.parse(done.stdout)
        if done.exit_code != 0 or parsed.error:
            detail = parsed.error or done.stderr.decode("utf-8", "replace")
            raise PlannerError(
                f"{spec.adapter} stopped with exit code {done.exit_code}: {redact(detail, 300)}"
            )
        if parsed.model:
            self.model_id = parsed.model
        return parsed.text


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
