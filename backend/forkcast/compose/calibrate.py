"""Measures the unchanged shop on real Sprites and says how long a full run would take.

    python -m forkcast.compose.calibrate          says what it would do
    python -m forkcast.compose.calibrate --yes    does it, for a few cents of Fly.io credit

It asks no model. It has to run on the hub, because forks reach the authoriser there. The receipt
goes to `receipts` in the data folder and holds names, times and verdicts, no secrets.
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
from typing import Any

from ..contracts.interfaces import LifecycleError
from ..contracts.models import Verdict, utcnow
from ..evaluation import InfrastructureError
from ..settings import Mode, Settings, SettingsError
from .minds import SetupError
from .probe import (
    Rig,
    baseline_spec,
    build_rig,
    head_commit,
    measure,
    save_receipt,
    stop_on_signals,
    template,
)

# Counted in complete experiments against the mocked API, docs/SPRITES_RUNBOOK.md.
FORKS = {2: 10, 4: 7}
TRIALS_FOR_THREE = 144
HOURLY_CPU_USD = 0.0385
HOURLY_GB_USD = 0.021875
SANDBOX = (4, 4)
HUB = (2, 2)
PINGS = 10


async def calibrate(rig: Rig, commit: str, *, trials_wanted: int, agent_s: int) -> dict[str, Any]:
    rig.watch()
    spec = baseline_spec(rig.evaluator, commit, name="calib")
    started = time.monotonic()
    receipt: dict[str, Any] = {
        "kind": "calibration",
        "mode": spec.mode.value,
        "at": utcnow().isoformat(),
        "experiment_id": spec.experiment_id,
        "commit": commit,
        "evaluator": spec.evaluator_version,
        "model_used": None,
    }
    async with template(rig, spec) as built:
        template_s = time.monotonic() - started
        begun = time.monotonic()
        fork = await rig.lifecycle.fork(
            built.sandbox, built.checkpoint, name="1", role="control", labels=[]
        )
        fork_s = time.monotonic() - begun
        rig.seconds.pop("exec", None)
        for _ in range(PINGS):
            await rig.lifecycle.exec(fork, ["true"])
        ping_s = rig.typical()["exec"]
        begun = time.monotonic()
        results = await measure(rig, spec, fork, list(spec.initial_cases))
        measured_s = time.monotonic() - begun
        begun = time.monotonic()
        await rig.lifecycle.destroy(fork)
        destroy_s = time.monotonic() - begun
    verdicts = Counter(r.verdict for r in results)
    broken = verdicts[Verdict.INFRA_ERROR]
    receipt |= {
        "seconds": {
            "template": round(template_s, 1),
            "fork_with_rules": round(fork_s, 1),
            "destroy": round(destroy_s, 1),
            "empty_command": ping_s,
            "all_cases_once": round(measured_s, 1),
            "whole_calibration": round(time.monotonic() - started, 1),
        },
        "typical_call_seconds": rig.typical(),
        "results": [
            {
                "case_id": r.case_id,
                "verdict": r.verdict.value,
                "seconds": round(r.duration_ms / 1000, 2),
                "p95_ms": r.latency.p95_ms if r.latency else None,
                "final_stock": r.final_stock,
                "orders": r.orders_committed,
                "infrastructure_error": r.infrastructure_error,
            }
            for r in results
        ],
        "usable": bool(results) and broken == 0,
    }
    if receipt["usable"]:
        receipt["projection"] = {
            f"{slots}_slots": project(
                template_s=template_s,
                fork_s=fork_s + destroy_s,
                trial_s=measured_s / len(results),
                trials=trials_wanted,
                agent_s=agent_s,
                slots=slots,
            )
            for slots in FORKS
        }
    return receipt


def project(
    *, template_s: float, fork_s: float, trial_s: float, trials: int, agent_s: int, slots: int
) -> dict[str, float]:
    """Two candidates that both reach the last cases, which is the longest ordinary run."""
    count = TRIALS_FOR_THREE * trials / 3
    side_by_side = 1.0 if slots == 2 else 2.0
    seconds = (
        template_s + (FORKS[slots] * fork_s + count * trial_s + 2 * agent_s) / side_by_side + 30
    )
    # Every sandbox is counted as if it used its whole limit, which it does not.
    hours = seconds / 3600
    sandboxes, hub = slots * hours, hours
    most = (sandboxes * SANDBOX[0] + hub * HUB[0]) * HOURLY_CPU_USD
    most += (sandboxes * SANDBOX[1] + hub * HUB[1]) * HOURLY_GB_USD
    return {
        "minutes": round(seconds / 60, 1),
        "fly_usd_at_most": round(most, 2),
        "suggested_wall_clock_seconds": min(3600, int(seconds * 1.5 // 60 + 1) * 60),
    }


def describe(receipt: dict[str, Any]) -> str:
    lines = ["", "Measured on Fly.io:"]
    lines += [f"  {name.replace('_', ' ')}: {s} s" for name, s in receipt["seconds"].items()]
    lines += [
        f"  {r['case_id']}: {r['verdict']} in {r['seconds']} s"
        + (f" ({r['infrastructure_error']})" if r["infrastructure_error"] else "")
        for r in receipt["results"]
    ]
    if not receipt["usable"]:
        lines += [
            "",
            "Some cases ended in an infrastructure error, so nothing is projected from this.",
            "Run `python -m forkcast doctor --live --yes`, which names the part that fails.",
        ]
        return "\n".join(lines)
    lines += ["", "A full run with two fixes, projected from these times:"]
    for name, plan in receipt["projection"].items():
        lines.append(
            f"  {name.replace('_', ' ')}: about {plan['minutes']} min, at most "
            f"${plan['fly_usd_at_most']:.2f} of Fly.io credit, time limit for the plan "
            f"{plan['suggested_wall_clock_seconds']} s"
        )
    lines.append("The model's cost is not in this. The unchanged shop is expected to fail cases.")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None, *, rig: Rig | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m forkcast.compose.calibrate",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--yes", action="store_true", help="create Sprites and use credit")
    parser.add_argument("--agent-seconds", type=int, default=300, metavar="N")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("forkcast").setLevel(logging.INFO)
    if not args.yes:
        print(__doc__)
        print("Two free places for Sprites are needed beside the hub. Nothing was done.")
        return 0

    async def work(settings: Settings, rig: Rig) -> dict[str, Any]:
        stop_on_signals()
        try:
            return await calibrate(
                rig, head_commit(), trials_wanted=settings.trials, agent_s=args.agent_seconds
            )
        finally:
            await rig.close()

    try:
        settings = Settings.from_env(os.environ, mode=Mode.SPRITES)
        receipt = asyncio.run(work(settings, rig or build_rig(settings)))
    except SettingsError as exc:
        print("\n".join(exc.problems), file=sys.stderr)
        return 2
    except SetupError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (LifecycleError, InfrastructureError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    except asyncio.CancelledError:
        print("Stopped. Its Sprites were removed.", file=sys.stderr)
        return 130
    print(describe(receipt))
    print(f"Receipt: {save_receipt(settings, 'calibration', receipt)}")
    return 0 if receipt["usable"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
