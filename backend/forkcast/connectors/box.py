from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from ..contracts.models import (
    TERMINAL_EXPERIMENT_STATES,
    ArtifactRef,
    ConnectorEvidence,
    ExperimentView,
    utcnow,
)
from ..security.hashing import sha256_bytes
from ..security.redact import redact
from .gateway import ConnectorError, GatewayClient, segment
from .requirements import SourceDocument

UPLOAD_LIMIT = 50 * 1024 * 1024 - 64 * 1024
MAX_REQUIREMENTS = 200_000
MAX_EXPORT_FILE = 5_000_000
MAX_EXPORT_TOTAL = 20_000_000
MAX_NAMES = 5
FILE_FIELDS = "id,type,name,size,sha1,item_status,parent,file_version"
TEXT_TYPES = (".md", ".markdown", ".txt", ".json")
EXPORTED_KINDS = frozenset({"patch", "results", "manifest", "decision", "capsule"})
_ID = re.compile(r"^[1-9][0-9]{0,24}$")


def _id(value: str, what: str) -> str:
    if not _ID.match(value):
        raise ValueError(f"the Box {what} id has to be a number, and the root folder is refused")
    return value


def _sha1(body: bytes) -> str:
    return hashlib.sha1(body, usedforsecurity=False).hexdigest()


def _nested(item: dict[str, Any], key: str) -> str | None:
    inner = item.get(key)
    value = inner.get("id") if isinstance(inner, dict) else None
    return value if isinstance(value, str) else None


@dataclass(frozen=True, slots=True)
class UploadedFile:
    file_id: str
    name: str
    sha256: str
    evidence: ConnectorEvidence
    verified: ConnectorEvidence


class BoxFolder:
    """One approved folder: read a file that lies in it, and add new files below it."""

    def __init__(
        self,
        gateway: GatewayClient,
        folder_id: str,
        *,
        api_path: str = "2.0",
        upload_path: str = "upload",
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._gateway = gateway
        self._folder_id = _id(folder_id, "folder")
        self._api = api_path.strip("/")
        self._upload = upload_path.strip("/")
        self._sleep = sleep

    async def read_document(self, file_id: str) -> SourceDocument:
        _id(file_id, "file")
        answer = await self._gateway.request(
            "GET",
            f"{self._api}/files/{segment(file_id)}",
            operation="read file details",
            resource_id=f"file {file_id}",
            params={"fields": FILE_FIELDS},
        )
        found = answer.json_object()
        name, size, version = found.get("name"), found.get("size"), _nested(found, "file_version")
        if found.get("id") != file_id or found.get("type") != "file":
            raise ConnectorError("file_mismatch", "Box answered with a different item.")
        if _nested(found, "parent") != self._folder_id:
            raise ConnectorError(
                "folder_not_approved", "The file does not lie in the approved Box folder.", 403
            )
        if found.get("item_status") != "active":
            raise ConnectorError("file_unavailable", "The Box file is in the trash.", 409)
        if not isinstance(name, str) or not name.lower().endswith(TEXT_TYPES):
            raise ConnectorError(
                "file_type_refused", "Requirements have to be Markdown, text or JSON.", 422
            )
        if not isinstance(size, int) or not 0 < size <= MAX_REQUIREMENTS:
            raise ConnectorError("too_large", "The requirements file is empty or too large.", 413)
        if version is None or not isinstance(found.get("sha1"), str):
            raise ConnectorError("unreadable_answer", "Box did not say which version this is.")
        body, evidence = await self._download(file_id, version, MAX_REQUIREMENTS, f"file {file_id}")
        if len(body) != size or _sha1(body) != found["sha1"]:
            raise ConnectorError(
                "hash_mismatch", "The downloaded file is not the version Box described."
            )
        return SourceDocument(
            file_id=file_id,
            version_id=version,
            name=name,
            sha256=sha256_bytes(body),
            body=body,
            evidence_id=evidence.evidence_id,
        )

    async def _download(
        self, file_id: str, version: str | None, limit: int, label: str
    ) -> tuple[bytes, ConnectorEvidence]:
        for _ in range(4):
            answer = await self._gateway.request(
                "GET",
                f"{self._api}/files/{segment(file_id)}/content",
                operation="download file",
                resource_id=label,
                params={"version": version} if version else None,
                expect=(200, 202),
                max_bytes=limit,
            )
            if answer.status == 200:
                return answer.body, answer.evidence
            wait = answer.headers.get("retry-after", "")
            await self._sleep(min(float(wait), 10.0) if wait.isdigit() else 2.0)
        raise ConnectorError("not_ready", "Box did not have the file ready in time.", 504)

    async def create_subfolder(self, name: str) -> tuple[str, str]:
        """A name that is taken gets a number. Nothing that exists is reused or replaced."""
        for attempt in range(1, MAX_NAMES + 1):
            chosen = name if attempt == 1 else f"{name}-{attempt}"
            try:
                answer = await self._gateway.request(
                    "POST",
                    f"{self._api}/folders",
                    operation="create folder",
                    resource_id=chosen,
                    json_body={"name": chosen, "parent": {"id": self._folder_id}},
                    expect=(201,),
                )
            except ConnectorError as exc:
                if exc.code == "conflict" and exc.provider_code in {"item_name_in_use", "conflict"}:
                    continue
                raise
            made = answer.json_object()
            folder_id = made.get("id")
            if (
                not isinstance(folder_id, str)
                or not _ID.match(folder_id)
                or _nested(made, "parent") != self._folder_id
            ):
                raise ConnectorError("folder_mismatch", "Box created something unexpected.")
            return folder_id, chosen
        raise ConnectorError("conflict", "Too many exports with this name exist already.", 409)

    async def upload(self, folder_id: str, name: str, body: bytes, media_type: str) -> UploadedFile:
        """Uploads one new file, then downloads it and compares the SHA-256."""
        if not body or len(body) > UPLOAD_LIMIT:
            raise ConnectorError("too_large", "A file is empty or too large for Box.", 413)
        attributes = json.dumps({"name": name, "parent": {"id": _id(folder_id, "folder")}})
        answer = await self._gateway.request(
            "POST",
            f"{self._upload}/files/content",
            operation="upload file",
            resource_id=name,
            form={"attributes": attributes},
            file=(name, body, media_type),
            expect=(201,),
        )
        entries = answer.json_object().get("entries")
        made = entries[0] if isinstance(entries, list) and len(entries) == 1 else None
        if not isinstance(made, dict) or not isinstance(made.get("id"), str):
            raise ConnectorError("unreadable_answer", "Box did not say what it stored.")
        if _nested(made, "parent") != folder_id or made.get("name") != name:
            raise ConnectorError("file_mismatch", "Box stored the file somewhere else.")
        file_id = _id(made["id"], "file")
        stored, evidence = await self._download(file_id, None, len(body) + 1_024, name)
        if sha256_bytes(stored) != sha256_bytes(body):
            raise ConnectorError(
                "hash_mismatch", "A file read back from Box differs from what was sent."
            )
        return UploadedFile(file_id, name, sha256_bytes(body), answer.evidence, evidence)


def _is_json(body: bytes) -> bool:
    try:
        json.loads(body)
    except (ValueError, RecursionError):
        return False
    return True


def _pretty(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def counterexamples_json(view: ExperimentView) -> bytes:
    decision = view.decision
    found = set(decision.counterexample_case_ids) if decision else set()
    return _pretty(
        {
            "experiment_id": view.spec.experiment_id,
            "mode": view.spec.mode.value,
            "counterexample_found": bool(decision and decision.counterexample_found),
            "cases": [
                {**c.model_dump(mode="json"), "broke_a_surviving_candidate": c.case_id in found}
                for c in view.generated_cases
            ],
        }
    )


def capsule_files(
    view: ExperimentView, bodies: Sequence[tuple[ArtifactRef, bytes]]
) -> tuple[list[tuple[str, bytes, str]], list[str]]:
    """Text is redacted. A patch that would need redaction stays home, or its hash would lie."""
    files: list[tuple[str, bytes, str]] = []
    withheld: list[str] = []
    listing: dict[str, Any] = {}
    made_here = (counterexamples_json(view), "application/json")
    offered = [
        *[(a.filename, a.kind, b, a.media_type, a.sha256) for a, b in bodies],
        ("counterexamples.json", "results", made_here[0], made_here[1], sha256_bytes(made_here[0])),
    ]
    for name, kind, body, media_type, digest in offered:
        if name in listing or name == "export.json":
            continue
        if kind not in EXPORTED_KINDS or sha256_bytes(body) != digest:
            withheld.append(name)
            continue
        try:
            text = body.decode()
        except UnicodeDecodeError:
            withheld.append(name)
            continue
        clean = redact(text, 2 * len(text) + 1_000).encode()
        changed = clean != body
        unusable = not clean or len(clean) > MAX_EXPORT_FILE
        broken = changed and media_type == "application/json" and not _is_json(clean)
        if (kind == "patch" and changed) or unusable or broken:
            withheld.append(name)
            continue
        listing[name] = {
            "sha256": sha256_bytes(clean),
            "original_sha256": digest,
            "redacted": changed,
        }
        files.append((name, clean, media_type))
    if sum(len(b) for _, b, _ in files) > MAX_EXPORT_TOTAL:
        raise ConnectorError("too_large", "The capsule is too large to export.", 413)
    summary = {
        "experiment_id": view.spec.experiment_id,
        "mode": view.spec.mode.value,
        "exported_at": utcnow().isoformat(),
        "files": listing,
        "withheld": withheld,
    }
    files.append(("export.json", _pretty(summary), "application/json"))
    return files, withheld


class BoxExporter:
    """The engine's exporter. Every file it reports was read back and compared."""

    def __init__(self, folder: BoxFolder) -> None:
        self._folder = folder

    async def __call__(
        self, view: ExperimentView, bodies: Sequence[tuple[ArtifactRef, bytes]]
    ) -> list[ConnectorEvidence]:
        if view.state not in TERMINAL_EXPERIMENT_STATES:
            raise ConnectorError("wrong_state", "Only a finished experiment can be exported.", 409)
        files, _ = capsule_files(view, bodies)
        name = f"forkcast-{view.spec.experiment_id}-{view.spec.mode.value}"
        folder_id, _ = await self._folder.create_subfolder(name)
        receipts: list[ConnectorEvidence] = []
        for filename, body, media_type in files:
            done = await self._folder.upload(folder_id, filename, body, media_type)
            receipts += [done.evidence, done.verified]
        return receipts
