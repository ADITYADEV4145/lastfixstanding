"""Needs the controller Sprite with its connectors. See docs/CONNECTORS.md.

FORKCAST_LIVE_CONNECTORS=github uv run pytest -m live tests/live/test_connectors_live.py -s

Naming Box here allows one new folder with one small file. Naming Pinecone allows one stored
vector and a few embedding tokens. Naming Deepgram allows one billed transcription.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest
from forkcast.connectors import smoke
from forkcast.connectors.composition import ConnectorConfig, ConnectorSet
from forkcast.contracts.models import ConnectorEvidence, ExecutionMode

pytestmark = pytest.mark.live
ALLOWED = {p.strip() for p in os.environ.get("FORKCAST_LIVE_CONNECTORS", "").split(",")}


class Real:
    def __init__(self, mode: ExecutionMode = ExecutionMode.SPRITES) -> None:
        self.receipts: list[ConnectorEvidence] = []
        self.config = ConnectorConfig.from_env()
        self.parts: ConnectorSet = smoke.connectors(self.config, self.receipts.append, mode=mode)

    def verify(self, provider: str) -> None:
        for receipt in self.receipts:
            print(receipt.model_dump_json())
        assert self.receipts and self.receipts[-1].outcome == "ok"
        assert {(r.provider, r.via) for r in self.receipts} == {(provider, "sprites_gateway")}


def only_if(provider: str) -> pytest.MarkDecorator:
    return pytest.mark.skipif(
        provider not in ALLOWED, reason=f"name {provider} in FORKCAST_LIVE_CONNECTORS"
    )


def setting(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"set {name}")
    return value


@only_if("github")
async def test_github() -> None:
    issue, commit = setting("FORKCAST_LIVE_ISSUE"), setting("FORKCAST_LIVE_COMMIT")
    real = Real()
    await smoke.check_github(real.parts, print, issue=int(issue), commit=commit)
    real.verify("github")


@only_if("box")
async def test_box() -> None:
    real = Real()
    file_id = real.config.box_requirements_file_id
    await smoke.check_box(real.parts, print, file_id=file_id, write=True)
    real.verify("box")


@only_if("pinecone")
async def test_pinecone_finds_a_real_failure() -> None:
    failure = smoke.newest_failure(Path(setting("FORKCAST_LIVE_DATABASE")))
    real = Real(failure.mode)
    await smoke.check_pinecone(real.parts, print, failure=failure)
    real.verify("pinecone")


@only_if("deepgram")
async def test_deepgram() -> None:
    clip = await asyncio.to_thread(Path(setting("FORKCAST_LIVE_CLIP")).read_bytes)
    real = Real()
    assert real.parts.transcriber is not None, "set FORKCAST_DEEPGRAM=on"
    print((await real.parts.transcriber.transcribe(clip)).text)
    real.verify("deepgram")


@only_if("model")
async def test_the_model_gateway_answers() -> None:
    real = Real()
    assert real.config.model_kind is not None, "set FORKCAST_MODEL_KIND"
    await real.parts.model.test(real.config.model_kind)
    real.verify("model")
