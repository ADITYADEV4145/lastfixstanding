from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ..contracts.interfaces import FailureMemory, IssueSource
from ..contracts.models import Capability, ConnectionState, ConnectorEvidence, ExecutionMode
from ..settings import default_data_root
from .box import BoxExporter, BoxFolder
from .deepgram import Transcriber
from .gateway import ConnectorFinder, GatewayClient, Provider
from .issues import GitHubIssueSource, LocalIssueSource
from .model import KINDS, ModelGateway, ModelKind
from .pinecone import CompositeMemory, PineconeIndex, PineconeSettings
from .requirements import ApprovalFile, ReviewedRequirements

NOT_SET_UP = "Not set up."
INDEX_PATH_MISSING = "Set FORKCAST_PINECONE_INDEX_PATH. See docs/CONNECTORS.md."


@dataclass(frozen=True, slots=True)
class ConnectorConfig:
    """Names, ids and routes. There is no secret here, because the gateway adds credentials."""

    state_dir: Path = field(default_factory=lambda: default_data_root() / "sprites" / "connectors")
    sprite_env: str = "sprite-env"
    github_repo: str | None = None
    local_issue: Path | None = None
    box_folder_id: str | None = None
    box_requirements_file_id: str | None = None
    box_api_path: str = "2.0"
    box_upload_path: str = "upload"
    pinecone: PineconeSettings | None = None
    pinecone_detail: str = NOT_SET_UP
    deepgram: bool = False
    model_kind: ModelKind | None = None
    # True when the connector admits `fcx-cand-` only, so that this Sprite is meant to be refused.
    model_for_candidates: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ConnectorConfig:
        """Reads these variables. All are optional, and an empty one counts as not set.

        FORKCAST_CONNECTOR_STATE_DIR     where the requirements review is kept,
                                         by default beside the database of sprites mode
        FORKCAST_SPRITE_ENV              the `sprite-env` program, if not on the PATH
        FORKCAST_GITHUB_REPO             the one approved repository, `owner/name`
        FORKCAST_LOCAL_ISSUE             a Markdown issue, for use outside Sprites only
        FORKCAST_BOX_FOLDER_ID           the one approved folder
        FORKCAST_BOX_REQUIREMENTS_FILE_ID  a file directly in that folder
        FORKCAST_BOX_API_PATH            default `2.0`
        FORKCAST_BOX_UPLOAD_PATH         default `upload`
        FORKCAST_PINECONE_INDEX          name of a dense index made for Forkcast
        FORKCAST_PINECONE_INDEX_PATH     where the gateway serves that index, with `{index}`
        FORKCAST_PINECONE_MODEL          default `llama-text-embed-v2`
        FORKCAST_PINECONE_DIMENSION      default `1024`
        FORKCAST_PINECONE_API_VERSION    default `2026-10`
        FORKCAST_PINECONE_EMBED_PATH     default `embed`
        FORKCAST_PINECONE_MIN_SCORE      default `0`
        FORKCAST_DEEPGRAM                `on` to allow transcription
        FORKCAST_MODEL_KIND              `claude`, `codex`, `gemini`, `openai` or `openrouter`
        """
        source = os.environ if env is None else env

        def get(name: str) -> str | None:
            return source.get(f"FORKCAST_{name}", "").strip() or None

        kind = get("MODEL_KIND")
        if kind is not None and kind not in KINDS:
            raise ValueError(f"FORKCAST_MODEL_KIND has to be one of {', '.join(KINDS)}")
        local = get("LOCAL_ISSUE")
        index, index_path = get("PINECONE_INDEX"), get("PINECONE_INDEX_PATH")
        pinecone = None
        if index and index_path:
            usual = PineconeSettings(index=index, index_path=index_path)
            pinecone = PineconeSettings(
                index=index,
                index_path=index_path,
                model=get("PINECONE_MODEL") or usual.model,
                dimension=int(get("PINECONE_DIMENSION") or usual.dimension),
                api_version=get("PINECONE_API_VERSION") or usual.api_version,
                embed_path=get("PINECONE_EMBED_PATH") or usual.embed_path,
                min_score=float(get("PINECONE_MIN_SCORE") or usual.min_score),
            )
        return cls(
            state_dir=Path(
                get("CONNECTOR_STATE_DIR")
                or Path(get("DATA_DIR") or default_data_root()) / "sprites" / "connectors"
            ),
            sprite_env=get("SPRITE_ENV") or "sprite-env",
            github_repo=get("GITHUB_REPO"),
            local_issue=Path(local) if local else None,
            box_folder_id=get("BOX_FOLDER_ID"),
            box_requirements_file_id=get("BOX_REQUIREMENTS_FILE_ID"),
            box_api_path=get("BOX_API_PATH") or "2.0",
            box_upload_path=get("BOX_UPLOAD_PATH") or "upload",
            pinecone=pinecone,
            pinecone_detail=INDEX_PATH_MISSING if index and not index_path else NOT_SET_UP,
            deepgram=(get("DEEPGRAM") or "").lower() in {"on", "1", "true", "yes"},
            model_kind=next((k for k in KINDS if k == kind), None),
        )


@dataclass(frozen=True, slots=True)
class ConnectorSet:
    """What the engine is given. A part that is None was not configured."""

    issues: IssueSource | None
    memory: CompositeMemory | None
    requirements: ReviewedRequirements | None
    exporter: BoxExporter | None
    capabilities: Callable[[], Awaitable[list[Capability]]]
    model: ModelGateway
    transcriber: Transcriber | None = None
    github: GitHubIssueSource | None = None
    box: BoxFolder | None = None
    pinecone: PineconeIndex | None = None
    gateways: Mapping[str, GatewayClient] = field(default_factory=dict)


def build_connectors(
    config: ConnectorConfig,
    *,
    record: Callable[[ConnectorEvidence], None],
    local_memory: FailureMemory,
    mode: ExecutionMode,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ConnectorSet:
    """Nothing is called here. Connectors are looked up when they are first used."""
    finder = ConnectorFinder(config.sprite_env)
    gateways: dict[str, GatewayClient] = {}

    def gateway(name: Provider, timeout_s: float = 20) -> GatewayClient:
        gateways[name] = GatewayClient(
            name, name, finder, record, transport=transport, timeout_s=timeout_s
        )
        return gateways[name]

    github = None
    issues: IssueSource | None = None
    if config.github_repo:
        issues = github = GitHubIssueSource(gateway("github"), config.github_repo)
    elif config.local_issue:
        if mode is ExecutionMode.SPRITES:
            raise ValueError("a local issue file cannot be used in sprites mode")
        issues = LocalIssueSource(config.local_issue)

    box = requirements = exporter = None
    if config.box_requirements_file_id and not config.box_folder_id:
        raise ValueError("a Box requirements file needs FORKCAST_BOX_FOLDER_ID as well")
    if config.box_folder_id:
        folder = box = BoxFolder(
            gateway("box", 60),
            config.box_folder_id,
            api_path=config.box_api_path,
            upload_path=config.box_upload_path,
        )
        exporter = BoxExporter(box)
        if file_id := config.box_requirements_file_id:
            requirements = ReviewedRequirements(
                file_id,
                lambda: folder.read_document(file_id),
                ApprovalFile(config.state_dir / "requirements-review.json"),
            )

    pinecone = memory = None
    if config.pinecone:
        pinecone = PineconeIndex(gateway("pinecone", 10), config.pinecone, mode)
        memory = CompositeMemory(local_memory, pinecone)

    transcriber = Transcriber(gateway("deepgram", 120)) if config.deepgram else None
    model = ModelGateway(finder, record, transport=transport)

    async def one(name: Provider) -> Capability:
        client = gateways.get(name)
        if client is None:
            detail = config.pinecone_detail if name == "pinecone" else NOT_SET_UP
            if name == "github" and issues is not None:
                detail = "Issues come from a local file."
            return Capability(name=name, state=ConnectionState.NOT_CONFIGURED, detail=detail)
        found = await client.discover()
        detail = found.detail
        if name == "box" and requirements is not None and requirements.waiting_for_review:
            detail += " The requirements file waits for the owner's review and is not used."
        if name == "pinecone" and memory is not None and memory.status.answered_by != "nobody":
            detail += f" Last search answered by {memory.status.answered_by}."
        return Capability(name=name, state=found.state, detail=detail[:300])

    async def model_capability() -> Capability:
        if config.model_kind is None:
            return Capability(name="model", state=ConnectionState.NOT_CONFIGURED, detail=NOT_SET_UP)
        found = await model.discover(config.model_kind)
        if config.model_for_candidates and found.match == "restricted":
            detail = "Closed to this Sprite, as intended. Candidates find it for themselves."
            return Capability(name="model", state=ConnectionState.NOT_CONFIGURED, detail=detail)
        return Capability(
            name="model", state=found.state, detail=f"{config.model_kind}: {found.detail}"[:300]
        )

    async def capabilities() -> list[Capability]:
        found = await asyncio.gather(
            one("github"), model_capability(), one("box"), one("pinecone"), one("deepgram")
        )
        return list(found)

    return ConnectorSet(
        issues=issues,
        memory=memory,
        requirements=requirements,
        exporter=exporter,
        capabilities=capabilities,
        model=model,
        transcriber=transcriber,
        github=github,
        box=box,
        pinecone=pinecone,
        gateways=gateways,
    )
