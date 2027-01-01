"""`doctor --live`: tries every part of a real run in the order in which a run needs them.

It stops at the first part that fails, says why and what to do, and removes what it made.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from ..connectors import ConnectorConfig
from ..connectors.gateway import ConnectorFinder
from ..connectors.model import ModelGateway, connectors_for
from ..contracts.interfaces import LifecycleError, PlanModel, PreparedTemplate
from ..contracts.models import ConnectorEvidence, ExperimentSpec, SandboxRef, Verdict, utcnow
from ..evaluation import InfrastructureError
from ..lifecycle.errors import AccessDenied
from ..lifecycle.names import HUB, PREFIX
from ..lifecycle.network import authoriser_url
from ..planner.planner import PlannerError
from ..settings import Settings
from ..workers.chat import ChatError, ChatModel, Conversation, Purse, Tool
from .minds import CANDIDATES, Minds, model_hosts, sprites_minds
from .probe import (
    Rig,
    baseline_spec,
    build_rig,
    head_commit,
    measure,
    save_receipt,
    stop_on_signals,
    template,
)

log = logging.getLogger("lastfix.doctor")
Say = Callable[[str], None]
SILENCE_S = 75
MODEL_S = 120.0

# Prints what happened to a request made inside a sandbox, without needing curl there.
_FETCH = """
import sys, urllib.error, urllib.request
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))
try:
    with urllib.request.urlopen(sys.argv[1], timeout=8) as reply:
        print("reached", reply.status, reply.read(200).decode("utf-8", "replace"))
except urllib.error.HTTPError as error:
    print("reached", error.code)
except Exception as error:
    print("blocked", type(error).__name__, str(error)[:120])
"""

_OPEN_CONNECTORS = """
import json, sys, urllib.error, urllib.request
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))
try:
    with urllib.request.urlopen(sys.argv[1], timeout=8) as reply:
        found = json.load(reply).get("connections") or []
except urllib.error.HTTPError as error:
    print("refused", error.code)
except OSError as error:
    print("blocked", type(error).__name__)
else:
    print("open", *sorted({str(c.get("provider")) for c in found}))
"""


class Stop(Exception):
    def __init__(self, problem: str, fix: str) -> None:
        super().__init__(problem)
        self.problem = problem
        self.fix = fix


@dataclass(slots=True)
class Live:
    settings: Settings
    env: Mapping[str, str]
    rig: Rig
    minds: Minds
    finder: ConnectorFinder
    say: Say
    hub_url: str = field(default_factory=authoriser_url)
    silence_s: float = SILENCE_S
    settled: dict[str, str] = field(default_factory=dict)
    receipt: dict[str, Any] = field(default_factory=dict)
    _pending: AsyncExitStack[bool | None] = field(default_factory=AsyncExitStack)
    _spec: ExperimentSpec | None = None
    _built: PreparedTemplate | None = None
    _fork: SandboxRef | None = None

    async def run(self, *, yes: bool) -> bool:
        """True when everything passed. Without `yes` it stops before anything costs credit."""
        free: list[tuple[str, Callable[[], Awaitable[str]]]] = [
            ("Token", self.token),
            ("Connectors", self.connectors),
        ]
        paid: list[tuple[str, Callable[[], Awaitable[str]]]] = [
            ("Model", self.model),
            ("Create, checkpoint and fork", self.sprites),
            ("Network rules", self.network),
            ("Authoriser from a fork", self.authoriser),
            ("One case and its database", self.case),
            ("Delete", self.delete),
        ]
        steps = [*free, *paid]
        self.receipt = {"kind": "doctor", "at": utcnow().isoformat(), "steps": []}
        self.rig.watch()
        async with AsyncExitStack() as stack:
            for number, (title, step) in enumerate(steps, start=1):
                if number == len(free) + 1 and not yes:
                    self.say("The next steps ask the model once and create Sprites, which uses")
                    self.say("credit. Add --yes to go on. Nothing has been created so far.")
                    self._finish(passed=False)
                    return False
                if title.startswith("Create"):
                    self._spec = baseline_spec(self.rig.evaluator, head_commit(), name="doctor")
                    # Entering it builds the template, leaving it removes every Sprite of the check.
                    self._pending = stack
                started = time.monotonic()
                self.say(f"[{number}/{len(steps)}] {title} ...")
                try:
                    detail = await step()
                except Stop as stop:
                    self._failed(title, stop)
                    return False
                except (LifecycleError, InfrastructureError) as error:
                    self._failed(
                        title,
                        Stop(
                            str(error),
                            "docs/SPRITES_RUNBOOK.md, When something fails, lists these answers.",
                        ),
                    )
                    return False
                seconds = round(time.monotonic() - started, 1)
                self.receipt["steps"].append({"step": title, "ok": True, "seconds": seconds})
                self.say(f"      ok, {seconds} s. {detail}")
        self._finish(passed=True)
        return True

    async def token(self) -> str:
        api = self.rig.lifecycle.api
        try:
            mine = await api.list_sprites(PREFIX)
        except AccessDenied as error:
            raise Stop(
                str(error),
                "Make a new token and store it with infrastructure/sprites_admin.py setup.",
            ) from error
        try:
            await api.get_sprite(HUB)
            scope = f"It covers all Sprites of the organization, {HUB} too."
        except LifecycleError:
            scope = f"It cannot see {HUB}, as intended."
        left = f" {len(mine)} sandboxes from earlier work exist." if mine else ""
        return f"Fly.io accepts the token. {scope}{left}"

    async def connectors(self) -> str:
        wanted = ConnectorConfig.from_env(self.env)
        names = [
            name
            for name, chosen in (
                ("github", wanted.github_repo),
                ("box", wanted.box_folder_id),
                ("pinecone", wanted.pinecone),
            )
            if chosen
        ]
        for name in names:
            found = await self.finder.find(name)
            if found.match != "connected":
                raise Stop(
                    f"{name}: {found.detail}",
                    f"In the Fly.io dashboard, open Connectors, connect {name} and set its name "
                    f"prefix to {HUB}.",
                )
        kind = self.settings.provider
        if kind is None:
            raise Stop("No model is chosen.", "docs/CONNECTORS.md, Model, has one block to copy.")
        inside = bool(model_hosts(self.settings)) and self.settings.planner_place == "sandbox"
        found_model = [await self.finder.find(n) for n in connectors_for(kind)]
        here = next((f for f in found_model if f.match == "connected"), None)
        if inside:
            if here is not None:
                raise Stop(
                    f"The model connector {here.name} admits {HUB}, so its prefix is not "
                    f"{CANDIDATES} and no candidate can use it.",
                    f"Set its name prefix to {CANDIDATES} in the dashboard.",
                )
            model = f"the model is closed to {HUB}, as it should be"
        elif here is None:
            raise Stop(
                f"{found_model[0].name}: {found_model[0].detail}",
                f"In the Fly.io dashboard, open Connectors, connect {kind} and set its name "
                f"prefix to {HUB}.",
            )
        else:
            model = f"the model through {here.name}"
        return f"Found {', '.join([*names, model])}."

    async def model(self) -> str:
        if self.settings.planning_usd is None:
            raise Stop(
                "Planning is not allowed yet, because it asks the model before any approval.",
                "Set LASTFIX_PLANNING_USD. 0 is right for a free model.",
            )
        started = time.monotonic()
        try:
            if self.minds.chat is not None:
                answered = await _use_a_tool(self.minds.chat)
            elif self.minds.planner is not None:
                answered = await _one_word(self.minds.planner)
            else:
                raise Stop("No planner is chosen.", "Set LASTFIX_CODING_AGENT.")
        except (ChatError, PlannerError, TimeoutError) as error:
            raise Stop(
                str(error) or "The model did not answer in two minutes.",
                "Check the connector and LASTFIX_MODEL. docs/CONNECTORS.md, Model, has the "
                "settings for each provider.",
            ) from error
        if self.minds.chat is None and self.settings.planner_place == "sandbox":
            self.settled["model connector from a candidate"] = (
                f"A Sprite named {CANDIDATES}... finds and uses it under closed network rules."
            )
        return f"{answered} It took {time.monotonic() - started:.1f} s."

    async def sprites(self) -> str:
        assert self._spec is not None  # noqa: S101
        spec, life = self._spec, self.rig.lifecycle
        built = await self._pending.enter_async_context(template(self.rig, spec))
        self._built = built
        self.settled["package registries during the build"] = "They cover PyPI and Python."
        own = built.checkpoint.checkpoint_id.startswith("lastfix-")
        self.settled["own checkpoint id"] = "It is kept." if own else "Fly.io makes its own."
        where = await life.exec(built.sandbox, ["pwd"])
        folder = where.stdout.decode().strip()
        if folder != built.sandbox.workdir:
            raise Stop(
                f"Commands ran in {folder}, not in {built.sandbox.workdir}.",
                "The field for the folder has another name. See `dir` in lifecycle/client.py.",
            )
        self.settled["working folder field"] = "`dir` works."
        fork = await life.fork(built.sandbox, built.checkpoint, name="1", role="control", labels=[])
        self._fork = fork
        self.settled["token of the hub"] = "It may create, label, run, save, fork and set rules."
        have = await life.exec(
            fork, ["sh", "-c", "for t in claude codex gemini git; do command -v $t; done; true"]
        )
        self.receipt["tools"] = have.stdout.decode(errors="replace").split()
        if model_hosts(self.settings):
            quiet = await life.exec(
                fork, ["sleep", f"{self.silence_s:g}"], timeout_s=self.silence_s + 20
            )
            if quiet.exit_code != 0:
                raise Stop(
                    f"A command that was silent for {self.silence_s:g} s did not end properly.",
                    "Use LASTFIX_CODING_AGENT=lastfix-loop, whose commands are short.",
                )
            self.settled["silent commands"] = f"An answer survives {self.silence_s:g} s."
        return f"{built.sandbox.name} and {fork.name} are up."

    async def network(self) -> str:
        fork = self._need_fork()
        rules = await self.rig.lifecycle.api.get_network_policy(fork.name)
        expected = list(self.rig.lifecycle.settings.measuring_policy or [])
        if [_rule(r) for r in rules] != [_rule(r) for r in expected]:
            raise Stop(
                f"{fork.name} has other rules than the ones that were set: {rules}",
                "Do not run a patch until this is understood. It could reach the internet.",
            )
        said = await self._fetch(fork, "https://example.com")
        if not said.startswith("blocked"):
            raise Stop(
                f"{fork.name} reached the internet although its rules deny everything.",
                "Do not run a patch until this is understood. Ask Fly.io's support.",
            )
        self.settled["network rules on a fork"] = "New rules apply without a restart."
        # Closed rules leave Fly.io's gateway open, so only the connector itself can shut one out.
        seen = await self._fetch(fork, "http://sprite.internal/v1/gateway/list", _OPEN_CONNECTORS)
        self.receipt["gateway_from_a_closed_fork"] = seen.strip()[:200]
        state, *names = seen.split() or ["silent"]
        if state not in {"open", "refused", "blocked"}:
            raise Stop(
                f"{fork.name} did not say which connectors it can use.",
                "Do not run a patch until this is understood. Look at the log above.",
            )
        if names and state == "open":
            raise Stop(
                f"{fork.name} can use these connectors: {', '.join(names)[:200]}. "
                "Code that an agent wrote could use them too.",
                "Dashboard, Sprites, Connectors. For each one turn off Allow all sprites, set "
                "Name Prefix to lastfix-hub and press Save.",
            )
        self.settled["connectors from a fork"] = "It can use none."
        return f"{fork.name} cannot reach the internet or use a connector."

    async def authoriser(self) -> str:
        fork, nonce = self._need_fork(), secrets.token_hex(8)
        async with _listener(self.rig.authoriser_port, nonce):
            said = await self._fetch(fork, self.hub_url)
        if nonce not in said:
            host = self.hub_url.removeprefix("http://").partition(":")[0]
            if said.startswith("blocked"):
                fix = (
                    f"The closed rules probably cover Fly.io's own network. Set "
                    f"LASTFIX_INTERNAL_HOSTS={host} and run this again."
                )
            else:
                fix = (
                    "The service `authoriser` or its grant is missing. Run "
                    "infrastructure/sprites_admin.py setup again. It has to run on the hub."
                )
            raise Stop(f"{fork.name} did not reach the hub: {said.strip()[:200]}", fix)
        self.settled["closed rules and Fly.io's own network"] = (
            "Services stay reachable."
            if not self.settings.internal_hosts
            else "Services need LASTFIX_INTERNAL_HOSTS."
        )
        return f"{fork.name} reaches port {self.rig.authoriser_port} of the hub."

    async def case(self) -> str:
        assert self._spec is not None  # noqa: S101
        fork = self._need_fork()
        case = next(c for c in self.rig.evaluator.initial_cases() if not c.latency_eligible)
        result = (await measure(self.rig, self._spec, fork, [case]))[0]
        if result.verdict is Verdict.INFRA_ERROR:
            said = result.infrastructure_error or "no reason was given"
            raise Stop(
                f"{case.case_id} on {fork.name}: {said}",
                "If it names a service that does not answer, set LASTFIX_FORK_SERVICES=true and "
                "run this again.",
            )
        if result.final_stock is None or result.orders_committed is None:
            raise Stop("The shop's database could not be read back.", "Look at the log above.")
        self.settled["services on a fork"] = (
            "They have to be made again."
            if self.settings.fork_services
            else "A fork keeps the ones of its template."
        )
        self.settled["service endpoint"] = "It reaches a listener on 0.0.0.0."
        return (
            f"The unchanged shop: {result.verdict.value}, {result.orders_committed} orders for "
            f"{case.params.initial_stock} in stock, read from its database."
        )

    async def delete(self) -> str:
        fork = self._need_fork()
        await self.rig.lifecycle.destroy(fork)
        if await self.rig.lifecycle.exists(fork):
            raise Stop(f"{fork.name} still exists.", "Look in the dashboard and delete it there.")
        return "The fork is gone, and the template goes next."

    def _need_fork(self) -> SandboxRef:
        assert self._fork is not None  # noqa: S101
        return self._fork

    async def _fetch(self, fork: SandboxRef, url: str, script: str = _FETCH) -> str:
        done = await self.rig.lifecycle.exec(
            fork, ["python3", "-I", "-c", script, url], timeout_s=20
        )
        if done.exit_code != 0:
            raise Stop(
                f"python3 on {fork.name} ended with exit code {done.exit_code}.",
                "The Sprite's image has no working python3. Set another one in lifecycle.",
            )
        return done.stdout.decode(errors="replace")

    def _failed(self, title: str, stop: Stop) -> None:
        self.receipt["steps"].append({"step": title, "ok": False, "problem": stop.problem})
        self.say(f"      FAILED: {stop.problem}")
        self.say(f"      Do this: {stop.fix}")
        self._finish(passed=False)

    def _finish(self, *, passed: bool) -> None:
        self.receipt |= {
            "passed": passed,
            "settled": self.settled,
            "typical_call_seconds": self.rig.typical(),
        }
        if self.settled:
            self.say("Settled for the table in docs/SPRITES_RUNBOOK.md:")
            for question, answer in self.settled.items():
                self.say(f"  {question}: {answer}")
        self.say(f"Receipt: {save_receipt(self.settings, 'doctor', self.receipt)}")


async def _use_a_tool(chat: ChatModel) -> str:
    """The built-in agent lives on tool calls, so one is asked for."""
    tool = Tool("ready", "Say that you can call a tool.", {"word": "Any single word"})
    talk = Conversation(chat.options, "You answer by calling the tool.", [tool])
    talk.say("Call the tool ready once with the word yes.")
    purse = Purse(3, chat.worst_usd(5_000) * 3 if chat.options.price else None)
    reply = await chat.ask(talk, purse, time.monotonic() + MODEL_S)
    if not reply.calls:
        raise ChatError(
            f"{chat.options.model} answered without calling the tool, so it cannot do this work. "
            "Choose another model."
        )
    left = chat.requests.left_today
    more = f" {left} requests are left for 24 hours." if left is not None else ""
    return f"{reply.model or chat.options.model} answered and called a tool.{more}"


async def _one_word(planner: PlanModel) -> str:
    text = await planner.complete(
        "You answer with one word.", "Answer with the word ready.", MODEL_S
    )
    if not text.strip():
        raise PlannerError("The model answered with nothing.")
    return f"{planner.model_id or 'The model'} answered."


@asynccontextmanager
async def _listener(port: int, nonce: str) -> AsyncIterator[None]:
    async def reply(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        head = f"HTTP/1.1 200 OK\r\nContent-Length: {len(nonce)}\r\nConnection: close"
        writer.write(f"{head}\r\n\r\n{nonce}".encode())
        await writer.drain()
        writer.close()

    try:
        server = await asyncio.start_server(reply, "0.0.0.0", port)  # noqa: S104
    except OSError as error:
        raise Stop(
            f"Port {port} of this machine is taken.",
            "An experiment is measuring. Wait for its end, or restart the service `http`.",
        ) from error
    async with server:
        yield


def _ignore(_: ConnectorEvidence) -> None:
    """The receipts of a check are its own file, not the database of a running server."""


def _rule(rule: Mapping[str, Any]) -> tuple[Any, Any]:
    return rule.get("domain"), rule.get("action")


async def examine_live(
    settings: Settings, *, yes: bool, env: Mapping[str, str] = os.environ, say: Say = print
) -> bool:
    stop_on_signals()
    rig = build_rig(settings, env)
    finder = ConnectorFinder(ConnectorConfig.from_env(env).sprite_env)
    minds = sprites_minds(settings, rig.lifecycle, ModelGateway(finder, _ignore), _ignore)
    try:
        return await Live(settings, env, rig, minds, finder, say).run(yes=yes)
    finally:
        await rig.close()
