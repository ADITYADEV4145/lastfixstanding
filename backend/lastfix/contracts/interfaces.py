from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from .models import (
    AgentRun,
    ArtifactRef,
    BoutRequest,
    CandidateSummary,
    Capability,
    CaseResult,
    Challenge,
    CheckpointRef,
    ComparisonView,
    ConnectorEvidence,
    Decision,
    DemoReport,
    Event,
    ExecutionMode,
    ExperimentSpec,
    ExperimentView,
    FailureMatch,
    FailureRecord,
    Hypothesis,
    IssueRef,
    PatchArtifact,
    PatchValidation,
    PlanRequest,
    Project,
    ProjectCreate,
    SandboxRef,
    StoreState,
    TitleView,
    WorkloadCase,
)


@dataclass(frozen=True, slots=True)
class ExecResult:
    exit_code: int
    stdout: bytes
    stderr: bytes
    truncated: bool = False
    timed_out: bool = False


class LifecycleError(Exception):
    code = "lifecycle_error"
    retryable = False


class SandboxNotFound(LifecycleError):
    code = "not_found"


class CapacityExceeded(LifecycleError):
    code = "capacity"


class OwnershipViolation(LifecycleError):
    code = "ownership"


class TransientLifecycleError(LifecycleError):
    code = "transient"
    retryable = True


@runtime_checkable
class LifecycleProvider(Protocol):
    """Every sandbox carries its experiment id. Destroy refuses anything not recorded here."""

    mode: ExecutionMode

    async def create(
        self, *, name: str, experiment_id: str, labels: Sequence[str]
    ) -> SandboxRef: ...

    async def exec(
        self,
        ref: SandboxRef,
        argv: Sequence[str],
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        stdin: bytes | None = None,
        timeout_s: float = 60,
        max_output_bytes: int = 1_000_000,
    ) -> ExecResult: ...

    async def put_file(
        self, ref: SandboxRef, path: str, data: bytes, mode: int = 0o644
    ) -> None: ...

    async def get_file(self, ref: SandboxRef, path: str, max_bytes: int = 5_000_000) -> bytes: ...

    async def checkpoint(self, ref: SandboxRef, comment: str) -> CheckpointRef: ...

    async def fork(
        self,
        source: SandboxRef,
        checkpoint: CheckpointRef,
        *,
        name: str,
        role: str,
        labels: Sequence[str],
    ) -> SandboxRef: ...

    async def exists(self, ref: SandboxRef) -> bool: ...

    async def stop(self, ref: SandboxRef) -> None: ...

    async def destroy(self, ref: SandboxRef) -> None: ...

    async def list_owned(self, experiment_id: str) -> list[SandboxRef]: ...


@dataclass(frozen=True, slots=True)
class PreparedTemplate:
    sandbox: SandboxRef
    checkpoint: CheckpointRef
    source_tree_sha256: str
    fixture_digest: str


class TemplateBuilder(Protocol):
    async def prepare(self, spec: ExperimentSpec) -> PreparedTemplate: ...

    async def tree_digest(self, ref: SandboxRef) -> str: ...


class TargetRuntime(Protocol):
    """One evaluated application, started from the clean fixture for each trial."""

    mode: ExecutionMode
    base_url: str
    source_tree_sha256: str

    async def start(self, *, initial_stock: int, server_workers: int) -> None: ...

    async def kill_and_restart(self) -> None: ...

    async def read_state(self) -> StoreState: ...

    async def check_route(self) -> None:
        """Raises an infrastructure error when the way to the application loses connections."""

    async def stop(self) -> None: ...

    async def close(self) -> None: ...


class RuntimeFactory(Protocol):
    async def open(self, sandbox: SandboxRef, authoriser_url: str) -> TargetRuntime: ...


OnResult = Callable[[CaseResult], Awaitable[None]]


class Evaluator(Protocol):
    version: str

    def initial_cases(self) -> list[WorkloadCase]: ...

    def heldout_digest(self) -> tuple[str, str]: ...

    def validate_patch(
        self, patch: PatchArtifact, body: bytes, spec: ExperimentSpec
    ) -> PatchValidation: ...

    async def evaluate(
        self,
        *,
        spec: ExperimentSpec,
        timeline_id: str,
        candidate_id: str,
        sandbox: SandboxRef,
        cases: Sequence[WorkloadCase],
        on_result: OnResult,
    ) -> list[CaseResult]: ...

    def propose_counterexamples(
        self, spec: ExperimentSpec, results: Sequence[CaseResult], memory: Sequence[FailureMatch]
    ) -> list[WorkloadCase]: ...

    def heldout_cases(self) -> list[WorkloadCase]: ...

    def summarise(
        self,
        spec: ExperimentSpec,
        candidate_id: str,
        results: Sequence[CaseResult],
        patch: PatchArtifact | None,
    ) -> CandidateSummary: ...

    def decide(
        self,
        spec: ExperimentSpec,
        results: Sequence[CaseResult],
        patches: Mapping[str, PatchArtifact],
        generated: Sequence[WorkloadCase],
    ) -> Decision: ...


@dataclass(frozen=True, slots=True)
class AgentTask:
    spec: ExperimentSpec
    hypothesis: Hypothesis
    timeout_s: int
    max_model_usd: float = 0.0


OnLog = Callable[[str], Awaitable[None]]


class CodingAgent(Protocol):
    """Edits the candidate checkout only. The controller collects the diff, not the agent."""

    adapter: str

    async def implement(self, sandbox: SandboxRef, task: AgentTask, on_log: OnLog) -> AgentRun: ...


class PlanModel(Protocol):
    """Returns raw text. The planner validates and repairs it."""

    model_id: str | None

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str: ...


class FailureMemory(Protocol):
    async def save(self, record: FailureRecord) -> None: ...

    async def search(self, project_id: str, text: str, limit: int = 5) -> list[FailureMatch]: ...

    async def list_records(self, project_id: str) -> list[FailureRecord]: ...


class IssueSource(Protocol):
    async def fetch_issue(self, owner: str, repo: str, number: int) -> IssueRef: ...


class EngineError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class Engine(Protocol):
    """What the HTTP layer may ask of the orchestrator. Raises EngineError for safe messages."""

    mode: ExecutionMode

    async def create_project(self, owner_id: str, body: ProjectCreate) -> Project: ...

    async def get_project(self, project_id: str) -> Project: ...

    async def list_projects(self) -> list[Project]: ...

    async def import_issue(self, project_id: str, number: int) -> IssueRef: ...

    async def plan(self, body: PlanRequest) -> ExperimentView: ...

    async def get(self, experiment_id: str) -> ExperimentView: ...

    async def list_experiments(self) -> list[ExperimentView]: ...

    async def approve(
        self, experiment_id: str, owner_id: str, spec_sha256: str
    ) -> ExperimentView: ...

    async def run(self, experiment_id: str, idempotency_key: str) -> ExperimentView: ...

    async def cancel(self, experiment_id: str) -> ExperimentView: ...

    async def events_after(self, experiment_id: str, seq: int, limit: int = 500) -> list[Event]: ...

    async def wait_for_event(self, experiment_id: str, seq: int, timeout_s: float) -> bool: ...

    async def comparison(self, experiment_id: str) -> ComparisonView: ...

    async def read_artifact(
        self, experiment_id: str, artifact_id: str
    ) -> tuple[ArtifactRef, bytes]: ...

    async def search_memory(self, project_id: str, text: str) -> list[FailureMatch]: ...

    async def list_memory(self, project_id: str) -> list[FailureRecord]: ...

    async def export(self, experiment_id: str) -> list[ConnectorEvidence]: ...

    async def capabilities(self) -> list[Capability]: ...

    async def latest_demo(self) -> DemoReport | None: ...

    async def title(self) -> TitleView: ...

    async def published_title(self) -> TitleView | None: ...

    async def add_challenge(self, text: str, name: str | None) -> Challenge: ...

    async def list_challenges(self) -> list[Challenge]: ...

    async def decline_challenge(self, challenge_id: str) -> Challenge: ...

    async def plan_challenge(self, challenge_id: str, body: BoutRequest) -> ExperimentView: ...
