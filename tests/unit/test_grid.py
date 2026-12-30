"""The recorded grid behind "Try to break it" is complete, and it belongs to this repository."""

from __future__ import annotations

from collections import Counter
from itertools import product

from lastfix.contracts.models import ExecutionMode, Verdict
from lastfix.evaluation import LastDropEvaluator
from lastfix.evaluation.cases import runnable
from lastfix.evaluation.workload import HarnessTiming, build_trace
from lastfix.grid import CONTROL, FIXES, SEEDS, TRIALS, Options, every_case, load
from lastfix.rehearsal import FOLDER
from lastfix.security.hashing import sha256_bytes

GRID = load()


def test_the_file_covers_exactly_the_options_offered() -> None:
    cases, left_out = every_case()
    assert GRID.options == Options()
    assert GRID.cases == cases
    assert GRID.left_out == left_out
    o = GRID.options
    chosen = [
        (
            c.params.buyers,
            (c.params.quantity, c.params.initial_stock),
            c.params.duplicate_timing,
            c.params.restart_during_auth,
            c.params.server_workers,
        )
        for c in cases
    ]
    orders = [(x.quantity, x.initial_stock) for x in o.orders]
    every = set(product(o.buyers, orders, o.repeats, o.crash, o.processes))
    unfair = {c for c in every if c[2] == "after_timeout" and c[3]}
    assert set(chosen) == every - unfair
    assert len(left_out) == len(unfair)
    assert all(runnable(c.params) is None for c in cases)


def test_every_combination_has_every_trial_of_every_fix() -> None:
    counted = Counter((r.case_id, r.candidate_id, r.trial, r.seed) for r in GRID.results)
    expected = {
        (case.case_id, fix, n + 1, SEEDS[n])
        for case in GRID.cases
        for fix in [CONTROL, *FIXES]
        for n in range(TRIALS)
    }
    assert set(counted) == expected
    assert set(counted.values()) == {1}


def test_the_file_was_measured_with_these_patches_and_this_evaluator() -> None:
    evaluator = LastDropEvaluator()
    assert GRID.evaluator_version == evaluator.version
    assert GRID.fixture_digest == evaluator.fixture_digest
    assert GRID.mode is ExecutionMode.LOCAL
    assert [f.fix_id for f in GRID.fixes] == [CONTROL, *FIXES]
    for fix in GRID.fixes[1:]:
        body = (FOLDER / "patches" / f"{fix.fix_id}.patch").read_bytes()
        assert fix.patch.encode() == body
        assert fix.sha256 == sha256_bytes(body)


def test_a_verdict_never_contradicts_its_reasons() -> None:
    for r in GRID.results:
        assert (r.verdict is Verdict.PASS) == (not r.problems)
        if r.verdict in (Verdict.PASS, Verdict.FAIL):
            assert r.orders_committed is not None and r.infrastructure_error is None


def test_requests_were_the_same_for_every_fix() -> None:
    for case in GRID.cases:
        assert GRID.workload_digests[case.case_id] == [
            build_trace(case, seed, HarnessTiming()).digest for seed in SEEDS
        ]
