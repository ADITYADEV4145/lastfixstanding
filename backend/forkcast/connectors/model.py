from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, get_args

import httpx

from ..contracts.models import ConnectorEvidence
from ..planner.models import ANTHROPIC_VERSION
from .gateway import (
    ConnectorError,
    ConnectorFinder,
    Discovery,
    GatewayClient,
    Record,
    parse_discovery,
)

ModelKind = Literal["claude", "codex", "gemini"]
KINDS: tuple[ModelKind, ...] = get_args(ModelKind)
PLACEHOLDER = "added-by-the-gateway"

_CONNECTORS: Mapping[ModelKind, tuple[str, ...]] = {
    "claude": ("claude", "anthropic"),
    "codex": ("codex", "openai"),
    "gemini": ("gemini",),
}
# GET routes that list models and use no tokens. Codex on a ChatGPT plan has no documented one.
_LISTING = {
    "claude": "v1/models",
    "anthropic": "v1/models",
    "openai": "v1/models",
    "gemini": "v1beta/models",
}


@dataclass(frozen=True, slots=True)
class ModelEndpoint:
    """How a coding CLI is pointed at the gateway. `env` holds no secret, only placeholders."""

    kind: ModelKind
    connector: str
    base_url: str
    env: Mapping[str, str] = field(default_factory=dict)
    extra_args: tuple[str, ...] = ()
    confirmed: bool = False


def _describe(kind: ModelKind, connector: str, base_url: str) -> ModelEndpoint:
    if kind == "claude":
        env = {"ANTHROPIC_BASE_URL": base_url, "ANTHROPIC_API_KEY": PLACEHOLDER}
        return ModelEndpoint(kind, connector, base_url, env, confirmed=True)
    if kind == "gemini":
        env = {"GOOGLE_GEMINI_BASE_URL": base_url, "GEMINI_API_KEY": PLACEHOLDER}
        return ModelEndpoint(kind, connector, base_url, env)
    openai = connector == "openai"
    if openai and not base_url.endswith("/v1"):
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
        kind, connector, base_url, {"OPENAI_API_KEY": PLACEHOLDER}, arguments, confirmed=openai
    )


def lookup_command(connector: str) -> list[str]:
    return ["sprite-env", "connectors", "find", connector]


def endpoint_from_lookup(kind: ModelKind, connector: str, stdout: bytes) -> ModelEndpoint:
    """For a policy that admits only candidates: run `lookup_command` in one and read it here."""
    if connector not in _CONNECTORS[kind]:
        raise ValueError(f"{connector} does not serve {kind}")
    found = parse_discovery(connector, stdout)
    if found.base_url is None:
        raise ConnectorError("model_not_connected", f"{kind}: {found.detail}", 409)
    return _describe(kind, connector, found.base_url)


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

    async def model_endpoint(self, kind: ModelKind) -> ModelEndpoint:
        found = await self.discover(kind)
        if found.base_url is None:
            raise ConnectorError("model_not_connected", f"{kind}: {found.detail}", 409)
        return _describe(kind, found.name, found.base_url)

    async def test(self, kind: ModelKind) -> ConnectorEvidence:
        """Lists models. It uses no tokens, and it does not prove that credit is left."""
        name = (await self.model_endpoint(kind)).connector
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
