from __future__ import annotations

import asyncio
import hmac
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from ..artifacts.demo import (
    NotPublishable,
    build_demo_report,
    read_demo_report,
    write_demo_report,
)
from ..artifacts.files import ArtifactError, ArtifactFiles
from ..artifacts.title import Record, read_title, title_view, write_title
from ..contracts.interfaces import (
    CodingAgent,
    EngineError,
    Evaluator,
    FailureMemory,
    IssueSource,
    LifecycleProvider,
    PlanModel,
    TemplateBuilder,
)
from ..contracts.models import (
    CANDIDATE_TRANSITIONS,
    TERMINAL_EXPERIMENT_STATES,
    Approval,
    ArtifactRef,
    BoutRequest,
    CandidateState,
    Capability,
    Challenge,
    Champion,
    ComparisonView,
    ConnectorEvidence,
    DemoReport,
    Event,
    EventType,
    ExecutionMode,
    ExperimentSpec,
    ExperimentState,
    ExperimentView,
    FailureMatch,
    FailureRecord,
    Hypothesis,
    IssueRef,
    PlanRequest,
    Project,
    ProjectCreate,
    Replay,
    TitleView,
    utcnow,
)
from ..memory.local import LocalFailureMemory
from ..planner.planner import (
    CHALLENGED_BY,
    ModelBudgetError,
    NoPlanModel,
    Planner,
    PlannerError,
    challenger_from,
)
from ..planner.profile import ApprovedRequirement, TargetProfile
from ..planner.prompt import Tried
from ..security.hashing import spec_digest
from ..security.redact import redact
from .config import EngineConfig
from .evidence import NotReplayable, keep_evidence, recorded_patch
from .pipeline import ExperimentRun, PipelineParts, record_matches
from .sandboxes import Janitor
from .store import DuplicateKey, InvalidTransition, NotFound, Store, brief

log = logging.getLogger("lastfix.orchestrator")

ACTIVE_STATES = frozenset(
    {
        ExperimentState.PREPARING,
        ExperimentState.CHECKPOINTED,
        ExperimentState.RUNNING,
        ExperimentState.EVALUATING,
        ExperimentState.DECIDING,
    }
)

MOST_TRIED = 12
CHALLENGE_WINDOW = timedelta(hours=24)

CapabilityProvider = Callable[[], Awaitable[list[Capability]]]
RequirementProvider = Callable[[Project], Awaitable[Sequence[ApprovedRequirement]]]
Exporter = Callable[
    [ExperimentView, Sequence[tuple[ArtifactRef, bytes]]], Awaitable[list[ConnectorEvidence]]
]


@dataclass(frozen=True, slots=True)
class EngineParts:
    """Everything the engine is given. What is None is reported as missing, never imitated."""

    lifecycle: LifecycleProvider
    templates: TemplateBuilder
    evaluator: Evaluator
    profile: TargetProfile
    plan_model: PlanModel | None = None
    agent: CodingAgent | None = None
    issues: IssueSource | None = None
    memory: FailureMemory | None = None
    capabilities: CapabilityProvider | None = None
    requirements: RequirementProvider | None = None
    exporter: Exporter | None = None
    config: EngineConfig = field(default_factory=EngineConfig)


class LastFixEngine:
    """Implements `contracts.interfaces.Engine`. Call `start` once before serving requests."""

    def __init__(self, store: Store, data_dir: Path, parts: EngineParts) -> None:
        self.store = store
        self.mode: ExecutionMode = parts.lifecycle.mode
        self._parts = parts
        self._files = ArtifactFiles(data_dir / "artifacts")
        self._demo_path = data_dir / "public" / "demo.json"
        self._title_path = data_dir / "public" / "title.json"
        self._memory = parts.memory or LocalFailureMemory(store, self.mode)
        self._planner = Planner(parts.plan_model, parts.profile, parts.evaluator)
        self._janitor = Janitor(store, parts.lifecycle, parts.config)
        self._runs: dict[str, tuple[ExperimentRun, asyncio.Task[None]]] = {}
        self._started = False

    async def start(self) -> None:
        """Settle whatever an earlier process left behind, then accept work."""
        interrupted = self.store.experiments_in(ACTIVE_STATES)
        for experiment_id in interrupted:
            await self._settle_interrupted(experiment_id)
        for experiment_id in self.store.experiments_with_leftovers():
            if experiment_id not in interrupted:
                await self._janitor.sweep_and_record(experiment_id)
        self._started = True

    async def _settle_interrupted(self, experiment_id: str) -> None:
        state = self.store.state(experiment_id)
        reason = f"interrupted: the controller stopped while the experiment was {state.value}"
        with self.store.tx() as tx:
            for timeline in self.store.timelines(experiment_id):
                if CANDIDATE_TRANSITIONS[timeline.state]:
                    tx.update_timeline(timeline.timeline_id, to=CandidateState.ERROR, error=reason)
        try:
            keep_evidence(self.store, self._files, experiment_id, reason)
        except Exception:
            log.exception("evidence of %s could not be stored", experiment_id)
        await self._janitor.sweep_and_record(experiment_id)
        with self.store.tx() as tx:
            tx.event(experiment_id, EventType.EXPERIMENT_FAILED, reason)
            tx.move(experiment_id, ExperimentState.FAILED, error=reason)

    async def close(self) -> None:
        """Stop running experiments, clean up after them and release the database."""
        self._started = False
        tasks = []
        for run, task in list(self._runs.values()):
            run.stop("shutdown")
            tasks.append(task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.store.close()

    async def join(self, experiment_id: str) -> None:
        """Wait until a running experiment has been wrapped up."""
        running = self._runs.get(experiment_id)
        if running is not None:
            await asyncio.wait({running[1]})

    def record_evidence(
        self, evidence: ConnectorEvidence, experiment_id: str | None = None
    ) -> None:
        """Connectors report every real call here."""
        with self.store.tx() as tx:
            tx.save_evidence(evidence, experiment_id)

    async def create_project(self, owner_id: str, body: ProjectCreate) -> Project:
        project = Project(owner_id=owner_id, **body.model_dump())
        with self.store.tx() as tx:
            tx.add_project(project)
        return project

    async def get_project(self, project_id: str) -> Project:
        try:
            return self.store.project(project_id)
        except NotFound as exc:
            raise EngineError("not_found", "No such project.", 404) from exc

    async def list_projects(self) -> list[Project]:
        return self.store.projects()

    async def import_issue(self, project_id: str, number: int) -> IssueRef:
        project = await self.get_project(project_id)
        if self._parts.issues is None:
            raise EngineError("github_unavailable", "No issue source is connected.", 409)
        try:
            issue = await self._parts.issues.fetch_issue(
                project.repo_owner, project.repo_name, number
            )
        except EngineError:
            raise
        except Exception as exc:
            log.warning("issue import failed: %s", type(exc).__name__)
            raise EngineError("issue_import_failed", "The issue could not be read.", 502) from exc
        wanted = (project.repo_owner.lower(), project.repo_name.lower(), number)
        if (issue.repo_owner.lower(), issue.repo_name.lower(), issue.number) != wanted:
            raise EngineError(
                "issue_mismatch", "The source answered with a different issue or repository.", 502
            )
        with self.store.tx() as tx:
            tx.save_issue(project_id, issue)
        return issue

    async def plan(self, body: PlanRequest) -> ExperimentView:
        project = await self.get_project(body.project_id)
        _require_two_sandboxes(body)
        try:
            self._planner.check_budget(body)
        except PlannerError as exc:
            raise _planner_error(exc) from exc
        issue, matches, requirements = await self._background(project, body)
        try:
            spec = await self._planner.draft(
                project=project,
                request=body,
                mode=self.mode,
                issue=issue,
                requirements=requirements,
                memory=matches,
            )
        except PlannerError as exc:
            raise _planner_error(exc) from exc
        return self._save_plan(spec, matches)

    async def _background(
        self, project: Project, body: PlanRequest
    ) -> tuple[IssueRef | None, list[FailureMatch], Sequence[ApprovedRequirement]]:
        """What a planning model may read beside the goal."""
        issue = await self._issue(project, body.issue_number)
        text = " ".join([body.goal, issue.title if issue else "", issue.body if issue else ""])
        matches = await self._search(project.project_id, text)
        requirements: Sequence[ApprovedRequirement] = ()
        if self._parts.requirements is not None:
            requirements = await self._parts.requirements(project)
        return issue, matches, requirements

    async def _issue(self, project: Project, number: int | None) -> IssueRef | None:
        if number is None:
            return None
        known = self.store.issue(project.project_id, number)
        return known or await self.import_issue(project.project_id, number)

    def _save_plan(
        self, spec: ExperimentSpec, matches: Sequence[FailureMatch], challenge_id: str | None = None
    ) -> ExperimentView:
        experiment_id, issue = spec.experiment_id, spec.issue
        with self.store.tx() as tx:
            tx.add_experiment(spec)
            if challenge_id is not None:
                tx.settle_challenge(challenge_id, "planned", experiment_id)
            if issue is not None and issue.evidence_id:
                evidence = self.store.evidence_by_id(issue.evidence_id)
                if evidence is not None:
                    tx.save_evidence(evidence, experiment_id)
                    tx.event(
                        experiment_id,
                        EventType.CONNECTOR_COMPLETED,
                        f"Issue #{issue.number} was imported",
                        data=evidence.model_dump(mode="json"),
                    )
            if matches:
                record_matches(self.store, tx, experiment_id, matches)
            tx.event(
                experiment_id,
                EventType.PLAN_READY,
                "The plan is ready for approval",
                data={
                    "spec_sha256": spec_digest(spec),
                    "candidates": [h.candidate_id for h in spec.hypotheses],
                    "planner_model": spec.planner_model,
                },
            )
            tx.move(experiment_id, ExperimentState.APPROVAL_REQUIRED)
        return self.store.view(experiment_id)

    async def title(self) -> TitleView:
        """Worked out from the database each time, so it cannot disagree with the results."""
        ids = self.store.experiment_ids()
        return title_view(
            [
                Record(
                    view, [*view.spec.initial_cases, *self.store.cases(i)], self.store.results(i)
                )
                for i in ids
                if (view := self.store.view(i)).decision is not None
            ]
        )

    async def published_title(self) -> TitleView | None:
        return await asyncio.to_thread(read_title, self._title_path)

    async def publish_title(self, *, confirm: bool, allow_fake: bool = False) -> TitleView:
        """Replace the public title. Nothing in Last Fix Standing calls this on its own."""
        view = await self.title()
        try:
            write_title(view, self._title_path, confirm=confirm, allow_fake=allow_fake)
        except NotPublishable as exc:
            raise EngineError("not_publishable", str(exc), 409) from exc
        return view

    async def add_challenge(self, text: str, name: str | None) -> Challenge:
        """Queues one sentence and does nothing else with it."""
        challenge = Challenge(
            text=brief(text, 400),
            name=brief(name, 40) if name else None,
            state="waiting",
            experiment_id=None,
        )
        limit = self._parts.config.challenges_per_day
        with self.store.tx() as tx:
            queued = tx.add_challenge(challenge, since=utcnow() - CHALLENGE_WINDOW, limit=limit)
        if not queued:
            raise EngineError(
                "challenges_full", "Enough challenges came in today. Try again tomorrow.", 429
            )
        return challenge

    async def list_challenges(self) -> list[Challenge]:
        return self.store.challenges()

    def _waiting_challenge(self, challenge_id: str) -> Challenge:
        try:
            challenge = self.store.challenge(challenge_id)
        except NotFound as exc:
            raise EngineError("not_found", "No such challenge.", 404) from exc
        if challenge.state != "waiting":
            raise _answered()
        return challenge

    async def decline_challenge(self, challenge_id: str) -> Challenge:
        self._waiting_challenge(challenge_id)
        with self.store.tx() as tx:
            tx.settle_challenge(challenge_id, "declined")
        return self.store.challenge(challenge_id)

    async def plan_challenge(self, challenge_id: str, body: BoutRequest) -> ExperimentView:
        """The champion against a visitor's sentence. No model is asked to write this plan."""
        challenge = self._waiting_challenge(challenge_id)
        project, champion, request = await self._bout(body)
        issue = await self._issue(project, body.issue_number)
        rival = challenger_from(challenge.text, {"control", champion.candidate_id})
        spec = self._planner.spec(
            project=project,
            request=request,
            mode=self.mode,
            issue=issue,
            hypotheses=[champion, rival],
            planner_model=CHALLENGED_BY,
        )
        try:
            return self._save_plan(spec, (), challenge_id)
        except InvalidTransition as exc:
            raise _answered() from exc

    async def plan_defence(self, body: BoutRequest) -> ExperimentView:
        """The champion against one new design from the planning model."""
        project, champion, request = await self._bout(body)
        try:
            self._planner.check_budget(request)
        except PlannerError as exc:
            raise _planner_error(exc) from exc
        issue, matches, requirements = await self._background(project, request)
        try:
            rival, model = await self._planner.challenger(
                request=request,
                champion=champion,
                tried=self._measured_designs(champion),
                issue=issue,
                requirements=requirements,
                memory=matches,
            )
        except PlannerError as exc:
            raise _planner_error(exc) from exc
        spec = self._planner.spec(
            project=project,
            request=request,
            mode=self.mode,
            issue=issue,
            hypotheses=[champion, rival],
            planner_model=model,
        )
        return self._save_plan(spec, matches)

    async def _bout(self, body: BoutRequest) -> tuple[Project, Hypothesis, PlanRequest]:
        """Refuses early whatever would keep this bout from being run."""
        project = await self.get_project(body.project_id)
        champion = (await self.title()).champion
        if champion is None:
            raise EngineError("no_champion", "No fix holds the title yet.", 409)
        origin = self.store.view(champion.experiment_id)
        if project.allowed_revision != origin.spec.base_commit:
            raise EngineError(
                "base_commit_mismatch",
                f"The champion was written for commit {origin.spec.base_commit}, and this project "
                f"starts from {project.allowed_revision}. Use a project with the same commit.",
                409,
            )
        request = PlanRequest(
            project_id=body.project_id,
            goal=origin.spec.goal,
            issue_number=body.issue_number,
            budget=body.budget,
        )
        _require_two_sandboxes(request)
        if body.budget.max_candidates < 2:
            raise EngineError(
                "budget_too_small", "A bout needs room for the champion and a challenger.", 422
            )
        agent = self._parts.agent
        if agent is None:
            raise EngineError("no_coding_agent", "No coding agent is connected.", 409)
        if getattr(agent, "metered", True) and body.budget.max_model_usd <= 0:
            raise EngineError(
                "model_budget", "The coding agent costs money. Set a model budget first.", 422
            )
        hypothesis = self._replayed(origin, champion)
        self._require_recorded(hypothesis.replay, origin.spec.base_commit)
        return project, hypothesis, request

    @staticmethod
    def _replayed(origin: ExperimentView, champion: Champion) -> Hypothesis:
        written = next(h for h in origin.spec.hypotheses if h.candidate_id == champion.candidate_id)
        patch = next(p for p in origin.patches if p.patch_id == champion.patch_id)
        replay = written.replay or Replay.model_validate(
            {
                "experiment_id": champion.experiment_id,
                "candidate_id": champion.candidate_id,
                "patch_id": champion.patch_id,
                "patch_sha256": champion.patch_sha256,
                "origin": patch.origin,
            }
        )
        return Hypothesis.model_validate(
            {**written.model_dump(exclude={"hypothesis_id"}), "replay": replay}
        )

    def _require_recorded(self, replay: Replay | None, base_commit: str) -> None:
        if replay is None:
            return
        try:
            recorded_patch(self.store, self._files, replay, base_commit)
        except NotReplayable as exc:
            raise EngineError(exc.code, f"The champion cannot be replayed: {exc}.", 409) from exc

    def _measured_designs(self, champion: Hypothesis) -> list[Tried]:
        """Names and mechanisms only. How a fix broke may come from a held-out case."""
        seen = {champion.title}
        found: list[Tried] = []
        for experiment_id in self.store.experiment_ids():
            view = self.store.view(experiment_id)
            if view.decision is None:
                continue
            for hypothesis in view.spec.hypotheses:
                if hypothesis.title not in seen and len(found) < MOST_TRIED:
                    seen.add(hypothesis.title)
                    found.append(Tried(hypothesis.title, hypothesis.approach))
        return found

    async def _search(self, project_id: str, text: str) -> list[FailureMatch]:
        try:
            async with asyncio.timeout(30):
                return await self._memory.search(project_id, text)
        except Exception as exc:
            log.warning("failure memory could not be searched: %s", type(exc).__name__)
            return []

    async def get(self, experiment_id: str) -> ExperimentView:
        try:
            return self.store.view(experiment_id)
        except NotFound as exc:
            raise EngineError("not_found", "No such experiment.", 404) from exc

    async def list_experiments(self) -> list[ExperimentView]:
        return [self.store.view(i) for i in self.store.experiment_ids()]

    async def approve(self, experiment_id: str, owner_id: str, spec_sha256: str) -> ExperimentView:
        view = await self.get(experiment_id)
        if self.store.project(view.spec.project_id).owner_id != owner_id:
            raise EngineError("forbidden", "Only the project's owner can approve this.", 403)
        if view.state is not ExperimentState.APPROVAL_REQUIRED:
            raise EngineError("wrong_state", "This plan is not waiting for approval.", 409)
        if not hmac.compare_digest(spec_digest(view.spec), spec_sha256):
            raise EngineError(
                "digest_mismatch", "The plan is not the one you approved. Review it again.", 409
            )
        approval = Approval(
            experiment_id=experiment_id, approved_by=owner_id, spec_sha256=spec_sha256
        )
        with self.store.tx() as tx:
            tx.add_approval(approval)
            tx.event(
                experiment_id,
                EventType.PLAN_APPROVED,
                "The owner approved the plan",
                data={"spec_sha256": spec_sha256},
            )
            tx.move(experiment_id, ExperimentState.APPROVED)
        return self.store.view(experiment_id)

    async def run(self, experiment_id: str, idempotency_key: str) -> ExperimentView:
        view = await self.get(experiment_id)
        used = self.store.run_key(experiment_id)
        if used == idempotency_key:
            return view
        if used is not None:
            raise EngineError("already_started", "This experiment was already started.", 409)
        if view.state is not ExperimentState.APPROVED or view.approval is None:
            raise EngineError("wrong_state", "Approve the plan first.", 409)
        if not self._started:
            raise EngineError("not_ready", "The controller is not ready.", 503)
        agent = self._parts.agent
        if agent is None:
            raise EngineError("no_coding_agent", "No coding agent is connected.", 409)
        spec = view.spec
        if spec_digest(spec) != view.approval.spec_sha256:
            raise EngineError("digest_mismatch", "The plan changed after it was approved.", 409)
        self._require_same_setup(view)
        await self._require_champion(spec)
        if getattr(agent, "metered", True) and spec.budget.max_model_usd <= 0:
            raise EngineError(
                "model_budget", "The coding agent costs money and the plan allows none.", 409
            )
        if len(self._runs) >= self._parts.config.max_active_experiments:
            raise EngineError("busy", "Another experiment is still running.", 409)
        try:
            with self.store.tx() as tx:
                tx.add_run_key(experiment_id, idempotency_key)
                tx.move(experiment_id, ExperimentState.PREPARING)
        except DuplicateKey as exc:
            raise EngineError("key_reused", "That key belongs to another run.", 409) from exc
        run = ExperimentRun(
            PipelineParts(
                store=self.store,
                files=self._files,
                lifecycle=self._parts.lifecycle,
                templates=self._parts.templates,
                evaluator=self._parts.evaluator,
                agent=agent,
                memory=self._memory,
                config=self._parts.config,
            ),
            spec,
        )
        task = asyncio.create_task(run.execute(), name=f"experiment-{experiment_id}")
        self._runs[experiment_id] = (run, task)
        task.add_done_callback(lambda done: self._ended(experiment_id, done))
        return self.store.view(experiment_id)

    def _require_same_setup(self, view: ExperimentView) -> None:
        """The approval covers one mode, evaluator, held-out suite and fixture."""
        spec, evaluator, profile = view.spec, self._parts.evaluator, self._parts.profile
        same = (
            spec.mode is self.mode
            and spec.evaluator_version == evaluator.version
            and (spec.heldout_suite_version, spec.heldout_suite_digest)
            == evaluator.heldout_digest()
            and spec.fixture_digest == profile.fixture_digest
            and spec.lockfile_digest == profile.lockfile_digest
        )
        if not same:
            raise EngineError(
                "setup_changed", "The evaluator or setup changed since approval. Plan again.", 409
            )

    async def _require_champion(self, spec: ExperimentSpec) -> None:
        """A bout is only worth its cost while the fix it replays still holds the title."""
        for replay in filter(None, (h.replay for h in spec.hypotheses)):
            self._require_recorded(replay, spec.base_commit)
            champion = (await self.title()).champion
            if champion is None or champion.patch_sha256 != replay.patch_sha256:
                raise EngineError(
                    "champion_changed",
                    "The fix in this plan no longer holds the title. Plan again.",
                    409,
                )

    def _ended(self, experiment_id: str, task: asyncio.Task[None]) -> None:
        self._runs.pop(experiment_id, None)
        if not task.cancelled() and (exc := task.exception()) is not None:
            log.error("experiment %s could not be wrapped up", experiment_id, exc_info=exc)

    async def cancel(self, experiment_id: str) -> ExperimentView:
        view = await self.get(experiment_id)
        if view.state is ExperimentState.CANCELLED:
            return view
        if view.state in TERMINAL_EXPERIMENT_STATES:
            raise EngineError("already_finished", "This experiment has already finished.", 409)
        running = self._runs.get(experiment_id)
        if running is not None:
            if not running[0].stop("cancel"):
                raise EngineError("already_finished", "This experiment is wrapping up.", 409)
            with self.store.tx() as tx:
                tx.request_cancel(experiment_id)
            return self.store.view(experiment_id)
        try:
            with self.store.tx() as tx:
                tx.request_cancel(experiment_id)
                tx.move(experiment_id, ExperimentState.CANCELLED, "Cancelled before it ran")
        except InvalidTransition as exc:
            raise EngineError("wrong_state", "This experiment cannot be cancelled.", 409) from exc
        return self.store.view(experiment_id)

    async def events_after(self, experiment_id: str, seq: int, limit: int = 500) -> list[Event]:
        await self.get(experiment_id)
        return self.store.events_after(experiment_id, seq, max(1, min(limit, 500)))

    async def wait_for_event(self, experiment_id: str, seq: int, timeout_s: float) -> bool:
        await self.get(experiment_id)
        return await self.store.wait_for_event(experiment_id, seq, timeout_s)

    async def comparison(self, experiment_id: str) -> ComparisonView:
        view = await self.get(experiment_id)
        return ComparisonView(
            experiment_id=experiment_id,
            mode=view.spec.mode,
            objective=view.spec.objective,
            cases=[*view.spec.initial_cases, *self.store.cases(experiment_id)],
            results=self.store.results(experiment_id),
            decision=view.decision,
        )

    async def read_artifact(
        self, experiment_id: str, artifact_id: str
    ) -> tuple[ArtifactRef, bytes]:
        await self.get(experiment_id)
        try:
            ref = self.store.artifact(experiment_id, artifact_id)
        except NotFound as exc:
            raise EngineError("not_found", "No such artifact.", 404) from exc
        try:
            return ref, self._files.read(ref)
        except ArtifactError as exc:
            raise EngineError("artifact_damaged", "The stored artifact is damaged.", 500) from exc

    async def search_memory(self, project_id: str, text: str) -> list[FailureMatch]:
        await self.get_project(project_id)
        try:
            return await self._memory.search(project_id, text)
        except Exception as exc:
            log.warning("failure memory could not be searched: %s", type(exc).__name__)
            raise EngineError(
                "memory_unavailable", "Failure memory could not be searched.", 502
            ) from exc

    async def list_memory(self, project_id: str) -> list[FailureRecord]:
        await self.get_project(project_id)
        try:
            return await self._memory.list_records(project_id)
        except Exception as exc:
            log.warning("failure memory could not be listed: %s", type(exc).__name__)
            raise EngineError(
                "memory_unavailable", "Failure memory could not be listed.", 502
            ) from exc

    async def export(self, experiment_id: str) -> list[ConnectorEvidence]:
        view = await self.get(experiment_id)
        if view.state not in TERMINAL_EXPERIMENT_STATES:
            raise EngineError("wrong_state", "Only a finished experiment can be exported.", 409)
        if self._parts.exporter is None:
            raise EngineError("export_unavailable", "No export target is connected.", 409)
        bodies = [await self.read_artifact(experiment_id, a.artifact_id) for a in view.artifacts]
        try:
            receipts = await self._parts.exporter(view, bodies)
        except EngineError:
            raise
        except Exception as exc:
            log.warning("export failed: %s", type(exc).__name__)
            raise EngineError("export_failed", "The export did not finish.", 502) from exc
        with self.store.tx() as tx:
            for receipt in receipts:
                tx.save_evidence(receipt, experiment_id)
                tx.event(
                    experiment_id,
                    EventType.CONNECTOR_COMPLETED,
                    f"{receipt.provider}: {receipt.operation}",
                    data=receipt.model_dump(mode="json"),
                )
        return receipts

    async def capabilities(self) -> list[Capability]:
        return await self._parts.capabilities() if self._parts.capabilities else []

    async def latest_demo(self) -> DemoReport | None:
        return await asyncio.to_thread(read_demo_report, self._demo_path)

    async def demo_report(self, experiment_id: str, source_commit: str) -> DemoReport:
        """The sanitised copy of a finished experiment, for the owner to review."""
        view = await self.get(experiment_id)
        try:
            return build_demo_report(
                view,
                await self.comparison(experiment_id),
                self._all_events(experiment_id),
                source_commit=source_commit,
                patches={
                    a.filename: (await self.read_artifact(experiment_id, a.artifact_id))[1]
                    for a in view.artifacts
                    if a.kind == "patch"
                },
            )
        except NotPublishable as exc:
            raise EngineError("not_publishable", str(exc), 409) from exc

    async def publish_demo(
        self, experiment_id: str, source_commit: str, *, confirm: bool, allow_fake: bool = False
    ) -> DemoReport:
        """Replace the public report. Nothing in Last Fix Standing calls this on its own."""
        report = await self.demo_report(experiment_id, source_commit)
        try:
            write_demo_report(report, self._demo_path, confirm=confirm, allow_fake=allow_fake)
        except NotPublishable as exc:
            raise EngineError("not_publishable", str(exc), 409) from exc
        return report

    def _all_events(self, experiment_id: str) -> list[Event]:
        events: list[Event] = []
        while batch := self.store.events_after(
            experiment_id, events[-1].seq if events else 0, 1_000
        ):
            events += batch
        return events


def _require_two_sandboxes(body: PlanRequest) -> None:
    if body.budget.max_live_sandboxes < 2:
        raise EngineError(
            "budget_too_small", "An experiment needs a template and one more sandbox.", 422
        )


def _answered() -> EngineError:
    return EngineError("wrong_state", "This challenge was already answered.", 409)


def _planner_error(exc: PlannerError) -> EngineError:
    status = 502
    if isinstance(exc, NoPlanModel):
        status = 409
    elif isinstance(exc, ModelBudgetError):
        status = 422
    return EngineError(exc.code, redact(str(exc), 500), status)
