from __future__ import annotations

from ..artifacts.capsule import decision_markdown, manifest_json, replay_markdown, results_json
from ..artifacts.files import ArtifactError, ArtifactFiles
from ..contracts.interfaces import LifecycleError
from ..contracts.models import Replay
from ..security.hashing import sha256_bytes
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


class NotReplayable(LifecycleError):
    """The recorded patch cannot be used again. The message says why."""

    code = "not_replayable"


def recorded_patch(store: Store, files: ArtifactFiles, replay: Replay, base_commit: str) -> bytes:
    """The bytes of an accepted patch, checked against what was recorded and what was approved."""
    patch = next(
        (p for p in store.patches(replay.experiment_id) if p.patch_id == replay.patch_id), None
    )
    if patch is None or patch.sha256 != replay.patch_sha256:
        raise NotReplayable("the recorded patch is not the one in the plan")
    if patch.validation is None or not patch.validation.accepted:
        raise NotReplayable("the recorded patch was never accepted")
    if patch.base_commit != base_commit:
        raise NotReplayable(
            f"the recorded patch belongs to commit {patch.base_commit[:12]}, "
            f"and this experiment starts from {base_commit[:12]}"
        )
    name = f"{patch.candidate_id}.patch"
    ref = next((a for a in store.artifacts(replay.experiment_id) if a.filename == name), None)
    if ref is None:
        raise NotReplayable("the file of the recorded patch is missing")
    try:
        body = files.read(ref)
    except ArtifactError as exc:
        raise NotReplayable(str(exc)) from exc
    if sha256_bytes(body) != replay.patch_sha256:
        raise NotReplayable("the file of the recorded patch does not match its hash")
    return body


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
    manifest = manifest_json(store.view(experiment_id), results, error)
    keep(store, files, experiment_id, "manifest", "manifest.json", "application/json", manifest)
