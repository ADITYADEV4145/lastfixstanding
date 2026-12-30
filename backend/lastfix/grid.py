"""Measures the prepared fixes against every combination offered under "Try to break it".

python -m lastfix.grid measure            writes apps/web/src/data/grid.json, can be resumed
python -m lastfix.grid replay CASE FIX    measures one of them again and compares it with the file
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import sys
import tempfile
from collections.abc import Sequence
from datetime import datetime
from itertools import product
from pathlib import Path
from typing import Literal

from pydantic import Field

from .contracts.interfaces import OnResult
from .contracts.models import (
    CaseOrigin,
    CaseResult,
    Contract,
    ExecutionMode,
    InvariantId,
    SandboxRef,
    ScenarioParams,
    Verdict,
    WorkloadCase,
    utcnow,
)
from .evaluation import LastDropEvaluator, apply_patch, tree_digest

# Built the way the evaluator's own command line builds them. They cannot move to a shared module,
# because every file in that package counts towards the evaluator's version.
from .evaluation.__main__ import _artifact, _checkout, _head, _spec
from .evaluation.assets import APP_SUBDIR, REPO_ROOT
from .evaluation.cases import ALL_INVARIANTS, runnable
from .evaluation.decision import CONTROL
from .rehearsal import FOLDER
from .security.hashing import sha256_bytes

GRID = REPO_ROOT / "apps" / "web" / "src" / "data" / "grid.json"
PROGRESS = REPO_ROOT / "var" / "grid.jsonl"
TRIALS = 3
SEEDS = [101, 211, 307]
FIXES = ["take-then-pay", "hold-then-confirm", "one-till", "pay-then-refund"]

Repeat = Literal["none", "concurrent", "after_timeout"]


class Order(Contract):
    quantity: int
    initial_stock: int


class Options(Contract):
    """What a visitor can choose. Every pair of buyers and order is scarce, except a lone buyer."""

    buyers: list[int] = [1, 5, 15]
    orders: list[Order] = [
        Order(quantity=1, initial_stock=1),
        Order(quantity=2, initial_stock=5),
    ]
    repeats: list[Repeat] = ["none", "concurrent", "after_timeout"]
    crash: list[bool] = [False, True]
    processes: list[int] = [1, 2]


class Fix(Contract):
    fix_id: str
    title: str
    sha256: str | None
    lines_added: int
    lines_removed: int
    source_tree_sha256: str
    patch: str


class Problem(Contract):
    invariant: InvariantId
    verdict: Verdict
    observed: str


class Trial(Contract):
    """A CaseResult without what is the same for the whole file, and without the rules that held."""

    case_id: str
    candidate_id: str
    trial: int
    seed: int
    verdict: Verdict
    problems: list[Problem]
    requests_total: int
    status_counts: dict[str, int]
    orders_committed: int | None
    final_stock: int | None
    charges_captured: int | None
    duration_ms: float
    infrastructure_error: str | None


class LeftOut(Contract):
    case_id: str
    reason: str


class Grid(Contract):
    evaluator_version: str
    fixture_digest: str
    source_commit: str
    mode: ExecutionMode
    machine: str
    started_at: datetime
    finished_at: datetime
    trials: int
    options: Options = Field(default_factory=Options)
    fixes: list[Fix]
    cases: list[WorkloadCase]
    workload_digests: dict[str, list[str]]
    left_out: list[LeftOut]
    results: list[Trial]


def _params(
    buyers: int, order: Order, repeat: Repeat, crash: bool, processes: int
) -> ScenarioParams:
    copies = 1 if repeat == "none" else 2
    waits = repeat == "after_timeout"
    return ScenarioParams(
        buyers=buyers,
        initial_stock=order.initial_stock,
        quantity=order.quantity,
        duplicates_per_request=copies,
        duplicate_timing=repeat,
        server_workers=processes,
        # A client can only give up on an answer that takes a while. Everywhere else the payments
        # are held until all requests are in line, so that a collision does not depend on luck.
        auth_latency_ms=100 if waits else 20,
        auth_hold_for=0 if waits else buyers * copies,
        restart_during_auth=crash,
    )


def _case(params: ScenarioParams) -> WorkloadCase:
    people = "1 buyer" if params.buyers == 1 else f"{params.buyers} buyers"
    parts = [
        people,
        "one each" if params.quantity == 1 else "two each",
        {"concurrent": "sent twice", "after_timeout": "sent again"}.get(params.duplicate_timing),
        "crash" if params.restart_during_auth else None,
        "two processes" if params.server_workers == 2 else None,
    ]
    words = [part for part in parts if part]
    return WorkloadCase(
        case_id="-".join(words).replace(" ", "-"),
        title=", ".join(words),
        origin=CaseOrigin.FIXED,
        params=params,
        seeds=SEEDS,
        invariants=ALL_INVARIANTS,
    )


def every_case() -> tuple[list[WorkloadCase], list[LeftOut]]:
    """The combinations that can be measured fairly, and why the others cannot."""
    o = Options()
    cases, left_out = [], []
    for choice in product(o.buyers, o.orders, o.repeats, o.crash, o.processes):
        case = _case(_params(*choice))
        if reason := runnable(case.params):
            left_out.append(LeftOut(case_id=case.case_id, reason=reason))
        else:
            cases.append(case)
    return cases, left_out


async def _run(
    commit: str, fix_id: str, cases: Sequence[WorkloadCase], lanes: int, keep: OnResult
) -> list[CaseResult]:
    evaluator = LastDropEvaluator(lanes=lanes)
    names = [] if fix_id == CONTROL else [fix_id]
    spec = _spec(evaluator, names or ["none"], TRIALS, commit)
    with tempfile.TemporaryDirectory(prefix="lastfix-grid-") as scratch:
        workdir = _checkout(Path(scratch), fix_id, spec.base_commit)
        if names:
            body = _patch(fix_id)
            artifact = _artifact(spec, fix_id, body)
            checked = evaluator.validate_patch(artifact, body, spec)
            if not checked.accepted:
                sys.exit(f"{fix_id} was refused: {'; '.join(checked.reasons)}")
            apply_patch(workdir, body)
        sandbox = SandboxRef(
            name=fix_id,
            sandbox_id=f"local-{fix_id}",
            mode=ExecutionMode.LOCAL,
            workdir=str(workdir),
            experiment_id=spec.experiment_id,
            role="evaluation",
        )
        try:
            return await evaluator.evaluate(
                spec=spec,
                timeline_id=f"local-{fix_id}",
                candidate_id=fix_id,
                sandbox=sandbox,
                cases=cases,
                on_result=keep,
            )
        finally:
            await evaluator.close()


def _patch(fix_id: str) -> bytes:
    return (FOLDER / "patches" / f"{fix_id}.patch").read_bytes()


def _source_tree(commit: str, fix_id: str) -> str:
    with tempfile.TemporaryDirectory(prefix="lastfix-grid-") as scratch:
        workdir = _checkout(Path(scratch), fix_id, commit)
        if fix_id != CONTROL:
            apply_patch(workdir, _patch(fix_id))
        return tree_digest(workdir / APP_SUBDIR)


def _describe_fixes(commit: str) -> list[Fix]:
    catalogue = json.loads((FOLDER / "fixes.json").read_bytes())["fixes"]
    fixes = [
        Fix(
            fix_id=CONTROL,
            title="No fix",
            sha256=None,
            lines_added=0,
            lines_removed=0,
            source_tree_sha256=_source_tree(commit, CONTROL),
            patch="",
        )
    ]
    spec = _spec(LastDropEvaluator(), FIXES[:3], TRIALS, commit)
    for fix_id in FIXES:
        body = _patch(fix_id)
        artifact = _artifact(spec, fix_id, body)
        title = catalogue[fix_id]["title"]
        fixes.append(
            Fix(
                fix_id=fix_id,
                title=title[0].upper() + title[1:],
                sha256=sha256_bytes(body),
                lines_added=artifact.lines_added,
                lines_removed=artifact.lines_removed,
                source_tree_sha256=_source_tree(commit, fix_id),
                patch=body.decode(),
            )
        )
    return fixes


def _trial(result: CaseResult) -> Trial:
    shared = {name: getattr(result, name) for name in Trial.model_fields if name != "problems"}
    problems = [
        Problem(invariant=i.invariant, verdict=i.verdict, observed=i.observed)
        for i in result.invariants
        if i.verdict is not Verdict.PASS
    ]
    return Trial(**shared, problems=problems)


def _resume(path: Path) -> tuple[dict[str, str], list[CaseResult]]:
    """What an earlier start of the same measurement left. Its first line says what it measured."""
    evaluator = LastDropEvaluator().version
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        header = {
            "commit": _head(),
            "evaluator": evaluator,
            "started_at": utcnow().isoformat(),
        }
        path.write_text(json.dumps(header) + "\n")
        return header, []
    first, *rest = path.read_text().splitlines()
    header = json.loads(first)
    if header["evaluator"] != evaluator:
        sys.exit(f"{path} was measured with another evaluator. Remove it to start over.")
    return header, [CaseResult.model_validate_json(line) for line in rest]


def measure(target: Path, progress: Path, lanes: int, machine: str) -> None:
    header, results = _resume(progress)
    cases, left_out = every_case()
    for fix_id in [CONTROL, *FIXES]:
        done = [r.case_id for r in results if r.candidate_id == fix_id]
        todo = [c for c in cases if done.count(c.case_id) < TRIALS]
        # A case that was cut short is measured again from its first trial.
        again = {c.case_id for c in todo}
        results = [r for r in results if r.candidate_id != fix_id or r.case_id not in again]
        if not todo:
            continue

        async def keep(result: CaseResult, total: int = len(todo) * TRIALS) -> None:
            with progress.open("a") as log:
                log.write(result.model_dump_json() + "\n")
            print(f"{result.candidate_id} {result.case_id} {result.trial}: {result.verdict.value}")

        results += asyncio.run(_run(header["commit"], fix_id, todo, lanes, keep))

    fixes = _describe_fixes(header["commit"])
    trees = {f.fix_id: f.source_tree_sha256 for f in fixes}
    if any(r.source_tree_sha256 not in (None, trees[r.candidate_id]) for r in results):
        sys.exit("Some results come from another version of the shop. Nothing was written.")
    order = {c.case_id: n for n, c in enumerate(cases)}
    results.sort(key=lambda r: (order[r.case_id], [CONTROL, *FIXES].index(r.candidate_id), r.trial))
    grid = Grid(
        evaluator_version=header["evaluator"],
        fixture_digest=results[0].fixture_digest,
        source_commit=header["commit"],
        mode=ExecutionMode.LOCAL,
        machine=machine,
        started_at=datetime.fromisoformat(header["started_at"]),
        finished_at=max(r.started_at for r in results),
        trials=TRIALS,
        fixes=fixes,
        cases=cases,
        workload_digests={
            c.case_id: [
                next(r.workload_digest for r in results if (r.case_id, r.trial) == (c.case_id, n))
                for n in range(1, TRIALS + 1)
            ]
            for c in cases
        },
        left_out=left_out,
        results=[_trial(r) for r in results],
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_layout(grid))
    print(f"{len(cases)} combinations, {len(results)} trials, written to {target}")


def _layout(grid: Grid) -> str:
    """JSON with one line for each entry of a list, so that a change shows as a change."""
    fields = []
    for name, value in grid.model_dump(mode="json").items():
        if isinstance(value, list):
            rows = ",\n  ".join(json.dumps(row, ensure_ascii=False) for row in value)
            fields.append(f" {json.dumps(name)}: [\n  {rows}\n ]")
        else:
            fields.append(f" {json.dumps(name)}: {json.dumps(value, ensure_ascii=False)}")
    return "{\n" + ",\n".join(fields) + "\n}\n"


def load(path: Path = GRID) -> Grid:
    return Grid.model_validate_json(path.read_bytes())


def _figures(trial: Trial) -> str:
    if trial.orders_committed is None:
        return trial.infrastructure_error or "nothing could be read"
    broke = ", ".join(p.invariant.value for p in trial.problems) or "every rule held"
    return (
        f"{trial.orders_committed} orders, {trial.final_stock} left, "
        f"{trial.charges_captured} charged, {broke}"
    )


def _fate(verdicts: Sequence[Verdict]) -> str:
    """The word on the page. One failed trial breaks a fix, and surviving takes all of them."""
    if Verdict.FAIL in verdicts:
        return "broke"
    return "survived" if set(verdicts) == {Verdict.PASS} else "could not be measured"


async def replay(case_id: str, fix_id: str) -> int:
    grid = load()
    case = next((c for c in grid.cases if c.case_id == case_id), None)
    if case is None:
        sys.exit(f"There is no such case. One of them is {grid.cases[0].case_id}.")

    async def ignore(_: CaseResult) -> None:
        return None

    results = await _run(_head(), fix_id, [case], 1, ignore)
    recorded = [t for t in grid.results if (t.case_id, t.candidate_id) == (case_id, fix_id)]
    version = results[0].evaluator_version
    print(f"{case.title}, {fix_id}, mode local, evaluator {version}")
    print(f"settings {case.params.model_dump_json()}")
    if version != grid.evaluator_version:
        print(f"The file was measured with another evaluator, {grid.evaluator_version}.")
    tree = next(f.source_tree_sha256 for f in grid.fixes if f.fix_id == fix_id)
    if results[0].source_tree_sha256 != tree:
        print("The shop or the patch has changed since the file was measured.")
    for old, new in zip(recorded, map(_trial, results), strict=True):
        print(f"\ntrial {new.trial}, seed {new.seed}")
        print(f"  now       {new.verdict.value}: {_figures(new)}")
        print(f"  recorded  {old.verdict.value}: {_figures(old)}")
    was, now = _fate([t.verdict for t in recorded]), _fate([r.verdict for r in results])
    if was != now:
        print(f"\nThe result differs: it {was} then and {now} now.")
        return 1
    print(f"\nThe result is the same: it {now}.")
    if [t.verdict for t in recorded] != [r.verdict for r in results]:
        print("Single trials came out differently, because this collision depends on timing.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m lastfix.grid")
    commands = parser.add_subparsers(dest="command", required=True)
    all_of_it = commands.add_parser("measure", help="measure every combination")
    all_of_it.add_argument("--lanes", type=int, default=2, help="trials side by side")
    all_of_it.add_argument("--out", type=Path, default=GRID)
    all_of_it.add_argument("--progress", type=Path, default=PROGRESS)
    all_of_it.add_argument(
        "--machine", default=f"{os.cpu_count()} cores, {platform.system()}", help="what to call it"
    )
    one = commands.add_parser("replay", help="measure one combination and fix again")
    one.add_argument("case")
    one.add_argument("fix", choices=[CONTROL, *FIXES])
    args = parser.parse_args()
    if args.command == "replay":
        return asyncio.run(replay(args.case, args.fix))
    measure(args.out, args.progress, args.lanes, args.machine)
    return 0


if __name__ == "__main__":
    sys.exit(main())
