from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from forkcast.contracts import models as m
from forkcast.security.redact import redact
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]


def test_exported_schemas_match_models() -> None:
    done = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts/export_schemas.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout


def test_terminal_states_have_no_exit() -> None:
    for state in m.TERMINAL_EXPERIMENT_STATES:
        assert not m.EXPERIMENT_TRANSITIONS[state]
    assert set(m.EXPERIMENT_TRANSITIONS) == set(m.ExperimentState)
    assert set(m.CANDIDATE_TRANSITIONS) == set(m.CandidateState)


def _summary(name: str, qualified: bool) -> m.CandidateSummary:
    return m.CandidateSummary(
        candidate_id=name,
        qualified=qualified,
        gate_verdict=m.Verdict.PASS if qualified else m.Verdict.FAIL,
        cases_passed=1,
        cases_failed=0,
        cases_other=0,
    )


def test_decision_cannot_name_an_unqualified_winner() -> None:
    with pytest.raises(ValidationError):
        m.Decision(
            experiment_id="exp_1",
            outcome=m.DecisionOutcome.RECOMMENDED,
            recommended_candidate="fast",
            baseline=_summary("control", False),
            candidates=[_summary("fast", False)],
            explanation="x",
            mode=m.ExecutionMode.FAKE,
        )


def test_scenario_vocabulary_is_closed() -> None:
    with pytest.raises(ValidationError):
        m.ScenarioParams.model_validate({"buyers": 2, "command": "rm -rf /"})
    with pytest.raises(ValidationError):
        m.ScenarioParams(duplicates_per_request=2)
    with pytest.raises(ValidationError):
        m.ScenarioParams(buyers=500)


def test_redaction() -> None:
    raw = "Authorization: Bearer abc\nsk-ant-" + "a" * 30 + " https://x.test/a?token=1 me@x.test"
    clean = redact(raw)
    assert "abc" not in clean and "sk-ant" not in clean
    assert "token=1" not in clean and "me@x.test" not in clean
