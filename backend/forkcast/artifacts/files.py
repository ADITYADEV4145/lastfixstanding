from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path

from ..contracts.models import ArtifactRef, new_id

_ID = re.compile(r"^[a-z]+_[0-9a-f]{16}$")


class ArtifactError(Exception):
    pass


class ArtifactFiles:
    """Artifact bodies on disk. The paths are built from generated ids, never from names."""

    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, experiment_id: str, artifact_id: str) -> Path:
        if not _ID.match(experiment_id) or not _ID.match(artifact_id):
            raise ArtifactError("malformed artifact id")
        return self._root / experiment_id / artifact_id

    def write(
        self,
        experiment_id: str,
        *,
        kind: str,
        filename: str,
        media_type: str,
        body: bytes,
    ) -> ArtifactRef:
        ref = ArtifactRef.model_validate(
            {
                "artifact_id": new_id("art"),
                "experiment_id": experiment_id,
                "kind": kind,
                "filename": filename,
                "media_type": media_type,
                "size_bytes": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            }
        )
        write_atomic(self._path(experiment_id, ref.artifact_id), body)
        return ref

    def read(self, ref: ArtifactRef) -> bytes:
        try:
            body = self._path(ref.experiment_id, ref.artifact_id).read_bytes()
        except FileNotFoundError as exc:
            raise ArtifactError("the artifact file is missing") from exc
        if hashlib.sha256(body).hexdigest() != ref.sha256:
            raise ArtifactError("the artifact file does not match its recorded hash")
        return body


def write_atomic(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
