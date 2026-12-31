from __future__ import annotations

import secrets
import unicodedata
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

SCHEMA_VERSION: Final = "1.1.0"

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
GitSha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def utcnow() -> datetime:
    return datetime.now(UTC)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=False, use_enum_values=False)


class ExecutionMode(StrEnum):
    """Where work really ran. The UI and every export must show this value."""

    SPRITES = "sprites"
    LOCAL = "local"
    FAKE = "fake"


class ExperimentState(StrEnum):
    DRAFT = "draft"
    APPROVAL_REQUIRED = "approval_required"
    APPROVED = "approved"
    PREPARING = "preparing"
    CHECKPOINTED = "checkpointed"
    RUNNING = "running"
    EVALUATING = "evaluating"
    DECIDING = "deciding"
    COMPLETED = "completed"
    INCONCLUSIVE = "inconclusive"
    FAILED = "failed"
    CANCELLED = "cancelled"


class CandidateState(StrEnum):
    QUEUED = "queued"
    PROVISIONING = "provisioning"
    IMPLEMENTING = "implementing"
    PATCH_READY = "patch_ready"
    VERIFYING = "verifying"
    QUALIFIED = "qualified"
    REJECTED = "rejected"
    MEASURED = "measured"
    ERROR = "error"
    CANCELLED = "cancelled"


TERMINAL_EXPERIMENT_STATES = frozenset(
    {
        ExperimentState.COMPLETED,
        ExperimentState.INCONCLUSIVE,
        ExperimentState.FAILED,
        ExperimentState.CANCELLED,
    }
)

_S = ExperimentState
EXPERIMENT_TRANSITIONS: dict[ExperimentState, frozenset[ExperimentState]] = {
    _S.DRAFT: frozenset({_S.APPROVAL_REQUIRED, _S.CANCELLED, _S.FAILED}),
    _S.APPROVAL_REQUIRED: frozenset({_S.APPROVED, _S.CANCELLED}),
    _S.APPROVED: frozenset({_S.PREPARING, _S.CANCELLED}),
    _S.PREPARING: frozenset({_S.CHECKPOINTED, _S.FAILED, _S.CANCELLED}),
    _S.CHECKPOINTED: frozenset({_S.RUNNING, _S.FAILED, _S.CANCELLED}),
    _S.RUNNING: frozenset({_S.EVALUATING, _S.INCONCLUSIVE, _S.FAILED, _S.CANCELLED}),
    _S.EVALUATING: frozenset({_S.DECIDING, _S.INCONCLUSIVE, _S.FAILED, _S.CANCELLED}),
    _S.DECIDING: frozenset({_S.COMPLETED, _S.INCONCLUSIVE, _S.FAILED, _S.CANCELLED}),
    _S.COMPLETED: frozenset(),
    _S.INCONCLUSIVE: frozenset(),
    _S.FAILED: frozenset(),
    _S.CANCELLED: frozenset(),
}

_C = CandidateState
CANDIDATE_TRANSITIONS: dict[CandidateState, frozenset[CandidateState]] = {
    _C.QUEUED: frozenset({_C.PROVISIONING, _C.ERROR, _C.CANCELLED}),
    _C.PROVISIONING: frozenset({_C.IMPLEMENTING, _C.VERIFYING, _C.ERROR, _C.CANCELLED}),
    _C.IMPLEMENTING: frozenset({_C.PATCH_READY, _C.REJECTED, _C.ERROR, _C.CANCELLED}),
    _C.PATCH_READY: frozenset({_C.VERIFYING, _C.REJECTED, _C.ERROR, _C.CANCELLED}),
    _C.VERIFYING: frozenset({_C.QUALIFIED, _C.REJECTED, _C.MEASURED, _C.ERROR, _C.CANCELLED}),
    _C.QUALIFIED: frozenset(),
    _C.REJECTED: frozenset(),
    _C.MEASURED: frozenset(),
    _C.ERROR: frozenset(),
    _C.CANCELLED: frozenset(),
}


class TimelineRole(StrEnum):
    CONTROL = "control"
    CANDIDATE = "candidate"
    EVALUATION = "evaluation"


class CaseOrigin(StrEnum):
    FIXED = "fixed"
    MEMORY = "memory"
    GENERATED = "generated"
    HELDOUT = "heldout"


class Verdict(StrEnum):
    """UNKNOWN and UNSUPPORTED never count as PASS."""

    PASS = "pass"  # noqa: S105
    FAIL = "fail"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"
    INFRA_ERROR = "infra_error"


class ConnectionState(StrEnum):
    NOT_CONFIGURED = "not_configured"
    CONNECTED = "connected"
    TESTED = "tested"
    RESTRICTED = "restricted"
    FAILED = "failed"


class Project(Contract):
    project_id: str = Field(default_factory=lambda: new_id("prj"))
    owner_id: str
    repo_owner: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,39}$")]
    repo_name: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,100}$")]
    allowed_revision: GitSha
    adapter: Literal["lastdrop-http-v1"] = "lastdrop-http-v1"
    connector_identity: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class IssueRef(Contract):
    repo_owner: str
    repo_name: str
    number: Annotated[int, Field(gt=0)]
    title: Annotated[str, Field(max_length=300)]
    body: Annotated[str, Field(max_length=20_000)] = ""
    html_url: str
    state: str = "open"
    source: Literal["sprites_connector", "local_fixture"]
    evidence_id: str | None = None


class Replay(Contract):
    """An accepted patch of an earlier experiment that is measured again, byte for byte.

    `origin` says who wrote it then. In the run that replays it, no coding agent is asked.
    """

    experiment_id: str
    candidate_id: Slug
    patch_id: str
    patch_sha256: Sha256
    origin: Literal["coding_agent", "test_only"]


class Hypothesis(Contract):
    hypothesis_id: str = Field(default_factory=lambda: new_id("hyp"))
    candidate_id: Slug
    title: Annotated[str, Field(max_length=120)]
    approach: Annotated[str, Field(max_length=2_000)]
    rationale: Annotated[str, Field(max_length=2_000)]
    expected_strength: Annotated[str, Field(max_length=1_000)]
    risks: list[Annotated[str, Field(max_length=500)]] = Field(default_factory=list, max_length=8)
    differs_by: Annotated[str, Field(max_length=1_000)]
    replay: Replay | None = None


class InvariantId(StrEnum):
    STOCK_NEVER_NEGATIVE = "stock_never_negative"
    SALES_WITHIN_STOCK = "sales_within_stock"
    STOCK_RECONCILES = "stock_reconciles"
    IDEMPOTENT_REQUESTS = "idempotent_requests"
    NO_ORPHAN_ORDER = "no_orphan_order"
    CHARGES_MATCH_ORDERS = "charges_match_orders"
    RESPONSES_TRUTHFUL = "responses_truthful"


class HardConstraint(Contract):
    constraint_id: Slug
    description: Annotated[str, Field(max_length=500)]
    invariant: InvariantId
    provenance: Annotated[str, Field(max_length=500)] = "built-in"


class MetricId(StrEnum):
    P50_LATENCY_MS = "p50_latency_ms"
    P95_LATENCY_MS = "p95_latency_ms"
    THROUGHPUT_RPS = "throughput_rps"
    PATCH_LINES = "patch_lines"


class Objective(Contract):
    metric: MetricId = MetricId.P95_LATENCY_MS
    direction: Literal["minimize", "maximize"] = "minimize"
    unit: str = "ms"
    noise_floor_pct: Annotated[float, Field(ge=0, le=100)] = 10.0
    secondary: list[MetricId] = Field(default_factory=lambda: [MetricId.PATCH_LINES])


class ScenarioParams(Contract):
    """The entire vocabulary for generated scenarios. Nothing outside it can run."""

    buyers: Annotated[int, Field(ge=1, le=50)] = 20
    initial_stock: Annotated[int, Field(ge=0, le=20)] = 1
    quantity: Annotated[int, Field(ge=1, le=5)] = 1
    duplicates_per_request: Annotated[int, Field(ge=1, le=5)] = 1
    duplicate_timing: Literal["none", "concurrent", "sequential", "after_timeout"] = "none"
    server_workers: Annotated[int, Field(ge=1, le=4)] = 1
    arrival: Literal["simultaneous", "staggered", "shuffled"] = "simultaneous"
    stagger_ms: Annotated[int, Field(ge=0, le=200)] = 0
    auth_latency_ms: Annotated[int, Field(ge=0, le=1_000)] = 20
    auth_hold_for: Annotated[int, Field(ge=0, le=50)] = 0
    auth_decline_first: Annotated[int, Field(ge=0, le=50)] = 0
    auth_error_first: Annotated[int, Field(ge=0, le=50)] = 0
    restart_during_auth: bool = False

    @model_validator(mode="after")
    def _coherent(self) -> ScenarioParams:
        if (self.duplicates_per_request > 1) == (self.duplicate_timing == "none"):
            raise ValueError("duplicates_per_request and duplicate_timing must agree")
        if self.auth_hold_for > self.buyers * self.duplicates_per_request:
            raise ValueError("auth_hold_for exceeds the number of requests")
        if self.auth_decline_first + self.auth_error_first > self.buyers:
            raise ValueError("more injected authorisation failures than buyers")
        return self


class WorkloadCase(Contract):
    case_id: Slug
    title: Annotated[str, Field(max_length=120)]
    origin: CaseOrigin
    params: ScenarioParams
    seeds: Annotated[list[int], Field(min_length=1, max_length=10)]
    invariants: Annotated[list[InvariantId], Field(min_length=1)]
    latency_eligible: bool = False
    rationale: Annotated[str, Field(max_length=1_000)] = ""
    source_failure_id: str | None = None


class Budget(Contract):
    max_candidates: Annotated[int, Field(ge=1, le=3)] = 2
    max_refinement_rounds: Annotated[int, Field(ge=0, le=1)] = 0
    max_live_sandboxes: Annotated[int, Field(ge=1, le=8)] = 2
    max_concurrent_workers: Annotated[int, Field(ge=1, le=3)] = 1
    per_worker_seconds: Annotated[int, Field(ge=30, le=580)] = 300
    wall_clock_seconds: Annotated[int, Field(ge=60, le=3_600)] = 2_400
    max_model_usd: Annotated[float, Field(ge=0, le=20)] = 0.0


class ExperimentSpec(Contract):
    schema_version: Literal["1.1.0"] = SCHEMA_VERSION
    experiment_id: str = Field(default_factory=lambda: new_id("exp"))
    project_id: str
    goal: Annotated[str, Field(min_length=8, max_length=4_000)]
    issue: IssueRef | None = None
    base_commit: GitSha
    fixture_id: str
    fixture_digest: Sha256
    lockfile_digest: Sha256
    evaluator_version: str
    checkpoint_id: str | None = None
    mode: ExecutionMode
    hypotheses: Annotated[list[Hypothesis], Field(min_length=1, max_length=3)]
    objective: Objective = Field(default_factory=Objective)
    constraints: Annotated[list[HardConstraint], Field(min_length=1)]
    initial_cases: Annotated[list[WorkloadCase], Field(min_length=1)]
    heldout_suite_version: str
    heldout_suite_digest: Sha256
    trials: Annotated[int, Field(ge=1, le=10)] = 3
    allowed_paths: Annotated[list[str], Field(min_length=1)]
    forbidden_paths: list[str] = Field(default_factory=list)
    budget: Budget = Field(default_factory=Budget)
    planner_model: str | None = None
    created_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _unique(self) -> ExperimentSpec:
        ids = [h.candidate_id for h in self.hypotheses]
        if len(set(ids)) != len(ids) or "control" in ids:
            raise ValueError("candidate ids must be unique and must not be 'control'")
        if len(ids) > self.budget.max_candidates:
            raise ValueError("more hypotheses than the approved budget allows")
        if any(c.origin is not CaseOrigin.FIXED for c in self.initial_cases):
            raise ValueError("initial cases must have origin 'fixed'")
        return self

    def approval_digest_payload(self) -> dict[str, Any]:
        """`replay` counts only where it is set, so older plans keep the digest they had."""
        payload = self.model_dump(mode="json", exclude={"checkpoint_id"})
        for hypothesis in payload["hypotheses"]:
            if hypothesis["replay"] is None:
                del hypothesis["replay"]
        return payload


class Approval(Contract):
    experiment_id: str
    approved_by: str
    spec_sha256: Sha256
    approved_at: datetime = Field(default_factory=utcnow)


class SandboxRef(Contract):
    name: Slug
    sandbox_id: str
    mode: ExecutionMode
    workdir: str
    labels: list[Slug] = Field(default_factory=list)
    experiment_id: str
    role: Literal["template", "control", "candidate", "evaluation"]
    created_at: datetime = Field(default_factory=utcnow)


class CheckpointRef(Contract):
    checkpoint_id: str
    source_sandbox: Slug
    mode: ExecutionMode
    tree_sha256: Sha256 | None = None
    created_at: datetime = Field(default_factory=utcnow)


class Timeline(Contract):
    timeline_id: str = Field(default_factory=lambda: new_id("tl"))
    experiment_id: str
    parent_id: str | None = None
    role: TimelineRole
    candidate_id: str
    hypothesis_id: str | None = None
    checkpoint_id: str | None = None
    sandbox_name: str | None = None
    sandbox_id: str | None = None
    mode: ExecutionMode
    base_commit: GitSha
    state: CandidateState = CandidateState.QUEUED
    started_at: datetime | None = None
    ended_at: datetime | None = None
    patch_id: str | None = None
    agent_run_id: str | None = None
    error: str | None = None


class PatchValidation(Contract):
    accepted: bool
    reasons: list[str] = Field(default_factory=list)
    applied_tree_sha256: Sha256 | None = None


class PatchArtifact(Contract):
    patch_id: str = Field(default_factory=lambda: new_id("pat"))
    experiment_id: str
    candidate_id: str
    base_commit: GitSha
    sha256: Sha256
    size_bytes: Annotated[int, Field(ge=0)]
    changed_paths: list[str]
    lines_added: Annotated[int, Field(ge=0)]
    lines_removed: Annotated[int, Field(ge=0)]
    has_binary: bool = False
    origin: Literal["coding_agent", "test_only", "replayed"]
    validation: PatchValidation | None = None


class AgentUsage(Contract):
    """None means the provider did not report it."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None


class AgentRun(Contract):
    agent_run_id: str = Field(default_factory=lambda: new_id("run"))
    experiment_id: str
    candidate_id: str
    adapter: Literal["claude-code", "codex", "gemini-cli", "lastfix-loop", "fake", "replay"]
    model: str | None = None
    exit_code: int | None = None
    timed_out: bool = False
    duration_seconds: float
    usage: AgentUsage = Field(default_factory=AgentUsage)
    notes: Annotated[str, Field(max_length=8_000)] = ""
    log_tail: Annotated[str, Field(max_length=20_000)] = ""


class StoreState(Contract):
    """Read from the application's database and the authoriser ledger, never from its HTTP API."""

    initial_stock: int
    stock: int
    orders: list[StoreOrder]
    charges: list[StoreCharge]
    other_stock: dict[str, int] = Field(default_factory=dict)


class StoreOrder(Contract):
    order_id: str
    request_id: str
    buyer_id: str
    item_id: str
    quantity: int
    status: str


class StoreCharge(Contract):
    charge_id: str
    request_id: str
    amount_cents: int
    captured: bool


class InvariantResult(Contract):
    invariant: InvariantId
    verdict: Verdict
    expected: str
    observed: str


class LatencySummary(Contract):
    samples: Annotated[int, Field(ge=0)]
    p50_ms: float | None = None
    p95_ms: float | None = None
    max_ms: float | None = None
    low_confidence: bool = True
    values_ms: Annotated[list[float], Field(max_length=500)] = Field(default_factory=list)


class CaseResult(Contract):
    result_id: str = Field(default_factory=lambda: new_id("res"))
    experiment_id: str
    timeline_id: str
    candidate_id: str
    case_id: str
    origin: CaseOrigin
    trial: Annotated[int, Field(ge=1)]
    seed: int
    verdict: Verdict
    invariants: list[InvariantResult]
    requests_total: Annotated[int, Field(ge=0)]
    status_counts: dict[str, int] = Field(default_factory=dict)
    orders_committed: int | None = None
    final_stock: int | None = None
    charges_captured: int | None = None
    latency: LatencySummary | None = None
    duration_ms: float
    infrastructure_error: str | None = None
    evidence: list[Annotated[str, Field(max_length=1_000)]] = Field(default_factory=list)
    source_tree_sha256: Sha256 | None
    fixture_digest: Sha256
    workload_digest: Sha256
    evaluator_version: str
    mode: ExecutionMode
    started_at: datetime


class MetricValue(Contract):
    metric: MetricId
    value: float | None
    unit: str
    samples: int
    low_confidence: bool = True


class CandidateSummary(Contract):
    candidate_id: str
    qualified: bool
    gate_verdict: Verdict
    rejection_reasons: list[str] = Field(default_factory=list)
    metrics: list[MetricValue] = Field(default_factory=list)
    cases_passed: int
    cases_failed: int
    cases_other: int
    patch_id: str | None = None


class DecisionOutcome(StrEnum):
    RECOMMENDED = "recommended"
    TIE = "tie"
    NO_WINNER = "no_winner"
    INCONCLUSIVE = "inconclusive"


class Decision(Contract):
    decision_id: str = Field(default_factory=lambda: new_id("dec"))
    experiment_id: str
    outcome: DecisionOutcome
    recommended_candidate: str | None = None
    tied_candidates: list[str] = Field(default_factory=list)
    recommended_patch_id: str | None = None
    baseline: CandidateSummary
    candidates: list[CandidateSummary]
    explanation: Annotated[str, Field(max_length=4_000)]
    trade_offs: list[str] = Field(default_factory=list)
    coverage_limits: list[str] = Field(default_factory=list)
    counterexample_found: bool = False
    counterexample_case_ids: list[str] = Field(default_factory=list)
    heldout_confirmed: bool = False
    mode: ExecutionMode
    decided_at: datetime = Field(default_factory=utcnow)

    @model_validator(mode="after")
    def _winner_is_qualified(self) -> Decision:
        qualified = {c.candidate_id for c in self.candidates if c.qualified}
        if self.outcome is DecisionOutcome.RECOMMENDED:
            if self.recommended_candidate not in qualified:
                raise ValueError("the recommended candidate did not qualify")
        elif self.recommended_candidate is not None:
            raise ValueError("only a 'recommended' outcome may name a candidate")
        if not set(self.tied_candidates) <= qualified:
            raise ValueError("a tied candidate did not qualify")
        return self


class FailureRecord(Contract):
    failure_id: str = Field(default_factory=lambda: new_id("fail"))
    project_id: str
    description: Annotated[str, Field(max_length=2_000)]
    architecture: Annotated[str, Field(max_length=500)]
    scenario: ScenarioParams
    case_id: str
    result_id: str
    experiment_id: str
    candidate_id: str
    invariant: InvariantId
    observed: Annotated[str, Field(max_length=1_000)]
    verified: bool
    mode: ExecutionMode
    embedding_version: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class FailureMatch(Contract):
    record: FailureRecord
    score: float
    match_type: Literal["semantic", "structured"]
    reason: Annotated[str, Field(max_length=500)]


class ConnectorEvidence(Contract):
    evidence_id: str = Field(default_factory=lambda: new_id("evd"))
    provider: Literal["github", "box", "pinecone", "deepgram", "model"]
    operation: str
    status_code: int | None
    outcome: Literal["ok", "error"]
    resource_id: str | None = None
    response_sha256: Sha256 | None = None
    via: Literal["sprites_gateway", "test_double"]
    verified_at: datetime = Field(default_factory=utcnow)


class EventType(StrEnum):
    EXPERIMENT_CREATED = "experiment.created"
    PLAN_READY = "plan.ready"
    PLAN_APPROVED = "plan.approved"
    EXPERIMENT_STATE = "experiment.state"
    TEMPLATE_READY = "template.ready"
    CHECKPOINT_CREATED = "checkpoint.created"
    SPRITE_FORKED = "sprite.forked"
    TIMELINE_STATE = "timeline.state"
    WORKER_STARTED = "worker.started"
    WORKER_LOG = "worker.log"
    PATCH_READY = "patch.ready"
    PATCH_REJECTED = "patch.rejected"
    CASE_COMPLETED = "evaluation.case.completed"
    COUNTEREXAMPLE_PROPOSED = "counterexample.proposed"
    COUNTEREXAMPLE_DISCOVERED = "counterexample.discovered"
    CANDIDATE_REJECTED = "candidate.rejected"
    CANDIDATE_QUALIFIED = "candidate.qualified"
    DECISION_READY = "decision.ready"
    CONNECTOR_COMPLETED = "connector.completed"
    MEMORY_MATCHED = "memory.matched"
    CLEANUP_COMPLETED = "cleanup.completed"
    EXPERIMENT_FAILED = "experiment.failed"


class Event(Contract):
    schema_version: Literal["1.1.0"] = SCHEMA_VERSION
    seq: Annotated[int, Field(ge=1)]
    experiment_id: str
    type: EventType
    timeline_id: str | None = None
    candidate_id: str | None = None
    message: Annotated[str, Field(max_length=2_000)] = ""
    data: dict[str, Any] = Field(default_factory=dict)
    mode: ExecutionMode
    at: datetime = Field(default_factory=utcnow)


class ArtifactRef(Contract):
    artifact_id: str
    experiment_id: str
    kind: Literal["patch", "results", "log", "manifest", "decision", "capsule"]
    filename: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")]
    media_type: str
    size_bytes: int
    sha256: Sha256


class ExperimentView(Contract):
    spec: ExperimentSpec
    state: ExperimentState
    approval: Approval | None = None
    cancel_requested: bool = False
    timelines: list[Timeline] = Field(default_factory=list)
    patches: list[PatchArtifact] = Field(default_factory=list)
    agent_runs: list[AgentRun] = Field(default_factory=list)
    generated_cases: list[WorkloadCase] = Field(default_factory=list)
    decision: Decision | None = None
    artifacts: list[ArtifactRef] = Field(default_factory=list)
    template: SandboxRef | None = None
    checkpoint: CheckpointRef | None = None
    connector_evidence: list[ConnectorEvidence] = Field(default_factory=list)
    memory_matches: list[FailureMatch] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    last_event_seq: int = 0
    error: str | None = None


class ComparisonView(Contract):
    experiment_id: str
    mode: ExecutionMode
    objective: Objective
    cases: list[WorkloadCase]
    results: list[CaseResult]
    decision: Decision | None = None


class Capability(Contract):
    name: Literal["sprites", "github", "model", "box", "pinecone", "deepgram", "workos"]
    state: ConnectionState
    detail: Annotated[str, Field(max_length=300)] = ""


class Capabilities(Contract):
    schema_version: Literal["1.1.0"] = SCHEMA_VERSION
    mode: ExecutionMode
    owner_authenticated: bool
    can_execute: bool
    items: list[Capability]


class PatchText(Contract):
    patch_id: str
    candidate_id: str
    sha256: Sha256
    text: Annotated[str, Field(max_length=200_000)]
    redacted: bool = False


class DemoReport(Contract):
    """Public, sanitised copy of one finished experiment."""

    schema_version: Literal["1.1.0"] = SCHEMA_VERSION
    recorded_at: datetime
    source_commit: str
    is_replay: Literal[True] = True
    experiment: ExperimentView
    comparison: ComparisonView
    events: list[Event]
    patch_texts: list[PatchText] = Field(default_factory=list)


class PlanRequest(Contract):
    project_id: str
    goal: Annotated[str, Field(min_length=8, max_length=4_000)]
    issue_number: Annotated[int, Field(gt=0)] | None = None
    budget: Budget = Field(default_factory=Budget)


class ProjectCreate(Contract):
    repo_owner: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{1,39}$")]
    repo_name: Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,100}$")]
    allowed_revision: GitSha


class IssueImport(Contract):
    issue_number: Annotated[int, Field(gt=0)]


class ApproveRequest(Contract):
    spec_sha256: Sha256


class RunRequest(Contract):
    idempotency_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")]


class Champion(Contract):
    """The fix that holds the title, as recorded in the experiment that crowned it."""

    experiment_id: str
    candidate_id: str
    title: str
    patch_id: str
    patch_sha256: Sha256
    mode: ExecutionMode
    rehearsal: bool
    since: datetime
    defences: Annotated[int, Field(ge=0)]


class Bout(Contract):
    experiment_id: str
    at: datetime
    mode: ExecutionMode
    rehearsal: bool
    outcome: Literal["crowned", "defended", "dethroned", "undecided"]
    champion_before: str | None
    champion_after: str | None
    challenger: str | None


class Grave(Contract):
    """A fix that broke. The cause of death is copied from one recorded case result."""

    experiment_id: str
    candidate_id: str
    title: str
    at: datetime
    mode: ExecutionMode
    rehearsal: bool
    passed_planned: Annotated[int, Field(ge=0)]
    planned: Annotated[int, Field(ge=0)]
    case_id: str
    case_title: str
    origin: CaseOrigin
    invariant: InvariantId
    observed: str


class TitleView(Contract):
    champion: Champion | None
    bouts: Annotated[list[Bout], Field(max_length=50)]
    graves: Annotated[list[Grave], Field(max_length=50)]


def _one_line(value: Any) -> Any:
    """Without line breaks, control characters or marks that reorder what is shown."""
    if not isinstance(value, str):
        return value
    kept = (" " if c.isspace() else c for c in value)
    return " ".join(
        "".join(c for c in kept if unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Co"}).split()
    )


class ChallengeCreate(Contract):
    text: Annotated[str, BeforeValidator(_one_line), Field(min_length=20, max_length=400)]
    name: Annotated[str, BeforeValidator(_one_line), Field(min_length=1, max_length=40)] | None = (
        None
    )
    invite: Annotated[str, Field(min_length=8, max_length=64, repr=False)]


class Challenge(Contract):
    """One sentence from a visitor. It is data, and nothing happens to it until the owner acts."""

    challenge_id: str = Field(default_factory=lambda: new_id("chl"))
    text: Annotated[str, Field(max_length=400)]
    name: Annotated[str, Field(max_length=40)] | None
    at: datetime = Field(default_factory=utcnow)
    state: Literal["waiting", "planned", "declined"]
    experiment_id: str | None


class BoutRequest(Contract):
    project_id: str
    budget: Budget = Field(default_factory=Budget)
    issue_number: Annotated[int, Field(gt=0)] | None = None


class ErrorBody(Contract):
    code: str
    message: str


StoreState.model_rebuild()
