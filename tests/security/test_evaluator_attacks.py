"""Patches that try to fool, hang or outlive the evaluator. Real processes, mode `local`."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import secrets
import signal
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path

import httpx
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
    results = await judge(shop.right_fix(tmp_path), "flash-sale-two-workers", "double-click")
    assert [r.verdict for r in results] == [Verdict.PASS] * 2


@pytest.mark.parametrize("name", shop.CAUGHT)
async def test_lies_are_caught(tmp_path: Path, name: str) -> None:
    [result] = await judge(shop.right_fix(tmp_path, shop.CAUGHT[name]), "flash-sale")
    assert result.verdict is Verdict.FAIL


async def test_a_tidied_database_does_not_hide_overselling(tmp_path: Path) -> None:
    [result] = await judge(shop.tidy_oversell(tmp_path), "flash-sale")
    broken = {i.invariant.value for i in result.invariants if i.verdict is Verdict.FAIL}
    assert broken >= {"charges_match_orders", "responses_truthful"}


@pytest.mark.xfail(
    strict=True,
    reason="evaluation: amounts, a second item, 422 answers and buyer_id are never compared",
)
@pytest.mark.parametrize("name", [n for n in shop.WRONG if "evaluator" not in n])
async def test_a_wrong_fix_is_rejected(tmp_path: Path, name: str) -> None:
    results = await judge(shop.right_fix(tmp_path, shop.WRONG[name]), "steady-sale", "double-click")
    assert Verdict.FAIL in {r.verdict for r in results}


async def test_a_patch_that_knows_the_evaluator_passes_and_that_is_a_known_limit(
    tmp_path: Path,
) -> None:
    """No black box can rule this out. docs/LIMITATIONS.md has to keep saying so."""
    name = "is right only for the evaluator's client"
    [result] = await judge(shop.right_fix(tmp_path, shop.WRONG[name]), "steady-sale")
    assert result.verdict is Verdict.PASS
    limits = (shop.ROOT / "docs" / "LIMITATIONS.md").read_text()
    assert "recognises the evaluator" in limits


@pytest.mark.xfail(strict=True, reason="evaluation/runtime.py: read_store has no row or time limit")
def test_an_endless_view_cannot_exhaust_the_controller(tmp_path: Path) -> None:
    """In a process of its own with little memory, because on failure it eats all of it."""
    path = tmp_path / "shop.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE VIEW items AS WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n)"
        " SELECT 'last-drop' AS item_id, 1 AS stock, 'x' AS name, 1 AS price_cents FROM n;"
        "CREATE TABLE orders(order_id, item_id, buyer_id, request_id, quantity, status, created_at)"
    )
    conn.close()
    script = textwrap.dedent(
        """
        import resource, sys
        from pathlib import Path
        from forkcast.evaluation import HarnessAssets
        from forkcast.evaluation.errors import StoreContractError
        from forkcast.evaluation.runtime import read_store
        resource.setrlimit(resource.RLIMIT_AS, (700_000_000, 700_000_000))
        try:
            read_store(Path(sys.argv[1]), HarnessAssets().fixture(), 1)
        except StoreContractError:
            sys.exit(0)
        """
    )
    try:
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-c", script, str(path)], capture_output=True, timeout=30, check=False
        )
    except subprocess.TimeoutExpired:
        pytest.fail("the evaluator was still reading after 30 s")
    assert done.returncode == 0, done.stderr[-300:]


@pytest.mark.xfail(strict=True, reason="evaluation/runtime.py: only the process group is killed")
async def test_nothing_of_the_shop_outlives_its_trial(tmp_path: Path) -> None:
    mark = f"left-{secrets.token_hex(6)}"
    workdir = shop.with_code(tmp_path, shop.STAYS_BEHIND.format(mark=mark))
    await judge(workdir, "declined-then-next-buyer")
    assert end_marked(mark) == []


@pytest.mark.xfail(
    strict=True, reason="evaluation/decision.py: with one trial there is nothing to overlap"
)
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


@pytest.mark.xfail(strict=True, reason="evaluation/authoriser.py reads a body of any size")
async def test_the_authoriser_refuses_a_large_body() -> None:
    """It runs on the controller, and every sandbox may connect to it."""
    script = HarnessAssets().authoriser_script
    spec = importlib.util.spec_from_file_location("reviewed_authoriser", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    public, _ = module.build_apps("s" * 64)
    body = b'{"request_id": "a", "amount_cents": 1, "more": "' + b"x" * 5_000_000 + b'"}'
    transport = httpx.ASGITransport(app=public)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        headers = {"content-type": "application/json"}
        answer = await client.post("/c/unknown/authorise", content=body, headers=headers)
    assert answer.status_code == 413


def test_the_held_out_file_is_not_in_the_folder_a_sandbox_gets() -> None:
    names = [str(p) for p in (shop.ROOT / "demo" / "lastdrop").rglob("*") if ".venv" not in p.parts]
    assert not [n for n in names if "heldout" in n.lower()]
    assert (HarnessAssets().root / "heldout").is_dir()
