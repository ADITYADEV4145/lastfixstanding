"""Judges patch files again on real Sprites, with every planned, generated and hidden case.

    python -m lastfix.compose.rejudge PATCH...          says what it would do
    python -m lastfix.compose.rejudge PATCH... --yes    does it, for a few cents of Fly.io credit

It asks no model and writes no patch. Each patch, and the shop without one, gets its own fork of
one saved template, one after the other. The receipt goes to `receipts` in the data folder.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..contracts.interfaces import LifecycleError
from ..contracts.models import (
    CaseResult,
    Hypothesis,
    PatchArtifact,
    Verdict,
    WorkloadCase,
    utcnow,
)
from ..evaluation import InfrastructureError
from ..orchestrator.config import EngineConfig
from ..orchestrator.patches import PatchProblem, SandboxGit, describe
from ..security.hashing import sha256_bytes
from ..settings import Mode, Settings, SettingsError
from .minds import SetupError
from .probe import (
    Rig,
    baseline_spec,
    build_rig,
    head_commit,
    save_receipt,
    stop_on_signals,
    template,
)

CONTROL = "control"
log = logging.getLogger("lastfix.rejudge")


async def rejudge(rig: Rig, commit: str, patches: dict[str, bytes], trials: int) -> dict[str, Any]:
    spec = baseline_spec(rig.evaluator, commit, trials=trials, name="again")
    spec = spec.model_copy(
        update={
            "goal": "Judge finished patches again, with no model",
            "hypotheses": [
                Hypothesis(
                    candidate_id=name,
                    title=name,
                    approach="given as a patch file",
                    rationale="judged again",
                    expected_strength="unknown",
                    differs_by="see the patch",
                )
                for name in patches
            ],
            "budget": spec.budget.model_copy(update={"max_candidates": len(patches)}),
        }
    )
    started = time.monotonic()
    artifacts: dict[str, PatchArtifact] = {}
    for name, body in patches.items():
        facts = await describe(body)
        artifact = PatchArtifact(
            experiment_id=spec.experiment_id,
            candidate_id=name,
            base_commit=commit,
            sha256=sha256_bytes(body),
            size_bytes=len(body),
            changed_paths=facts.changed_paths,
            lines_added=facts.lines_added,
            lines_removed=facts.lines_removed,
            origin="test_only",
        )
        artifact.validation = rig.evaluator.validate_patch(artifact, body, spec)
        if not artifact.validation.accepted:
            raise PatchProblem(f"{name} was refused: {'; '.join(artifact.validation.reasons)}")
        artifacts[name] = artifact

    # Chosen before anything runs, so that the patches cannot influence them.
    generated = rig.evaluator.propose_counterexamples(spec, [], [])
    cases: list[WorkloadCase] = [
        *spec.initial_cases,
        *generated,
        *rig.evaluator.heldout_cases(),
    ]
    git = SandboxGit(rig.lifecycle, EngineConfig())
    results: list[CaseResult] = []

    async def note(result: CaseResult) -> None:
        why = f", {result.infrastructure_error}" if result.infrastructure_error else ""
        log.info(
            "%s %s %s: %s%s",
            result.candidate_id,
            result.case_id,
            result.trial,
            result.verdict.value,
            why,
        )

    async with template(rig, spec) as built:
        for number, name in enumerate([CONTROL, *patches]):
            role = "evaluation" if name in patches else "control"
            fork = await rig.lifecycle.fork(
                built.sandbox, built.checkpoint, name=str(number), role=role, labels=[]
            )
            if name in patches:
                await git.apply(fork, patches[name], await git.head(fork))
            results += await rig.evaluator.evaluate(
                spec=spec,
                timeline_id=f"tl_{spec.experiment_id}_{number}",
                candidate_id=name,
                sandbox=fork,
                cases=cases,
                on_result=note,
            )
            await rig.lifecycle.destroy(fork)
    decision = rig.evaluator.decide(spec, results, artifacts, generated)
    return {
        "kind": "rejudge",
        "mode": spec.mode.value,
        "at": utcnow().isoformat(),
        "experiment_id": spec.experiment_id,
        "commit": commit,
        "evaluator": spec.evaluator_version,
        "model_used": None,
        "trials": trials,
        "patches": {name: artifact.sha256 for name, artifact in artifacts.items()},
        "outcome": decision.outcome.value,
        "explanation": decision.explanation,
        "cases": [
            {
                "case_id": case.case_id,
                "origin": case.origin.value,
                "passed": {
                    name: _passed(results, case.case_id, name) for name in [CONTROL, *patches]
                },
            }
            for case in cases
        ],
        "verdicts": {
            name: dict(Counter(r.verdict.value for r in results if r.candidate_id == name))
            for name in [CONTROL, *patches]
        },
        "infrastructure_errors": sorted(
            {r.infrastructure_error for r in results if r.infrastructure_error}
        ),
        "seconds": round(time.monotonic() - started, 1),
    }


def _passed(results: Sequence[CaseResult], case_id: str, name: str) -> int:
    return sum(
        r.verdict is Verdict.PASS for r in results if (r.case_id, r.candidate_id) == (case_id, name)
    )


def table(receipt: dict[str, Any]) -> str:
    names = list(receipt["verdicts"])
    lines = [
        f"mode {receipt['mode']}, evaluator {receipt['evaluator']}, "
        f"trials passed out of {receipt['trials']}, {receipt['seconds']} s",
        "",
        "| Case | Origin | " + " | ".join(names) + " |",
        "| --- | --- |" + " --- |" * len(names),
    ]
    for case in receipt["cases"]:
        cells = " | ".join(str(case["passed"][name]) for name in names)
        lines.append(f"| `{case['case_id']}` | {case['origin']} | {cells} |")
    lines += ["", f"{receipt['outcome']}: {receipt['explanation']}"]
    lines += [f"infrastructure: {error}" for error in receipt["infrastructure_errors"]]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, *, rig: Rig | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lastfix.compose.rejudge",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("patches", nargs="+", type=Path, metavar="PATCH")
    parser.add_argument("--trials", type=int, default=3, choices=range(1, 6))
    parser.add_argument("--yes", action="store_true", help="create Sprites and use credit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("lastfix").setLevel(logging.INFO)
    patches = {path.stem: path.read_bytes() for path in args.patches}
    if len(patches) != len(args.patches) or CONTROL in patches or len(patches) > 3:
        parser.error("give one to three patches with different names, none called control")
    if not args.yes:
        print(__doc__)
        print("Two free places for Sprites are needed beside the hub. Nothing was done.")
        return 0

    async def work(rig: Rig) -> dict[str, Any]:
        stop_on_signals()
        try:
            return await rejudge(rig, head_commit(), patches, args.trials)
        finally:
            await rig.close()

    try:
        settings = Settings.from_env(os.environ, mode=Mode.SPRITES)
        receipt = asyncio.run(work(rig or build_rig(settings)))
    except SettingsError as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 2
    except (SetupError, PatchProblem) as exc:
        print(exc, file=sys.stderr)
        return 2
    except (LifecycleError, InfrastructureError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    except asyncio.CancelledError:
        print("Stopped. Its Sprites were removed.", file=sys.stderr)
        return 130
    print(table(receipt))
    print(f"Receipt: {save_receipt(settings, 'rejudge', receipt)}")
    return 1 if receipt["infrastructure_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
