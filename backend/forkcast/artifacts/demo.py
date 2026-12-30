from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..contracts.models import (
    ComparisonView,
    ConnectorEvidence,
    DemoReport,
    Event,
    ExecutionMode,
    ExperimentState,
    ExperimentView,
    FailureMatch,
    utcnow,
)
from ..security.redact import redact
from .files import write_atomic

log = logging.getLogger("forkcast.artifacts")
PUBLISHABLE = frozenset({ExperimentState.COMPLETED, ExperimentState.INCONCLUSIVE})
_PRIVATE_PATH = re.compile(r"/(?:home|root|Users|tmp|var|private)/[^\s\"'`,;:)\]}]*")


class NotPublishable(Exception):
    pass


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return _PRIVATE_PATH.sub("[path]", redact(value))
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def build_demo_report(
    view: ExperimentView,
    comparison: ComparisonView,
    events: Sequence[Event],
    *,
    source_commit: str,
    evidence: Sequence[ConnectorEvidence] = (),
    memory: Sequence[FailureMatch] = (),
) -> DemoReport:
    """Copy a finished experiment for anonymous readers. Nothing is written."""
    if view.state not in PUBLISHABLE:
        raise NotPublishable("only a completed or inconclusive experiment can be published")
    public_evidence = [
        e if e.provider == "github" else e.model_copy(update={"resource_id": None})
        for e in evidence
    ]
    report = DemoReport(
        recorded_at=utcnow(),
        source_commit=source_commit,
        experiment=view,
        comparison=comparison,
        events=list(events),
        connector_evidence=public_evidence,
        memory_matches=list(memory),
    )
    return DemoReport.model_validate(_clean(report.model_dump(mode="json")))


def write_demo_report(
    report: DemoReport, path: Path, *, confirm: bool, allow_fake: bool = False
) -> None:
    """Put a report where anonymous visitors can read it. The caller must say so explicitly."""
    if confirm is not True:
        raise NotPublishable("publishing needs an explicit confirmation")
    if report.experiment.spec.mode is ExecutionMode.FAKE and not allow_fake:
        raise NotPublishable("a run on fake infrastructure cannot be published")
    write_atomic(path, report.model_dump_json(indent=2).encode())


def read_demo_report(path: Path) -> DemoReport | None:
    try:
        return DemoReport.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except ValidationError:
        log.error("the published demo report does not match the current schema")
        return None
