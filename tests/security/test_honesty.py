"""Labels that would tell a reader something untrue about where a result came from."""

from __future__ import annotations

import pytest
from forkcast.contracts.models import DemoReport
from forkcast.rehearsal import NOTICE, WRITTEN_BY


@pytest.mark.xfail(
    strict=True,
    reason="rehearsal.py says 'not by a model', the commit that added the patches names one",
)
def test_the_rehearsal_does_not_deny_who_wrote_its_patches() -> None:
    assert "not by a model" not in NOTICE
    assert "no model" not in WRITTEN_BY


def test_a_report_always_says_where_it_ran_and_who_wrote_each_patch() -> None:
    schema = DemoReport.model_json_schema()
    parts = schema["$defs"]
    assert "mode" in parts["ExperimentSpec"]["required"]
    assert "origin" in parts["PatchArtifact"]["required"]
    assert "adapter" in parts["AgentRun"]["required"]
