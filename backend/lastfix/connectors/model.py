from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, get_args

import httpx

from ..contracts.models import ConnectorEvidence
from ..workers.chat import ANTHROPIC_VERSION, Wire
from .gateway import (
    ConnectorError,
    ConnectorFinder,
    Discovery,
    GatewayClient,
    Record,
    parse_discovery,
)

ModelKind = Literal["claude", "codex", "gemini", "openai", "openrouter"]
Cli = Literal["claude-code", "codex", "gemini-cli"]
KINDS: tuple[ModelKind, ...] = get_args(ModelKind)
PLACEHOLDER = "added-by-the-gateway"
_CLAUDE_MODELS = (
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)

_CONNECTORS: Mapping[ModelKind, tuple[str, ...]] = {
    "claude": ("claude", "anthropic"),
    "codex": ("codex", "openai"),
    "gemini": ("gemini",),
    "openai": ("openai",),
    "openrouter": ("openrouter",),
}
# GET routes that list models and use no tokens. Codex on a ChatGPT plan has no documented one.
_LISTING = {
    "claude": "v1/models",
    "anthropic": "v1/models",
    "openai": "v1/models",
    "gemini": "v1beta/models",
    "openrouter": "v1/models",
}
# Which providers each program can speak to, and the one it uses unless told otherwise.
CLI_KINDS: Mapping[Cli, tuple[ModelKind, ...]] = {
    "claude-code": ("claude", "openrouter"),
    "codex": ("codex", "openai", "openrouter"),
    "gemini-cli": ("gemini",),
}
# Where a chat with tools is served below each connector's address.
CHAT_ROUTES: Mapping[ModelKind, tuple[Wire, str]] = {
    "claude": ("anthropic", "v1/messages"),
    "gemini": ("openai", "v1beta/openai/chat/completions"),
    "openai": ("openai", "v1/chat/completions"),
    "openrouter": ("openai", "v1/chat/completions"),
}
# Sprites 2 serves every connector here. Rules for a sandbox have to be written before the lookup.
GATEWAY_HOST = "sprite.internal"


@dataclass(frozen=True, slots=True)
class ModelEndpoint:
    """How a coding CLI is pointed at the gateway. `env` holds no secret, only placeholders."""

    kind: ModelKind
    connector: str
    base_url: str
    env: Mapping[str, str] = field(default_factory=dict)
    extra_args: tuple[str, ...] = ()
    confirmed: bool = False


def describe(
    cli: Cli, kind: ModelKind, connector: str, base_url: str, model: str | None = None
) -> ModelEndpoint:
    if kind not in CLI_KINDS[cli]:
        raise ValueError(f"{cli} cannot use {kind}")
    if cli == "claude-code":
        env = {"ANTHROPIC_BASE_URL": base_url, "ANTHROPIC_API_KEY": PLACEHOLDER}
        if model:
            # Its small background tasks would otherwise go to a Claude model of their own.
            env |= dict.fromkeys(_CLAUDE_MODELS, model)
        return ModelEndpoint(kind, connector, base_url, env, confirmed=kind == "claude")
    if cli == "gemini-cli":
        env = {"GOOGLE_GEMINI_BASE_URL": base_url, "GEMINI_API_KEY": PLACEHOLDER}
        return ModelEndpoint(kind, connector, base_url, env)
    if connector in {"openai", "openrouter"} and not base_url.endswith("/v1"):
        base_url += "/v1"
    provider = {
        "model_provider": "sprites",
        "model_providers.sprites.name": "Sprites gateway",
        "model_providers.sprites.base_url": base_url,
        "model_providers.sprites.env_key": "OPENAI_API_KEY",
        "model_providers.sprites.wire_api": "responses",
    }
    arguments = tuple(
        part for k, v in provider.items() for part in ("--config", f"{k}={json.dumps(v)}")
    )
    return ModelEndpoint(
        kind,
        connector,
        base_url,
        {"OPENAI_API_KEY": PLACEHOLDER},
        arguments,
        confirmed=connector == "openai",
    )


def connectors_for(kind: ModelKind) -> tuple[str, ...]:
    return _CONNECTORS[kind]


def lookup_command(connector: str) -> list[str]:
    return ["sprite-env", "connectors", "find", connector]


def endpoint_from_lookup(
    cli: Cli, kind: ModelKind, connector: str, stdout: bytes, model: str | None = None
) -> ModelEndpoint:
    """For a policy that admits only candidates: run `lookup_command` in one and read it here."""
    if connector not in _CONNECTORS[kind]:
        raise ValueError(f"{connector} does not serve {kind}")
    found = parse_discovery(connector, stdout)
    if found.base_url is None:
        raise ConnectorError("model_not_connected", f"{connector}: {found.detail}", 409)
    return describe(cli, kind, connector, found.base_url, model)


class ModelGateway:
    """Finds the model connector on the controller, if its policy admits the controller."""

    def __init__(
        self,
        finder: ConnectorFinder,
        record: Record,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._finder = finder
        self._record = record
        self._transport = transport
        self._clients: dict[str, GatewayClient] = {}

    async def discover(self, kind: ModelKind) -> Discovery:
        """The first connected one, or the most useful explanation of why there is none."""
        seen: list[Discovery] = []
        for name in _CONNECTORS[kind]:
            client = self._clients.get(name)
            found = await (client.discover() if client else self._finder.find(name))
            if found.match == "connected":
                return found
            seen.append(found)
        order = ("restricted", "unreachable", "available", "none")
        return min(seen, key=lambda d: order.index(d.match))

    async def find(self, kind: ModelKind) -> Discovery:
        found = await self.discover(kind)
        if found.base_url is None:
            raise ConnectorError("model_not_connected", f"{found.name}: {found.detail}", 409)
        return found

    async def address(self, kind: ModelKind) -> str:
        return str((await self.find(kind)).base_url)

    async def model_endpoint(
        self, cli: Cli, kind: ModelKind, model: str | None = None
    ) -> ModelEndpoint:
        found = await self.find(kind)
        return describe(cli, kind, found.name, str(found.base_url), model)

    async def test(self, kind: ModelKind) -> ConnectorEvidence:
        """Lists models. It uses no tokens, and it does not prove that credit is left."""
        name = (await self.find(kind)).name
        route = _LISTING.get(name)
        if route is None:
            raise ConnectorError(
                "no_free_test", "This connector has no documented call that is free.", 409
            )
        client = self._clients.setdefault(
            name,
            GatewayClient("model", name, self._finder, self._record, transport=self._transport),
        )
        headers = {"anthropic-version": ANTHROPIC_VERSION} if kind == "claude" else None
        answer = await client.request(
            "GET", route, operation="list models", resource_id=name, headers=headers
        )
        answer.json_object()
        return answer.evidence
