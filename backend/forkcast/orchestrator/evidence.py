from __future__ import annotations

from ..artifacts.capsule import decision_markdown, manifest_json, replay_markdown, results_json
from ..artifacts.files import ArtifactFiles
from .store import Store


def keep(
    store: Store,
    files: ArtifactFiles,
    experiment_id: str,
    kind: str,
    filename: str,
    media_type: str,
    body: bytes,
) -> None:
    """Store an artifact once. Evidence that is already there is never replaced."""
    if any(a.filename == filename for a in store.artifacts(experiment_id)):
        return
    ref = files.write(experiment_id, kind=kind, filename=filename, media_type=media_type, body=body)
    with store.tx() as tx:
        tx.add_artifact(ref)


def keep_evidence(
    store: Store, files: ArtifactFiles, experiment_id: str, error: str | None
) -> None:
    """Write the result, decision, replay and manifest files from what the database holds."""
    view = store.view(experiment_id)
    results = store.results(experiment_id)
    cases = [*view.spec.initial_cases, *store.cases(experiment_id)]
    ran = {r.case_id for r in results}
    for kind, filename, media_type, body in (
        ("results", "results.json", "application/json", results_json(view, cases, results)),
        ("decision", "decision.md", "text/markdown", decision_markdown(view, error)),
        (
            "capsule",
            "replay.md",
            "text/markdown",
            replay_markdown(view, [c for c in cases if c.case_id in ran]),
        ),
    ):
        keep(store, files, experiment_id, kind, filename, media_type, body)
    manifest = manifest_json(store.view(experiment_id), store.facts(experiment_id), results, error)
    keep(store, files, experiment_id, "manifest", "manifest.json", "application/json", manifest)
