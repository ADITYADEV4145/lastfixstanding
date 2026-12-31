"""One experiment from the terminal, through the same engine and the same approval as the pages."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import re
import secrets
import signal
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from ..contracts.models import (
    TERMINAL_EXPERIMENT_STATES,
    BoutRequest,
    Budget,
    Event,
    EventType,
    ExperimentState,
    ExperimentView,
    PlanRequest,
    Project,
    ProjectCreate,
)
from ..rehearsal import NOTICE, is_rehearsal
from ..security.auth import OwnerAuth
from ..security.hashing import spec_digest
from ..settings import Settings
from .parts import Composition, compose, head_commit

OWNER = OwnerAuth.owner_id
GOAL = "Stop the checkout from selling more than there is in stock, without making it much slower."
SENT_BACK = 3
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


@dataclass(frozen=True, slots=True)
class Order:
    repo: str = ""
    revision: str | None = None
    issue: int | None = None
    goal: str = GOAL
    candidates: int = 2
    sandboxes: int = 3
    seconds: int = 900
    model_usd: float = 0.0
    approve: str | None = None
    defend: bool = False
    challenge: str | None = None


class Refused(Exception):
    """The run did not start. The message says why."""


@asynccontextmanager
async def running(settings: Settings) -> AsyncIterator[Composition]:
    composition = await compose(settings)
    try:
        await composition.engine.start()
        yield composition
    finally:
        await composition.close()


async def run(settings: Settings, order: Order) -> int:
    loop, me = asyncio.get_running_loop(), asyncio.current_task()
    assert me is not None  # noqa: S101
    for stop in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(stop, me.cancel)
    try:
        async with running(settings) as composition:
            view = await _approved(composition, order)
            if view is None:
                return SENT_BACK
            return await _follow(composition, view.spec.experiment_id)
    except asyncio.CancelledError:
        say("Stopped. The sandboxes of this run were removed.")
        return 130


async def _approved(composition: Composition, order: Order) -> ExperimentView | None:
    engine = composition.engine
    if order.approve is not None:
        view = await _waiting(composition, order.approve)
        show_plan(view)
    else:
        view = await (_plan_bout if order.defend else _plan)(composition, order)
        show_plan(view)
        if not sys.stdin.isatty():
            say("")
            say("Nothing has run yet. To approve exactly this plan, run the same command with")
            say(f"  --approve {spec_digest(view.spec)}")
            return None
        answer = await asyncio.to_thread(input, "\nApprove this plan? Type yes: ")
        if answer.strip().lower() != "yes":
            say("Not approved. The plan stays saved and nothing ran.")
            return None
    if view.state is ExperimentState.APPROVED:
        return view
    return await engine.approve(view.spec.experiment_id, OWNER, spec_digest(view.spec))


async def _waiting(composition: Composition, digest: str) -> ExperimentView:
    """The saved plan with this digest. A wrong digest starts nothing and plans nothing."""
    for view in await composition.engine.list_experiments():
        if view.state in (
            ExperimentState.APPROVAL_REQUIRED,
            ExperimentState.APPROVED,
        ) and hmac.compare_digest(spec_digest(view.spec).encode(), digest.strip().lower().encode()):
            return view
    raise Refused("No saved plan has that digest, so nothing was approved and nothing ran.")


async def _plan(composition: Composition, order: Order) -> ExperimentView:
    engine = composition.engine
    project = await _project(composition, order)
    if order.issue is not None:
        issue = await engine.import_issue(project.project_id, order.issue)
        say(f"Issue #{issue.number}: {clean(issue.title)} (source: {issue.source})")
    return await engine.plan(
        PlanRequest(
            project_id=project.project_id,
            goal=order.goal,
            issue_number=order.issue,
            budget=_budget(order),
        )
    )


async def _plan_bout(composition: Composition, order: Order) -> ExperimentView:
    engine = composition.engine
    champion = (await engine.title()).champion
    if champion is None:
        raise Refused("No fix holds the title yet, so there is nothing to defend.")
    say(f"Champion: {clean(champion.title)}, {champion.defences} defences")
    origin = await engine.get(champion.experiment_id)
    body = BoutRequest(project_id=origin.spec.project_id, budget=_budget(order))
    if order.challenge is not None:
        return await engine.plan_challenge(order.challenge, body)
    return await engine.plan_defence(body)


def _budget(order: Order) -> Budget:
    return Budget(
        max_candidates=order.candidates,
        max_live_sandboxes=order.sandboxes,
        wall_clock_seconds=order.seconds,
        max_model_usd=order.model_usd,
    )


async def _project(composition: Composition, order: Order) -> Project:
    owner, _, name = order.repo.partition("/")
    revision = order.revision or await asyncio.to_thread(head_commit)
    for project in await composition.engine.list_projects():
        if (project.repo_owner, project.repo_name) == (owner, name) and (
            project.allowed_revision == revision
        ):
            return project
    body = ProjectCreate(repo_owner=owner, repo_name=name, allowed_revision=revision)
    return await composition.engine.create_project(OWNER, body)


async def _follow(composition: Composition, experiment_id: str) -> int:
    engine = composition.engine
    await engine.run(experiment_id, secrets.token_urlsafe(16))
    say("")
    seq = 0
    while True:
        for event in await engine.events_after(experiment_id, seq):
            seq = event.seq
            say(line_for(event))
        view = await engine.get(experiment_id)
        if view.state in TERMINAL_EXPERIMENT_STATES and view.last_event_seq <= seq:
            break
        await engine.wait_for_event(experiment_id, seq, 5.0)
    show_outcome(view)
    done = {ExperimentState.COMPLETED, ExperimentState.INCONCLUSIVE}
    return 0 if view.state in done else 1


def line_for(event: Event) -> str:
    who = f"{event.candidate_id}: " if event.candidate_id else ""
    text = event.message or event.type.value
    if event.type is EventType.CASE_COMPLETED:
        broken = ", ".join(event.data.get("broken_invariants", []))
        text += f" (trial {event.data.get('trial')}{', broke ' + broken if broken else ''})"
    if text.startswith(who):
        who = ""
    return clean(f"{event.at:%H:%M:%S} {event.seq:>4} {who}{text}")


def show_plan(view: ExperimentView) -> None:
    spec = view.spec
    budget = spec.budget
    say("")
    say(f"Plan {spec.experiment_id}, mode {spec.mode.value}")
    if is_rehearsal(view):
        say(f"Rehearsal. {NOTICE}")
    say(f"Written by: {clean(spec.planner_model or 'the model gave no name')}")
    say(f"Goal: {clean(spec.goal)}")
    say(f"Start from: {spec.base_commit}")
    for number, hypothesis in enumerate(spec.hypotheses, start=1):
        say(f"  {number}. {clean(hypothesis.title)}")
        say(f"     {clean(hypothesis.approach)}")
        if replay := hypothesis.replay:
            say(f"     Not written again. This recorded patch is replayed: {replay.patch_sha256}")
            say(f"     It comes from experiment {replay.experiment_id}")
        for risk in hypothesis.risks:
            say(f"     Risk: {clean(risk)}")
    times = "once" if spec.trials == 1 else f"{spec.trials} times"
    say(f"Cases: {len(spec.initial_cases)} fixed, each {times}, then generated and held-out ones")
    say(f"Held-out suite: {spec.heldout_suite_version}")
    say(f"Files a fix may change: {', '.join(spec.allowed_paths)}")
    say(
        f"Limits: {budget.max_live_sandboxes} sandboxes at once, "
        f"{budget.wall_clock_seconds} s in total, ${budget.max_model_usd:g} for models"
    )
    say(f"Digest: {spec_digest(spec)}")


def show_outcome(view: ExperimentView) -> None:
    say("")
    say(f"State: {view.state.value}, mode {view.spec.mode.value}")
    if view.error:
        say(f"Reason: {clean(view.error)}")
    decision = view.decision
    if decision is not None:
        say(f"Outcome: {decision.outcome.value}")
        say(clean(decision.explanation))
        for summary in (decision.baseline, *decision.candidates):
            verdict = "passed everything" if summary.qualified else "did not qualify"
            say(
                f"  {summary.candidate_id}: {verdict}, {summary.cases_passed} cases passed, "
                f"{summary.cases_failed} failed, {summary.cases_other} other"
            )
    if is_rehearsal(view):
        say(f"This was a rehearsal. {NOTICE}")
    say(f"Experiment: {view.spec.experiment_id}")


def clean(text: str) -> str:
    """Text from an issue or a model must not be able to steer the terminal."""
    return _CONTROL.sub("", text.replace("\n", " ").replace("\r", " "))


def say(text: str) -> None:
    with contextlib.suppress(BrokenPipeError):
        print(text, flush=True)
