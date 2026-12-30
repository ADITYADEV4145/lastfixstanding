from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from ..contracts.models import AgentUsage

AdapterName = Literal["claude-code", "codex", "gemini-cli"]


@dataclass(frozen=True, slots=True)
class CliOptions:
    """What the operator decides. `env` may hold gateway settings but is never logged.

    `sandbox` replaces Codex's own sandbox while coding, for hosts where it cannot start.
    """

    model: str | None = None
    base_url: str | None = None
    executable: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    extra_args: tuple[str, ...] = ()
    metered: bool = True
    sandbox: str | None = None


@dataclass(frozen=True, slots=True)
class Invocation:
    """`editable` and `test_command` are set for coding and empty for planning."""

    options: CliOptions
    system: str | None = None
    editable: tuple[str, ...] = ()
    test_command: tuple[str, ...] = ()
    max_usd: float | None = None

    @property
    def planning(self) -> bool:
        return not self.editable


@dataclass(frozen=True, slots=True)
class ParsedOutput:
    """Fields the CLI did not report stay None."""

    text: str = ""
    error: str | None = None
    model: str | None = None
    usage: AgentUsage = field(default_factory=AgentUsage)


@dataclass(frozen=True, slots=True)
class CliSpec:
    adapter: AdapterName
    executable: str
    arguments: Callable[[Invocation], list[str]]
    parse: Callable[[bytes], ParsedOutput]
    base_url_env: str | None
    fixed_env: Mapping[str, str]
    takes_system_prompt: bool = False

    def command(self, call: Invocation) -> list[str]:
        return [
            call.options.executable or self.executable,
            *self.arguments(call),
        ]

    def environment(self, options: CliOptions) -> dict[str, str]:
        env = dict(self.fixed_env)
        if options.base_url and self.base_url_env:
            env[self.base_url_env] = options.base_url
        return {**env, **options.env}


def _claude_arguments(call: Invocation) -> list[str]:
    args = [
        "--print",
        "--bare",
        "--output-format",
        "json",
        "--no-session-persistence",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--permission-mode",
        "dontAsk",
        "--permission-prompts",
        "none",
    ]
    if call.options.model:
        args += ["--model", call.options.model]
    if call.max_usd is not None:
        args += ["--max-budget-usd", f"{call.max_usd:.4f}"]
    if call.system:
        args += ["--system-prompt", call.system]
    if call.planning:
        args += ["--tools", "", "--max-turns", "1"]
    else:
        test = " ".join(call.test_command)
        args += [
            "--tools",
            "Bash,Read,Edit,Write",
            "--allowedTools",
            "Read",
            *[f"Edit({path})" for path in call.editable],
            *([f"Bash({test})", f"Bash({test} *)"] if test else []),
            "--max-turns",
            "60",
        ]
    return [*args, *call.options.extra_args]


def _codex_arguments(call: Invocation) -> list[str]:
    args = [
        "exec",
        "--json",
        "--ephemeral",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only" if call.planning else call.options.sandbox or "workspace-write",
        "--config",
        'approval_policy="never"',
    ]
    if call.options.base_url:
        args += ["--config", f"openai_base_url={json.dumps(call.options.base_url)}"]
    if call.options.model:
        args += ["--model", call.options.model]
    return [*args, *call.options.extra_args, "-"]


def _gemini_arguments(call: Invocation) -> list[str]:
    args = [
        "--output-format",
        "json",
        "--approval-mode",
        "default" if call.planning else "yolo",
    ]
    if call.options.model:
        args += ["--model", call.options.model]
    return [*args, *call.options.extra_args]


def _number(source: Any, key: str) -> int | None:
    value = source.get(key) if isinstance(source, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _total(values: Sequence[int | None]) -> int | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def _json_objects(raw: bytes) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    text = raw.decode("utf-8", "replace").strip()
    try:
        whole = json.loads(text)
    except ValueError:
        whole = None
    if isinstance(whole, dict):
        return [whole]
    if isinstance(whole, list):
        return [o for o in whole if isinstance(o, dict)]
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            found.append(value)
    return found


def _parse_claude(raw: bytes) -> ParsedOutput:
    results = [o for o in _json_objects(raw) if o.get("type") == "result"]
    if not results:
        return ParsedOutput(error="the CLI did not return a result object")
    result = results[-1]
    models = result.get("modelUsage")
    models = models if isinstance(models, dict) else {}
    cost = result.get("total_cost_usd")
    text = result.get("result")
    subtype = str(result.get("subtype", ""))
    failed = result.get("is_error") is True or subtype.startswith("error")
    return ParsedOutput(
        text=text if isinstance(text, str) else "",
        error=(text if isinstance(text, str) and text else subtype or "failed") if failed else None,
        model=", ".join(sorted(models)) or None,
        usage=AgentUsage(
            input_tokens=_total(
                [
                    _number(m, key)
                    for m in models.values()
                    for key in ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
                ]
            ),
            output_tokens=_total([_number(m, "outputTokens") for m in models.values()]),
            cost_usd=float(cost)
            if isinstance(cost, int | float) and not isinstance(cost, bool)
            else None,
        ),
    )


def _parse_codex(raw: bytes) -> ParsedOutput:
    text = ""
    error: str | None = None
    finished = False
    usages: list[Any] = []
    for event in _json_objects(raw):
        kind = event.get("type")
        item = event.get("item")
        if kind == "item.completed" and isinstance(item, dict):
            if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                text = item["text"]
        elif kind == "turn.completed":
            finished = True
            usages.append(event.get("usage"))
        elif kind == "turn.failed":
            detail = event.get("error")
            message = detail.get("message") if isinstance(detail, dict) else None
            error = str(message or "the turn failed")
    if not finished and error is None:
        error = "the CLI did not report a completed turn"
    return ParsedOutput(
        text=text,
        error=error,
        usage=AgentUsage(
            input_tokens=_total([_number(u, "input_tokens") for u in usages]),
            output_tokens=_total([_number(u, "output_tokens") for u in usages]),
        ),
    )


def _parse_gemini(raw: bytes) -> ParsedOutput:
    objects = [o for o in _json_objects(raw) if "response" in o or "error" in o]
    if not objects:
        return ParsedOutput(error="the CLI did not return a JSON result")
    result = objects[-1]
    stats = result.get("stats")
    models = stats.get("models") if isinstance(stats, dict) else None
    models = models if isinstance(models, dict) else {}
    tokens = [m.get("tokens") for m in models.values() if isinstance(m, dict)]
    failure = result.get("error")
    message = failure.get("message") if isinstance(failure, dict) else failure
    text = result.get("response")
    return ParsedOutput(
        text=text if isinstance(text, str) else "",
        error=str(message or "failed") if failure else None,
        model=", ".join(sorted(models)) or None,
        usage=AgentUsage(
            input_tokens=_total([_number(t, "prompt") for t in tokens]),
            output_tokens=_total(
                [_number(t, key) for t in tokens for key in ("candidates", "thoughts")]
            ),
        ),
    )


ADAPTERS: Mapping[AdapterName, CliSpec] = {
    "claude-code": CliSpec(
        adapter="claude-code",
        executable="claude",
        arguments=_claude_arguments,
        parse=_parse_claude,
        base_url_env="ANTHROPIC_BASE_URL",
        fixed_env={"DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
        takes_system_prompt=True,
    ),
    "codex": CliSpec(
        adapter="codex",
        executable="codex",
        arguments=_codex_arguments,
        parse=_parse_codex,
        base_url_env=None,
        fixed_env={},
    ),
    "gemini-cli": CliSpec(
        adapter="gemini-cli",
        executable="gemini",
        arguments=_gemini_arguments,
        parse=_parse_gemini,
        base_url_env="GOOGLE_GEMINI_BASE_URL",
        fixed_env={"GEMINI_CLI_TRUST_WORKSPACE": "true", "GEMINI_SANDBOX": "false"},
    ),
}
