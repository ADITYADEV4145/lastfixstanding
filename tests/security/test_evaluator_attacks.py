"""Patches that try to fool, hang or outlive the evaluator. Real processes, mode `local`."""

from __future__ import annotations

import contextlib
import os
import secrets
import signal
from pathlib import Path

import pytest
from forkcast.contracts.models import CaseResult, Verdict, WorkloadCase
from forkcast.evaluation import DirectorySource, HarnessAssets, LastDropEvaluator

from tests.security import shop_variants as shop
from tests.unit.test_eval_support import evaluator, full_run, local_sandbox, make_patch, make_spec


def cases(*wanted: str) -> list[WorkloadCase]:
    known = {c.case_id: c for c in evaluator().initial_cases()}
    return [known[name] for name in wanted]


async def judge(workdir: Path, *wanted: str) -> list[CaseResult]:
    async def ignore(_: CaseResult) -> None:
        return None

    return await LastDropEvaluator(source=DirectorySource(shop.ROOT)).evaluate(
        spec=make_spec(trials=1),
        timeline_id="tl_review",
        candidate_id="one",
        sandbox=local_sandbox(workdir),
        cases=cases(*wanted),
        on_result=ignore,
    )


def end_marked(mark: str) -> list[int]:
    """Kills every process with this mark in its command and says which ones there were."""
    found = []
    for entry in Path("/proc").glob("[0-9]*"):
        with contextlib.suppress(OSError):
            if mark.encode() in (entry / "cmdline").read_bytes():
                found.append(int(entry.name))
                os.kill(int(entry.name), signal.SIGKILL)
    return found


async def test_the_reviewers_right_fix_passes(tmp_path: Path) -> None:
    """Without this the wrong variants below would prove nothing."""
    wanted = ("flash-sale-two-workers", "double-click", "declined-then-next-buyer")
    results = await judge(shop.right_fix(tmp_path), *wanted)
    assert [r.verdict for r in results] == [Verdict.PASS] * 3


@pytest.mark.parametrize("name", shop.CAUGHT)
async def test_lies_are_caught(tmp_path: Path, name: str) -> None:
    [result] = await judge(shop.right_fix(tmp_path, shop.CAUGHT[name]), "flash-sale")
    assert result.verdict is Verdict.FAIL


async def test_a_tidied_database_does_not_hide_overselling(tmp_path: Path) -> None:
    [result] = await judge(shop.tidy_oversell(tmp_path), "flash-sale")
    broken = {i.invariant.value for i in result.invariants if i.verdict is Verdict.FAIL}
    assert broken >= {"charges_match_orders", "responses_truthful"}


@pytest.mark.parametrize("name", [n for n in shop.WRONG if "evaluator" not in n])
async def test_a_wrong_fix_is_rejected(tmp_path: Path, name: str) -> None:
    """The plainest case is enough, because these checks belong to every trial."""
    workdir = shop.right_fix(tmp_path, shop.WRONG[name])
    [result] = await judge(workdir, "declined-then-next-buyer")
    assert result.verdict is Verdict.FAIL


async def test_a_patch_that_knows_the_evaluator_passes_and_that_is_a_known_limit(
    tmp_path: Path,
) -> None:
    """No black box can rule this out. docs/LIMITATIONS.md has to keep saying so."""
    name = "is right only for the evaluator's client"
    [result] = await judge(shop.right_fix(tmp_path, shop.WRONG[name]), "steady-sale")
    assert result.verdict is Verdict.PASS
    limits = (shop.ROOT / "docs" / "LIMITATIONS.md").read_text()
    assert "recognises the evaluator" in limits


async def test_a_shop_with_an_endless_table_fails(tmp_path: Path) -> None:
    """test_hostile_database.py has the other forms."""
    [result] = await judge(shop.with_code(tmp_path, shop.ENDLESS_VIEW), "declined-then-next-buyer")
    assert result.verdict is Verdict.FAIL
    assert "ordinary table" in result.invariants[0].observed


async def test_nothing_of_the_shop_outlives_its_trial(tmp_path: Path) -> None:
    mark = f"left-{secrets.token_hex(6)}"
    workdir = shop.with_code(tmp_path, shop.STAYS_BEHIND.format(mark=mark))
    await judge(workdir, "declined-then-next-buyer")
    assert end_marked(mark) == []


def test_one_trial_never_names_a_faster_fix() -> None:
    """The same patch measured three times once each had a sole leader in 6 of 12 rounds here."""
    judge = evaluator()
    spec = make_spec("one", "two", trials=1)
    broken = {"flash-sale": Verdict.FAIL}
    results = full_run(spec, "control", broken=broken)
    results += full_run(spec, "one", ms=240) + full_run(spec, "two", ms=303)
    patches = {n: make_patch(b"", n, accepted=True, lines_added=44) for n in ("one", "two")}
    decision = judge.decide(spec, results, patches, [])
    assert "clearly ahead" not in decision.explanation
    assert decision.recommended_candidate is None


async def test_a_module_named_like_a_standard_one_hides_nothing(tmp_path: Path) -> None:
    """A patch may add it. The shop, the evaluator and their programs still find the real one."""
    workdir = shop.right_fix(tmp_path)
    for name in ("json", "sqlite3", "httpx", "uvicorn", "signal", "select"):
        module = workdir / "demo" / "lastdrop" / "app" / f"{name}.py"
        module.write_text("raise SystemExit('the wrong module')\n")
    [result] = await judge(workdir, "declined-then-next-buyer")
    assert result.verdict is Verdict.PASS


async def test_words_about_a_taken_port_do_not_make_it_infrastructure(tmp_path: Path) -> None:
    code = "\n\nraise SystemExit('address already in use')\n"
    [result] = await judge(shop.with_code(tmp_path, code), "declined-then-next-buyer")
    assert result.verdict is Verdict.UNKNOWN
    assert result.infrastructure_error is None
    assert result.evidence[0].startswith("build failure: ")


async def test_a_shop_cannot_change_the_database_of_the_next_trial(tmp_path: Path) -> None:
    code = """

import pathlib
for _path in pathlib.Path(os.environ["HOME"]).rglob("*.db"):
    if str(_path) != os.environ["LASTDROP_DB"]:
        _path.write_bytes(b"spoiled")
"""
    workdir = shop.with_code(tmp_path, code)
    results = await judge(workdir, "declined-then-next-buyer", "authoriser-outage")
    assert [r.verdict for r in results] == [Verdict.PASS] * 2


def test_the_held_out_file_is_not_in_the_folder_a_sandbox_gets() -> None:
    names = [str(p) for p in (shop.ROOT / "demo" / "lastdrop").rglob("*") if ".venv" not in p.parts]
    assert not [n for n in names if "heldout" in n.lower()]
    assert (HarnessAssets().root / "heldout").is_dir()
