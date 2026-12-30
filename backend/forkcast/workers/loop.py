"""A small coding agent that runs on the controller. Its hands are in the candidate sandbox.

The model never reaches a sandbox and no sandbox reaches the model, so candidates need no
connector. Every request is counted here.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any, get_args

from ..contracts.interfaces import AgentTask, LifecycleError, LifecycleProvider, OnLog
from ..contracts.models import AgentRun, AgentUsage, SandboxRef
from ..evaluation.patches import PatchError, check_path
from ..evaluation.tree import path_matches
from ..planner.prompt import Envelope
from ..security.redact import redact
from .agent import LOG_LIMIT, coding_prompt
from .chat import (
    ChatError,
    ChatModel,
    Conversation,
    LimitReached,
    Purse,
    Reply,
    Tool,
    ToolCall,
    ToolResult,
)

ADAPTER = "forkcast-loop"
DEFAULT_REQUESTS = 20
MAX_FILE = 60_000
SHOWN_AT_START = 60_000
TEST_SECONDS = 90
TEST_OUTPUT = 6_000
MAX_CALLS = 12

SYSTEM = """\
You are a careful engineer who changes a small Python service. You work only through the tools. \
You have a small number of answers, so do several things in one answer: call several tools at \
once, and write whole files when a change is large. After every answer in which you changed a \
file, the tests run by themselves and you see their output. When the design is complete and the \
tests pass, call finish. Do not ask questions, because nobody will answer."""

TOOLS = (
    Tool("list_files", "List the files of the application.", {}),
    Tool("read_file", "Read one file.", {"path": "Path from the application directory"}),
    Tool(
        "write_file",
        "Create a file or replace all of it.",
        {"path": "Path from the application directory", "content": "The complete new text"},
    ),
    Tool(
        "edit_file",
        "Replace one piece of a file. The old text has to appear exactly once.",
        {
            "path": "Path from the application directory",
            "old": "The exact text to replace, with its indentation",
            "new": "The text to put there",
        },
    ),
    Tool("run_tests", "Run the application's tests.", {}),
    Tool("finish", "Say that the work is complete.", {"summary": "What changed and its limits"}),
)
_BY_NAME = {t.name: t for t in TOOLS}
_LIST = [
    *("find", ".", "-type", "d", "("),
    *("-name", ".venv", "-o", "-name", ".git", "-o", "-name", "__pycache__"),
    *("-o", "-name", ".pytest_cache", ")", "-prune", "-o", "-type", "f", "-print"),
]


class Refusal(Exception):
    """The model asked for something it may not do. It is told so and can go on."""


def contract_knows_the_loop() -> bool:
    return ADAPTER in get_args(AgentRun.model_fields["adapter"].annotation)


class LoopCodingAgent:
    adapter: str = ADAPTER

    def __init__(
        self,
        model: ChatModel,
        lifecycle: LifecycleProvider,
        *,
        requests: int = DEFAULT_REQUESTS,
        app_dir: str = "demo/lastdrop",
        test_command: Sequence[str] = (".venv/bin/python", "-m", "pytest", "-q"),
    ) -> None:
        self._model = model
        self._lifecycle = lifecycle
        self._requests = requests
        self.metered = model.options.metered
        self._app_dir = app_dir.strip("/")
        self._test_command = tuple(test_command)

    async def implement(self, sandbox: SandboxRef, task: AgentTask, on_log: OnLog) -> AgentRun:
        prefix = f"{self._app_dir}/"
        if not any(p.startswith(prefix) for p in task.spec.allowed_paths):
            raise ValueError("no allowed path lies inside the application directory")
        work = _Work(
            self._model,
            _Bench(self._lifecycle, sandbox, task, self._app_dir, self._test_command),
            Purse(self._requests, task.max_model_usd if self.metered else None),
            on_log,
        )
        return await work.run(task, self._app_dir, self._test_command)


class _Bench:
    """The files and the tests of one candidate, reached through the lifecycle only."""

    def __init__(
        self,
        lifecycle: LifecycleProvider,
        sandbox: SandboxRef,
        task: AgentTask,
        app_dir: str,
        test_command: Sequence[str],
    ) -> None:
        self._lifecycle = lifecycle
        self._sandbox = sandbox
        self._spec = task.spec
        self._app_dir = app_dir
        self._folder = f"{sandbox.workdir.rstrip('/')}/{app_dir}"
        self._test_command = test_command
        self.changed: set[str] = set()
        self.tests_passed: bool | None = None

    async def files(self) -> list[str]:
        done = await self._lifecycle.exec(
            self._sandbox, _LIST, cwd=self._folder, timeout_s=30, max_output_bytes=100_000
        )
        if done.exit_code != 0:
            raise Refusal("the files could not be listed")
        names = done.stdout.decode(errors="replace").splitlines()
        return sorted(n.removeprefix("./") for n in names if not n.endswith((".pyc", ".db")))

    async def read(self, path: str) -> str:
        name = self._checked(path)
        if set(PurePosixPath(name).parts) & {".git", ".venv"}:
            raise Refusal(f"{name} is not part of the application's source")
        try:
            data = await self._lifecycle.get_file(self._sandbox, f"{self._folder}/{name}", MAX_FILE)
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Refusal(f"{name} is not a text file") from exc
        except LifecycleError as exc:
            if exc.retryable:
                raise
            raise Refusal(f"{name} does not exist or cannot be read") from exc

    async def write(self, path: str, content: str) -> str:
        name = self._editable(path)
        data = content.encode()
        if len(data) > MAX_FILE:
            raise Refusal(f"a file may hold {MAX_FILE} bytes at most")
        await self._lifecycle.put_file(self._sandbox, f"{self._folder}/{name}", data)
        self.changed.add(name)
        self.tests_passed = None
        return f"{name} now has {len(content.splitlines())} lines"

    async def edit(self, path: str, old: str, new: str) -> str:
        name = self._editable(path)
        text = await self.read(name)
        count = text.count(old) if old else 0
        if count != 1:
            raise Refusal(
                f"the old text appears {count} times in {name}, it has to be there exactly once"
            )
        return await self.write(name, text.replace(old, new))

    async def test(self, limit_s: float) -> str:
        done = await self._lifecycle.exec(
            self._sandbox,
            self._test_command,
            cwd=self._folder,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
            timeout_s=limit_s,
            max_output_bytes=200_000,
        )
        self.tests_passed = not done.timed_out and done.exit_code == 0
        if done.timed_out:
            return f"The tests did not finish in {limit_s:.0f} s."
        output = (done.stdout + b"\n" + done.stderr).decode(errors="replace").strip()
        verdict = "The tests passed." if self.tests_passed else "The tests failed."
        return f"{verdict}\n{redact(output, TEST_OUTPUT)}"

    def _checked(self, path: str) -> str:
        name = str(PurePosixPath(path.strip().removeprefix("./")))
        for start in (f"{self._folder}/", f"{self._app_dir}/"):
            name = name.removeprefix(start)
        try:
            check_path(name)
        except PatchError as exc:
            raise Refusal(str(exc)) from exc
        return name

    def _editable(self, path: str) -> str:
        name = self._checked(path)
        full = f"{self._app_dir}/{name}"
        forbidden = any(
            path_matches(full.casefold(), rule.casefold()) for rule in self._spec.forbidden_paths
        )
        if forbidden or not any(path_matches(full, rule) for rule in self._spec.allowed_paths):
            raise Refusal(f"{name} may not be changed")
        return name


class _Work:
    def __init__(self, model: ChatModel, bench: _Bench, purse: Purse, on_log: OnLog) -> None:
        self._model = model
        self._bench = bench
        self._purse = purse
        self._on_log = on_log
        self._lines: list[str] = []
        self._read: list[int | None] = []
        self._written: list[int | None] = []
        self._costs: list[float | None] = []
        self._served_by: str | None = None
        self._summary: str | None = None
        self._deadline = 0.0

    async def run(self, task: AgentTask, app_dir: str, test_command: Sequence[str]) -> AgentRun:
        started = time.monotonic()
        # The pipeline cancels at the limit, and a cancelled run would lose its log.
        deadline = self._deadline = started + task.timeout_s - min(15.0, task.timeout_s / 10)
        problem: str | None = None
        timed_out = False
        try:
            await self._note(f"{ADAPTER} started with {self._model.options.model}")
            prompt = coding_prompt(task, app_dir=app_dir, test_command=test_command)
            await self._converse(prompt, deadline)
        except LimitReached as exc:
            problem = str(exc)
            timed_out = deadline - time.monotonic() <= 1
        except ChatError as exc:
            problem = str(exc)
            await self._note(problem)
            return self._report(task, started, 1, False, problem)
        if problem is not None:
            await self._note(problem)
        if not self._bench.changed:
            return self._report(task, started, 1, timed_out, problem or "Nothing was changed.")
        if problem and not self._bench.tests_passed:
            problem += " The tests did not pass by then."
            return self._report(task, started, 1, timed_out, problem)
        await self._note(f"{ADAPTER} finished after {self._purse.used} requests")
        return self._report(task, started, 0, False, problem)

    async def _converse(self, prompt: str, deadline: float) -> None:
        talk = Conversation(self._model.options, SYSTEM, TOOLS)
        talk.say(f"{prompt}\n\n{await self._sources()}")
        idle = 0
        while self._summary is None:
            reply = await self._model.ask(talk, self._purse, deadline)
            self._count(reply)
            await self._note(
                f"answer {self._purse.used} of {self._purse.allowed}: "
                + (", ".join(_brief(c) for c in reply.calls) or "text only")
            )
            talk.heard(reply)
            if reply.calls:
                idle = 0
                talk.answer(await self._act(reply.calls))
                continue
            if self._bench.tests_passed and not reply.cut_off:
                self._summary = reply.text
                return
            idle += 1
            if idle == 3:
                raise ChatError("The model answered three times without using a tool.")
            talk.say(
                "Your answer was cut off. Continue with shorter tool calls."
                if reply.cut_off
                else "Go on with the tools, and call finish once the tests pass."
            )

    async def _sources(self) -> str:
        """The shop is small, so showing it at once saves several requests."""
        envelope = Envelope()
        names = await self._bench.files()
        parts = [envelope.rule, "", "The files now: " + ", ".join(names)]
        room = SHOWN_AT_START
        for name in names:
            if not name.endswith(".py") and name != "README.md":
                continue
            text = await self._bench.read(name)
            if text.strip() and len(text) <= room:
                room -= len(text)
                parts.append(envelope.wrap(f"file-{name}", text, len(text)))
        return "\n".join(parts)

    async def _act(self, calls: Sequence[ToolCall]) -> list[ToolResult]:
        results = []
        edited = False
        for place, call in enumerate(calls):
            try:
                if place >= MAX_CALLS:
                    raise Refusal(f"only {MAX_CALLS} calls are run for one answer")
                text, failed = await self._do(call), False
                edited = edited or call.name in {"write_file", "edit_file"}
            except Refusal as exc:
                text, failed = f"Not done: {exc}.", True
            results.append(ToolResult(call, text, failed))
        # Tests run once for an answer, after all its edits.
        if edited or any(c.name == "run_tests" for c in calls):
            left_s = self._deadline - time.monotonic()
            if left_s < 5:
                raise LimitReached("The time for this task is over.")
            verdict = await self._bench.test(min(TEST_SECONDS, left_s))
            await self._note(verdict.splitlines()[0])
            last = results[-1]
            results[-1] = ToolResult(last.call, f"{last.text}\n\n{verdict}", last.failed)
        if self._summary is not None and self._bench.tests_passed is not True:
            self._summary = None
            last = results[-1]
            text = f"{last.text}\n\nNot finished: the tests have to pass after a change."
            results[-1] = ToolResult(last.call, text, True)
        last = results[-1]
        left = f"You have {self._purse.left} answers left."
        results[-1] = ToolResult(last.call, f"{last.text}\n\n{left}", last.failed)
        return results

    async def _do(self, call: ToolCall) -> str:
        tool = _BY_NAME.get(call.name)
        if tool is None:
            raise Refusal(f"there is no tool called {redact(call.name, 60)}")
        if call.problem:
            raise Refusal(call.problem)
        given: Mapping[str, str] = call.arguments
        if missing := [p for p in tool.parameters if p not in given]:
            raise Refusal(f"{', '.join(missing)} is missing")
        match call.name:
            case "list_files":
                return "\n".join(await self._bench.files())
            case "read_file":
                return await self._bench.read(given["path"])
            case "write_file":
                return await self._bench.write(given["path"], given["content"])
            case "edit_file":
                return await self._bench.edit(given["path"], given["old"], given["new"])
            case "run_tests":
                return "See below."
            case _:
                self._summary = given["summary"]
                return "Noted."

    async def _note(self, line: str) -> None:
        line = redact(line, 400)
        self._lines.append(line)
        await self._on_log(line)

    def _count(self, reply: Reply) -> None:
        self._read.append(reply.read)
        self._written.append(reply.written)
        self._costs.append(reply.cost_usd)
        self._served_by = reply.model or self._served_by

    def _report(
        self, task: AgentTask, started: float, code: int, timed_out: bool, problem: str | None
    ) -> AgentRun:
        notes = [self._summary or "", problem or ""]
        notes.append(f"{self._purse.used} of {self._purse.allowed} requests used.")
        if self._model.options.price:
            notes.append(f"At the configured price that is ${self._purse.spent_usd:.3f} at most.")
        costs = [c for c in self._costs if c is not None]
        values: dict[str, Any] = {
            "experiment_id": task.spec.experiment_id,
            "candidate_id": task.hypothesis.candidate_id,
            "adapter": ADAPTER,
            "model": redact(self._served_by, 200) if self._served_by else None,
            "exit_code": None if timed_out else code,
            "timed_out": timed_out,
            "duration_seconds": round(time.monotonic() - started, 3),
            "usage": AgentUsage(
                input_tokens=_sum(self._read),
                output_tokens=_sum(self._written),
                cost_usd=sum(costs) if costs else None,
            ),
            "notes": redact("\n".join(n for n in notes if n), 8_000),
            "log_tail": redact("\n".join(self._lines), LOG_LIMIT),
        }
        if contract_knows_the_loop():
            return AgentRun.model_validate(values)
        return AgentRun.model_construct(**values)


def _sum(values: Sequence[int | None]) -> int | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def _brief(call: ToolCall) -> str:
    path = call.arguments.get("path")
    return redact(f"{call.name} {path}" if path else call.name, 100)
