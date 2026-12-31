from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Literal, NoReturn

from ..artifacts.files import ArtifactFiles
from ..contracts.interfaces import (
    AgentTask,
    CodingAgent,
    Evaluator,
    FailureMemory,
    LifecycleError,
    LifecycleProvider,
    PreparedTemplate,
    TemplateBuilder,
)
from ..contracts.models import (
    CANDIDATE_TRANSITIONS,
    EXPERIMENT_TRANSITIONS,
    AgentRun,
    CandidateState,
    CaseOrigin,
    CaseResult,
    Decision,
    DecisionOutcome,
    EventType,
    ExperimentSpec,
    ExperimentState,
    FailureMatch,
    FailureRecord,
    Hypothesis,
    PatchArtifact,
    PatchValidation,
    Replay,
    SandboxRef,
    Timeline,
    TimelineRole,
    Verdict,
    WorkloadCase,
    utcnow,
)
from ..lifecycle.names import sandbox_name
from ..planner.planner import model_share
from ..security.hashing import sha256_bytes
from ..security.redact import redact
from .config import EngineConfig
from .evidence import keep, keep_evidence, recorded_patch
from .patches import PatchProblem, SandboxGit, describe
from .sandboxes import Janitor, with_retries
from .slots import NoCapacity, OverlapMeter, SlotPool
from .store import Store, Tx, brief

log = logging.getLogger("lastfix.orchestrator")
StopReason = Literal["cancel", "shutdown", "wall_clock"]
CONTROL = "control"
MAX_LOG_EVENTS = 200


class Inconclusive(Exception):
    """The experiment ran but cannot support a conclusion."""


@dataclass(frozen=True, slots=True)
class PipelineParts:
    store: Store
    files: ArtifactFiles
    lifecycle: LifecycleProvider
    templates: TemplateBuilder
    evaluator: Evaluator
    agent: CodingAgent
    memory: FailureMemory | None
    config: EngineConfig


@dataclass(slots=True)
class _Candidate:
    hypothesis: Hypothesis
    timeline_id: str
    patch: PatchArtifact | None = None
    body: bytes = b""
    # The git tree the agent left. A replayed patch has none, only its validated digest.
    tree: str = ""
    evaluated_digest: str = ""
    infrastructure: str | None = None


@dataclass(slots=True)
class _Subject:
    """What an evaluation fork holds: the baseline, or the baseline plus one accepted patch.

    `fork` is an evaluation fork that is still open after a phase, for the next one to go on with.
    """

    candidate_id: str
    timeline_id: str
    candidate: _Candidate | None = None
    results: list[CaseResult] = field(default_factory=list)
    infrastructure: str | None = None
    refused: str | None = None
    fork: SandboxRef | None = None

    @property
    def measurable(self) -> bool:
        return self.infrastructure is None and self.refused is None

    @property
    def standing(self) -> bool:
        return (
            self.measurable
            and bool(self.results)
            and all(r.verdict is Verdict.PASS for r in self.results)
        )


def _claims_nothing(result: CaseResult) -> bool:
    """True when the application's source was never opened and the result admits it."""
    return result.source_tree_sha256 is None and result.verdict not in (Verdict.PASS, Verdict.FAIL)


def _reason(exc: BaseException) -> str:
    if isinstance(exc, LifecycleError | PatchProblem | NoCapacity | Inconclusive):
        return brief(str(exc) or type(exc).__name__, 1_000)
    return f"internal error ({type(exc).__name__})"


class ExperimentRun:
    """Drives one approved experiment from `preparing` to a terminal state.

    `_work` does the experiment and may be cancelled at any await. `execute` is never cancelled:
    whatever happens to the work, it keeps the evidence, removes the sandboxes and then, last,
    writes the terminal state.
    """

    def __init__(self, parts: PipelineParts, spec: ExperimentSpec) -> None:
        self._p = parts
        self._store = parts.store
        self._spec = spec
        self.experiment_id = spec.experiment_id
        self._janitor = Janitor(parts.store, parts.lifecycle, parts.config)
        self._git = SandboxGit(parts.lifecycle, parts.config)
        self.slots = SlotPool(spec.budget.max_live_sandboxes)
        self.overlap = OverlapMeter()
        self._workers = asyncio.Semaphore(spec.budget.max_concurrent_workers)
        parallel = parts.config.parallel_evaluation
        if parallel is None:
            parallel = spec.mode.value == "sprites"
        self._evaluations = asyncio.Semaphore(spec.budget.max_live_sandboxes if parallel else 1)
        self._template: PreparedTemplate | None = None
        self._base = ""
        self._forks: Counter[str] = Counter()
        self._stop: StopReason | None = None
        self._stopping = asyncio.Event()
        self._finishing = False

    def stop(self, reason: StopReason) -> bool:
        """Cancel the running work. False when the experiment is already being wrapped up."""
        if self._finishing:
            return False
        if self._stop is None:
            self._stop = reason
            self._stopping.set()
        return True

    async def execute(self) -> None:
        budget = self._spec.budget.wall_clock_seconds
        limit = min(budget, self._p.config.wall_clock_cap_s or budget)
        inner = asyncio.create_task(self._work())
        asked = asyncio.create_task(self._stopping.wait())
        await asyncio.wait({inner, asked}, timeout=limit, return_when=asyncio.FIRST_COMPLETED)
        asked.cancel()
        if not inner.done():
            self._stop = self._stop or "wall_clock"
            inner.cancel()
            await asyncio.wait({inner}, timeout=self._p.config.stop_grace_s)
        self._finishing = True
        state, error = self._outcome(inner if inner.done() else None, limit)
        try:
            self._close_timelines(state, error)
            self._keep_evidence(error)
        except Exception as exc:
            log.exception("evidence of %s could not be stored", self.experiment_id)
            error = error or f"the evidence could not be stored ({type(exc).__name__})"
            state = self._failure_state()
        report = await self._janitor.sweep_and_record(self.experiment_id)
        if report["orphaned"]:
            log.error("experiment %s left sandboxes behind", self.experiment_id)
        with self._store.tx() as tx:
            if state is ExperimentState.FAILED:
                tx.event(self.experiment_id, EventType.EXPERIMENT_FAILED, error or "")
            tx.move(self.experiment_id, state, error=error)

    def _outcome(
        self, inner: asyncio.Task[ExperimentState] | None, limit: float
    ) -> tuple[ExperimentState, str | None]:
        exc = inner.exception() if inner is not None and not inner.cancelled() else None
        if inner is not None and not inner.cancelled() and exc is None:
            return inner.result(), None
        if exc is not None and self._stop is None:
            if not isinstance(exc, Inconclusive | LifecycleError | NoCapacity):
                log.error("experiment %s failed", self.experiment_id, exc_info=exc)
                return ExperimentState.FAILED, _reason(exc)
            return self._failure_state(), _reason(exc)
        if self._stop == "cancel":
            return ExperimentState.CANCELLED, None
        if self._stop == "wall_clock":
            return self._failure_state(), f"the time limit of {limit:g} seconds was reached"
        return ExperimentState.FAILED, "interrupted: the controller was shut down"

    def _failure_state(self) -> ExperimentState:
        allowed = EXPERIMENT_TRANSITIONS[self._store.state(self.experiment_id)]
        if ExperimentState.INCONCLUSIVE in allowed:
            return ExperimentState.INCONCLUSIVE
        return ExperimentState.FAILED

    def _close_timelines(self, state: ExperimentState, error: str | None) -> None:
        to = (
            CandidateState.CANCELLED if state is ExperimentState.CANCELLED else CandidateState.ERROR
        )
        with self._store.tx() as tx:
            for timeline in self._store.timelines(self.experiment_id):
                if CANDIDATE_TRANSITIONS[timeline.state]:
                    reason = error or "the experiment ended first"
                    tx.update_timeline(
                        timeline.timeline_id,
                        to=to,
                        error=None if to is CandidateState.CANCELLED else reason,
                    )

    def _keep(self, kind: str, filename: str, media_type: str, body: bytes) -> None:
        keep(self._store, self._p.files, self.experiment_id, kind, filename, media_type, body)

    def _keep_evidence(self, error: str | None) -> None:
        with self._store.tx() as tx:
            tx.set_fact(self.experiment_id, "parallelism", self.overlap.report())
            tx.set_fact(self.experiment_id, "peak_live_sandboxes", self.slots.peak)
        keep_evidence(self._store, self._p.files, self.experiment_id, error)

    async def _work(self) -> ExperimentState:
        await self._prepare()
        candidates = await self._implement()
        control, subjects = await self._evaluate(candidates)
        return await self._decide(control, candidates, subjects)

    async def _prepare(self) -> None:
        config = self._p.config
        await self.slots.acquire(for_good=True)

        async def sweep() -> None:
            await self._janitor.sweep(self.experiment_id)

        template = await with_retries(
            lambda: self._p.templates.prepare(self._spec),
            config,
            timeout_s=config.prepare_timeout_s,
            recover=sweep,
        )
        with self._store.tx() as tx:
            tx.record_sandbox(template.sandbox)
        if template.sandbox.mode is not self._spec.mode:
            raise LifecycleError("the template ran in a different mode from the approved plan")
        if template.fixture_digest != self._spec.fixture_digest:
            raise LifecycleError("the template's fixture is not the approved one")
        if await self._template_digest(template) != template.source_tree_sha256:
            raise LifecycleError("the template does not match its recorded digest")
        self._base = await self._git.head(template.sandbox)
        self._template = template
        self._spec = self._spec.model_copy(
            update={"checkpoint_id": template.checkpoint.checkpoint_id}
        )
        box = {
            "sandbox_name": template.sandbox.name,
            "sandbox_id": template.sandbox.sandbox_id,
            "checkpoint_id": template.checkpoint.checkpoint_id,
            "tree_sha256": template.source_tree_sha256,
        }
        with self._store.tx() as tx:
            tx.set_checkpoint(self.experiment_id, template.checkpoint.checkpoint_id)
            tx.set_fact(self.experiment_id, "template", template.sandbox.model_dump(mode="json"))
            tx.set_fact(
                self.experiment_id, "checkpoint", template.checkpoint.model_dump(mode="json")
            )
            tx.set_fact(self.experiment_id, "template_git_head", self._base)
            tx.set_fact(self.experiment_id, "template_tree_before", template.source_tree_sha256)
            tx.event(
                self.experiment_id,
                EventType.TEMPLATE_READY,
                "The clean template is ready",
                data=box,
            )
            tx.event(
                self.experiment_id,
                EventType.CHECKPOINT_CREATED,
                "Checkpoint created",
                data=box,
            )
            tx.move(self.experiment_id, ExperimentState.CHECKPOINTED)

    async def _template_digest(self, template: PreparedTemplate) -> str:
        return await with_retries(
            lambda: self._p.templates.tree_digest(template.sandbox), self._p.config
        )

    async def _open_fork(self, role: str, timeline_id: str) -> SandboxRef:
        await self.slots.acquire()
        self._forks[role] += 1
        name = sandbox_name(role, self.experiment_id, str(self._forks[role]))
        try:
            return await self._start_fork(name, role, timeline_id)
        except Exception:
            await self._close_fork(name, None)
            raise

    async def _close_fork(self, name: str, ref: SandboxRef | None) -> None:
        if await self._janitor.destroy(name, ref, self.experiment_id):
            await self.slots.release()
        else:
            await self.slots.forfeit()

    @asynccontextmanager
    async def _fork(self, role: str, timeline_id: str) -> AsyncIterator[SandboxRef]:
        """After a cancellation the fork is left to the sweep, which nothing can interrupt."""
        ref = await self._open_fork(role, timeline_id)
        try:
            yield ref
        except Exception:
            await self._close_fork(ref.name, ref)
            raise
        await self._close_fork(ref.name, ref)

    async def _start_fork(self, name: str, role: str, timeline_id: str) -> SandboxRef:
        template = self._template
        assert template is not None  # noqa: S101
        if self._finishing:
            raise asyncio.CancelledError
        with self._store.tx() as tx:
            tx.plan_sandbox(name, self.experiment_id, role)
        ref = await with_retries(
            lambda: self._p.lifecycle.fork(
                template.sandbox,
                template.checkpoint,
                name=name,
                role=role,
                labels=[f"lastfix-{role}"],
            ),
            self._p.config,
            recover=lambda: self._janitor.find(self.experiment_id, name),
        )
        with self._store.tx() as tx:
            if ref.name != name:
                tx.end_sandbox(name, "destroyed", f"the provider named it {ref.name}")
            tx.record_sandbox(ref)
            timeline = tx.update_timeline(
                timeline_id,
                sandbox_name=ref.name,
                sandbox_id=ref.sandbox_id,
                checkpoint_id=template.checkpoint.checkpoint_id,
            )
            tx.event(
                self.experiment_id,
                EventType.SPRITE_FORKED,
                f"Forked {ref.name}",
                timeline_id=timeline_id,
                candidate_id=timeline.candidate_id,
                data={
                    "sandbox_name": ref.name,
                    "sandbox_id": ref.sandbox_id,
                    "source_sandbox": template.sandbox.name,
                    "checkpoint_id": template.checkpoint.checkpoint_id,
                    "role": role,
                },
            )
        if ref.experiment_id != self.experiment_id or ref.mode is not self._spec.mode:
            raise LifecycleError("the fork is not the sandbox that was asked for")
        return ref

    def _new_timeline(self, role: TimelineRole, candidate_id: str, **more: Any) -> Timeline:
        return Timeline(
            experiment_id=self.experiment_id,
            role=role,
            candidate_id=candidate_id,
            mode=self._spec.mode,
            base_commit=self._spec.base_commit,
            checkpoint_id=self._spec.checkpoint_id,
            **more,
        )

    def _advance(self, timeline_id: str, to: CandidateState, message: str = "", **f: Any) -> None:
        with self._store.tx() as tx:
            tx.update_timeline(timeline_id, to=to, message=message, **f)

    def _reject(self, timeline_ids: Sequence[str], candidate_id: str, reason: str) -> None:
        with self._store.tx() as tx:
            for timeline_id in timeline_ids:
                tx.update_timeline(timeline_id, to=CandidateState.REJECTED, error=reason)
            tx.event(
                self.experiment_id,
                EventType.CANDIDATE_REJECTED,
                reason,
                timeline_id=timeline_ids[0],
                candidate_id=candidate_id,
            )

    async def _implement(self) -> list[_Candidate]:
        self._control = self._new_timeline(TimelineRole.CONTROL, CONTROL)
        candidates = []
        with self._store.tx() as tx:
            tx.move(self.experiment_id, ExperimentState.RUNNING)
            tx.add_timeline(self._control)
            for hypothesis in self._spec.hypotheses:
                timeline = self._new_timeline(
                    TimelineRole.CANDIDATE,
                    hypothesis.candidate_id,
                    hypothesis_id=hypothesis.hypothesis_id,
                )
                tx.add_timeline(timeline)
                candidates.append(_Candidate(hypothesis, timeline.timeline_id))
        async with asyncio.TaskGroup() as group:
            for candidate in candidates:
                group.create_task(self._candidate(candidate))
        if all(c.infrastructure for c in candidates):
            raise Inconclusive(
                "no candidate could be attempted: "
                + "; ".join(f"{c.hypothesis.candidate_id}: {c.infrastructure}" for c in candidates)
            )
        return candidates

    async def _candidate(self, candidate: _Candidate) -> None:
        """One candidate from fork to verdict on its patch. Its failure stays its own."""
        name = candidate.hypothesis.candidate_id
        try:
            if candidate.hypothesis.replay is not None:
                await self._replay(candidate, candidate.hypothesis.replay)
            else:
                async with self._workers, self._fork_for(candidate) as ref:
                    await self._implement_one(candidate, ref)
            if candidate.patch is not None:
                await self._validate(candidate)
        except PatchProblem as exc:
            candidate.patch = None
            self._reject([candidate.timeline_id], name, _reason(exc))
        except Exception as exc:
            candidate.patch = None
            candidate.infrastructure = _reason(exc)
            log.warning("candidate %s stopped: %s", name, candidate.infrastructure)
            self._fail_timeline(candidate.timeline_id, candidate.infrastructure)

    def _fail_timeline(self, timeline_id: str, reason: str) -> None:
        with self._store.tx() as tx:
            state = next(
                t.state
                for t in self._store.timelines(self.experiment_id)
                if t.timeline_id == timeline_id
            )
            if CANDIDATE_TRANSITIONS[state]:
                tx.update_timeline(timeline_id, to=CandidateState.ERROR, error=reason)

    @asynccontextmanager
    async def _fork_for(self, candidate: _Candidate) -> AsyncIterator[SandboxRef]:
        self._advance(candidate.timeline_id, CandidateState.PROVISIONING, started_at=utcnow())
        async with self._fork("candidate", candidate.timeline_id) as ref:
            yield ref

    async def _replay(self, candidate: _Candidate, replay: Replay) -> None:
        """The recorded patch, byte for byte. No agent and no sandbox are needed to have it.

        It is validated again next, and measured on fresh forks like every other patch.
        """
        name = candidate.hypothesis.candidate_id
        source = f"patch {replay.patch_id} of experiment {replay.experiment_id}"
        started = time.monotonic()
        self._advance(candidate.timeline_id, CandidateState.PROVISIONING, started_at=utcnow())
        self._advance(
            candidate.timeline_id,
            CandidateState.IMPLEMENTING,
            f"{name}: replaying {source}, no coding agent is asked",
        )
        body = recorded_patch(self._store, self._p.files, replay, self._spec.base_commit)
        facts = await describe(body)
        patch = PatchArtifact(
            experiment_id=self.experiment_id,
            candidate_id=name,
            base_commit=self._spec.base_commit,
            sha256=replay.patch_sha256,
            size_bytes=len(body),
            changed_paths=facts.changed_paths,
            lines_added=facts.lines_added,
            lines_removed=facts.lines_removed,
            has_binary=facts.has_binary,
            origin="replayed",
        )
        run = AgentRun(
            experiment_id=self.experiment_id,
            candidate_id=name,
            adapter="replay",
            duration_seconds=round(time.monotonic() - started, 3),
            notes=f"Replayed {source}. No coding agent worked on this fix in this run.",
        )
        self._keep("patch", f"{name}.patch", "text/x-diff", body)
        with self._store.tx() as tx:
            tx.save_patch(patch)
            tx.add_agent_run(run)
            tx.update_timeline(
                candidate.timeline_id,
                to=CandidateState.PATCH_READY,
                patch_id=patch.patch_id,
                agent_run_id=run.agent_run_id,
            )
        candidate.patch, candidate.body = patch, body

    async def _implement_one(self, candidate: _Candidate, ref: SandboxRef) -> None:
        name = candidate.hypothesis.candidate_id
        with self._store.tx() as tx:
            tx.update_timeline(candidate.timeline_id, to=CandidateState.IMPLEMENTING)
            tx.event(
                self.experiment_id,
                EventType.WORKER_STARTED,
                f"{self._p.agent.adapter} is working on {candidate.hypothesis.title}",
                timeline_id=candidate.timeline_id,
                candidate_id=name,
            )
        run = await self._run_agent(candidate, ref)
        problem = None
        if run.timed_out:
            problem = "the coding agent ran out of time"
        elif run.exit_code != 0:
            problem = f"the coding agent stopped with exit code {run.exit_code}"
        try:
            collected = await self._git.collect(ref, self._base, self._p.config.max_patch_bytes)
            facts = await describe(collected.body)
        except (PatchProblem, LifecycleError):
            if problem:
                raise PatchProblem(problem) from None
            raise
        patch = PatchArtifact(
            experiment_id=self.experiment_id,
            candidate_id=name,
            base_commit=self._spec.base_commit,
            sha256=sha256_bytes(collected.body),
            size_bytes=len(collected.body),
            changed_paths=facts.changed_paths,
            lines_added=facts.lines_added,
            lines_removed=facts.lines_removed,
            has_binary=facts.has_binary,
            origin="test_only" if self._p.agent.adapter == "fake" else "coding_agent",
            validation=PatchValidation(accepted=False, reasons=[problem]) if problem else None,
        )
        self._keep("patch", f"{name}.patch", "text/x-diff", collected.body)
        with self._store.tx() as tx:
            tx.save_patch(patch)
            tx.update_timeline(candidate.timeline_id, patch_id=patch.patch_id)
        if problem:
            raise PatchProblem(problem)
        self._advance(candidate.timeline_id, CandidateState.PATCH_READY)
        candidate.patch, candidate.body, candidate.tree = patch, collected.body, collected.tree

    async def _run_agent(self, candidate: _Candidate, ref: SandboxRef) -> AgentRun:
        name = candidate.hypothesis.candidate_id
        approved = self._spec.budget.per_worker_seconds
        limit = min(approved, self._p.config.worker_cap_s or approved)

        lines_left = MAX_LOG_EVENTS

        async def on_log(line: str) -> None:
            nonlocal lines_left
            lines_left -= 1
            if lines_left < 0:
                return
            with self._store.tx() as tx:
                tx.event(
                    self.experiment_id,
                    EventType.WORKER_LOG,
                    line[:4_000],
                    timeline_id=candidate.timeline_id,
                    candidate_id=name,
                )

        budget = self._spec.budget
        task = AgentTask(
            self._spec,
            candidate.hypothesis,
            timeout_s=max(1, int(limit)),
            max_model_usd=model_share(budget.max_model_usd, budget.max_candidates),
        )
        started = time.monotonic()
        with self.overlap.working():
            try:
                async with asyncio.timeout(limit):
                    run = await self._p.agent.implement(ref, task, on_log)
            except TimeoutError:
                run = AgentRun.model_validate(
                    {
                        "experiment_id": self.experiment_id,
                        "candidate_id": name,
                        "adapter": self._p.agent.adapter,
                        "timed_out": True,
                        "duration_seconds": round(time.monotonic() - started, 3),
                    }
                )
        run = run.model_copy(
            update={"notes": redact(run.notes, 8_000), "log_tail": redact(run.log_tail, 20_000)}
        )
        if run.log_tail or run.notes:
            body = f"{run.log_tail}\n\nNotes from the agent, not verified:\n{run.notes}\n"
            self._keep("log", f"{name}.log", "text/plain", body.encode())
        with self._store.tx() as tx:
            tx.add_agent_run(run)
            tx.update_timeline(candidate.timeline_id, agent_run_id=run.agent_run_id)
        return run

    async def _validate(self, candidate: _Candidate) -> None:
        patch = candidate.patch
        assert patch is not None  # noqa: S101
        name = candidate.hypothesis.candidate_id
        verdict = await asyncio.to_thread(
            self._p.evaluator.validate_patch, patch, candidate.body, self._spec
        )
        patch = candidate.patch = patch.model_copy(update={"validation": verdict})
        with self._store.tx() as tx:
            tx.save_patch(patch)
            tx.event(
                self.experiment_id,
                EventType.PATCH_READY if verdict.accepted else EventType.PATCH_REJECTED,
                "The patch was accepted for evaluation"
                if verdict.accepted
                else "The patch was refused",
                timeline_id=candidate.timeline_id,
                candidate_id=name,
                data={
                    "patch_id": patch.patch_id,
                    "sha256": patch.sha256,
                    "changed_paths": patch.changed_paths,
                    "lines_added": patch.lines_added,
                    "lines_removed": patch.lines_removed,
                    "reasons": verdict.reasons,
                },
            )
        if not verdict.accepted:
            reasons = "; ".join(verdict.reasons) or "no reason was given"
            self._reject([candidate.timeline_id], name, f"patch refused: {reasons}")

    async def _evaluate(self, candidates: list[_Candidate]) -> tuple[_Subject, list[_Subject]]:
        accepted = [
            c for c in candidates if c.patch and c.patch.validation and c.patch.validation.accepted
        ]
        control = _Subject(CONTROL, self._control.timeline_id)
        subjects = []
        with self._store.tx() as tx:
            tx.set_fact(self.experiment_id, "parallelism", self.overlap.report())
            tx.move(self.experiment_id, ExperimentState.EVALUATING)
            for candidate in accepted:
                timeline = self._new_timeline(
                    TimelineRole.EVALUATION,
                    candidate.hypothesis.candidate_id,
                    parent_id=candidate.timeline_id,
                    hypothesis_id=candidate.hypothesis.hypothesis_id,
                    patch_id=candidate.patch.patch_id if candidate.patch else None,
                )
                tx.add_timeline(timeline)
                tx.update_timeline(candidate.timeline_id, to=CandidateState.VERIFYING)
                subjects.append(
                    _Subject(candidate.hypothesis.candidate_id, timeline.timeline_id, candidate)
                )

        await self._phase([control, *subjects], self._spec.initial_cases)
        self._require_baseline(control)
        after_fixed = {s.candidate_id for s in subjects if s.standing}

        explored = await self._counterexamples([control, *subjects])
        if explored:
            self._announce_counterexamples(subjects, after_fixed, explored)

        for subject in (control, *subjects):
            await self._put_away(subject)
        finalists = [s for s in subjects if s.standing]
        if finalists:
            heldout = self._p.evaluator.heldout_cases()
            if any(c.origin is not CaseOrigin.HELDOUT for c in heldout):
                raise Inconclusive("the held-out suite contains a case of another origin")
            with self._store.tx() as tx:
                for case in heldout:
                    tx.add_case(self.experiment_id, case)
            await self._phase([control, *finalists], heldout, last=True)
        return control, subjects

    def _require_baseline(self, control: _Subject) -> None:
        if control.infrastructure:
            raise Inconclusive(f"the baseline could not be measured: {control.infrastructure}")
        if not any(r.verdict in (Verdict.PASS, Verdict.FAIL) for r in control.results):
            raise Inconclusive("the baseline gave no usable result, so nothing can be compared")

    async def _phase(
        self, subjects: Sequence[_Subject], cases: Sequence[WorkloadCase], *, last: bool = False
    ) -> None:
        """Measure every subject. Those with an open fork go first, because others wait for it."""
        todo = sorted((s for s in subjects if s.measurable), key=lambda s: s.fork is None)
        waiting = {s.candidate_id for s in todo if s.fork is None}
        async with asyncio.TaskGroup() as group:
            for subject in todo:
                group.create_task(self._measure(subject, cases, waiting, last))

    async def _measure(
        self, subject: _Subject, cases: Sequence[WorkloadCase], waiting: set[str], last: bool
    ) -> None:
        """Run cases on a fork of the checkpoint. Every trial starts from the clean fixture.

        The fork stays open for the next phase only if nobody needs its slot.
        """
        try:
            async with self._evaluations:
                ref = subject.fork or await self._bench(subject)
                waiting.discard(subject.candidate_id)
                await self._run_cases(subject, ref, cases)
        except PatchProblem as exc:
            subject.refused = _reason(exc)
        except Exception as exc:
            subject.infrastructure = _reason(exc)
            if not isinstance(exc, LifecycleError | NoCapacity):
                log.warning("evaluation of %s failed", subject.candidate_id, exc_info=exc)
        waiting.discard(subject.candidate_id)
        if last or not subject.measurable or self.slots.free < len(waiting):
            await self._put_away(subject)

    async def _bench(self, subject: _Subject) -> SandboxRef:
        """A new fork holding exactly what is to be measured."""
        self._start_measuring(subject)
        role = "evaluation" if subject.candidate else "control"
        ref = subject.fork = await self._open_fork(role, subject.timeline_id)
        if subject.candidate:
            await self._apply(subject.candidate, ref)
        self._now_verifying(subject)
        return ref

    async def _put_away(self, subject: _Subject) -> None:
        ref, subject.fork = subject.fork, None
        if ref is not None:
            await self._close_fork(ref.name, ref)

    def _state_of(self, timeline_id: str) -> CandidateState:
        return next(
            t.state
            for t in self._store.timelines(self.experiment_id)
            if t.timeline_id == timeline_id
        )

    def _start_measuring(self, subject: _Subject) -> None:
        if self._state_of(subject.timeline_id) is CandidateState.QUEUED:
            self._advance(subject.timeline_id, CandidateState.PROVISIONING, started_at=utcnow())

    def _now_verifying(self, subject: _Subject) -> None:
        if self._state_of(subject.timeline_id) is CandidateState.PROVISIONING:
            self._advance(subject.timeline_id, CandidateState.VERIFYING)

    async def _apply(self, candidate: _Candidate, ref: SandboxRef) -> None:
        tree = await self._git.apply(ref, candidate.body, self._base)
        if candidate.tree and tree != candidate.tree:
            raise PatchProblem("the patch did not reproduce the tree it was taken from")
        digest = candidate.evaluated_digest = await with_retries(
            lambda: self._p.templates.tree_digest(ref), self._p.config
        )
        validation = candidate.patch.validation if candidate.patch else None
        if validation and validation.applied_tree_sha256 not in (None, digest):
            raise LifecycleError("the fork does not hold the source that was validated")
        with self._store.tx() as tx:
            key = f"evaluated_tree:{candidate.hypothesis.candidate_id}"
            tx.set_fact(self.experiment_id, key, {"git_tree": tree, "tree_sha256": digest})

    async def _run_cases(
        self, subject: _Subject, ref: SandboxRef, cases: Sequence[WorkloadCase]
    ) -> None:
        known = {c.case_id: c.origin for c in cases}

        async def on_result(result: CaseResult) -> None:
            self._check_result(subject, result, known)
            with self._store.tx() as tx:
                if not tx.add_result(result):
                    return
                broken = [i.invariant.value for i in result.invariants if i.verdict is Verdict.FAIL]
                tx.event(
                    self.experiment_id,
                    EventType.CASE_COMPLETED,
                    f"{subject.candidate_id}: {result.case_id} {result.verdict.value}",
                    timeline_id=subject.timeline_id,
                    candidate_id=subject.candidate_id,
                    data={
                        "result_id": result.result_id,
                        "case_id": result.case_id,
                        "origin": result.origin.value,
                        "trial": result.trial,
                        "verdict": result.verdict.value,
                        "broken_invariants": broken,
                    },
                )
            subject.results.append(result)

        returned = await self._p.evaluator.evaluate(
            spec=self._spec,
            timeline_id=subject.timeline_id,
            candidate_id=subject.candidate_id,
            sandbox=ref,
            cases=cases,
            on_result=on_result,
        )
        for result in returned:
            await on_result(result)
        missing = set(known) - {r.case_id for r in subject.results}
        if missing:
            raise LifecycleError(f"no result for {', '.join(sorted(missing))}")

    def _check_result(
        self, subject: _Subject, result: CaseResult, known: dict[str, CaseOrigin]
    ) -> None:
        assert self._template is not None  # noqa: S101
        tree = self._template.source_tree_sha256
        if subject.candidate:
            tree = subject.candidate.evaluated_digest
        wrong = [
            name
            for name, ok in (
                ("experiment", result.experiment_id == self.experiment_id),
                ("candidate", result.candidate_id == subject.candidate_id),
                ("timeline", result.timeline_id == subject.timeline_id),
                ("case", known.get(result.case_id) is result.origin),
                ("mode", result.mode is self._spec.mode),
                ("fixture", result.fixture_digest == self._spec.fixture_digest),
                ("evaluator version", result.evaluator_version == self._spec.evaluator_version),
                ("source tree", result.source_tree_sha256 == tree or _claims_nothing(result)),
            )
            if not ok
        ]
        if wrong:
            raise LifecycleError(f"a result has the wrong {', '.join(wrong)}")

    async def _counterexamples(self, subjects: Sequence[_Subject]) -> list[WorkloadCase]:
        results = [r for s in subjects for r in s.results]
        matches = await self._recall(results)
        proposed = self._p.evaluator.propose_counterexamples(self._spec, results, matches)
        taken = {c.case_id for c in self._spec.initial_cases}
        cases: list[WorkloadCase] = []
        for raw in proposed:
            case = WorkloadCase.model_validate(raw.model_dump())
            if case.origin not in (CaseOrigin.MEMORY, CaseOrigin.GENERATED):
                raise Inconclusive("a proposed case claims to be part of the approved plan")
            if case.case_id not in taken and len(cases) < self._p.config.max_counterexamples:
                taken.add(case.case_id)
                cases.append(case)
        if not cases:
            return []
        with self._store.tx() as tx:
            for case in cases:
                tx.add_case(self.experiment_id, case)
                tx.event(
                    self.experiment_id,
                    EventType.COUNTEREXAMPLE_PROPOSED,
                    case.title,
                    data={"case_id": case.case_id, "origin": case.origin.value},
                )
        await self._phase(subjects, cases)
        self._require_baseline(subjects[0])
        return cases

    async def _recall(self, results: Sequence[CaseResult]) -> list[FailureMatch]:
        if self._p.memory is None:
            return []
        broken = {i.invariant.value for r in results for i in r.invariants if i.verdict == "fail"}
        text = " ".join(
            [self._spec.goal, *(h.title for h in self._spec.hypotheses), *sorted(broken)]
        )
        try:
            async with asyncio.timeout(30):
                matches = await self._p.memory.search(self._spec.project_id, text)
        except Exception as exc:
            log.warning("failure memory could not be searched: %s", type(exc).__name__)
            return []
        usable = [m for m in matches if m.record.verified]
        if usable:
            with self._store.tx() as tx:
                record_matches(self._store, tx, self.experiment_id, usable)
        return usable

    def _announce_counterexamples(
        self, subjects: Sequence[_Subject], after_fixed: set[str], cases: Sequence[WorkloadCase]
    ) -> None:
        with self._store.tx() as tx:
            for case in cases:
                broken = [
                    s.candidate_id
                    for s in subjects
                    if s.candidate_id in after_fixed
                    and any(
                        r.case_id == case.case_id and r.verdict is Verdict.FAIL for r in s.results
                    )
                ]
                if broken:
                    tx.event(
                        self.experiment_id,
                        EventType.COUNTEREXAMPLE_DISCOVERED,
                        f"{', '.join(broken)} passed every fixed case and failed {case.case_id}",
                        data={
                            "case_id": case.case_id,
                            "origin": case.origin.value,
                            "candidate_ids": broken,
                        },
                    )

    async def _decide(
        self, control: _Subject, candidates: list[_Candidate], subjects: list[_Subject]
    ) -> ExperimentState:
        assert self._template is not None  # noqa: S101
        with self._store.tx() as tx:
            tx.move(self.experiment_id, ExperimentState.DECIDING)
        await self._check_template_unchanged(self._template)

        results = self._store.results(self.experiment_id)
        patches = {p.candidate_id: p for p in self._store.patches(self.experiment_id)}
        generated = self._store.view(self.experiment_id).generated_cases
        decision = self._p.evaluator.decide(self._spec, results, patches, generated)
        self._check_decision(decision, patches)
        untested = {
            c.hypothesis.candidate_id: c.infrastructure for c in candidates if c.infrastructure
        }
        untested |= {s.candidate_id: s.infrastructure for s in subjects if s.infrastructure}
        limits = [f"{k} was not fully tested: {v}" for k, v in untested.items()]
        decision = decision.model_copy(
            update={"coverage_limits": [*decision.coverage_limits, *limits]}
        )
        if untested and decision.outcome is DecisionOutcome.NO_WINNER:
            # Nobody qualified, but not everybody was tested, so "no winner" would claim too much.
            note = f" Not fully tested: {', '.join(untested)}."
            decision = decision.model_copy(
                update={
                    "outcome": DecisionOutcome.INCONCLUSIVE,
                    "explanation": (decision.explanation + note)[:4_000],
                }
            )
        self._record_decision(decision, control, subjects)
        await self._remember(results)
        return (
            ExperimentState.INCONCLUSIVE
            if decision.outcome is DecisionOutcome.INCONCLUSIVE
            else ExperimentState.COMPLETED
        )

    async def _check_template_unchanged(self, template: PreparedTemplate) -> None:
        try:
            after: str | None = await self._template_digest(template)
        except LifecycleError:
            after = None
        with self._store.tx() as tx:
            tx.set_fact(self.experiment_id, "template_tree_after", after)
        if after is None:
            raise Inconclusive("the template could not be checked at the end")
        if after != template.source_tree_sha256:
            raise Inconclusive("the template changed during the experiment")

    def _check_decision(self, decision: Decision, patches: dict[str, PatchArtifact]) -> None:
        def refuse(why: str) -> NoReturn:
            raise Inconclusive(f"the evaluator's decision is not consistent: {why}")

        if decision.experiment_id != self.experiment_id or decision.mode is not self._spec.mode:
            refuse("it belongs to another experiment")
        named = decision.recommended_candidate
        for candidate_id in filter(None, [named, *decision.tied_candidates]):
            patch = patches.get(candidate_id)
            if patch is None or patch.validation is None or not patch.validation.accepted:
                refuse(f"{candidate_id} has no accepted patch")
        if named and decision.recommended_patch_id != patches[named].patch_id:
            refuse("it names a different patch")

    def _record_decision(
        self, decision: Decision, control: _Subject, subjects: Sequence[_Subject]
    ) -> None:
        summaries = {s.candidate_id: s for s in (decision.baseline, *decision.candidates)}
        with self._store.tx() as tx:
            tx.save_decision(decision)
            for subject in (control, *subjects):
                summary = summaries.get(subject.candidate_id)
                timelines = [subject.timeline_id]
                if subject.candidate:
                    timelines.append(subject.candidate.timeline_id)
                reasons = "; ".join(summary.rejection_reasons) if summary else ""
                error: str | None = None
                if subject.infrastructure:
                    to, error = CandidateState.ERROR, subject.infrastructure
                elif summary and summary.gate_verdict is Verdict.INFRA_ERROR:
                    to, error = CandidateState.ERROR, reasons or "it could not be measured"
                elif subject.candidate is None:
                    to = CandidateState.MEASURED
                elif summary and summary.qualified:
                    to = CandidateState.QUALIFIED
                else:
                    to = CandidateState.REJECTED
                    error = subject.refused or reasons or "it did not qualify"
                for timeline_id in timelines:
                    tx.update_timeline(timeline_id, to=to, error=error)
                if subject.candidate and to is not CandidateState.ERROR:
                    tx.event(
                        self.experiment_id,
                        EventType.CANDIDATE_QUALIFIED
                        if to is CandidateState.QUALIFIED
                        else EventType.CANDIDATE_REJECTED,
                        error or "Every required check passed",
                        timeline_id=subject.timeline_id,
                        candidate_id=subject.candidate_id,
                    )
            tx.event(
                self.experiment_id,
                EventType.DECISION_READY,
                decision.explanation,
                data={
                    "outcome": decision.outcome.value,
                    "recommended_candidate": decision.recommended_candidate,
                    "tied_candidates": decision.tied_candidates,
                    "counterexample_found": decision.counterexample_found,
                },
            )

    async def _remember(self, results: Sequence[CaseResult]) -> None:
        """Save what the evaluator saw fail. Held-out cases stay out, or they would leak."""
        if self._p.memory is None:
            return
        cases: dict[str, WorkloadCase] = {
            c.case_id: c
            for c in (*self._spec.initial_cases, *self._store.cases(self.experiment_id))
        }
        designs = {h.candidate_id: f"{h.title}: {h.approach}" for h in self._spec.hypotheses}
        seen: set[tuple[str, str, str]] = set()
        saved = 0
        for result in results:
            case = cases[result.case_id]
            if result.verdict is not Verdict.FAIL or case.origin is CaseOrigin.HELDOUT:
                continue
            for broken in result.invariants:
                key = (result.candidate_id, result.case_id, broken.invariant.value)
                if broken.verdict is not Verdict.FAIL or key in seen:
                    continue
                seen.add(key)
                record = FailureRecord(
                    project_id=self._spec.project_id,
                    description=f"{case.title}: {broken.invariant.value.replace('_', ' ')} broken",
                    architecture=designs.get(result.candidate_id, "the unchanged baseline")[:500],
                    scenario=case.params,
                    case_id=case.case_id,
                    result_id=result.result_id,
                    experiment_id=self.experiment_id,
                    candidate_id=result.candidate_id,
                    invariant=broken.invariant,
                    observed=broken.observed[:1_000],
                    verified=True,
                    mode=self._spec.mode,
                )
                try:
                    async with asyncio.timeout(30):
                        await self._p.memory.save(record)
                    saved += 1
                except Exception as exc:
                    log.warning("a failure could not be remembered: %s", type(exc).__name__)
        with self._store.tx() as tx:
            tx.set_fact(
                self.experiment_id, "failures_remembered", {"saved": saved, "found": len(seen)}
            )


def record_matches(
    store: Store, tx: Tx, experiment_id: str, matches: Sequence[FailureMatch]
) -> None:
    kept = {m["record"]["failure_id"]: m for m in store.facts(experiment_id).get("memory", [])}
    kept |= {m.record.failure_id: m.model_dump(mode="json") for m in matches}
    tx.set_fact(experiment_id, "memory", list(kept.values()))
    tx.event(
        experiment_id,
        EventType.MEMORY_MATCHED,
        f"{len(matches)} earlier failures look related",
        data={
            "matches": [
                {
                    "failure_id": m.record.failure_id,
                    "experiment_id": m.record.experiment_id,
                    "case_id": m.record.case_id,
                    "match_type": m.match_type,
                    "score": m.score,
                    "reason": m.reason,
                }
                for m in matches
            ]
        },
    )
