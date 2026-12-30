from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..contracts.interfaces import LifecycleError, OnResult, RuntimeFactory, TargetRuntime
from ..contracts.models import (
    CandidateSummary,
    CaseResult,
    Decision,
    ExperimentSpec,
    FailureMatch,
    PatchArtifact,
    PatchValidation,
    SandboxRef,
    Verdict,
    WorkloadCase,
    utcnow,
)
from ..security.hashing import canonical_json, sha256_bytes
from ..security.redact import redact
from . import cases as authored
from . import counterexamples, decision
from .assets import REPO_ROOT, HarnessAssets
from .authoriser import AuthoriserChannel, AuthoriserProvider, ProcessAuthoriserProvider
from .errors import ApplicationStartError, InfrastructureError
from .invariants import same_verdict, worst
from .metrics import summarise_latency
from .patches import DirectorySource, GitSource, SourceProvider, validate_patch
from .quiet import Quiet
from .runtime import LocalRuntimeFactory
from .trial import ClientFactory, Trial, TrialOutcome, plain_client
from .workload import HarnessTiming, build_trace

Item = tuple[WorkloadCase, int]

START_ATTEMPTS = 2


class LastDropEvaluator:
    """Judges patched copies of LastDrop from outside. Implements the Evaluator contract."""

    def __init__(
        self,
        runtimes: RuntimeFactory | None = None,
        authoriser: AuthoriserProvider | None = None,
        source: SourceProvider | None = None,
        *,
        assets: HarnessAssets | None = None,
        timing: HarnessTiming | None = None,
        client_factory: ClientFactory = plain_client,
        lanes: int | None = None,
    ) -> None:
        """`lanes` is how many copies of one application may be tested side by side.

        Cases that measure time always run alone.
        """
        self._assets = assets or HarnessAssets()
        self._runtimes: RuntimeFactory = runtimes or LocalRuntimeFactory(self._assets)
        self._authoriser: AuthoriserProvider = authoriser or ProcessAuthoriserProvider(self._assets)
        self._source = source or default_source(REPO_ROOT)
        self._timing = timing or HarnessTiming()
        self._client_factory = client_factory
        self._lanes = lanes or (2 if isinstance(self._runtimes, LocalRuntimeFactory) else 1)
        self._fixture = self._assets.fixture()
        self._quiet = Quiet()
        self.version = f"lastdrop-1.1.0+{self._assets.evaluator_digest()[:12]}"

    async def close(self) -> None:
        """Ends the authoriser. Call it once no evaluation is running."""
        await self._authoriser.close()

    @property
    def fixture_id(self) -> str:
        return self._fixture.fixture_id

    @property
    def fixture_digest(self) -> str:
        return self._fixture.digest

    def initial_cases(self) -> list[WorkloadCase]:
        return authored.fixed_cases()

    def heldout_digest(self) -> tuple[str, str]:
        raw, digest = self._assets.heldout()
        return raw["version"], digest

    def heldout_cases(self) -> list[WorkloadCase]:
        return authored.heldout_cases(self._assets.heldout()[0])

    def workload_digest(self, cases: Sequence[WorkloadCase]) -> str:
        """One digest for a whole suite: every request of every seed, and the harness waits."""
        digests = [build_trace(c, seed, self._timing).digest for c in cases for seed in c.seeds]
        return sha256_bytes(canonical_json(digests))

    def validate_patch(
        self, patch: PatchArtifact, body: bytes, spec: ExperimentSpec
    ) -> PatchValidation:
        return validate_patch(
            patch,
            body,
            base_commit=spec.base_commit,
            allowed=spec.allowed_paths,
            forbidden=spec.forbidden_paths,
            source=self._source,
        )

    async def evaluate(
        self,
        *,
        spec: ExperimentSpec,
        timeline_id: str,
        candidate_id: str,
        sandbox: SandboxRef,
        cases: Sequence[WorkloadCase],
        on_result: OnResult,
    ) -> list[CaseResult]:
        run = _Run(self, spec, timeline_id, candidate_id, sandbox, on_result)
        await run.all(cases)
        return run.results

    def propose_counterexamples(
        self, spec: ExperimentSpec, results: Sequence[CaseResult], memory: Sequence[FailureMatch]
    ) -> list[WorkloadCase]:
        # Exploration must not use up a held-out scenario before the confirmation run.
        reserved = [case.params for case in self.heldout_cases()]
        return counterexamples.propose(spec, results, memory, reserved)

    def summarise(
        self,
        spec: ExperimentSpec,
        candidate_id: str,
        results: Sequence[CaseResult],
        patch: PatchArtifact | None,
    ) -> CandidateSummary:
        return decision.summarise(spec, candidate_id, results, patch, self.heldout_cases())

    def decide(
        self,
        spec: ExperimentSpec,
        results: Sequence[CaseResult],
        patches: Mapping[str, PatchArtifact],
        generated: Sequence[WorkloadCase],
    ) -> Decision:
        return decision.decide(spec, results, patches, generated, self.heldout_cases())


def default_source(root: Path) -> SourceProvider:
    return GitSource(root) if (root / ".git").exists() else DirectorySource(root)


class _Run:
    """One timeline: one sandbox, one private ledger, every case and trial in order."""

    def __init__(
        self,
        owner: LastDropEvaluator,
        spec: ExperimentSpec,
        timeline_id: str,
        candidate_id: str,
        sandbox: SandboxRef,
        on_result: OnResult,
    ) -> None:
        self._owner = owner
        self._spec = spec
        self._timeline_id = timeline_id
        self._candidate_id = candidate_id
        self._sandbox = sandbox
        self._on_result = on_result
        self._build_error: str | None = None
        self._lane_error: str | None = None
        self._reporting = asyncio.Lock()
        self.results: list[CaseResult] = []

    async def all(self, cases: Sequence[WorkloadCase]) -> None:
        todo = [(case, trial) for case in cases for trial in range(1, self._spec.trials + 1)]
        timed = deque(item for item in todo if item[0].latency_eligible)
        rest = deque(item for item in todo if not item[0].latency_eligible)
        quiet_over = asyncio.Event()
        lanes = [
            asyncio.create_task(self._lane(n, timed, rest, quiet_over))
            for n in range(min(self._owner._lanes, len(todo)))
        ]
        try:
            await asyncio.gather(*lanes)
        finally:
            for lane in lanes:
                # A second cancellation would interrupt the cleanup that the first one started.
                if not lane.cancelling():
                    lane.cancel()
            await asyncio.gather(*lanes, return_exceptions=True)
        await self._fill(todo)
        order = {(case.case_id, trial): n for n, (case, trial) in enumerate(todo)}
        self.results.sort(key=lambda r: order[r.case_id, r.trial])

    async def _lane(
        self, number: int, timed: deque[Item], rest: deque[Item], quiet_over: asyncio.Event
    ) -> None:
        runtime: TargetRuntime | None = None
        try:
            if number > 0:
                await quiet_over.wait()
            async with self._owner._authoriser.open(self._sandbox) as channel:
                try:
                    runtime = await self._owner._runtimes.open(self._sandbox, channel.app_url)
                    while timed:
                        await self._trial(*timed.popleft(), runtime, channel)
                    quiet_over.set()
                    while rest:
                        await self._trial(*rest.popleft(), runtime, channel)
                finally:
                    if runtime is not None:
                        await runtime.close()
        except ApplicationStartError as exc:
            self._build_error = _short(exc)
        except (InfrastructureError, LifecycleError, OSError) as exc:
            self._lane_error = _short(exc)
        finally:
            quiet_over.set()

    async def _fill(self, todo: Sequence[Item]) -> None:
        """Accounts for every trial that no lane could run."""
        done = {(r.case_id, r.trial) for r in self.results}
        cause = None if self._build_error else self._lane_error or "the evaluation stopped early"
        for case, trial in todo:
            if (case.case_id, trial) not in done:
                outcome = self._unstarted(case, cause)
                await self._record(case, trial, outcome, None, infrastructure=cause)

    def _unstarted(self, case: WorkloadCase, infrastructure: str | None) -> TrialOutcome:
        if infrastructure is not None:
            text = f"not observed: {infrastructure}"[:500]
            return TrialOutcome(same_verdict(case.invariants, Verdict.INFRA_ERROR, text))
        text = f"{decision.BUILD_FAILURE}{self._build_error}"[:900]
        return TrialOutcome(
            same_verdict(case.invariants, Verdict.UNKNOWN, "the application did not start"),
            evidence=[text],
        )

    async def _trial(
        self,
        case: WorkloadCase,
        number: int,
        runtime: TargetRuntime,
        channel: AuthoriserChannel,
    ) -> None:
        if self._build_error is not None:
            await self._record(case, number, self._unstarted(case, None), runtime)
            return
        owner = self._owner
        infrastructure: str | None = None
        try:
            await self._start(case, runtime, channel)
            trace = build_trace(case, self._seed(case, number), owner._timing)
            async with (
                owner._client_factory(runtime) as client,
                owner._quiet.trial(timed=case.latency_eligible),
            ):
                outcome = await Trial(
                    case, trace, runtime, channel, owner._fixture, owner._timing, client
                ).run()
        except ApplicationStartError as exc:
            self._build_error = _short(exc)
            outcome = self._unstarted(case, None)
        except (InfrastructureError, LifecycleError, OSError) as exc:
            infrastructure = _short(exc)
            outcome = self._unstarted(case, infrastructure)
        finally:
            await runtime.stop()
        await self._record(case, number, outcome, runtime, infrastructure=infrastructure)

    async def _start(
        self, case: WorkloadCase, runtime: TargetRuntime, channel: AuthoriserChannel
    ) -> None:
        for attempt in range(START_ATTEMPTS):
            try:
                await channel.configure(case.params, self._owner._timing)
                await runtime.start(
                    initial_stock=case.params.initial_stock,
                    server_workers=case.params.server_workers,
                )
                return
            except (InfrastructureError, LifecycleError, OSError):
                if attempt == START_ATTEMPTS - 1:
                    raise

    def _seed(self, case: WorkloadCase, trial: int) -> int:
        return case.seeds[(trial - 1) % len(case.seeds)]

    async def _record(
        self,
        case: WorkloadCase,
        trial: int,
        outcome: TrialOutcome,
        runtime: TargetRuntime | None,
        *,
        infrastructure: str | None = None,
    ) -> None:
        state, replay = outcome.state, outcome.replay
        seed = self._seed(case, trial)
        orders = sum(o.status == "confirmed" for o in state.orders) if state else None
        charges = sum(c.captured for c in state.charges) if state else None
        latencies = replay.latencies() if case.latency_eligible else []
        result = CaseResult(
            experiment_id=self._spec.experiment_id,
            timeline_id=self._timeline_id,
            candidate_id=self._candidate_id,
            case_id=case.case_id,
            origin=case.origin,
            trial=trial,
            seed=seed,
            verdict=worst([i.verdict for i in outcome.invariants]),
            invariants=outcome.invariants,
            requests_total=len(replay.answers),
            status_counts=replay.status_counts(),
            orders_committed=orders,
            final_stock=state.stock if state else None,
            charges_captured=charges,
            latency=summarise_latency(latencies) if latencies else None,
            duration_ms=round(replay.duration_ms, 2),
            infrastructure_error=infrastructure,
            evidence=[redact(line, 1_000) for line in outcome.evidence],
            source_tree_sha256=runtime.source_tree_sha256 if runtime else None,
            fixture_digest=self._owner.fixture_digest,
            workload_digest=build_trace(case, seed, self._owner._timing).digest,
            evaluator_version=self._owner.version,
            mode=self._sandbox.mode,
            started_at=utcnow(),
        )
        async with self._reporting:
            self.results.append(result)
            await self._on_result(result)


def _short(exc: BaseException) -> str:
    return redact(str(exc) or type(exc).__name__, 600)
