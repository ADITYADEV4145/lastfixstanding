"""Puts the engine together for one mode. Everything that depends on the mode is in this file."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..connectors import ConnectorConfig, build_connectors
from ..contracts.interfaces import (
    EngineError,
    Evaluator,
    FailureMemory,
    IssueSource,
    LifecycleProvider,
    TemplateBuilder,
)
from ..contracts.models import (
    TERMINAL_EXPERIMENT_STATES,
    BoutRequest,
    Budget,
    Capability,
    ConnectionState,
    ConnectorEvidence,
    ExecutionMode,
    ExperimentState,
    ExperimentView,
    PlanRequest,
)
from ..evaluation import HarnessAssets
from ..lifecycle import (
    LocalLifecycle,
    SpritesApi,
    SpritesApiConfig,
    SpritesLifecycle,
    local_evaluator,
    local_templates,
    lockfile_digest,
    sprites_evaluator,
    sprites_templates,
)
from ..memory.local import LocalFailureMemory
from ..orchestrator.config import EngineConfig
from ..orchestrator.engine import (
    CapabilityProvider,
    EngineParts,
    Exporter,
    LastFixEngine,
    RequirementProvider,
)
from ..orchestrator.store import Store
from ..planner.planner import MAX_REPAIRS
from ..planner.profile import lastdrop_profile
from ..rehearsal import Fixes, IssueFile, RehearsalAgent, RehearsalPlanModel
from ..settings import REPO_ROOT, Mode, Settings
from ..workers.chat import RequestLog
from .awake import Awake
from .minds import Minds, SetupError, local_minds, model_hosts, sandbox_rules, sprites_minds

# A plan usually takes one request. The rest is for a repair and a busy provider.
PLANNING_REQUESTS = 4


Closer = Callable[[], Awaitable[None]]


@dataclass(slots=True)
class Composition:
    settings: Settings
    engine: LastFixEngine
    closers: list[Closer] = field(default_factory=list)
    _closed: bool = False

    async def close(self) -> None:
        """Stops running work, removes its sandboxes, then lets go of everything. Repeatable."""
        if self._closed:
            return
        self._closed = True
        try:
            await self.engine.close()
        finally:
            for closer in self.closers:
                await closer()


class LimitedEngine(LastFixEngine):
    """Refuses a plan that asks for more than the operator of this installation allows."""

    def __init__(
        self,
        store: Store,
        data_dir: Path,
        parts: EngineParts,
        limits: Settings,
        *,
        requests: RequestLog | None = None,
        awake: Awake | None = None,
    ) -> None:
        super().__init__(store, data_dir, parts)
        self._limits = limits
        self._requests = requests
        self._awake = awake
        self._plan_model = parts.plan_model

    async def plan(self, body: PlanRequest) -> ExperimentView:
        self._check_limits(body.budget)
        self._check_planner(body.budget.max_candidates)
        await self._stay_awake()
        return await super().plan(body)

    async def plan_defence(self, body: BoutRequest) -> ExperimentView:
        self._check_limits(body.budget)
        self._check_planner(1)
        await self._stay_awake()
        return await super().plan_defence(body)

    async def plan_challenge(self, challenge_id: str, body: BoutRequest) -> ExperimentView:
        if self._limits.mode is Mode.REHEARSAL:
            raise EngineError(
                "rehearsal",
                "A rehearsal has no coding agent, so it cannot write a visitor's fix. "
                "Use local or sprites mode.",
                409,
            )
        self._check_limits(body.budget)
        await self._stay_awake()
        return await super().plan_challenge(challenge_id, body)

    async def _stay_awake(self) -> None:
        if self._awake is not None:
            await self._awake.hold()

    def _check_limits(self, budget: Budget) -> None:
        limits = self._limits
        if budget.max_model_usd > limits.max_model_usd:
            raise EngineError(
                "over_limit",
                f"This installation allows ${limits.max_model_usd:g} for models. "
                "The operator can change LASTFIX_MAX_MODEL_USD.",
                422,
            )
        if budget.max_live_sandboxes > limits.max_sandboxes:
            raise EngineError(
                "over_limit",
                f"This installation allows {limits.max_sandboxes} sandboxes at once. "
                "The operator can change LASTFIX_MAX_SANDBOXES.",
                422,
            )

    def _check_planner(self, candidates: int) -> None:
        if self._limits.planner != "none" and self._plan_model is not None:
            self._check_planning()
            self._check_requests(PLANNING_REQUESTS, candidates)

    async def run(self, experiment_id: str, idempotency_key: str) -> ExperimentView:
        before = await self.get(experiment_id)
        if before.state is ExperimentState.APPROVED and self._requests is not None:
            written = [h for h in before.spec.hypotheses if h.replay is None]
            self._check_requests(0, len(written))
        view = await super().run(experiment_id, idempotency_key)
        if self._awake is not None:
            self._awake.follow(lambda: self._busy(experiment_id))
        return view

    async def close(self) -> None:
        if self._awake is not None:
            await self._awake.close()
        await super().close()

    async def _busy(self, experiment_id: str) -> bool:
        return (await self.get(experiment_id)).state not in TERMINAL_EXPERIMENT_STATES

    def _check_planning(self) -> None:
        """The model is asked before anyone approved anything, so the operator allows it apart."""
        allowed = self._limits.planning_usd
        if allowed is None:
            raise EngineError(
                "planning_off",
                "Making a plan asks a model before you approve anything. "
                "The operator has to allow that with LASTFIX_PLANNING_USD.",
                409,
            )
        if not getattr(self._plan_model, "metered", True):
            return
        most = (getattr(self._plan_model, "max_usd_per_call", None) or 0.0) * (MAX_REPAIRS + 1)
        if allowed <= 0 or most > allowed + 1e-9:
            raise EngineError(
                "planning_budget",
                f"Making this plan may cost up to ${most:.2f}, and ${allowed:g} is allowed. "
                "The operator can change LASTFIX_PLANNING_USD.",
                422,
            )

    def _check_requests(self, planning: int, candidates: int) -> None:
        left = self._requests.left_today if self._requests else None
        needed = planning + candidates * self._limits.loop_requests
        if left is not None and needed > left:
            raise EngineError(
                "request_limit",
                f"This may take {needed} model requests, and {left} are left of the "
                f"{self._limits.model_rpd} for 24 hours. Use fewer fixes, lower "
                "LASTFIX_LOOP_REQUESTS, or wait.",
                409,
            )


@dataclass(slots=True)
class _Place:
    """Where the work runs, this machine or Fly.io, and what can be reached from there."""

    lifecycle: LifecycleProvider
    templates: TemplateBuilder
    evaluator: Evaluator
    capabilities: CapabilityProvider
    minds: Minds
    awake: Awake | None = None
    issues: IssueSource | None = None
    memory: FailureMemory | None = None
    requirements: RequirementProvider | None = None
    exporter: Exporter | None = None
    closers: list[Closer] = field(default_factory=list)


async def compose(settings: Settings, env: Mapping[str, str] = os.environ) -> Composition:
    """Build the engine. No sandbox is made and no model is asked. The caller starts it."""
    commit = await asyncio.to_thread(head_commit)
    store = Store(settings.data_dir / "lastfix.db")
    try:
        if settings.mode is Mode.SPRITES:
            place = await _sprites(settings, env, store)
        else:
            place = _local(settings, env)
        engine = _engine(settings, store, place, commit)
    except BaseException:
        store.close()
        raise
    return Composition(settings, engine, place.closers)


def open_records(settings: Settings) -> LastFixEngine:
    """An engine for reading saved experiments. It is never started, so it cannot run any."""
    changes = {"coding_agent": "none", "planner": "none", "agent_env": ()}
    settings = settings.model_copy(update=changes)
    store = Store(settings.data_dir / "lastfix.db")
    return _engine(settings, store, _local(settings, {}), head_commit())


def _engine(settings: Settings, store: Store, place: _Place, commit: str) -> LastFixEngine:
    fixture = HarnessAssets().fixture()
    minds = place.minds
    parts = EngineParts(
        lifecycle=place.lifecycle,
        templates=place.templates,
        evaluator=place.evaluator,
        profile=lastdrop_profile(
            fixture_id=fixture.fixture_id,
            fixture_digest=fixture.digest,
            lockfile_digest=lockfile_digest(REPO_ROOT, commit),
            trials=settings.trials,
        ),
        plan_model=minds.planner,
        agent=minds.agent,
        issues=place.issues,
        memory=place.memory,
        capabilities=place.capabilities,
        requirements=place.requirements,
        exporter=place.exporter,
        config=EngineConfig(
            wall_clock_cap_s=settings.max_run_seconds,
            worker_cap_s=settings.max_agent_seconds,
            challenges_per_day=settings.challenges_per_day,
        ),
    )
    return LimitedEngine(
        store, settings.data_dir, parts, settings, requests=minds.requests, awake=place.awake
    )


def _local(settings: Settings, env: Mapping[str, str]) -> _Place:
    if unset := [name for name in settings.agent_env if not env.get(name)]:
        raise SetupError(f"LASTFIX_AGENT_ENV names variables that are not set: {unset}")
    lifecycle = LocalLifecycle(
        settings.data_dir / "machines",
        max_sandboxes=settings.max_sandboxes,
        search_path=_search_path(env) if settings.coding_agent != "none" else None,
    )
    evaluator = local_evaluator()
    return _Place(
        lifecycle=lifecycle,
        templates=local_templates(lifecycle, env=env),
        evaluator=evaluator,
        capabilities=_local_capabilities(settings),
        minds=_rehearsal(settings, lifecycle)
        if settings.mode is Mode.REHEARSAL
        else local_minds(settings, lifecycle, env),
        issues=IssueFile(settings.issue_file),
        closers=[evaluator.close],
    )


async def _sprites(settings: Settings, env: Mapping[str, str], store: Store) -> _Place:
    try:
        config = SpritesApiConfig.from_env(env)
        wanted = ConnectorConfig.from_env(env)
    except ValueError as exc:
        raise SetupError(f"The settings for Sprites are not usable: {exc}") from exc
    if config.token is None and not env.get("LASTFIX_SPRITES_BASE_URL"):
        raise SetupError("Sprites mode needs LASTFIX_SPRITES_TOKEN_FILE. See docs/RUNNING.md.")
    if not env.get("LASTFIX_CONNECTOR_STATE_DIR"):
        wanted = replace(wanted, state_dir=settings.data_dir / "connectors")
    in_candidates = bool(model_hosts(settings))
    wanted = replace(
        wanted,
        model_kind=settings.provider,
        model_for_candidates=in_candidates and settings.planner_place == "sandbox",
    )

    def record(evidence: ConnectorEvidence) -> None:
        with store.tx() as tx:
            tx.save_evidence(evidence, None)

    mode = ExecutionMode.SPRITES
    connected = build_connectors(
        wanted, record=record, local_memory=LocalFailureMemory(store, mode), mode=mode
    )
    api = SpritesApi(config)
    lifecycle = SpritesLifecycle(
        api, settings.data_dir / "sprites-ledger.json", sandbox_rules(settings)
    )
    evaluator = sprites_evaluator(lifecycle)

    async def capabilities() -> list[Capability]:
        sprites = Capability(
            name="sprites",
            state=ConnectionState.NOT_CONFIGURED,
            detail="A token is set. It is tested when an experiment starts.",
        )
        return [sprites, *await connected.capabilities()]

    return _Place(
        lifecycle=lifecycle,
        templates=sprites_templates(
            lifecycle, model_hosts=model_hosts(settings), internal_hosts=settings.internal_hosts
        ),
        evaluator=evaluator,
        capabilities=capabilities,
        minds=sprites_minds(settings, lifecycle, connected.model, record),
        awake=Awake(wanted.sprite_env),
        issues=connected.issues,
        memory=connected.memory,
        requirements=connected.requirements,
        exporter=connected.exporter,
        closers=[evaluator.close, api.close],
    )


def _rehearsal(settings: Settings, lifecycle: LifecycleProvider) -> Minds:
    fixes = Fixes(settings.rehearsal_set)
    return Minds(RehearsalPlanModel(fixes), RehearsalAgent(lifecycle, fixes))


def _local_capabilities(settings: Settings) -> CapabilityProvider:
    none = ConnectionState.NOT_CONFIGURED
    if settings.mode is Mode.REHEARSAL:
        model = "Rehearsal. No model is asked, and the patches were prepared in advance."
    elif settings.coding_agent == "none":
        model = "No coding agent was chosen."
    else:
        model = f"{settings.coding_agent} was chosen. Whether it can reach its model is not tested."
    items = [
        Capability(name="sprites", state=none, detail="Work runs in folders on this machine."),
        Capability(name="github", state=none, detail="Issues come from a file, not from GitHub."),
        Capability(name="model", state=none, detail=model),
        Capability(name="box", state=none, detail="Connectors only answer on a Sprite."),
        Capability(name="pinecone", state=none, detail="Failures are kept in the local database."),
    ]

    async def read() -> list[Capability]:
        return items

    return read


def _search_path(env: Mapping[str, str]) -> str:
    """A coding agent's program often starts another one, such as node, from the user's path."""
    return os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", os.defpath)])


__all__ = ["Composition", "SetupError", "compose", "head_commit", "open_records"]


def head_commit(repo: Path = REPO_ROOT) -> str:
    try:
        done = subprocess.run(  # noqa: S603
            ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD^{commit}"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except OSError as exc:
        raise SetupError("git is not installed") from exc
    if done.returncode != 0:
        raise SetupError("this folder is not a git checkout, and experiments start from a commit")
    return done.stdout.strip()
