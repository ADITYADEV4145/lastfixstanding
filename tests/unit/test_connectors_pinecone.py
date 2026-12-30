from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from forkcast.connectors.gateway import ConnectorError
from forkcast.connectors.pinecone import CompositeMemory, PineconeIndex, PineconeSettings
from forkcast.contracts import models as m
from forkcast.memory.local import LocalFailureMemory
from forkcast.orchestrator.store import Store
from test_connectors_support import Bench
from test_memory import record

SETTINGS = PineconeSettings(index="forkcast-failures", index_path="mock-index/{index}", dimension=4)
MODE = m.ExecutionMode.FAKE


class MockPinecone:
    """Stores what it is given. Embeddings and scores are fixed values and mean nothing."""

    def __init__(self) -> None:
        self.index: dict[str, Any] = {
            "name": SETTINGS.index,
            "dimension": 4,
            "metric": "cosine",
            "vector_type": "dense",
            "status": {"ready": True, "state": "Ready"},
        }
        self.embedding: dict[str, Any] = {
            "model": SETTINGS.model,
            "vector_type": "dense",
            "data": [{"vector_type": "dense", "values": [0.1, 0.2, 0.3, 0.4]}],
        }
        self.stored: dict[str, list[dict[str, Any]]] = {}
        self.extra: list[dict[str, Any]] = []
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["x-pinecone-api-version"] == SETTINGS.api_version
        route = request.url.path.removeprefix("/v1/gateway/pinecone/conn_mock1/")
        if self.status != 200:
            return httpx.Response(self.status, text="Unauthorized")
        if route == f"indexes/{SETTINGS.index}":
            return httpx.Response(200, json=self.index)
        if route == "embed":
            return httpx.Response(200, json=self.embedding)
        asked = json.loads(request.content)
        if route == f"mock-index/{SETTINGS.index}/vectors/upsert":
            self.stored.setdefault(asked["namespace"], []).extend(asked["vectors"])
            return httpx.Response(200, json={"upsertedCount": len(asked["vectors"])})
        if route == f"mock-index/{SETTINGS.index}/query":
            matches = [
                {"id": v["id"], "score": 0.8125, "metadata": v["metadata"]}
                for v in self.stored.get(asked["namespace"], [])
            ]
            return httpx.Response(
                200, json={"namespace": asked["namespace"], "matches": matches + self.extra}
            )
        return httpx.Response(404)


class Shelf(Bench):
    def __init__(self, folder: Path, mode: m.ExecutionMode = MODE) -> None:
        self.pinecone = MockPinecone()
        super().__init__(folder, "pinecone", self.pinecone)
        self.index = PineconeIndex(self.client, SETTINGS, mode)

    def memory(self, folder: Path, **options: Any) -> CompositeMemory:
        local = LocalFailureMemory(Store(folder / "f.db"))
        return CompositeMemory(local, self.index, **options)


async def test_a_verified_failure_is_found_again(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    failure = record(observed="3 orders, contact a@example.com")
    await shelf.index.save(failure)
    [match] = await shelf.index.search("prj_1", "the last item was sold twice")
    assert (match.match_type, match.score) == ("semantic", 0.8125)
    assert match.record.failure_id == failure.failure_id
    assert match.record.embedding_version == "llama-text-embed-v2@4/text-1"
    assert "0.812" in match.reason and "may not apply" in match.reason
    assert "example.com" not in json.dumps(shelf.pinecone.stored)
    embeds = [json.loads(r.content) for r in shelf.mock.requests if r.url.path.endswith("embed")]
    assert [e["parameters"]["input_type"] for e in embeds] == ["passage", "query"]
    question = json.loads(shelf.mock.requests[-1].content)
    assert {"project_id": {"$eq": "prj_1"}} in question["filter"]["$and"]
    assert {"verified": {"$eq": True}} in question["filter"]["$and"]
    assert question["vector"] == [0.1, 0.2, 0.3, 0.4]
    assert shelf.mock.calls.count(f"GET indexes/{SETTINGS.index}") == 1


async def test_projects_and_modes_have_their_own_namespace(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    await shelf.index.save(record())
    assert await shelf.index.search("prj_2", "sold twice") == []
    real = PineconeIndex(shelf.client, SETTINGS, m.ExecutionMode.SPRITES)
    assert real.namespace("prj_1") != shelf.index.namespace("prj_1")
    with pytest.raises(ValueError, match="another execution mode"):
        await real.save(record())


async def test_only_verified_failures_are_sent(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    with pytest.raises(ValueError, match="confirmed by the evaluator"):
        await shelf.index.save(record(verified=False))
    assert shelf.mock.requests == []


def _raw(failure: m.FailureRecord, **metadata: Any) -> dict[str, Any]:
    kept = failure.model_copy(update={"embedding_version": SETTINGS.embedding_version})
    return {
        "id": failure.failure_id,
        "score": 0.99,
        "metadata": {
            "schema": "failure-1",
            "project_id": failure.project_id,
            "embedding_version": SETTINGS.embedding_version,
            "record": kept.model_dump_json(),
            **metadata,
        },
    }


async def test_results_are_checked_again_here(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    good = _raw(record())
    shelf.pinecone.extra = [
        _raw(record(project="prj_other")),
        _raw(record(project="prj_other"), project_id="prj_1"),
        _raw(record(), schema="failure-2"),
        _raw(record(), embedding_version="other@4/text-1"),
        _raw(record(verified=False)),
        _raw(record(mode=m.ExecutionMode.LOCAL)),
        _raw(record(), record='{"failure_id": "x"'),
        {**good, "id": "fail_someone_else"},
        {**good, "score": "high"},
        {"id": "bare"},
        good,
    ]
    found = await shelf.index.search("prj_1", "sold twice")
    assert [f.record.failure_id for f in found] == [good["id"]]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"dimension": 1024}, "index_mismatch"),
        ({"metric": "euclidean"}, "index_mismatch"),
        ({"vector_type": "sparse"}, "index_mismatch"),
        ({"embed": {"model": "multilingual-e5-large"}}, "index_mismatch"),
        ({"name": "someone-elses"}, "index_mismatch"),
        ({"status": {"ready": False}}, "index_not_ready"),
        ({"schema": {"fields": {"body": {"type": "string", "embed": {}}}}}, "index_mismatch"),
    ],
)
async def test_a_wrong_index_is_never_used(
    tmp_path: Path, change: dict[str, Any], code: str
) -> None:
    shelf = Shelf(tmp_path)
    shelf.pinecone.index.update(change)
    with pytest.raises(ConnectorError) as caught:
        await shelf.index.save(record())
    assert caught.value.code == code
    assert shelf.mock.calls == [f"GET indexes/{SETTINGS.index}"]


async def test_the_newer_index_format(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    vectors = {"type": "dense_vector", "dimension": 4, "metric": "cosine"}
    shelf.pinecone.index = {
        "name": SETTINGS.index,
        "schema": {"fields": {"_values": vectors}},
        "status": {"ready": True},
    }
    info = await shelf.index.check()
    assert (info.dimension, info.metric, info.model) == (4, "cosine", None)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"model": "another-model"}, "model_mismatch"),
        ({"data": [{"values": [0.1, 0.2]}]}, "dimension_mismatch"),
        ({"data": [{"values": [0.1, 0.2, 0.3, "x"]}]}, "dimension_mismatch"),
        ({"data": []}, "model_mismatch"),
    ],
)
async def test_a_wrong_embedding_is_never_stored(
    tmp_path: Path, change: dict[str, Any], code: str
) -> None:
    shelf = Shelf(tmp_path)
    shelf.pinecone.embedding.update(change)
    with pytest.raises(ConnectorError) as caught:
        await shelf.index.save(record())
    assert caught.value.code == code
    assert shelf.pinecone.stored == {}


async def test_both_memories_keep_a_failure(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    memory = shelf.memory(tmp_path)
    await memory.save(record())
    [match] = await memory.search("prj_1", "sold twice")
    assert match.match_type == "semantic"
    assert (memory.status.answered_by, memory.not_mirrored) == ("pinecone", 0)


async def test_the_list_of_failures_is_the_local_one(tmp_path: Path) -> None:
    kept = [record()]

    class MockLocal:
        async def list_records(self, project_id: str) -> list[m.FailureRecord]:
            return kept if project_id == "prj_1" else []

    shelf = Shelf(tmp_path)
    memory = CompositeMemory(MockLocal(), shelf.index)  # type: ignore[arg-type]
    assert await memory.list_records("prj_1") == kept
    assert shelf.mock.requests == []


async def test_local_memory_answers_when_pinecone_cannot(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    memory = shelf.memory(tmp_path)
    shelf.pinecone.status = 401
    await memory.save(record())
    [match] = await memory.search("prj_1", "oversold with several worker processes")
    assert match.match_type == "structured"
    assert memory.status.answered_by == "local" and "Authorise it again" in memory.status.detail
    assert memory.not_mirrored == 1

    shelf.pinecone.status = 200
    await memory.search("prj_1", "oversold with several worker processes")
    assert memory.status.detail == "Pinecone had no match."


async def test_a_slow_pinecone_does_not_hold_up_planning(tmp_path: Path) -> None:
    shelf = Shelf(tmp_path)
    shelf.pinecone.status = 429
    memory = shelf.memory(tmp_path, patience_s=0.05)
    shelf.client._sleep = asyncio.sleep
    await memory.save(record())
    assert await memory.search("prj_1", "oversold with several worker processes")
    assert memory.status == type(memory.status)("local", "Pinecone was not used. It took too long.")


@pytest.mark.parametrize("path", ["index", "../{index}", "http://x/{index}", "{index}?a=1"])
def test_index_paths_are_plain(path: str) -> None:
    with pytest.raises(ValueError):
        PineconeSettings(index="ok", index_path=path)
