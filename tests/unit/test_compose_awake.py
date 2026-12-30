from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from forkcast.compose.awake import Awake


def program(tmp_path: Path, body: str) -> str:
    path = tmp_path / "sprite-env"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return str(path)


async def test_the_hold_is_renewed_until_the_work_ends(tmp_path: Path) -> None:
    calls = tmp_path / "calls"
    awake = Awake(program(tmp_path, f'echo "$@" >>{calls}'), renew_s=0.01)
    answers = [True, True, False]

    async def busy() -> bool:
        return answers.pop(0)

    awake.follow(busy)
    async with asyncio.timeout(5):
        while answers:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    await awake.close()
    assert calls.read_text().splitlines() == ["keep-awake --for 10m"] * 2


@pytest.mark.parametrize("body", ["echo denied >&2; exit 1", None])
async def test_a_failure_is_told_and_stops_nothing(
    tmp_path: Path, body: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    awake = Awake(program(tmp_path, body) if body else "no-such-program")
    assert not await awake.hold()
    assert "awake" in caplog.text


async def test_closing_ends_the_renewals(tmp_path: Path) -> None:
    awake = Awake(program(tmp_path, "exit 0"), renew_s=60)

    async def busy() -> bool:
        return True

    awake.follow(busy)
    await asyncio.sleep(0.05)
    async with asyncio.timeout(2):
        await awake.close()
