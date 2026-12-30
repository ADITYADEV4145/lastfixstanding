"""Puts the engine together for one mode. Everything that depends on the mode is in this file."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ..contracts.interfaces import (
    CodingAgent,
    EngineError,
    Evaluator,
    IssueSource,
    LifecycleProvider,
    PlanModel,
    TemplateBuilder,
)
from ..contracts.models import Capability, ConnectionState, ExperimentView, PlanRequest
from ..evaluation import HarnessAssets, LastDropEvaluator
from ..lifecycle import LocalLifecycle, RepositoryTemplateBuilder, lockfile_digest
from ..orchestrator.config import EngineConfig
from ..orchestrator.engine import EngineParts, ForkcastEngine
from ..orchestrator.store import Store
from ..planner.models import CliPlanModel, MessagesPlanModel
from ..planner.profile import lastdrop_profile
from ..rehearsal import Fixes, IssueFile, RehearsalAgent, RehearsalPlanModel
from ..settings import REPO_ROOT, Mode, Settings
from ..workers.adapters import ADAPTERS, CliOptions
from ..workers.agent import CliCodingAgent

# What a package download may need from the surroundings of this process. None of it reaches the
# application or a coding agent.
INSTALL_VARIABLES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "UV_NATIVE_TLS",
    "UV_SYSTEM_CERTS",
    "UV_DEFAULT_INDEX",
)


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


@dataclass(slots=True)
class _Place:
    """Where the work runs: this machine or Fly.io."""

    lifecycle: LifecycleProvider
    templates: TemplateBuilder
    evaluator: Evaluator
    closers: list[Closer] = field(default_factory=list)


def compose(settings: Settings, env: Mapping[str, str] = os.environ) -> Composition:
    """Build the engine. Nothing is contacted and no sandbox is made. The caller starts it."""
    fixture = HarnessAssets().fixture()
    place = _sprites(settings, env) if settings.mode is Mode.SPRITES else _local(settings, env)
    planner, agent = _minds(settings, place.lifecycle, env)
    parts = EngineParts(
        lifecycle=place.lifecycle,
        templates=place.templates,
        evaluator=place.evaluator,
        profile=lastdrop_profile(
            fixture_id=fixture.fixture_id,
            fixture_digest=fixture.digest,
            lockfile_digest=lockfile_digest(REPO_ROOT, head_commit()),
            trials=settings.trials,
        ),
        plan_model=planner,
        agent=agent,
        issues=_issues(settings),
        capabilities=_capabilities(settings),
        config=EngineConfig(
            wall_clock_cap_s=settings.max_run_seconds, worker_cap_s=settings.max_agent_seconds
        ),
    )
    store = Store(settings.data_dir / "forkcast.db")
    engine = LimitedEngine(store, settings.data_dir, parts, settings)
    return Composition(settings, engine, place.closers)


def _local(settings: Settings, env: Mapping[str, str]) -> _Place:
    lifecycle = LocalLifecycle(
        settings.data_dir / "machines",
        max_sandboxes=settings.max_sandboxes,
        search_path=_search_path(env) if settings.coding_agent != "none" else None,
    )
    install = {k: env[k] for k in INSTALL_VARIABLES if env.get(k)}
    # The cache that `uv sync` has just filled, so most packages are not downloaded again.
    install["UV_CACHE_DIR"] = env.get("UV_CACHE_DIR") or str(Path.home() / ".cache" / "uv")
    evaluator = LastDropEvaluator()
    templates = RepositoryTemplateBuilder(
        lifecycle, REPO_ROOT, fixture_digest=evaluator.fixture_digest, install_env=install
    )
    return _Place(lifecycle, templates, evaluator)


def _sprites(settings: Settings, env: Mapping[str, str]) -> _Place:
    raise SetupError(
        "Sprites mode is not put together yet. Nothing was created and nothing was contacted. "
        "docs/agents/compose.md says what is left."
    )


def _minds(
    settings: Settings, lifecycle: LifecycleProvider, env: Mapping[str, str]
) -> tuple[PlanModel | None, CodingAgent | None]:
    """The planner and the coding agent. What was not chosen stays None and is never imitated."""
    if settings.mode is Mode.REHEARSAL:
        fixes = Fixes(settings.rehearsal_set)
        return RehearsalPlanModel(fixes), RehearsalAgent(lifecycle, fixes)
    given = {name: env[name] for name in settings.agent_env if name in env}
    if missing := [name for name in settings.agent_env if name not in env]:
        raise SetupError(f"FORKCAST_AGENT_ENV names variables that are not set: {missing}")
    planner: PlanModel | None = None
    agent: CodingAgent | None = None
    if settings.coding_agent != "none":
        name = settings.coding_agent
        options = CliOptions(
            model=settings.model,
            base_url=settings.model_base_url,
            executable=shutil.which(ADAPTERS[name].executable)
            if settings.mode is Mode.LOCAL
            else None,
            env=given,
            metered=settings.model_metered,
        )
        agent = CliCodingAgent(name, lifecycle, options)
        if settings.planner == "cli":
            planner = CliPlanModel(
                name,
                CliOptions(
                    model=settings.planner_model or settings.model,
                    base_url=settings.model_base_url,
                    env=given,
                    metered=settings.model_metered,
                ),
                max_usd_per_call=settings.planner_call_usd if settings.model_metered else None,
            )
    model = settings.planner_model or settings.model
    if settings.planner == "messages" and settings.model_base_url and model:
        planner = MessagesPlanModel(settings.model_base_url, model)
    return planner, agent


def _issues(settings: Settings) -> IssueSource | None:
    return None if settings.mode is Mode.SPRITES else IssueFile(settings.issue_file)


def _capabilities(settings: Settings) -> Callable[[], Awaitable[list[Capability]]]:
    none = ConnectionState.NOT_CONFIGURED
    if settings.mode is Mode.REHEARSAL:
        model = "Rehearsal. No model is used, the patches were written by hand."
    elif settings.coding_agent == "none":
        model = "No coding agent was chosen."
    else:
        model = f"{settings.coding_agent} was chosen. It has not been tried."
    items = [
        Capability(name="sprites", state=none, detail="Work runs in folders on this machine."),
        Capability(name="github", state=none, detail="Issues come from a file, not from GitHub."),
        Capability(name="model", state=none, detail=model),
        Capability(name="box", state=none, detail="Not connected."),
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
