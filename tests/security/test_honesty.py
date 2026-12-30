"""Labels that would tell a reader something untrue about where a result came from."""

from __future__ import annotations

import pytest
from forkcast.contracts.models import DemoReport
from forkcast.rehearsal import NOTICE, WRITTEN_BY

from tests.unit.test_eval_support import ROOT

TEXTS = [
    *("README.md", "rehearsal/README.md", "rehearsal/fixes.json", "docs/RUNNING.md"),
    *("docs/LIMITATIONS.md", "docs/DEMO_SCRIPT.md", "docs/EXPERIMENT_PROTOCOL.md"),
    *(str(p.relative_to(ROOT)) for p in (ROOT / "backend" / "forkcast").rglob("*.py")),
]


def test_the_rehearsal_says_that_its_patches_were_prepared() -> None:
    for text in (NOTICE.lower(), WRITTEN_BY):
        assert "prepared in advance, not written by a coding agent during this run" in text


@pytest.mark.parametrize("name", TEXTS)
def test_nothing_says_that_a_person_or_no_model_wrote_them(name: str) -> None:
    text = " ".join((ROOT / name).read_text().lower().split())
    for claim in ("by hand", "hand-written", "no model wrote", "not by a model"):
        assert claim not in text


def test_a_report_always_says_where_it_ran_and_who_wrote_each_patch() -> None:
    schema = DemoReport.model_json_schema()
    parts = schema["$defs"]
    assert "mode" in parts["ExperimentSpec"]["required"]
    assert "origin" in parts["PatchArtifact"]["required"]
    assert "adapter" in parts["AgentRun"]["required"]
