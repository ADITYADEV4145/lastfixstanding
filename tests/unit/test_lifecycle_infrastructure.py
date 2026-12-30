"""Mocked: checks the scripts' decisions against FakeSprites. Nothing here reaches Fly.io."""

from __future__ import annotations

from pathlib import Path

import pytest

from infrastructure import sprites_admin
from infrastructure.smoke import Smoke
from tests.unit.test_lifecycle_support import FakeSprites

HUB = sprites_admin.HUB


@pytest.fixture
def fake(tmp_path: Path) -> FakeSprites:
    return FakeSprites(tmp_path)


@pytest.mark.parametrize(("others", "together"), [(0, True), (1, False)])
async def test_the_smoke_script_runs_within_three_sprites(
    fake: FakeSprites, others: int, together: bool
) -> None:
    for i in range(others):
        fake.add(f"somebody-{i}", [])
    receipt = await Smoke(fake.lifecycle(), patience_s=0.5).run()
    assert receipt["passed"], receipt["checks"]
    assert receipt["forks_side_by_side"] is together
    assert len({s["id"] for s in receipt["sprites"]}) == 3
    assert receipt["left_behind"] == []
    assert list(fake.sprites) == [f"somebody-{i}" for i in range(others)]


async def test_the_smoke_script_cleans_up_after_a_failure(fake: FakeSprites) -> None:
    life = fake.lifecycle()

    async def broken(*_: object) -> bytes:
        raise RuntimeError("went wrong")

    life.get_file = broken  # type: ignore[assignment, method-assign]
    with pytest.raises(RuntimeError, match="went wrong"):
        await Smoke(life, patience_s=0.5).run()
    assert fake.sprites == {}


async def admin_setup(fake: FakeSprites, *, yes: bool, start: str | None = "serve") -> None:
    api = fake.lifecycle().api
    await sprites_admin.setup(api, yes=yes, start=start, hub_token=None, lifecycle=False)


async def test_setup_only_explains_itself_without_yes(
    fake: FakeSprites, capsys: pytest.CaptureFixture[str]
) -> None:
    await admin_setup(fake, yes=False)
    assert fake.requests == []
    assert "Nothing was changed" in capsys.readouterr().out


async def test_setup_can_be_repeated_and_grants_stay_narrow(
    fake: FakeSprites, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def skip(*_: object) -> None:
        return None

    monkeypatch.setattr(sprites_admin, "_install", skip)
    await admin_setup(fake, yes=True)
    fake.grants[0]["source"] = {"labels_all": ["somebody"]}
    await admin_setup(fake, yes=True)
    assert list(fake.sprites) == [HUB]
    assert fake.sprites[HUB]["labels"] == ["forkcast-controller"]
    assert set(fake.sprites[HUB]["services"]) == {"authoriser", "http"}
    routes = {
        g["service_name"]: (g["source"]["labels_all"], g["target"]["labels_all"])
        for g in fake.grants
    }
    assert routes == {
        **{
            f"lastdrop{lane}": (["forkcast-controller"], ["forkcast-sandbox"])
            for lane in ("", "-2", "-3", "-4")
        },
        "authoriser": (["forkcast-sandbox"], ["forkcast-controller"]),
    }


async def test_setup_leaves_a_stranger_with_our_name_alone(fake: FakeSprites) -> None:
    fake.add(HUB, [])
    with pytest.raises(SystemExit, match="without our label"):
        await admin_setup(fake, yes=True)
    assert fake.grants == []


async def test_teardown_removes_only_our_own(
    fake: FakeSprites, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.add("fcx-tmpl-exp-1", ["forkcast-sandbox"])
    fake.add(HUB, ["forkcast-controller"])
    fake.add("fcx-cand-exp-1-1", ["forkcast-sandbox"])
    fake.add("fcx-notes", [])
    fake.add("somebody", ["forkcast-sandbox"])
    fake.grants = [*sprites_admin.grants(False), {"id": "theirs", "service_name": "db"}]
    api = fake.lifecycle().api

    await sprites_admin.teardown(api, yes=False, keep_hub=False)
    assert len(fake.sprites) == 5 and len(fake.grants) == 6
    await sprites_admin.teardown(api, yes=True, keep_hub=True)
    assert set(fake.sprites) == {HUB, "fcx-notes", "somebody"}
    assert len(fake.grants) == 6
    await sprites_admin.teardown(api, yes=True, keep_hub=False)
    assert set(fake.sprites) == {"fcx-notes", "somebody"}
    assert [g["id"] for g in fake.grants] == ["theirs"]
    deleted = [p.rsplit("/", 1)[-1] for m, p, _ in fake.requests if m == "DELETE"]
    names = [d for d in deleted if d.startswith("fcx-") or d == HUB]
    assert names == ["fcx-cand-exp-1-1", "fcx-tmpl-exp-1", HUB]
    await sprites_admin.teardown(api, yes=True, keep_hub=False)
    assert "nothing of Forkcast's" in capsys.readouterr().out
