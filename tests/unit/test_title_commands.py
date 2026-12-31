"""`defend` and `publish-title` over an engine made of doubles."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from lastfix.__main__ import _defence, _parser
from lastfix.artifacts.title import read_title
from lastfix.compose import headless, public
from lastfix.compose.headless import Order, Refused
from lastfix.contracts import models as m
from lastfix.contracts.interfaces import EngineError
from lastfix.security.hashing import spec_digest
from lastfix.settings import Settings
from test_orchestrator_support import FakePlanModel, Lab, plan_json

SENTENCE = "Queue the buyers in one table and let a single worker sell to them in order."


@pytest.fixture
async def lab(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Lab]:
    lab = Lab(tmp_path, plan_model=FakePlanModel(plan_json(), plan_json(2)))

    @asynccontextmanager
    async def running(_: Settings) -> AsyncIterator[SimpleNamespace]:
        yield SimpleNamespace(engine=lab.engine)

    monkeypatch.setattr(headless, "running", running)
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    await lab.engine.start()
    yield lab
    await lab.engine.close()


def order(settings: Settings, *args: str) -> Order:
    return _defence(_parser().parse_args(["defend", *args]), settings)


async def test_a_defence_is_planned_shown_and_run_only_with_its_digest(
    lab: Lab, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings.from_env({"LASTFIX_DATA_DIR": str(tmp_path)})
    with pytest.raises(Refused, match="nothing to defend"):
        await headless.run(settings, order(settings))
    await lab.finished()
    tasks = len(lab.agent.tasks)

    assert await headless.run(settings, order(settings)) == headless.SENT_BACK
    shown = capsys.readouterr().out
    plan = next(
        v
        for v in await lab.engine.list_experiments()
        if v.state is m.ExperimentState.APPROVAL_REQUIRED
    )
    champion = (await lab.engine.title()).champion
    assert champion and champion.patch_sha256 in shown
    assert "This recorded patch is replayed" in shown and "Reservation ledger" in shown
    digest = spec_digest(plan.spec)
    assert f"--approve {digest}" in shown and "Nothing has run yet" in shown
    assert len(lab.agent.tasks) == tasks

    with pytest.raises(Refused):
        await headless.run(settings, order(settings, "--approve", "0" * 64))
    assert await headless.run(settings, order(settings, "--approve", digest)) == 0
    assert len(lab.agent.tasks) == tasks + 1
    assert len((await lab.engine.title()).bouts) == 2


async def test_a_waiting_challenge_can_be_named(lab: Lab, tmp_path: Path) -> None:
    settings = Settings.from_env({"LASTFIX_DATA_DIR": str(tmp_path)})
    await lab.finished()
    challenge = await lab.engine.add_challenge(SENTENCE, None)
    chosen = order(settings, "--challenge", challenge.challenge_id)
    assert await headless.run(settings, chosen) == headless.SENT_BACK
    assert (await lab.engine.list_challenges())[0].state == "planned"
    with pytest.raises(EngineError):
        await headless.run(settings, chosen)


async def test_publishing_shows_first_and_refuses_rehearsals(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings.from_env({"LASTFIX_DATA_DIR": str(tmp_path)})
    target = settings.data_dir / "public" / "title.json"

    async def publish(yes: bool, allowed: bool) -> int:
        engine = lab.build()
        engine._title_path = target
        real = engine.publish_title
        monkeypatch.setattr(
            engine, "publish_title", lambda confirm: real(confirm=confirm, allow_fake=True)
        )
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        (settings.data_dir / "lastfix.db").touch()
        monkeypatch.setattr(public, "open_records", lambda _: engine)
        return await public.publish_title(settings, yes=yes, allow_rehearsal=allowed)

    await lab.finished()
    lab.engine.store.close()
    with pytest.raises(Refused, match="rehearsal"):
        await publish(yes=True, allowed=False)
    assert await publish(yes=False, allowed=True) == 2
    shown = capsys.readouterr().out
    assert "Champion: Conditional stock update, mode fake, a rehearsal" in shown
    assert "In-process mutex: passed 2 of 2 planned cases" in shown
    assert "nothing was written" in shown and not target.exists()
    assert await publish(yes=True, allowed=True) == 0
    view = read_title(target)
    assert view and view.champion and view.champion.rehearsal
    lab.engine = lab.build()
