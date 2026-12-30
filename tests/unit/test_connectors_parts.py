from __future__ import annotations

import io
import json
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest
from forkcast.connectors import review, smoke
from forkcast.connectors.composition import ConnectorConfig, ConnectorSet, build_connectors
from forkcast.connectors.deepgram import Transcriber
from forkcast.connectors.gateway import ConnectorError
from forkcast.connectors.model import endpoint_from_lookup
from forkcast.contracts import models as m
from forkcast.memory.local import LocalFailureMemory
from forkcast.orchestrator.store import Store
from test_connectors_box import FILE, FOLDER, RULES, MockBox
from test_connectors_issues import REPO, mock_issue
from test_connectors_pinecone import SETTINGS, MockPinecone
from test_connectors_support import (
    Bench,
    MockProvider,
    connected,
    gateway_url,
    mock_sprite_env,
    replies,
)
from test_memory import record


def clip(seconds: float) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8_000)
        audio.writeframes(b"\0\0" * int(8_000 * seconds))
    return out.getvalue()


HEARD = {
    "metadata": {"duration": 1.0},
    "results": {
        "channels": [{"alternatives": [{"transcript": "Stop overselling.", "confidence": 0.9}]}]
    },
}


async def test_a_short_clip_is_transcribed(tmp_path: Path) -> None:
    bench = Bench(tmp_path, "deepgram", replies(httpx.Response(200, json=HEARD)))
    heard = await Transcriber(bench.client).transcribe(clip(1))
    assert (heard.text, heard.confidence, heard.seconds) == ("Stop overselling.", 0.9, 1.0)
    assert heard.evidence == bench.receipts[0]
    assert bench.mock.calls == ["POST v1/listen"]
    assert bench.mock.requests[0].headers["content-type"] == "audio/wav"


async def test_other_clips_are_refused_before_they_cost_anything(tmp_path: Path) -> None:
    bench = Bench(tmp_path, "deepgram", replies(httpx.Response(200, json=HEARD)))
    listen = Transcriber(bench.client)
    for bad in (b"", b"ID3 not a wav", clip(0), clip(61), b"x" * 8_000_001):
        with pytest.raises(ConnectorError):
            await listen.transcribe(bad)
    assert bench.mock.requests == []


async def test_silence_and_strange_answers(tmp_path: Path) -> None:
    empty = {"results": {"channels": [{"alternatives": [{"transcript": ""}]}]}}
    for answer, code in ((empty, "no_speech"), ({"results": {}}, "unreadable_answer")):
        bench = Bench(tmp_path, "deepgram", replies(httpx.Response(200, json=answer)))
        with pytest.raises(ConnectorError) as caught:
            await Transcriber(bench.client).transcribe(clip(1))
        assert caught.value.code == code


def build(
    folder: Path, config: ConnectorConfig, handler: Any, answers: dict[str, Any], **options: Any
) -> tuple[ConnectorSet, MockProvider, list[m.ConnectorEvidence]]:
    mock = MockProvider(handler)
    receipts: list[m.ConnectorEvidence] = []
    folder.mkdir(exist_ok=True)
    program = mock_sprite_env(folder, answers)
    parts = build_connectors(
        ConnectorConfig(
            **{**{f: getattr(config, f) for f in config.__slots__}, "sprite_env": program}
        ),
        record=receipts.append,
        local_memory=LocalFailureMemory(Store(folder / "f.db")),
        mode=options.pop("mode", m.ExecutionMode.FAKE),
        transport=mock.transport,
    )
    return parts, mock, receipts


async def test_model_endpoints(tmp_path: Path) -> None:
    parts, mock, receipts = build(
        tmp_path,
        ConnectorConfig(model_kind="claude"),
        replies(httpx.Response(200, json={"data": []})),
        {
            "claude": {"match": "restricted"},
            "anthropic": connected("anthropic"),
            "openai": connected("openai"),
        },
    )
    claude = await parts.model.model_endpoint("claude-code", "claude")
    assert (claude.connector, claude.base_url) == ("anthropic", gateway_url("anthropic"))
    assert claude.env["ANTHROPIC_BASE_URL"] == claude.base_url and claude.confirmed
    codex = await parts.model.model_endpoint("codex", "codex")
    assert codex.base_url == gateway_url("openai") + "/v1"
    assert f'model_providers.sprites.base_url="{codex.base_url}"' in codex.extra_args
    with pytest.raises(ConnectorError, match="gemini: Fly.io has no connector"):
        await parts.model.model_endpoint("gemini-cli", "gemini")
    assert mock.requests == []
    assert (await parts.model.test("claude")).operation == "list models"
    assert mock.calls == ["GET v1/models"] and len(receipts) == 1
    states = {c.name: c.state for c in await parts.capabilities()}
    assert states["model"] is m.ConnectionState.TESTED


def test_a_candidate_can_look_the_model_up_itself() -> None:
    raw = json.dumps(connected("claude")).encode()
    found = endpoint_from_lookup("claude-code", "claude", "claude", raw)
    assert found.env["ANTHROPIC_BASE_URL"] == gateway_url("claude")
    with pytest.raises(ConnectorError, match="access policy"):
        endpoint_from_lookup("claude-code", "claude", "claude", b'{"match": "restricted"}')
    with pytest.raises(ValueError):
        endpoint_from_lookup("claude-code", "claude", "openai", raw)


def test_a_free_model_is_used_for_everything_a_program_asks() -> None:
    raw = json.dumps(connected("openrouter")).encode()
    model = "some/model:free"
    claude = endpoint_from_lookup("claude-code", "openrouter", "openrouter", raw, model)
    asked = {v for k, v in claude.env.items() if k.endswith("_MODEL")}
    assert asked == {model} and "ANTHROPIC_DEFAULT_HAIKU_MODEL" in claude.env
    codex = endpoint_from_lookup("codex", "openrouter", "openrouter", raw, model)
    assert codex.base_url.endswith("/v1") and 'model_provider="sprites"' in codex.extra_args
    with pytest.raises(ValueError, match="cannot use"):
        endpoint_from_lookup("gemini-cli", "openrouter", "openrouter", raw, model)


async def test_nothing_configured_means_nothing_offered(tmp_path: Path) -> None:
    parts, mock, _ = build(tmp_path, ConnectorConfig.from_env({}), replies(httpx.Response(200)), {})
    for part in (parts.issues, parts.memory, parts.requirements, parts.exporter):
        assert part is None
    assert parts.transcriber is None
    found = await parts.capabilities()
    assert [c.name for c in found] == ["github", "model", "box", "pinecone", "deepgram"]
    assert {c.state for c in found} == {m.ConnectionState.NOT_CONFIGURED}
    assert mock.requests == []


async def test_settings_from_the_environment(tmp_path: Path) -> None:
    config = ConnectorConfig.from_env(
        {
            "FORKCAST_GITHUB_REPO": REPO,
            "FORKCAST_BOX_FOLDER_ID": FOLDER,
            "FORKCAST_BOX_REQUIREMENTS_FILE_ID": FILE,
            "FORKCAST_PINECONE_INDEX": "forkcast-failures",
            "FORKCAST_PINECONE_INDEX_PATH": "somewhere/{index}",
            "FORKCAST_PINECONE_DIMENSION": "512",
            "FORKCAST_DEEPGRAM": "on",
            "FORKCAST_CONNECTOR_STATE_DIR": str(tmp_path),
        }
    )
    assert config.pinecone is not None and config.pinecone.dimension == 512
    parts, _, _ = build(
        tmp_path,
        config,
        replies(mock_issue()),
        {"github": connected("github"), "box": {"match": "restricted"}},
    )
    assert parts.issues and parts.memory and parts.requirements and parts.exporter
    assert (await parts.issues.fetch_issue("octo-owner", "last-drop", 7)).number == 7
    states = {c.name: c.state for c in await parts.capabilities()}
    assert states["github"] is m.ConnectionState.TESTED
    details = {c.name: c.detail for c in await parts.capabilities()}
    assert "waits for the owner's review" in details["box"]
    assert states["box"] is m.ConnectionState.RESTRICTED
    assert states["pinecone"] is m.ConnectionState.NOT_CONFIGURED


def test_incomplete_settings(tmp_path: Path) -> None:
    half = ConnectorConfig.from_env({"FORKCAST_PINECONE_INDEX": "x"})
    assert half.pinecone is None and "INDEX_PATH" in half.pinecone_detail
    with pytest.raises(ValueError):
        ConnectorConfig.from_env({"FORKCAST_MODEL_KIND": "llama"})
    with pytest.raises(ValueError, match="FOLDER_ID"):
        build(tmp_path, ConnectorConfig(box_requirements_file_id=FILE), None, {})
    with pytest.raises(ValueError, match="sprites mode"):
        build(
            tmp_path,
            ConnectorConfig(local_issue=tmp_path / "issue.md"),
            None,
            {},
            mode=m.ExecutionMode.SPRITES,
        )


async def test_smoke_checks_against_mocks(tmp_path: Path) -> None:
    said: list[str] = []
    github, _, _ = build(
        tmp_path,
        ConnectorConfig(github_repo=REPO),
        lambda r: (
            mock_issue()
            if "/issues/" in r.url.path
            else httpx.Response(200, json={"full_name": REPO, "default_branch": "main"})
        ),
        {"github": connected("github")},
    )
    await smoke.check_github(github, said.append, issue=7)
    box, mock, _ = build(
        tmp_path / "box",
        ConnectorConfig(box_folder_id=FOLDER),
        MockBox(),
        {"box": connected("box")},
    )
    await smoke.check_box(box, said.append, file_id=FILE)
    assert all(call.startswith("GET") for call in mock.calls)
    await smoke.check_box(box, said.append, write=True)
    assert said[1].startswith("Issue #7") and "read it back" in said[-1]


async def test_the_pinecone_check_waits_for_the_index_to_catch_up(tmp_path: Path) -> None:
    pinecone = MockPinecone()
    hidden = 2

    def lagging(request: httpx.Request) -> httpx.Response:
        nonlocal hidden
        answer = pinecone(request)
        if request.url.path.endswith("/query") and hidden:
            hidden -= 1
            return httpx.Response(200, json={"matches": []})
        return answer

    parts, mock, receipts = build(
        tmp_path, ConnectorConfig(pinecone=SETTINGS), lagging, {"pinecone": connected("pinecone")}
    )
    said: list[str] = []
    await smoke.check_pinecone(parts, said.append, failure=record(), pause_s=0)
    assert said[-1] == "Found it again by meaning, similarity 0.8125"
    assert sum(c.endswith("/query") for c in mock.calls) == 3
    assert {r.via for r in receipts} == {"test_double"}


async def test_the_smoke_check_does_not_invent_failures(tmp_path: Path) -> None:
    path = tmp_path / "forkcast.db"
    memory = LocalFailureMemory(store := Store(path))
    with pytest.raises(ConnectorError, match="does not invent one"):
        smoke.newest_failure(path)
    await memory.save(record())
    last = record()
    await memory.save(last)
    assert smoke.newest_failure(path).failure_id == last.failure_id
    store.close()
    with pytest.raises(ConnectorError):
        smoke.newest_failure(tmp_path / "none.db")


def test_the_commands_explain_themselves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("GITHUB_REPO", "BOX_FOLDER_ID", "BOX_REQUIREMENTS_FILE_ID", "MODEL_KIND"):
        monkeypatch.delenv(f"FORKCAST_{name}", raising=False)
    monkeypatch.setenv("FORKCAST_SPRITE_ENV", str(tmp_path / "missing"))
    assert smoke.main(["github"]) == 1
    assert "FORKCAST_GITHUB_REPO" in capsys.readouterr().err
    assert smoke.main(["pinecone", "--yes"]) == 1
    monkeypatch.setenv("FORKCAST_GITHUB_REPO", REPO)
    assert smoke.main(["github"]) == 1
    printed = capsys.readouterr()
    assert "Writes nothing" in printed.out and "inside a Fly.io Sprite" in printed.err
    assert review.main(["show"]) == 2


async def test_a_review_shows_what_would_be_used(tmp_path: Path) -> None:
    parts, _, _ = build(
        tmp_path,
        ConnectorConfig(box_folder_id=FOLDER, box_requirements_file_id=FILE, state_dir=tmp_path),
        MockBox(),
        {"box": connected("box")},
    )
    assert parts.requirements is not None
    text = review.describe(await parts.requirements.propose())
    assert "sales_within_stock" in text and "reads like an instruction" in text
    assert "evil.example" not in text and b"evil.example" in RULES
