from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final, Literal

from pydantic import ValidationError

from ..contracts.interfaces import FailureMemory
from ..contracts.models import ExecutionMode, FailureMatch, FailureRecord
from ..security.hashing import sha256_bytes
from ..security.redact import redact
from .gateway import ConnectorError, GatewayClient, segment

log = logging.getLogger(__name__)

RECORD_SCHEMA: Final = "failure-1"
TEXT_FORMAT: Final = "text-1"
MAX_METADATA_BYTES = 38_000
MAX_QUERY_CHARS = 6_000
_INDEX = re.compile(r"^[a-z0-9]([a-z0-9-]{0,43}[a-z0-9])?$")
_TEMPLATE = re.compile(r"^[A-Za-z0-9._/-]*\{index\}[A-Za-z0-9._/-]*$")


@dataclass(frozen=True, slots=True)
class PineconeSettings:
    """`index_path` is where the gateway serves the index's own host, with `{index}` in it."""

    index: str
    index_path: str = "indexes/{index}"
    model: str = "llama-text-embed-v2"
    dimension: int = 1024
    metric: Literal["cosine"] = "cosine"
    api_version: str = "2026-10"
    embed_path: str = "embed"
    min_score: float = 0.0

    def __post_init__(self) -> None:
        if not _INDEX.match(self.index):
            raise ValueError("malformed Pinecone index name")
        if not _TEMPLATE.match(self.index_path) or ".." in self.index_path:
            raise ValueError("the index path has to contain {index} and be a plain path")

    @property
    def embedding_version(self) -> str:
        return f"{self.model}@{self.dimension}/{TEXT_FORMAT}"


@dataclass(frozen=True, slots=True)
class IndexInfo:
    dimension: int
    metric: str
    model: str | None
    ready: bool


def read_index(value: dict[str, Any]) -> IndexInfo:
    """The older answer has the vector settings on top, the newer one under `schema.fields`."""
    schema = value.get("schema")
    fields = schema.get("fields") if isinstance(schema, dict) else None
    vectors: Any = value
    if isinstance(fields, dict):
        vectors = fields.get("_values")
        if not isinstance(vectors, dict) or vectors.get("type") != "dense_vector":
            raise ConnectorError(
                "index_mismatch",
                "This Pinecone index is not a plain dense vector index. Create a new one.",
                409,
            )
    embed = value.get("embed")
    model = embed.get("model") if isinstance(embed, dict) else None
    status = value.get("status")
    dimension, metric = vectors.get("dimension"), vectors.get("metric")
    if value.get("vector_type", "dense") != "dense" or not isinstance(dimension, int):
        raise ConnectorError("index_mismatch", "The Pinecone index holds no dense vectors.", 409)
    return IndexInfo(
        dimension=dimension,
        metric=str(metric),
        model=model if isinstance(model, str) else None,
        ready=isinstance(status, dict) and status.get("ready") is True,
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _embedding_text(record: FailureRecord) -> str:
    settings = record.scenario.model_dump(mode="json", exclude_defaults=True)
    conditions = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sorted(settings.items()))
    return "\n".join(
        [
            record.description,
            f"Broken rule: {record.invariant.value.replace('_', ' ')}",
            f"Design: {record.architecture}",
            f"Observed: {record.observed}",
            f"Conditions: {conditions or 'defaults'}",
        ]
    )


class PineconeIndex:
    """Verified failures as vectors from Pinecone's hosted model. No vector is made here."""

    def __init__(
        self, gateway: GatewayClient, settings: PineconeSettings, mode: ExecutionMode
    ) -> None:
        self._gateway = gateway
        self.settings = settings
        self._mode = mode
        self._checked = False

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-Pinecone-Api-Version": self.settings.api_version}

    def _data_path(self, route: str) -> str:
        base = self.settings.index_path.replace("{index}", self.settings.index).strip("/")
        return f"{base}/{route}"

    def namespace(self, project_id: str) -> str:
        """One namespace for each project and mode, so a local run never meets a real one."""
        return f"lastfix-{self._mode.value}-{sha256_bytes(project_id.encode())[:32]}"

    async def check(self) -> IndexInfo:
        """Dimension and metric come from the index. The model is confirmed by each embedding."""
        want = self.settings
        answer = await self._gateway.request(
            "GET",
            f"indexes/{segment(want.index)}",
            operation="describe index",
            resource_id=want.index,
            headers=self._headers,
        )
        found = answer.json_object()
        if found.get("name") != want.index:
            raise ConnectorError("index_mismatch", "Pinecone answered for a different index.")
        info = read_index(found)
        if (info.dimension, info.metric) != (want.dimension, want.metric):
            raise ConnectorError(
                "index_mismatch",
                f"The index has {info.dimension} dimensions and {redact(info.metric)[:20]}, "
                f"but {want.dimension} and {want.metric} are configured.",
                409,
            )
        if info.model is not None and info.model != want.model:
            raise ConnectorError(
                "index_mismatch", "The index belongs to another embedding model.", 409
            )
        if not info.ready:
            raise ConnectorError("index_not_ready", "The Pinecone index is not ready yet.", 503)
        self._checked = True
        return info

    async def _embed(self, text: str, purpose: Literal["passage", "query"]) -> list[float]:
        if not self._checked:
            await self.check()
        want = self.settings
        parameters: dict[str, Any] = {"input_type": purpose, "truncate": "END"}
        if want.model == "llama-text-embed-v2":
            parameters["dimension"] = want.dimension
        answer = await self._gateway.request(
            "POST",
            want.embed_path,
            operation=f"embed {purpose}",
            resource_id=want.model,
            headers=self._headers,
            json_body={
                "model": want.model,
                "inputs": [{"text": text}],
                "parameters": parameters,
            },
            idempotent=True,
        )
        found = answer.json_object()
        data = found.get("data")
        first = data[0] if isinstance(data, list) and len(data) == 1 else None
        values = first.get("values") if isinstance(first, dict) else None
        if found.get("model") != want.model or not isinstance(values, list):
            raise ConnectorError("model_mismatch", "Pinecone embedded with a different model.")
        if len(values) != want.dimension or not all(map(_is_number, values)):
            raise ConnectorError(
                "dimension_mismatch", "The embedding does not fit the index and was not used."
            )
        return [float(v) for v in values]

    async def save(self, record: FailureRecord) -> FailureRecord:
        if not record.verified:
            raise ValueError("only failures confirmed by the evaluator are remembered")
        if record.mode is not self._mode:
            raise ValueError("the record comes from another execution mode")
        clean = record.model_copy(
            update={
                "description": redact(record.description, 2_000),
                "architecture": redact(record.architecture, 500),
                "observed": redact(record.observed, 1_000),
                "embedding_version": self.settings.embedding_version,
            }
        )
        stored = clean.model_dump_json()
        if len(stored.encode()) > MAX_METADATA_BYTES:
            raise ConnectorError("too_large", "The failure record is too large to store.", 413)
        metadata = {
            "schema": RECORD_SCHEMA,
            "project_id": clean.project_id,
            "mode": clean.mode.value,
            "verified": True,
            "invariant": clean.invariant.value,
            "embedding_version": self.settings.embedding_version,
            "record": stored,
        }
        vector = await self._embed(_embedding_text(clean), "passage")
        answer = await self._gateway.request(
            "POST",
            self._data_path("vectors/upsert"),
            operation="upsert failure",
            resource_id=clean.failure_id,
            headers=self._headers,
            json_body={
                "namespace": self.namespace(clean.project_id),
                "vectors": [{"id": clean.failure_id, "values": vector, "metadata": metadata}],
            },
            idempotent=True,
        )
        if answer.json_object().get("upsertedCount") != 1:
            raise ConnectorError("not_stored", "Pinecone did not confirm the stored record.")
        return clean

    async def search(
        self, project_id: str, text: str, limit: int = 5, *, distinct: bool = True
    ) -> list[FailureMatch]:
        """`distinct` keeps the best match for each scenario and broken rule."""
        question = redact(text, 4 * MAX_QUERY_CHARS)[:MAX_QUERY_CHARS].strip()
        if not question or limit < 1:
            return []
        vector = await self._embed(question, "query")
        answer = await self._gateway.request(
            "POST",
            self._data_path("query"),
            operation="search failures",
            resource_id=self.settings.index,
            headers=self._headers,
            json_body={
                "namespace": self.namespace(project_id),
                "vector": vector,
                "topK": min(limit * 4, 50),
                "includeMetadata": True,
                "includeValues": False,
                "filter": {
                    "$and": [
                        {"schema": {"$eq": RECORD_SCHEMA}},
                        {"project_id": {"$eq": project_id}},
                        {"mode": {"$eq": self._mode.value}},
                        {"verified": {"$eq": True}},
                        {"embedding_version": {"$eq": self.settings.embedding_version}},
                    ]
                },
            },
            idempotent=True,
        )
        found = answer.json_object()
        matches = found.get("matches")
        if not isinstance(matches, list):
            raise ConnectorError("unreadable_answer", "Pinecone answered in an unknown format.")
        if found.get("namespace", self.namespace(project_id)) != self.namespace(project_id):
            raise ConnectorError("foreign_result", "Pinecone answered from another namespace.")
        kept: dict[tuple[str, ...], FailureMatch] = {}
        for raw in matches:
            match = self._accept(raw, project_id)
            if match is None:
                log.warning("a search result was refused: wrong project, schema or format")
            elif match.score >= self.settings.min_score:
                record = match.record
                same = (record.scenario.model_dump_json(), record.invariant.value)
                key = same if distinct else (record.failure_id,)
                kept.setdefault(key, match)
        return sorted(kept.values(), key=lambda m: -m.score)[:limit]

    def _accept(self, raw: Any, project_id: str) -> FailureMatch | None:
        """The filter already ran at Pinecone. This does not rely on it."""
        metadata = raw.get("metadata") if isinstance(raw, dict) else None
        if not isinstance(metadata, dict) or metadata.get("schema") != RECORD_SCHEMA:
            return None
        score = raw.get("score")
        if not _is_number(score):
            return None
        try:
            record = FailureRecord.model_validate_json(str(metadata.get("record")))
        except ValidationError:
            return None
        version = self.settings.embedding_version
        if not (
            record.project_id == metadata.get("project_id") == project_id
            and record.failure_id == raw.get("id")
            and record.verified
            and record.mode is self._mode
            and record.embedding_version == metadata.get("embedding_version") == version
        ):
            return None
        return FailureMatch(
            record=record,
            score=round(float(score), 4),
            match_type="semantic",
            reason=(
                f"close in meaning to an earlier failure of {record.invariant.value} "
                f"({self.settings.metric} similarity {score:.3f}, {self.settings.model}). "
                "It may not apply here."
            ),
        )


@dataclass(frozen=True, slots=True)
class MemoryStatus:
    """Who answered last. The interface can show it instead of guessing."""

    answered_by: Literal["pinecone", "local", "nobody"]
    detail: str


class CompositeMemory:
    """Keeps every failure locally, and in Pinecone too when it is connected."""

    def __init__(
        self, local: FailureMemory, semantic: PineconeIndex, *, patience_s: float = 15
    ) -> None:
        self._local = local
        self._patience_s = patience_s
        self._semantic = semantic
        self.status = MemoryStatus("nobody", "Not searched yet.")
        self.not_mirrored = 0

    async def save(self, record: FailureRecord) -> None:
        await self._local.save(record)
        await self._guard(lambda: self._semantic.save(record), "save")

    async def _guard[T](self, call: Callable[[], Awaitable[T]], what: str) -> T | None:
        try:
            async with asyncio.timeout(self._patience_s):
                return await call()
        except (ConnectorError, ValueError, TimeoutError) as exc:
            if isinstance(exc, ConnectorError):
                reason = exc.message
            elif isinstance(exc, TimeoutError):
                reason = "It took too long."
            else:
                reason = "The record was refused."
            log.warning("pinecone %s failed: %s", what, reason)
            if what == "save":
                self.not_mirrored += 1
            else:
                self.status = MemoryStatus("local", f"Pinecone was not used. {reason}")
            return None

    async def search(self, project_id: str, text: str, limit: int = 5) -> list[FailureMatch]:
        found = await self._guard(lambda: self._semantic.search(project_id, text, limit), "search")
        if found:
            self.status = MemoryStatus("pinecone", f"{len(found)} semantic matches.")
            return found
        if found is not None:
            self.status = MemoryStatus("local", "Pinecone had no match.")
        return await self._local.search(project_id, text, limit)

    async def list_records(self, project_id: str) -> list[FailureRecord]:
        return await self._local.list_records(project_id)


async def create_dense_index(
    gateway: GatewayClient, settings: PineconeSettings, *, cloud: str, region: str
) -> None:
    """Needs the owner's yes. New indexes made in Pinecone's console may be of another kind."""
    await gateway.request(
        "POST",
        "indexes",
        operation="create index",
        resource_id=settings.index,
        headers={"X-Pinecone-Api-Version": settings.api_version},
        json_body={
            "name": settings.index,
            "deployment": {"deployment_type": "managed", "cloud": cloud, "region": region},
            "schema": {
                "fields": {
                    "_values": {
                        "type": "dense_vector",
                        "dimension": settings.dimension,
                        "metric": settings.metric,
                    }
                }
            },
            "deletion_protection": "disabled",
        },
        expect=(201,),
    )
