from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..contracts.models import (
    ComparisonView,
    DemoReport,
    Event,
    EventType,
    ExecutionMode,
    ExperimentState,
    ExperimentView,
    PatchText,
    utcnow,
)
from ..security.hashing import sha256_bytes
from ..security.redact import redact
from .files import write_atomic

log = logging.getLogger("forkcast.artifacts")
MAX_PATCH_TEXT = 200_000
NO_LIMIT = 1_000_000_000
PUBLISHABLE = frozenset({ExperimentState.COMPLETED, ExperimentState.INCONCLUSIVE})
_REST = r"/[^\s\"'`,;:)\]}]*"
_PRIVATE_PATH = re.compile(
    rf"/(?:home|root|Users|tmp|var|private){_REST}"
    # These are also ordinary folder names, so they only count at the start of a path.
    rf"|(?<![\w.-])/(?:workspaces?|mnt|media|data|opt|srv|Volumes|projects?|repos?|code|sandbox)"
    rf"{_REST}"
)


class NotPublishable(Exception):
    pass


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return _PRIVATE_PATH.sub("[path]", redact(value, NO_LIMIT))
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _patch_text(body: bytes | None, sha256: str) -> str | None:
    """None for a patch that is missing, not text or too long to show whole."""
    if body is None or sha256_bytes(body) != sha256:
        return None
    try:
        text: str = _clean(body.decode())
    except UnicodeDecodeError:
        return None
    return text if len(text) <= MAX_PATCH_TEXT else None


def _public_event(event: Event) -> Event:
    if event.type is EventType.CONNECTOR_COMPLETED and event.data.get("provider") != "github":
        return event.model_copy(update={"data": {**event.data, "resource_id": None}})
    return event


def build_demo_report(
    view: ExperimentView,
    comparison: ComparisonView,
    events: Sequence[Event],
    *,
    source_commit: str,
    patches: Mapping[str, bytes],
) -> DemoReport:
    """Copy a finished experiment for anonymous readers. Nothing is written.

    `patches` are the stored patch files by name. Their text is shown redacted, so it can differ
    from the bytes that `sha256` names when a patch held something private.
    """
    if view.state not in PUBLISHABLE:
        raise NotPublishable("only a completed or inconclusive experiment can be published")
    public_evidence = [
        e if e.provider == "github" else e.model_copy(update={"resource_id": None})
        for e in view.connector_evidence
    ]
    texts = [
        PatchText(
            patch_id=p.patch_id,
            candidate_id=p.candidate_id,
            sha256=p.sha256,
            text=text,
            redacted=sha256_bytes(text.encode()) != p.sha256,
        )
        for p in view.patches
        if (text := _patch_text(patches.get(f"{p.candidate_id}.patch"), p.sha256)) is not None
    ]
    report = DemoReport(
        recorded_at=utcnow(),
        source_commit=source_commit,
        experiment=view.model_copy(update={"connector_evidence": public_evidence}),
        comparison=comparison,
        events=[_public_event(e) for e in events],
        patch_texts=texts,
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
