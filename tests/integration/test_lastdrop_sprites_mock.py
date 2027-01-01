"""The real shop, evaluator and authoriser behind the Sprites code, against the mocked API.

FakeSprites runs every command in a local folder, so this proves our side of the exchange: the
order of calls, the scripts, the lanes and the crash. It says nothing about Fly.io.
"""

from __future__ import annotations

import socket
from collections import Counter
from pathlib import Path

import httpx
from lastfix.contracts.models import (
    CaseResult,
    ExecutionMode,
    ExperimentSpec,
    SandboxRef,
    Verdict,
)
from lastfix.evaluation import LastDropEvaluator, apply_patch
from lastfix.lifecycle import RuntimeSettings, SpritesLifecycle, sprites_evaluator
from lastfix.lifecycle.assembly import INSTALL_VARIABLES

from tests.unit.test_eval_support import REFERENCE, ROOT, head, make_spec, needs_git
from tests.unit.test_lifecycle_support import FakeSprites, LinkedUv

pytestmark = needs_git
HUB = "http://authoriser--lastfix-hub.sprite.internal:9100"


def free_ports(count: int) -> list[int]:
    socks = [socket.socket() for _ in range(count)]
    for sock in socks:
        sock.bind(("127.0.0.1", 0))
    ports = [int(sock.getsockname()[1]) for sock in socks]
    for sock in socks:
        sock.close()
    return ports


class ServiceNetwork(httpx.AsyncHTTPTransport):
    def __init__(self, ports: dict[str, int]) -> None:
        super().__init__()
        self._ports = ports

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        service = request.url.host.partition("--")[0]
        request.url = request.url.copy_with(host="127.0.0.1", port=self._ports[service])
        return await super().handle_async_request(request)


class HttpService(ServiceNetwork):
    """What Fly.io's handling of HTTP services did on January 1, 2027."""

    at_once = 1_000

    def __init__(self, ports: dict[str, int]) -> None:
        super().__init__(ports)
        self._open = 0
        self.stand_ins = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._open >= self.at_once:
            self.stand_ins += 1
            return httpx.Response(502)
        self._open += 1
        try:
            reply = await super().handle_async_request(request)
            await reply.aread()
            return reply
        except httpx.HTTPError:
            self.stand_ins += 1
            return httpx.Response(502)
        finally:
            self._open -= 1


class SixteenAtOnce(HttpService):
    at_once = 16


CASES = ("flash-sale-two-workers", "steady-sale", "heldout-crash-with-spare-stock")


async def judged(
    tmp_path: Path, names: tuple[str, ...], network: type[ServiceNetwork]
) -> tuple[FakeSprites, list[CaseResult], list[CaseResult], list[ServiceNetwork]]:
    fake = FakeSprites(tmp_path)
    life = fake.lifecycle()
    ports = free_ports(3)
    shop = {"lastdrop": ports[0], "lastdrop-2": ports[1]}
    fake.aliases[HUB] = f"http://127.0.0.1:{ports[2]}"
    used: list[ServiceNetwork] = []

    def http(base: str) -> httpx.AsyncClient:
        used.append(network(shop))
        return httpx.AsyncClient(base_url=base, transport=used[-1])

    judge = sprites_evaluator(
        life,
        ROOT,
        authoriser_port=ports[2],
        settings=RuntimeSettings(
            bind_host="127.0.0.1", service=lambda lane: list(shop.items())[lane]
        ),
        http=http,
    )
    spec = make_spec(trials=1, base_commit=head(), mode=ExecutionMode.SPRITES)
    try:
        control, fixed = await both_shops(fake, life, judge, spec, names)
    finally:
        await judge.close()
    return fake, control, fixed, used


async def test_a_stand_in_for_a_dead_shop_is_read_as_a_dropped_connection(tmp_path: Path) -> None:
    _, _, fixed, used = await judged(tmp_path, CASES[2:], HttpService)
    assert sum(n.stand_ins for n in used if isinstance(n, HttpService)) > 0
    assert [r.verdict for r in fixed] == [Verdict.PASS], fixed[0].invariants
    assert "502" not in fixed[0].status_counts


async def test_a_way_too_narrow_for_the_case_says_nothing_about_the_shop(tmp_path: Path) -> None:
    _, control, fixed, _ = await judged(tmp_path, CASES[:1], SixteenAtOnce)
    assert [r.verdict for r in [*control, *fixed]] == [Verdict.INFRA_ERROR] * 2
    assert "of 50 requests at once reached" in str(fixed[0].infrastructure_error)


async def test_the_evaluator_works_through_the_sprites_code(tmp_path: Path) -> None:
    fake, control, fixed, _ = await judged(tmp_path, CASES, ServiceNetwork)

    assert {r.case_id: r.verdict for r in control} == {
        "flash-sale-two-workers": Verdict.FAIL,
        "steady-sale": Verdict.FAIL,
        "heldout-crash-with-spare-stock": Verdict.FAIL,
    }
    assert {r.verdict for r in fixed} == {Verdict.PASS}, [r.invariants for r in fixed]
    assert {r.mode for r in [*control, *fixed]} == {ExecutionMode.SPRITES}
    assert len({r.source_tree_sha256 for r in control}) == 1
    timed = next(r for r in fixed if r.case_id == "steady-sale")
    assert timed.latency and len(timed.latency.values_ms) == timed.latency.samples == 40

    used = Counter(p.rsplit("/", 1)[-1] for m, p, _ in fake.requests if m == "POST")
    print(dict(used), "for", len(control) + len(fixed), "trials")


async def both_shops(
    fake: FakeSprites,
    life: SpritesLifecycle,
    judge: LastDropEvaluator,
    spec: ExperimentSpec,
    names: tuple[str, ...],
) -> tuple[list[CaseResult], list[CaseResult]]:
    import os

    install = {name: os.environ[name] for name in INSTALL_VARIABLES if name in os.environ}
    builder = LinkedUv(life, ROOT, fixture_digest=judge.fixture_digest, install_env=install)
    lock = builder_lock(spec)
    built = await builder.prepare(spec.model_copy(update={"lockfile_digest": lock}))
    known = {c.case_id: c for c in [*judge.initial_cases(), *judge.heldout_cases()]}
    cases = [known[name] for name in names]
    fake.requests.clear()

    async def measure(role: str, patch: str | None) -> list[CaseResult]:
        fork: SandboxRef = await life.fork(
            built.sandbox, built.checkpoint, name="1", role=role, labels=[]
        )
        if patch:
            apply_patch(fake.home(fork.name) / "repo", (REFERENCE / f"{patch}.patch").read_bytes())

        async def note(_: CaseResult) -> None:
            return None

        return await judge.evaluate(
            spec=spec,
            timeline_id=f"tl_{role}",
            candidate_id=role,
            sandbox=fork,
            cases=cases,
            on_result=note,
        )

    return await measure("control", None), await measure("evaluation", "leased-reservation")


def builder_lock(spec: ExperimentSpec) -> str:
    from lastfix.lifecycle import lockfile_digest

    return lockfile_digest(ROOT, spec.base_commit)
