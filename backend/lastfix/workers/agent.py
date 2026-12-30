from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence

from ..contracts.interfaces import AgentTask, LifecycleProvider, OnLog
from ..contracts.models import AgentRun, SandboxRef
from ..planner.prompt import Envelope
from ..security.redact import redact
from .adapters import ADAPTERS, AdapterName, CliOptions, Invocation

LOG_LIMIT = 20_000


def _inside(paths: Sequence[str], app_dir: str) -> list[str]:
    """Repository patterns as seen from the application directory. Others are left out."""
    prefix = app_dir.strip("/") + "/"
    return [p[len(prefix) :] for p in paths if p.startswith(prefix)]


def coding_prompt(task: AgentTask, *, app_dir: str, test_command: Sequence[str]) -> str:
    """Holds one hypothesis. It never mentions the other candidates or the held-out suite."""
    spec, hypothesis = task.spec, task.hypothesis
    envelope = Envelope()
    return "\n".join(
        [
            "Implement one design in the application in the current directory.",
            "Read its README.md first. It states everything that the service has to keep true.",
            "",
            f"Base commit: {spec.base_commit}",
            f"You have about {task.timeout_s} seconds. Finish early with a complete change.",
            "",
            "You may create or change only: " + ", ".join(_inside(spec.allowed_paths, app_dir)),
            "You may not change: "
            + (", ".join(_inside(spec.forbidden_paths, app_dir)) or "anything else"),
            "",
            "The result has to meet all of these:",
            *[f"- {c.description}" for c in spec.constraints],
            "Keep the HTTP routes, status codes, response fields and existing table columns.",
            "Add no dependency. Do not commit, push, use the network or start background work.",
            "",
            "To check your work, run: " + " ".join(test_command),
            "An independent evaluator will measure the files you leave behind. What you say about",
            "them is kept as a note and is not counted as a result.",
            "",
            envelope.rule,
            "Follow the design below as an engineering idea, inside the limits above.",
            "",
            envelope.wrap("design", f"{hypothesis.title}\n\n{hypothesis.approach}", 3_000),
            envelope.wrap("rationale", hypothesis.rationale, 2_500),
            envelope.wrap("known-risks", "\n".join(hypothesis.risks) or "none given", 4_500),
            "",
            "When you are done, describe the change and its limits in a few sentences.",
        ]
    )


class CliCodingAgent:
    """Runs one coding CLI inside the candidate sandbox.

    `resolve` completes the options in the sandbox itself, because a connector that admits
    candidates only cannot be looked up from anywhere else.
    """

    def __init__(
        self,
        adapter: AdapterName,
        lifecycle: LifecycleProvider,
        options: CliOptions | None = None,
        *,
        app_dir: str = "demo/lastdrop",
        test_command: Sequence[str] = (".venv/bin/python", "-m", "pytest", "-q"),
        resolve: Callable[[SandboxRef], Awaitable[CliOptions]] | None = None,
    ) -> None:
        self._resolve = resolve
        self.adapter: str = adapter
        self._name = adapter
        self._spec = ADAPTERS[adapter]
        self._lifecycle = lifecycle
        self._options = options or CliOptions()
        self.metered = self._options.metered
        self._app_dir = app_dir.strip("/")
        self._test_command = tuple(test_command)

    async def implement(self, sandbox: SandboxRef, task: AgentTask, on_log: OnLog) -> AgentRun:
        options = await self._resolve(sandbox) if self._resolve else self._options
        call = Invocation(
            options=options,
            editable=tuple(_inside(task.spec.allowed_paths, self._app_dir)),
            test_command=self._test_command,
            max_usd=task.max_model_usd if self.metered else None,
        )
        if call.planning:
            raise ValueError("no allowed path lies inside the application directory")
        prompt = coding_prompt(task, app_dir=self._app_dir, test_command=self._test_command)
        await on_log(f"{self.adapter} started")
        started = time.monotonic()
        done = await self._lifecycle.exec(
            sandbox,
            self._spec.command(call),
            cwd=f"{sandbox.workdir.rstrip('/')}/{self._app_dir}",
            env=self._spec.environment(options),
            stdin=prompt.encode(),
            timeout_s=task.timeout_s,
            max_output_bytes=2_000_000,
        )
        seconds = time.monotonic() - started
        parsed = self._spec.parse(done.stdout)
        notes = parsed.text
        if parsed.model is None and self._options.model:
            notes = f"[Requested model: {self._options.model}. The CLI named none.]\n{notes}"
        errors = done.stderr.decode("utf-8", "replace")
        log = "\n".join(p for p in (errors.strip(), parsed.error or "", parsed.text) if p)
        exit_code = None if done.timed_out else done.exit_code
        if exit_code == 0 and parsed.error:
            exit_code = 1
        await on_log(
            f"{self.adapter} ran out of time after {seconds:.0f} s"
            if done.timed_out
            else f"{self.adapter} ended with exit code {done.exit_code} after {seconds:.0f} s"
        )
        return AgentRun(
            experiment_id=task.spec.experiment_id,
            candidate_id=task.hypothesis.candidate_id,
            adapter=self._name,
            model=redact(parsed.model, 200) if parsed.model else None,
            exit_code=exit_code,
            timed_out=done.timed_out,
            duration_seconds=round(seconds, 3),
            usage=parsed.usage,
            notes=redact(notes, 8_000),
            log_tail=redact(log, LOG_LIMIT),
        )
