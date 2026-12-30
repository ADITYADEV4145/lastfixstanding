from __future__ import annotations

import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from forkcast.compose import Composition, SetupError, compose, head_commit
from forkcast.compose.headless import clean
from forkcast.contracts.interfaces import EngineError, LifecycleError
from forkcast.contracts.models import (
    Budget,
    ExecutionMode,
    IssueRef,
    PlanRequest,
    ProjectCreate,
    SandboxRef,
)
from forkcast.evaluation import parse_patch
from forkcast.planner.planner import near_duplicates
from forkcast.rehearsal import FOLDER, Fixes, IssueFile, RehearsalAgent, SetName, is_rehearsal
from forkcast.settings import REPO_ROOT, Settings


@pytest.fixture
async def composition(tmp_path: Path) -> AsyncIterator[Composition]:
    env = {"FORKCAST_DATA_DIR": str(tmp_path), "FORKCAST_MAX_SANDBOXES": "3"}
    composition = await compose(Settings.from_env(env, mode="rehearsal"), {})
    await composition.engine.start()
    yield composition
    await composition.close()
    await composition.close()


async def project(composition: Composition) -> str:
    body = ProjectCreate(repo_owner="local", repo_name="demo", allowed_revision=head_commit())
    return (await composition.engine.create_project("owner", body)).project_id


@pytest.mark.parametrize("name", ["mixed", "no-winner"])
def test_each_set_holds_three_different_patches_that_say_who_wrote_them(name: SetName) -> None:
    fixes = Fixes(name)
    assert len(fixes.drafts) == 3
    assert not near_duplicates(fixes.drafts)
    for draft in fixes.drafts:
        assert draft.title.startswith("Rehearsal: ")
        assert draft.rationale.startswith("Prepared in advance, not written by a coding agent")
        changes = parse_patch(fixes.patch(draft.title) or b"")
        assert {c.path.rsplit("/", 1)[0] for c in changes} == {"demo/lastdrop/app"}


@pytest.mark.parametrize("count", [1, 2, 3])
async def test_a_plan_is_marked_as_a_rehearsal(composition: Composition, count: int) -> None:
    request = PlanRequest(
        project_id=await project(composition),
        goal="Do not oversell the last item",
        issue_number=1,
        budget=Budget(max_candidates=count),
    )
    view = await composition.engine.plan(request)
    assert view.spec.mode is ExecutionMode.LOCAL
    assert view.spec.planner_model == "rehearsal, prepared in advance"
    assert is_rehearsal(view)
    assert len(view.spec.hypotheses) == count
    assert all(h.candidate_id.startswith("rehearsal-") for h in view.spec.hypotheses)
    assert all("Prepared in advance" in h.rationale for h in view.spec.hypotheses)
    assert view.spec.issue and view.spec.issue.source == "local_fixture"


async def test_the_operator_sets_the_ceiling(composition: Composition) -> None:
    project_id = await project(composition)
    for budget, name in (
        (Budget(max_model_usd=0.5), "FORKCAST_MAX_MODEL_USD"),
        (Budget(max_live_sandboxes=4), "FORKCAST_MAX_SANDBOXES"),
    ):
        with pytest.raises(EngineError, match=name):
            await composition.engine.plan(
                PlanRequest(project_id=project_id, goal="Do not oversell", budget=budget)
            )


async def test_no_capability_claims_a_connection(composition: Composition) -> None:
    items = await composition.engine.capabilities()
    assert {i.state.value for i in items} == {"not_configured"}


async def test_local_mode_without_an_agent_plans_nothing(tmp_path: Path) -> None:
    composition = await compose(Settings.from_env({"FORKCAST_DATA_DIR": str(tmp_path)}), {})
    try:
        body = PlanRequest(project_id=await project(composition), goal="Do not oversell")
        with pytest.raises(EngineError) as caught:
            await composition.engine.plan(body)
        assert caught.value.code == "no_plan_model"
    finally:
        await composition.close()


async def test_a_chosen_agent_is_wired_without_being_run(tmp_path: Path) -> None:
    env = {
        "FORKCAST_DATA_DIR": str(tmp_path),
        "FORKCAST_CODING_AGENT": "claude-code",
        "FORKCAST_MODEL": "some-model",
        "FORKCAST_AGENT_ENV": "SOME_KEY",
        "SOME_KEY": "value-that-stays-private",
        "PATH": "/usr/bin",
    }
    composition = await compose(Settings.from_env(env), env)
    try:
        parts = composition.engine._parts
        assert parts.agent and parts.agent.adapter == "claude-code"
        assert parts.plan_model and parts.plan_model.model_id == "some-model"
        assert await refusal(composition) == "planning_off"
        assert "value-that-stays-private" not in repr(composition)
    finally:
        await composition.close()
    for allowed, budget, code in (("0.1", 0.0, "planning_budget"), ("0.3", 0.0, "model_budget")):
        more = {"FORKCAST_PLANNING_USD": allowed}
        composition = await compose(Settings.from_env({**env, **more}), env)
        try:
            assert await refusal(composition, budget) == code
        finally:
            await composition.close()


async def refusal(composition: Composition, usd: float = 0.0) -> str:
    body = PlanRequest(
        project_id=await project(composition),
        goal="Do not oversell",
        budget=Budget(max_model_usd=usd),
    )
    with pytest.raises(EngineError) as caught:
        await composition.engine.plan(body)
    return caught.value.code


async def test_a_variable_for_the_agent_has_to_exist(tmp_path: Path) -> None:
    env = {"FORKCAST_DATA_DIR": str(tmp_path), "FORKCAST_AGENT_ENV": "SOME_KEY"}
    with pytest.raises(SetupError, match="SOME_KEY"):
        await compose(Settings.from_env(env), {})


async def test_sprites_mode_says_what_is_missing_and_lets_go_of_the_database(
    tmp_path: Path,
) -> None:
    settings = Settings.from_env({"FORKCAST_DATA_DIR": str(tmp_path)}, mode="sprites")
    for _ in range(2):
        with pytest.raises(SetupError, match="Sprites mode"):
            await compose(settings, {})


async def test_the_stand_in_refuses_to_work_on_a_sprite(composition: Composition) -> None:
    agent = RehearsalAgent(composition.engine._parts.lifecycle, Fixes("mixed"))
    sprite = SandboxRef(
        name="fcx-cand-1",
        sandbox_id="s",
        mode=ExecutionMode.SPRITES,
        workdir="/home/sprite/repo",
        experiment_id="exp_1",
        role="candidate",
    )

    async def quiet(_: str) -> None: ...

    with pytest.raises(LifecycleError):
        await agent.implement(sprite, None, quiet)  # type: ignore[arg-type]


async def test_the_issue_file_holds_one_synthetic_issue() -> None:
    source = IssueFile(REPO_ROOT / "rehearsal" / "issue.md")
    issue: IssueRef = await source.fetch_issue("acme", "shop", 1)
    assert issue.title and not issue.title.startswith("#")
    assert "synthetic" in issue.body
    assert issue.html_url == "local:issue.md"
    with pytest.raises(EngineError):
        await source.fetch_issue("acme", "shop", 2)


def test_the_issue_does_not_hint_at_a_fix() -> None:
    text = (FOLDER / "issue.md").read_text()
    hints = r"\b(lock|mutex|transaction|atomic|race|reserv\w*|lease\w*|index|UPDATE)\b"
    assert not re.search(hints, text, re.IGNORECASE)


def test_text_from_outside_cannot_steer_the_terminal() -> None:
    assert clean("a\x1b[2J\r\nb\x07\x9b") == "a[2J  b"
