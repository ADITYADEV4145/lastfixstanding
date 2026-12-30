"""Measures a few cells of the recorded grid again, with the real evaluator and real processes."""

from __future__ import annotations

import subprocess
import sys

import pytest
from lastfix.grid import CONTROL, load

from tests.unit.test_eval_support import ROOT, needs_git

pytestmark = needs_git

GRID = load()

# One of each kind, and the fix that is left. These end the same way in every trial.
SAMPLE = [
    ("15-buyers-one-each", CONTROL),
    ("15-buyers-one-each-crash", "take-then-pay"),
    ("15-buyers-one-each-sent-twice", "pay-then-refund"),
    ("15-buyers-one-each-sent-twice-crash-two-processes", "hold-then-confirm"),
    ("5-buyers-two-each-sent-again", "hold-then-confirm"),
]


@pytest.mark.parametrize(("case_id", "fix_id"), SAMPLE)
def test_the_command_on_the_page_gives_the_recorded_result(case_id: str, fix_id: str) -> None:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "lastfix.grid", "replay", case_id, fix_id],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    recorded = [r for r in GRID.results if (r.case_id, r.candidate_id) == (case_id, fix_id)]
    assert len(recorded) == GRID.trials
    now = [line for line in done.stdout.splitlines() if line.startswith("  now ")]
    assert [line.split()[1].rstrip(":") for line in now] == [r.verdict.value for r in recorded]
    # The figures too, not only the verdict: orders, stock left and charges.
    for line, r in zip(now, recorded, strict=True):
        assert (
            f"{r.orders_committed} orders, {r.final_stock} left, {r.charges_captured} charged"
            in line
        )
    assert "has changed since" not in done.stdout


def test_the_lock_breaks_again_with_two_processes() -> None:
    """Which process gets a request is up to the system, so a single trial can go well.

    Measured again ten times, 25 of 30 trials failed and none of the ten runs passed in full.
    """
    case_id, fix_id = "15-buyers-one-each-two-processes", "one-till"
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "lastfix.grid", "replay", case_id, fix_id],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "it broke" in done.stdout
    assert "2 orders, -1 left, 2 charged" in done.stdout


def test_the_command_refuses_a_case_that_is_not_in_the_file() -> None:
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "lastfix.grid", "replay", "no-such-case", CONTROL],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode != 0
    assert "no such case" in done.stderr
