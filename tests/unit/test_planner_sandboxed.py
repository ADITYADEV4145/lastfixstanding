"""Planning in a Sprite of its own, against the mocked API and a stand-in program."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from forkcast.contracts.models import SandboxRef
from forkcast.lifecycle import SpritesLifecycle, run_policy
from forkcast.planner.planner import PlannerError
from forkcast.planner.sandboxed import SandboxPlanModel
from forkcast.workers.adapters import CliOptions
from test_workers import executable

from tests.unit.test_lifecycle_support import FakeSprites, refusal

RULES = run_policy(["sprite.internal"])


def planner(life: SpritesLifecycle, tmp_path: Path, mode: str = "") -> SandboxPlanModel:
    async def resolve(ref: SandboxRef) -> CliOptions:
        assert ref.role == "candidate"
        return CliOptions(executable=executable(tmp_path), env={"FAKE_CLI_MODE": mode})

    return SandboxPlanModel("claude-code", life, resolve, policy=RULES, metered=True)


@pytest.fixture
def fake(tmp_path: Path) -> FakeSprites:
    return FakeSprites(tmp_path / "fly")


async def test_a_plan_is_made_in_a_candidate_name_and_nothing_stays(
    fake: FakeSprites, tmp_path: Path
) -> None:
    life = fake.lifecycle()
    model = planner(life, tmp_path)
    (tmp_path / "app").mkdir()
    # The stand-in writes app/main.py where it runs.
    seen = {}
    ask = model._ask

    async def look(room: SandboxRef, *rest: object) -> str:
        (fake.home(room.name) / "repo" / "app").mkdir(parents=True)
        text = await ask(room, *rest)  # type: ignore[arg-type]
        seen.update(fake.sprites[room.name])
        seen["files"] = sorted(p.name for p in (fake.home(room.name) / "repo").iterdir())
        return text

    model._ask = look  # type: ignore[method-assign, assignment]
    text = await model.complete("Answer in JSON.", "the prompt", 20)
    assert text.startswith("All tests pass")
    assert str(seen["name"]).startswith("fcx-cand-plan-")
    assert seen["policy"] == RULES
    created = next(b for m, p, b in fake.requests if (m, p) == ("POST", "/sprites"))
    assert created["services"] == {} and created["labels"][0] == "forkcast-sandbox"
    assert seen["files"] == ["app", "argv.json", "prompt.txt"], "no file of the repository"
    assert fake.sprites == {}
    assert model.model_id == "fake-model"


@pytest.mark.parametrize("mode", ["garbage", "hang"])
async def test_it_is_destroyed_after_a_failure(
    fake: FakeSprites, tmp_path: Path, mode: str
) -> None:
    model = planner(fake.lifecycle(), tmp_path, mode)
    with pytest.raises((PlannerError, TimeoutError)):
        await model.complete("s", "p", 1)
    assert fake.sprites == {}


async def test_it_is_destroyed_when_the_caller_goes_away(fake: FakeSprites, tmp_path: Path) -> None:
    model = planner(fake.lifecycle(), tmp_path, "hang")
    task = asyncio.create_task(model.complete("s", "p", 30))
    async with asyncio.timeout(10):
        while not any("claude" in p or b.get("argv", [""])[-1] == "1" for _, p, b in fake.requests):
            await asyncio.sleep(0.05)
            if any("timeout" in str(b) and "fake-agent" in str(b) for _, _, b in fake.requests):
                break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert fake.sprites == {}


async def test_a_leftover_is_removed_before_the_next_plan(
    fake: FakeSprites, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    life = fake.lifecycle()
    model = planner(life, tmp_path, "garbage")
    fake.plan("DELETE", r"/sprites/fcx-cand-plan-.*", refusal(403, "forbidden"))
    with pytest.raises(PlannerError, match="did not return a result"):
        await model.complete("s", "p", 10)
    left = list(fake.sprites)
    assert len(left) == 1
    assert left[0] in caplog.text and "teardown --keep-hub" in caplog.text
    again = planner(fake.lifecycle(), tmp_path, "garbage")
    with pytest.raises(PlannerError):
        await again.complete("s", "p", 10)
    assert fake.sprites == {}


async def test_a_full_plan_says_what_to_do(fake: FakeSprites, tmp_path: Path) -> None:
    fake.plan("POST", "/sprites", refusal(402, "free_plan_limit"))
    with pytest.raises(PlannerError, match="Making a Sprite failed.*teardown --keep-hub"):
        await planner(fake.lifecycle(), tmp_path).complete("s", "p", 10)
    assert json.loads((fake.root / "ledger.json").read_text())
