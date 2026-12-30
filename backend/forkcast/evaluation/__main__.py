"""Replays the evaluation on this machine: python -m forkcast.evaluation --patch a.patch b.patch"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from ..contracts.models import (
    Budget,
    CaseResult,
    ExecutionMode,
    ExperimentSpec,
    HardConstraint,
    Hypothesis,
    InvariantId,
    PatchArtifact,
    SandboxRef,
    Verdict,
    WorkloadCase,
)
from ..security.hashing import sha256_bytes
from .assets import APP_SUBDIR, REPO_ROOT
from .decision import CONTROL
from .evaluator import LastDropEvaluator, default_source
from .patches import EDITABLE, PROTECTED, PatchError, apply_patch, parse_patch


def _head() -> str:
    done = subprocess.run(  # noqa: S603
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    return done.stdout.strip() if done.returncode == 0 else "0" * 40


def _spec(evaluator: LastDropEvaluator, names: list[str], trials: int, base: str) -> ExperimentSpec:
    version, digest = evaluator.heldout_digest()
    lock = (REPO_ROOT / APP_SUBDIR / "uv.lock").read_bytes()
    return ExperimentSpec(
        project_id="local-replay",
        goal="Stop LastDrop from selling more than it has",
        base_commit=base,
        fixture_id=evaluator.fixture_id,
        fixture_digest=evaluator.fixture_digest,
        lockfile_digest=sha256_bytes(lock),
        evaluator_version=evaluator.version,
        mode=ExecutionMode.LOCAL,
        hypotheses=[
            Hypothesis(
                candidate_id=name,
                title=name,
                approach="given as a patch file",
                rationale="local replay",
                expected_strength="unknown",
                differs_by="see the patch",
            )
            for name in names
        ],
        constraints=[
            HardConstraint(constraint_id=i.value.replace("_", "-"), description=i, invariant=i)
            for i in InvariantId
        ],
        initial_cases=evaluator.initial_cases(),
        heldout_suite_version=version,
        heldout_suite_digest=digest,
        trials=trials,
        allowed_paths=[EDITABLE],
        forbidden_paths=list(PROTECTED),
        budget=Budget(max_candidates=3),
    )


def _artifact(spec: ExperimentSpec, name: str, body: bytes) -> PatchArtifact:
    try:
        changes = parse_patch(body)
    except PatchError as exc:
        sys.exit(f"{name}: {exc}")
    return PatchArtifact(
        experiment_id=spec.experiment_id,
        candidate_id=name,
        base_commit=spec.base_commit,
        sha256=sha256_bytes(body),
        size_bytes=len(body),
        changed_paths=[c.path for c in changes],
        lines_added=sum(c.added for c in changes),
        lines_removed=sum(c.removed for c in changes),
        origin="test_only",
    )


def _checkout(scratch: Path, name: str, base_commit: str) -> Path:
    workdir = scratch / name
    workdir.mkdir()
    default_source(REPO_ROOT).export(base_commit, workdir)
    return workdir


def _row(case: WorkloadCase, results: list[CaseResult], names: list[str]) -> str:
    cells = []
    for name in names:
        mine = [r.verdict for r in results if (r.case_id, r.candidate_id) == (case.case_id, name)]
        counts = Counter(mine)
        good = counts[Verdict.PASS]
        cells.append(f"{good}/{len(mine)}")
    return f"| `{case.case_id}` | {case.origin.value} | " + " | ".join(cells) + " |"


async def replay(patches: list[Path], trials: int) -> int:
    evaluator = LastDropEvaluator()
    names = [path.stem for path in patches]
    spec = _spec(evaluator, names or ["none"], trials, _head())
    artifacts = {}
    generated: list[WorkloadCase] = []
    results: list[CaseResult] = []

    async def note(result: CaseResult) -> None:
        print(
            f"{result.candidate_id} {result.case_id} {result.trial}: {result.verdict.value}",
            file=sys.stderr,
        )

    with tempfile.TemporaryDirectory(prefix="forkcast-replay-") as scratch:
        for name, path in [(CONTROL, None), *zip(names, patches, strict=True)]:
            workdir = _checkout(Path(scratch), name, spec.base_commit)
            if path is not None:
                body = path.read_bytes()
                artifact = _artifact(spec, name, body)
                artifact.validation = evaluator.validate_patch(artifact, body, spec)
                artifacts[name] = artifact
                if not artifact.validation.accepted:
                    print(f"{name} refused: {artifact.validation.reasons}")
                    continue
                apply_patch(workdir, body)
            sandbox = SandboxRef(
                name=name,
                sandbox_id=f"local-{name}",
                mode=ExecutionMode.LOCAL,
                workdir=str(workdir),
                experiment_id=spec.experiment_id,
                role="evaluation",
            )
            # The same cases for everyone, so they are chosen before anyone runs.
            generated = generated or evaluator.propose_counterexamples(spec, [], [])
            started = time.monotonic()
            results += await evaluator.evaluate(
                spec=spec,
                timeline_id=f"local-{name}",
                candidate_id=name,
                sandbox=sandbox,
                cases=[*spec.initial_cases, *generated, *evaluator.heldout_cases()],
                on_result=note,
            )
            print(f"{name}: evaluated in {time.monotonic() - started:.1f} s")

    columns = [CONTROL, *names]
    print(f"\nmode local, evaluator {evaluator.version}, trials passed out of {trials}\n")
    print("| Case | Origin | " + " | ".join(columns) + " |")
    print("| --- | --- |" + " --- |" * len(columns))
    for case in [*spec.initial_cases, *generated, *evaluator.heldout_cases()]:
        print(_row(case, results, columns))
    if not names:
        return 0
    decision = evaluator.decide(spec, results, artifacts, generated)
    print(f"\n{decision.outcome.value}: {decision.explanation}\n")
    for summary in [decision.baseline, *decision.candidates]:
        shown = [f"{m.metric.value}={m.value} (n={m.samples})" for m in summary.metrics]
        print(f"{summary.candidate_id}: qualified={summary.qualified} {', '.join(shown)}")
        for reason in summary.rejection_reasons:
            print(f"  - {reason}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="python -m forkcast.evaluation")
    parser.add_argument("--patch", type=Path, nargs="*", default=[], help="up to three patches")
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    sys.exit(asyncio.run(replay(args.patch, args.trials)))
