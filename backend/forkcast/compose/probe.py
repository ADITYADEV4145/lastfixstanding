"""A real template and forks of it for checks and measurements, without a plan or a model."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import signal
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

from ..contracts.interfaces import PreparedTemplate, TemplateBuilder
from ..contracts.models import (
    Budget,
    CaseResult,
    ExecutionMode,
    ExperimentSpec,
    Hypothesis,
    SandboxRef,
    WorkloadCase,
    utcnow,
)
from ..evaluation import HarnessAssets, LastDropEvaluator
from ..lifecycle import (
    SpritesApi,
    SpritesApiConfig,
    SpritesLifecycle,
    lockfile_digest,
    sprites_evaluator,
    sprites_templates,
)
from ..lifecycle.network import AUTHORISER_PORT
from ..planner.profile import lastdrop_profile
from ..settings import REPO_ROOT, Settings
from .minds import SetupError, model_hosts, sandbox_rules
from .parts import head_commit

log = logging.getLogger("forkcast.probe")
FREE_PLAN = 3


@dataclass(slots=True)
class Rig:
    lifecycle: SpritesLifecycle
    templates: TemplateBuilder
    evaluator: LastDropEvaluator
    authoriser_port: int = AUTHORISER_PORT
    seconds: dict[str, list[float]] = field(default_factory=dict)

    def watch(self) -> None:
        def note(kind: str, seconds: float) -> None:
            self.seconds.setdefault(kind, []).append(seconds)

        self.lifecycle.api.watch = note

    def typical(self) -> dict[str, float]:
        return {kind: round(median(seen), 3) for kind, seen in sorted(self.seconds.items())}

    async def close(self) -> None:
        await self.evaluator.close()
        await self.lifecycle.api.close()


def build_rig(settings: Settings, env: Mapping[str, str] = os.environ) -> Rig:
    try:
        config = SpritesApiConfig.from_env(env)
    except ValueError as exc:
        raise SetupError(str(exc)) from exc
    if config.token is None and not env.get("FORKCAST_SPRITES_BASE_URL"):
        raise SetupError(
            "No Sprites token is set. On the hub, load its settings first: "
            "infrastructure/sprites_admin.py on-hub does that"
        )
    api = SpritesApi(config)
    ledger = settings.data_root / "checks" / "sprites-ledger.json"
    lifecycle = SpritesLifecycle(api, ledger, sandbox_rules(settings))
    return Rig(
        lifecycle,
        sprites_templates(
            lifecycle, model_hosts=model_hosts(settings), internal_hosts=settings.internal_hosts
        ),
        sprites_evaluator(lifecycle),
    )


def baseline_spec(
    evaluator: LastDropEvaluator, commit: str, *, trials: int = 1, name: str = "check"
) -> ExperimentSpec:
    """The approved facts of every experiment, with a placeholder where the fixes would be."""
    profile = lastdrop_profile(
        fixture_id=evaluator.fixture_id,
        fixture_digest=HarnessAssets().fixture().digest,
        lockfile_digest=lockfile_digest(REPO_ROOT, commit),
        trials=trials,
    )
    version, digest = evaluator.heldout_digest()
    return ExperimentSpec(
        experiment_id=f"{name}-{secrets.token_hex(3)}",
        project_id="prj_check",
        goal="Measure the unchanged shop, with no model and no patch",
        base_commit=commit,
        fixture_id=profile.fixture_id,
        fixture_digest=profile.fixture_digest,
        lockfile_digest=profile.lockfile_digest,
        evaluator_version=evaluator.version,
        mode=ExecutionMode.SPRITES,
        hypotheses=[
            Hypothesis(
                candidate_id="none",
                title="No fix",
                approach="Nothing is changed in this measurement.",
                rationale="It measures the unchanged shop only.",
                expected_strength="none",
                differs_by="none",
            )
        ],
        constraints=list(profile.constraints),
        initial_cases=evaluator.initial_cases(),
        heldout_suite_version=version,
        heldout_suite_digest=digest,
        trials=trials,
        allowed_paths=list(profile.allowed_paths),
        forbidden_paths=list(profile.forbidden_paths),
        budget=Budget(max_candidates=1),
    )


@asynccontextmanager
async def template(rig: Rig, spec: ExperimentSpec) -> AsyncIterator[PreparedTemplate]:
    """Removes every Sprite of this check afterwards, whatever happened in between."""
    try:
        log.info("building the template, which installs Python and the shop's packages")
        yield await rig.templates.prepare(spec)
    finally:
        cleaning = asyncio.ensure_future(clean(rig, spec.experiment_id))
        try:
            await asyncio.shield(cleaning)
        except asyncio.CancelledError:
            await cleaning
            raise


async def clean(rig: Rig, experiment_id: str) -> None:
    owned = await rig.lifecycle.list_owned(experiment_id)
    for ref in sorted(owned, key=lambda r: r.role == "template"):
        try:
            await rig.lifecycle.destroy(ref)
        except Exception as error:
            log.error(
                "%s was not removed and may cost credit: %s. Remove it with "
                "infrastructure/sprites_admin.py teardown --keep-hub",
                ref.name,
                error,
            )


async def measure(
    rig: Rig, spec: ExperimentSpec, fork: SandboxRef, cases: list[WorkloadCase]
) -> list[CaseResult]:
    async def note(result: CaseResult) -> None:
        why = f", {result.infrastructure_error}" if result.infrastructure_error else ""
        log.info("%s: %s%s", result.case_id, result.verdict.value, why)

    return await rig.evaluator.evaluate(
        spec=spec,
        timeline_id=f"tl_{spec.experiment_id}",
        candidate_id="control",
        sandbox=fork,
        cases=cases,
        on_result=note,
    )


def stop_on_signals() -> None:
    """A signal cancels the work, so that its Sprites are removed on the way out."""
    loop, me = asyncio.get_running_loop(), asyncio.current_task()
    assert me is not None  # noqa: S101
    for stop in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(stop, me.cancel)


def save_receipt(settings: Settings, name: str, body: dict[str, Any]) -> Path:
    folder = settings.data_root / "receipts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}-{utcnow():%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")
    return path


__all__ = [
    "FREE_PLAN",
    "Rig",
    "baseline_spec",
    "build_rig",
    "clean",
    "head_commit",
    "measure",
    "save_receipt",
    "stop_on_signals",
    "template",
]
