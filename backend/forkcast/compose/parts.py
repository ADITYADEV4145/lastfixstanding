"""Puts the engine together for one mode. Everything that depends on the mode is in this file."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urlsplit

from ..connectors import ConnectorConfig, ConnectorError, build_connectors
from ..connectors.model import ModelKind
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
    Capability,
    ConnectionState,
    ConnectorEvidence,
    ExecutionMode,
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
    ForkcastEngine,
    RequirementProvider,
)
from ..orchestrator.store import Store
from ..planner.models import CliPlanModel, MessagesPlanModel
from ..planner.profile import lastdrop_profile
from ..rehearsal import Fixes, IssueFile, RehearsalAgent, RehearsalPlanModel
from ..settings import REPO_ROOT, Mode, Settings
from ..workers.adapters import ADAPTERS, CliOptions
from ..workers.agent import CliCodingAgent

log = logging.getLogger("forkcast.compose")
MODEL_KINDS: Mapping[str, ModelKind] = {
    "claude-code": "claude",
    "codex": "codex",
    "gemini-cli": "gemini",
}


class SetupError(Exception):
    """Something this mode needs is missing. The message is safe to show."""


Closer = Callable[[], Awaitable[None]]


@dataclass(slots=True)
class Composition:
    settings: Settings
    engine: ForkcastEngine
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


class LimitedEngine(ForkcastEngine):
    """Refuses a plan that asks for more than the operator of this installation allows."""

    def __init__(self, store: Store, data_dir: Path, parts: EngineParts, limits: Settings) -> None:
        super().__init__(store, data_dir, parts)
        self._limits = limits

    async def plan(self, body: PlanRequest) -> ExperimentView:
        budget, limits = body.budget, self._limits
        if budget.max_model_usd > limits.max_model_usd:
            raise EngineError(
                "over_limit",
                f"This installation allows ${limits.max_model_usd:g} for models. "
                "The operator can change FORKCAST_MAX_MODEL_USD.",
                422,
            )
        if budget.max_live_sandboxes > limits.max_sandboxes:
            raise EngineError(
                "over_limit",
                f"This installation allows {limits.max_sandboxes} sandboxes at once. "
                "The operator can change FORKCAST_MAX_SANDBOXES.",
                422,
            )
        return await super().plan(body)


@dataclass(frozen=True, slots=True)
class _Route:
    """How a coding agent's program reaches its model. `env` may hold a key, so it has no repr."""

    base_url: str | None = None
    env: Mapping[str, str] = field(default_factory=dict, repr=False)
    extra_args: tuple[str, ...] = ()


@dataclass(slots=True)
class _Place:
    """Where the work runs, this machine or Fly.io, and what can be reached from there."""

    lifecycle: LifecycleProvider
    templates: TemplateBuilder
    evaluator: Evaluator
    capabilities: CapabilityProvider
    route: _Route | None = None
    issues: IssueSource | None = None
    memory: FailureMemory | None = None
    requirements: RequirementProvider | None = None
    exporter: Exporter | None = None
    closers: list[Closer] = field(default_factory=list)


async def compose(settings: Settings, env: Mapping[str, str] = os.environ) -> Composition:
    """Build the engine. No sandbox is made and no model is asked. The caller starts it."""
    commit = await asyncio.to_thread(head_commit)
    store = Store(settings.data_dir / "forkcast.db")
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


def open_records(settings: Settings) -> ForkcastEngine:
    """An engine for reading saved experiments. It is never started, so it cannot run any."""
    changes = {"coding_agent": "none", "planner": "none", "agent_env": ()}
    settings = settings.model_copy(update=changes)
    store = Store(settings.data_dir / "forkcast.db")
    return _engine(settings, store, _local(settings, {}), head_commit())


def _engine(settings: Settings, store: Store, place: _Place, commit: str) -> ForkcastEngine:
    fixture = HarnessAssets().fixture()
    planner, agent = _minds(settings, place)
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
        plan_model=planner,
        agent=agent,
        issues=place.issues,
        memory=place.memory,
        capabilities=place.capabilities,
        requirements=place.requirements,
        exporter=place.exporter,
        config=EngineConfig(
            wall_clock_cap_s=settings.max_run_seconds, worker_cap_s=settings.max_agent_seconds
        ),
    )
    return LimitedEngine(store, settings.data_dir, parts, settings)


def _local(settings: Settings, env: Mapping[str, str]) -> _Place:
    if unset := [name for name in settings.agent_env if not env.get(name)]:
        raise SetupError(f"FORKCAST_AGENT_ENV names variables that are not set: {unset}")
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
        route=_Route(settings.model_base_url, {name: env[name] for name in settings.agent_env}),
        issues=IssueFile(settings.issue_file),
        closers=[evaluator.close],
    )


async def _sprites(settings: Settings, env: Mapping[str, str], store: Store) -> _Place:
    try:
        config = SpritesApiConfig.from_env(env)
        wanted = replace(
            ConnectorConfig.from_env(env),
            state_dir=settings.data_dir / "connectors",
            model_kind=MODEL_KINDS.get(settings.coding_agent),
        )
    except (OSError, ValueError) as exc:
        raise SetupError(f"The settings for Sprites are not usable: {exc}") from exc
    if config.token is None and "FORKCAST_SPRITES_BASE_URL" not in env:
        raise SetupError("Sprites mode needs FORKCAST_SPRITES_TOKEN_FILE. See docs/RUNNING.md.")

    def record(evidence: ConnectorEvidence) -> None:
        with store.tx() as tx:
            tx.save_evidence(evidence, None)

    mode = ExecutionMode.SPRITES
    connected = build_connectors(
        wanted, record=record, local_memory=LocalFailureMemory(store, mode), mode=mode
    )
    route = None
    if wanted.model_kind is not None:
        try:
            endpoint = await connected.model.model_endpoint(wanted.model_kind)
            route = _Route(endpoint.base_url, endpoint.env, endpoint.extra_args)
        except ConnectorError as exc:
            # The public page has to work even when no experiment can.
            log.warning("no coding agent: %s", exc.message)
    host = urlsplit(route.base_url or "").hostname if route else None

    api = SpritesApi(config)
    lifecycle = SpritesLifecycle(api, settings.data_dir / "sprites-ledger.json")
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
        templates=sprites_templates(lifecycle, model_hosts=[host] if host else []),
        evaluator=evaluator,
        capabilities=capabilities,
        route=route,
        issues=connected.issues,
        memory=connected.memory,
        requirements=connected.requirements,
        exporter=connected.exporter,
        closers=[evaluator.close, api.close],
    )


def _minds(settings: Settings, place: _Place) -> tuple[PlanModel | None, CodingAgent | None]:
    """The planner and the coding agent. What was not chosen stays None and is never imitated."""
    if settings.mode is Mode.REHEARSAL:
        fixes = Fixes(settings.rehearsal_set)
        return RehearsalPlanModel(fixes), RehearsalAgent(place.lifecycle, fixes)
    route = place.route
    if route is None:
        return None, None
    wanted = settings.planner_model or settings.model
    planner: PlanModel | None = None
    agent: CodingAgent | None = None
    if settings.coding_agent != "none":
        name = settings.coding_agent
        options = CliOptions(
            model=settings.model,
            # On Sprites the connector's own settings already hold the address.
            base_url=route.base_url if settings.mode is Mode.LOCAL else None,
            # A local sandbox has a short PATH, so the program is named by its full path there.
            executable=shutil.which(ADAPTERS[name].executable)
            if settings.mode is Mode.LOCAL
            else None,
            env=dict(route.env),
            extra_args=route.extra_args,
            metered=settings.model_metered,
        )
        agent = CliCodingAgent(name, place.lifecycle, options)
        if settings.planner == "cli":
            limit = settings.planner_call_usd if settings.model_metered else None
            planner = CliPlanModel(name, replace(options, model=wanted), max_usd_per_call=limit)
    if settings.planner == "messages" and route.base_url and wanted:
        planner = MessagesPlanModel(route.base_url, wanted)
    return planner, agent


def _local_capabilities(settings: Settings) -> CapabilityProvider:
    none = ConnectionState.NOT_CONFIGURED
    if settings.mode is Mode.REHEARSAL:
        model = "Rehearsal. No model is used, the patches were written by hand."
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
