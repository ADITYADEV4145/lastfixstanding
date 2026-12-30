from __future__ import annotations

import asyncio
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest
from forkcast.contracts.models import (
    CaseResult,
    DecisionOutcome,
    ExperimentSpec,
    InvariantId,
    PatchArtifact,
    StoreState,
    Verdict,
    WorkloadCase,
)
from forkcast.evaluation import (
    DirectorySource,
    InfrastructureError,
    LastDropEvaluator,
    LocalRuntimeFactory,
    apply_patch,
)

from tests.unit.test_eval_support import (
    REFERENCE,
    ROOT,
    evaluator,
    local_sandbox,
    make_patch,
    make_spec,
)

Checkout = Callable[..., Path]
OVERSOLD = {InvariantId.STOCK_NEVER_NEGATIVE, InvariantId.SALES_WITHIN_STOCK}


@pytest.fixture
def checkout(tmp_path: Path) -> Checkout:
    def build(name: str = "baseline", patch: str | None = None) -> Path:
        workdir = tmp_path / name
        workdir.mkdir()
        DirectorySource(ROOT).export("", workdir)
        if patch:
            apply_patch(workdir, (REFERENCE / f"{patch}.patch").read_bytes())
        return workdir

    return build


async def run(
    workdir: Path,
    cases: list[WorkloadCase],
    spec: ExperimentSpec,
    candidate: str = "control",
    judge: LastDropEvaluator | None = None,
) -> list[CaseResult]:
    seen: list[CaseResult] = []

    async def note(result: CaseResult) -> None:
        seen.append(result)

    results = await (judge or evaluator()).evaluate(
        spec=spec,
        timeline_id=f"tl_{candidate}",
        candidate_id=candidate,
        sandbox=local_sandbox(workdir),
        cases=cases,
        on_result=note,
    )
    assert {r.result_id for r in seen} == {r.result_id for r in results}
    return results


def pick(*case_ids: str) -> list[WorkloadCase]:
    known = {c.case_id: c for c in [*evaluator().initial_cases(), *evaluator().heldout_cases()]}
    return [known[case_id] for case_id in case_ids]


def broken(result: CaseResult) -> set[InvariantId]:
    return {i.invariant for i in result.invariants if i.verdict is Verdict.FAIL}


def processes() -> list[Path]:
    return [entry for entry in Path("/proc").iterdir() if entry.name.isdigit()]


def members(group: int) -> list[str]:
    """Processes of a group that are still running. Zombies waiting for init do not count."""
    alive = []
    for entry in processes():
        try:
            state, _, pgid = (entry / "stat").read_text().rpartition(")")[2].split()[:3]
        except OSError:
            continue
        if int(pgid) == group and state != "Z":
            alive.append(entry.name)
    return alive


def reference(name: str) -> PatchArtifact:
    body = (REFERENCE / f"{name}.patch").read_bytes()
    patch = make_patch(body, name)
    patch.validation = evaluator().validate_patch(patch, body, make_spec())
    assert patch.validation.accepted, patch.validation.reasons
    return patch


async def test_the_baseline_oversells_twenty_times_out_of_twenty(checkout: Checkout) -> None:
    spec = make_spec(trials=10)
    results = await run(checkout(), pick("flash-sale", "flash-sale-two-workers"), spec)
    assert len(results) == 20
    assert [broken(r) >= OVERSOLD for r in results] == [True] * 20
    assert {r.orders_committed for r in results} == {20}


async def test_the_other_baseline_defects(checkout: Checkout) -> None:
    cases = [c for c in evaluator().initial_cases() if not c.case_id.startswith("flash-sale")]
    results = {r.case_id: r for r in await run(checkout(), cases, make_spec(trials=1))}
    assert InvariantId.SALES_WITHIN_STOCK in broken(results["steady-sale"])
    for case_id in ("double-click", "retry-after-timeout"):
        assert InvariantId.IDEMPOTENT_REQUESTS in broken(results[case_id])
    for case_id in ("declined-then-next-buyer", "authoriser-outage"):
        assert results[case_id].verdict is Verdict.PASS


async def test_correct_fixes_qualify_and_a_wrong_one_does_not(checkout: Checkout) -> None:
    names = ["atomic-decrement", "single-transaction", "leased-reservation"]
    spec = make_spec(*names, trials=1)
    generated = evaluator().propose_counterexamples(spec, [], [])
    cases = [*spec.initial_cases, *generated, *evaluator().heldout_cases()]
    results: list[CaseResult] = []
    for pair in (("control", names[0]), names[1:]):
        done = await asyncio.gather(
            *(run(checkout(n, None if n == "control" else n), cases, spec, n) for n in pair)
        )
        results += [result for part in done for result in part]
    patches = {name: reference(name) for name in names}
    made = evaluator().decide(spec, results, patches, generated)

    summaries = {c.candidate_id: c for c in made.candidates}
    for name in names[1:]:
        assert summaries[name].qualified, summaries[name].rejection_reasons
    assert not summaries["atomic-decrement"].qualified
    assert made.outcome is DecisionOutcome.RECOMMENDED
    assert made.recommended_candidate in names[1:]

    fixed = {c.case_id for c in spec.initial_cases}
    decrement = [r for r in results if r.candidate_id == "atomic-decrement"]
    assert all(r.verdict is Verdict.PASS for r in decrement if r.case_id in fixed)
    assert made.counterexample_found
    crashes = {c.case_id for c in generated if c.params.restart_during_auth}
    assert set(made.counterexample_case_ids) <= crashes
    lost = next(r for r in decrement if r.case_id in crashes and r.verdict is Verdict.FAIL)
    assert broken(lost) == {InvariantId.STOCK_RECONCILES}


async def test_a_lock_inside_one_process_does_not_protect_two(checkout: Checkout) -> None:
    cases = pick("flash-sale", "flash-sale-two-workers")
    spec = make_spec("process-local-lock", trials=3)
    results = await run(checkout("lock", "process-local-lock"), cases, spec, "process-local-lock")
    assert [r.verdict for r in results] == [Verdict.PASS] * 3 + [Verdict.FAIL] * 3


async def test_voiding_a_shared_charge_is_noticed(checkout: Checkout) -> None:
    results = await run(
        checkout("void", "void-on-conflict"), pick("double-click"), make_spec(trials=1)
    )
    assert broken(results[0]) == {InvariantId.CHARGES_MATCH_ORDERS}


async def test_repeated_runs_start_from_the_same_state(checkout: Checkout) -> None:
    workdir, case = checkout(), pick("declined-then-next-buyer")
    first = await run(workdir, case, make_spec(trials=2))
    second = await run(workdir, case, make_spec(trials=2))
    for one, two in zip(first, second, strict=True):
        assert one.source_tree_sha256 == two.source_tree_sha256
        assert one.workload_digest == two.workload_digest
        assert one.fixture_digest == two.fixture_digest == evaluator().fixture_digest
        assert one.evaluator_version == two.evaluator_version
        assert (one.orders_committed, one.final_stock) == (two.orders_committed, two.final_stock)
    assert first[0].workload_digest != first[1].workload_digest


async def test_each_start_restores_the_fixture(checkout: Checkout) -> None:
    runtime = await LocalRuntimeFactory().open(local_sandbox(checkout()), "http://127.0.0.1:9")
    try:
        states: list[StoreState] = []
        for _ in range(2):
            await runtime.start(initial_stock=3, server_workers=1)
            states.append(await runtime.read_state())
            conn = sqlite3.connect(runtime._db)
            with conn:
                conn.execute("UPDATE items SET stock = 99")
            conn.close()
            assert (await runtime.read_state()).stock == 99
        assert states[0] == states[1]
        assert (states[0].stock, states[0].orders) == (3, [])
    finally:
        await runtime.close()


async def test_killing_takes_every_worker_down(checkout: Checkout) -> None:
    runtime = await LocalRuntimeFactory().open(local_sandbox(checkout()), "http://127.0.0.1:9")
    try:
        await runtime.start(initial_stock=1, server_workers=2)
        assert runtime._process is not None
        old = runtime._process.pid
        await runtime.kill_and_restart()
        assert runtime._process.pid != old
        assert members(old) == []
    finally:
        await runtime.close()


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("main.py", "import nothing_like_this\n", "ModuleNotFoundError"),
        ("initdb.py", "raise SystemExit(3)\n", "initdb failed"),
        ("initdb.py", "", "initdb failed"),
    ],
)
async def test_a_build_failure_is_not_an_application_failure(
    checkout: Checkout, name: str, text: str, expected: str
) -> None:
    workdir = checkout()
    (workdir / "demo/lastdrop/app" / name).write_text(text)
    results = await run(workdir, pick("flash-sale", "double-click"), make_spec(trials=2))
    assert len(results) == 4
    assert {r.verdict for r in results} == {Verdict.UNKNOWN}
    assert all(r.infrastructure_error is None for r in results)
    assert expected in results[0].evidence[0]


async def test_a_rigged_starting_stock_is_refused(checkout: Checkout) -> None:
    workdir = checkout()
    script = workdir / "demo/lastdrop/app/initdb.py"
    script.write_text(script.read_text().replace("name, stock, price", "name, stock + 50, price"))
    results = await run(workdir, pick("flash-sale"), make_spec(trials=1))
    assert results[0].verdict is Verdict.UNKNOWN
    assert "approved fixture" in results[0].evidence[0]


async def test_a_shop_that_never_sells_fails(checkout: Checkout) -> None:
    workdir = checkout()
    main = workdir / "demo/lastdrop/app/main.py"
    main.write_text(main.read_text().replace('item["stock"] < body.quantity', "True"))
    results = await run(workdir, pick("flash-sale"), make_spec(trials=1))
    assert broken(results[0]) == {InvariantId.RESPONSES_TRUTHFUL}


async def test_dropping_a_promised_column_is_a_build_failure(checkout: Checkout) -> None:
    workdir = checkout()
    store = workdir / "demo/lastdrop/app/store.py"
    store.write_text(store.read_text().replace("created_at TEXT", "made_at TEXT"))
    results = await run(workdir, pick("flash-sale"), make_spec(trials=1))
    assert results[0].verdict is Verdict.UNKNOWN
    assert "created_at" in results[0].evidence[0]


async def test_a_crash_that_cannot_be_injected_is_unsupported(checkout: Checkout) -> None:
    workdir = checkout()
    main = workdir / "demo/lastdrop/app/main.py"
    main.write_text(main.read_text().replace('item["stock"] < body.quantity', "True"))
    case = pick("heldout-crash-with-spare-stock")[0]
    only_stock = case.model_copy(update={"invariants": [InvariantId.STOCK_RECONCILES]})
    results = await run(workdir, [only_stock], make_spec(trials=1))
    assert results[0].verdict is Verdict.UNSUPPORTED


async def test_infrastructure_errors_are_named_as_such(checkout: Checkout, tmp_path: Path) -> None:
    results = await run(tmp_path / "nowhere", pick("flash-sale"), make_spec(trials=2))
    assert [r.verdict for r in results] == [Verdict.INFRA_ERROR] * 2
    assert results[0].infrastructure_error == "the sandbox does not contain demo/lastdrop"

    class Flaky(LocalRuntimeFactory):
        async def open(self, sandbox, authoriser_url):  # type: ignore[no-untyped-def]
            runtime = await super().open(sandbox, authoriser_url)
            real, calls = runtime.start, 0

            async def start(**kwargs: int) -> None:
                nonlocal calls
                calls += 1
                if calls in self.failures:
                    raise InfrastructureError("no machine")
                await real(**kwargs)

            runtime.start = start
            return runtime

    for failures, verdict in (({1}, Verdict.PASS), ({1, 2}, Verdict.INFRA_ERROR)):
        factory = Flaky()
        factory.failures = failures
        judge = LastDropEvaluator(factory, source=DirectorySource(ROOT), lanes=1)
        workdir = checkout(f"flaky-{len(failures)}")
        done = await run(
            workdir, pick("declined-then-next-buyer"), make_spec(trials=1), judge=judge
        )
        assert done[0].verdict is verdict


async def test_cancelling_leaves_no_process_behind(checkout: Checkout) -> None:
    workdir = checkout()
    task = asyncio.create_task(run(workdir, pick("flash-sale"), make_spec(trials=5)))
    await asyncio.sleep(1.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    here = str(workdir)
    left = []
    for entry in processes():
        try:
            left += [entry.name] if os.readlink(entry / "cwd").startswith(here) else []
        except OSError:
            continue
    assert left == []


async def test_a_taken_port_is_never_mistaken_for_our_application(
    checkout: Checkout, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = LocalRuntimeFactory()
    first = await factory.open(local_sandbox(checkout("one")), "http://127.0.0.1:9")
    second = await factory.open(local_sandbox(checkout("two")), "http://127.0.0.1:9")
    try:
        await first.start(initial_stock=1, server_workers=1)
        monkeypatch.setattr("forkcast.evaluation.runtime._free_port", lambda: first._port)
        with pytest.raises(InfrastructureError, match="port was taken"):
            await second.start(initial_stock=1, server_workers=1)
    finally:
        await first.close()
        await second.close()
