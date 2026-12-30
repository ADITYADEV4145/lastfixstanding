"""The planner and the coding agent for the chosen model. What was not chosen stays None."""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from typing import cast
from urllib.parse import urlsplit

from ..connectors import (
    CHAT_ROUTES,
    GATEWAY_HOST,
    ConnectorError,
    ModelEndpoint,
    ModelGateway,
    ModelKind,
    connectors_for,
    endpoint_from_lookup,
    lookup_command,
)
from ..contracts.interfaces import CodingAgent, LifecycleError, LifecycleProvider, PlanModel
from ..contracts.models import ConnectorEvidence, SandboxRef
from ..lifecycle import SpritesLifecycle, SpritesSettings, run_policy
from ..planner.models import ChatPlanModel, CliPlanModel, MessagesPlanModel
from ..planner.planner import PlannerError
from ..planner.sandboxed import SandboxPlanModel
from ..security.hashing import sha256_bytes
from ..security.redact import redact
from ..settings import Settings
from ..workers.adapters import ADAPTERS, AdapterName, CliOptions
from ..workers.agent import CliCodingAgent
from ..workers.chat import ChatError, ChatModel, ChatOptions, Price, Receipt, RequestLog
from ..workers.loop import ADAPTER, LoopCodingAgent, contract_knows_the_loop

# For local mode, where there is no gateway to ask.
ADDRESSES: Mapping[ModelKind, str] = {
    "claude": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "openai": "https://api.openai.com",
    "openrouter": "https://openrouter.ai/api",
}
CANDIDATES = "fcx-cand-"


class SetupError(Exception):
    """Something this mode needs is missing. The message is safe to show."""


@dataclass(frozen=True, slots=True)
class Minds:
    planner: PlanModel | None = None
    agent: CodingAgent | None = None
    requests: RequestLog | None = None
    chat: ChatModel | None = None


def model_hosts(settings: Settings) -> list[str]:
    """What a candidate has to reach. With the built-in agent that is nothing at all."""
    return [] if settings.coding_agent in ("none", ADAPTER) else [GATEWAY_HOST]


def sandbox_rules(settings: Settings) -> SpritesSettings:
    return SpritesSettings(
        measuring_policy=run_policy(settings.internal_hosts),
        services_on_fork=settings.fork_services,
    )


def local_minds(settings: Settings, lifecycle: LifecycleProvider, env: Mapping[str, str]) -> Minds:
    keys = {name: env[name] for name in settings.agent_env}
    if settings.coding_agent == ADAPTER:
        kind = _chat_kind(settings)
        address = settings.model_base_url or ADDRESSES[kind]
        value = next(iter(keys.values()), None)
        headers = {}
        if value:
            headers = (
                {"x-api-key": value}
                if CHAT_ROUTES[kind][0] == "anthropic"
                else {"authorization": f"Bearer {value}"}
            )

        async def fixed() -> str:
            return address

        return _loop(settings, lifecycle, fixed, headers, trust_env=True)
    planner: PlanModel | None = None
    agent: CodingAgent | None = None
    if settings.coding_agent != "none":
        name = cast(AdapterName, settings.coding_agent)
        options = _options(settings)
        options = replace(
            options,
            base_url=settings.model_base_url,
            # A local sandbox has a short PATH, so the program is named by its full path.
            executable=shutil.which(ADAPTERS[name].executable),
            env=keys,
        )
        agent = CliCodingAgent(name, lifecycle, options)
        if settings.planner == "cli":
            planner = CliPlanModel(
                name, _for_planning(settings, options), max_usd_per_call=_call_limit(settings)
            )
    if settings.planner == "messages" and settings.model_base_url:
        planner = MessagesPlanModel(settings.model_base_url, _planning_model(settings))
    return Minds(planner, agent)


def sprites_minds(
    settings: Settings,
    lifecycle: SpritesLifecycle,
    gateway: ModelGateway,
    record: Callable[[ConnectorEvidence], None],
) -> Minds:
    """Nothing is looked up here, so a connector that is added later needs no restart."""
    if settings.coding_agent == ADAPTER:
        kind = _chat_kind(settings)

        async def look_up() -> str:
            try:
                return await gateway.address(kind)
            except ConnectorError as exc:
                raise ChatError(
                    f"{exc.message} In the Fly.io dashboard, open Connectors, connect {kind} and "
                    "set its name prefix to forkcast-hub."
                ) from exc

        def receipt(status: int, body: bytes) -> None:
            record(
                ConnectorEvidence(
                    provider="model",
                    operation="ask the model",
                    status_code=status,
                    outcome="ok" if status == 200 else "error",
                    resource_id=redact(settings.model or "", 160),
                    response_sha256=sha256_bytes(body),
                    via="sprites_gateway",
                )
            )

        return _loop(settings, lifecycle, look_up, {}, receipt=receipt)
    planner: PlanModel | None = None
    agent: CodingAgent | None = None
    if settings.coding_agent != "none":
        name = cast(AdapterName, settings.coding_agent)
        options = _options(settings)
        agent = CliCodingAgent(
            name, lifecycle, options, resolve=_inside(settings, lifecycle, options)
        )
        if settings.planner == "cli":
            planner = _cli_planner(settings, lifecycle, gateway, name, options)
    if settings.planner == "messages":
        base = settings.model_base_url
        planner = _MessagesOnHub(gateway, _planning_model(settings), base)
    return Minds(planner, agent)


def _cli_planner(
    settings: Settings,
    lifecycle: SpritesLifecycle,
    gateway: ModelGateway,
    name: AdapterName,
    options: CliOptions,
) -> PlanModel:
    options = _for_planning(settings, options)
    limit = _call_limit(settings)
    if settings.planner_place == "sandbox":
        return SandboxPlanModel(
            name,
            lifecycle,
            _inside(settings, lifecycle, options),
            policy=run_policy([GATEWAY_HOST]),
            metered=options.metered,
            model=options.model,
            max_usd_per_call=limit,
        )
    kind = _kind(settings)

    async def on_hub() -> CliOptions:
        try:
            found = await gateway.model_endpoint(name, kind, options.model)
        except ConnectorError as exc:
            raise PlannerError(
                f"{exc.message} FORKCAST_PLANNER_PLACE=hub needs a second connection whose name "
                "prefix is forkcast-hub."
            ) from exc
        return _with(options, found)

    return CliPlanModel(name, options, max_usd_per_call=limit, resolve=on_hub)


class _MessagesOnHub:
    """`FORKCAST_PLANNER=messages` with an address that is looked up when it is needed."""

    metered = True
    max_usd_per_call: float | None = None

    def __init__(self, gateway: ModelGateway, model: str, base_url: str | None) -> None:
        self._gateway = gateway
        self._base_url = base_url
        self.model_id: str | None = model

    async def complete(self, system: str, prompt: str, timeout_s: float) -> str:
        try:
            address = self._base_url or await self._gateway.address("claude")
        except ConnectorError as exc:
            raise PlannerError(exc.message) from exc
        asked = MessagesPlanModel(address, self.model_id or "")
        text = await asked.complete(system, prompt, timeout_s)
        self.model_id = asked.model_id
        return text


def _inside(
    settings: Settings, lifecycle: LifecycleProvider, options: CliOptions
) -> Callable[[SandboxRef], Awaitable[CliOptions]]:
    """The connector admits candidates only, so the candidate asks for the address itself."""
    kind = _kind(settings)
    name = cast(AdapterName, settings.coding_agent)

    async def resolve(ref: SandboxRef) -> CliOptions:
        said = ""
        for connector in connectors_for(kind):
            home = ref.workdir.rsplit("/", 1)[0]
            done = await lifecycle.exec(ref, lookup_command(connector), cwd=home, timeout_s=30)
            try:
                found = endpoint_from_lookup(name, kind, connector, done.stdout, options.model)
            except ConnectorError as exc:
                said = said or exc.message
                continue
            host = urlsplit(found.base_url).hostname
            if host != GATEWAY_HOST:
                raise LifecycleError(
                    f"the model gateway is at {host}, but {ref.name} may only reach "
                    f"{GATEWAY_HOST}. GATEWAY_HOST in connectors/model.py has to change"
                )
            return _with(options, found)
        raise LifecycleError(
            f"{ref.name} cannot use the model connector. {said} In the Fly.io dashboard its name "
            f"prefix has to be {CANDIDATES}"
        )

    return resolve


def _with(options: CliOptions, found: ModelEndpoint) -> CliOptions:
    return replace(options, env={**found.env, **options.env}, extra_args=found.extra_args)


def _options(settings: Settings) -> CliOptions:
    return CliOptions(model=settings.model, metered=settings.model_metered)


def _for_planning(settings: Settings, options: CliOptions) -> CliOptions:
    return replace(options, model=settings.planner_model or settings.model)


def _planning_model(settings: Settings) -> str:
    return settings.planner_model or settings.model or ""


def _call_limit(settings: Settings) -> float | None:
    return settings.planner_call_usd if settings.model_metered else None


def _kind(settings: Settings) -> ModelKind:
    kind = settings.provider
    if kind is None:
        raise SetupError("FORKCAST_MODEL_KIND has to name the model's provider")
    return kind


def _chat_kind(settings: Settings) -> ModelKind:
    kind = _kind(settings)
    if kind not in CHAT_ROUTES:
        raise SetupError(f"FORKCAST_MODEL_KIND={kind} only works with its own program")
    return kind


def _loop(
    settings: Settings,
    lifecycle: LifecycleProvider,
    locate: Callable[[], Awaitable[str]],
    headers: Mapping[str, str],
    *,
    trust_env: bool = False,
    receipt: Receipt | None = None,
) -> Minds:
    if not contract_knows_the_loop():
        raise SetupError(
            f"AgentRun.adapter in contracts/models.py does not list '{ADAPTER}' yet, so its runs "
            "could not be saved"
        )
    kind = _chat_kind(settings)
    wire, path = CHAT_ROUTES[kind]
    options = ChatOptions(
        model=settings.model or "",
        wire=wire,
        path=settings.model_path or path,
        headers=headers,
        price=Price.parse(settings.model_price) if settings.model_price else None,
        refuse_paid=kind == "openrouter" and not settings.model_metered,
        metered=settings.model_metered,
    )
    requests = RequestLog(
        settings.data_dir / "model-requests.json",
        per_minute=settings.model_rpm,
        per_day=settings.model_rpd,
    )
    chat = ChatModel(options, requests, locate, trust_env=trust_env, receipt=receipt)
    planner = None
    if settings.planner == "loop":
        thinking = replace(options, model=_planning_model(settings))
        planner = ChatPlanModel(
            ChatModel(thinking, requests, locate, trust_env=trust_env, receipt=receipt)
        )
    agent = LoopCodingAgent(chat, lifecycle, requests=settings.loop_requests)
    return Minds(planner, agent, requests, chat)
