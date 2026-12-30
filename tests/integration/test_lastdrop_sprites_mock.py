"""The real shop, evaluator and authoriser behind the Sprites code, against the mocked API.

FakeSprites runs every command in a local folder, so this proves our side of the exchange: the
order of calls, the scripts, the lanes and the crash. It says nothing about Fly.io.
"""

from __future__ import annotations

import socket
from collections import Counter
from pathlib import Path

import httpx
from forkcast.contracts.models import (
    CaseResult,
    ExecutionMode,
    ExperimentSpec,
    SandboxRef,
    Verdict,
)
from forkcast.evaluation import LastDropEvaluator, apply_patch
from forkcast.lifecycle import RuntimeSettings, SpritesLifecycle, sprites_evaluator
from forkcast.lifecycle.assembly import INSTALL_VARIABLES

from tests.unit.test_eval_support import REFERENCE, ROOT, head, make_spec, needs_git
from tests.unit.test_lifecycle_support import FakeSprites, LinkedUv

pytestmark = needs_git
HUB = "http://authoriser--forkcast-hub.sprite.internal"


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


async def test_the_evaluator_works_through_the_sprites_code(tmp_path: Path) -> None:
    fake = FakeSprites(tmp_path)
    life = fake.lifecycle()
    ports = free_ports(3)
    shop = {"lastdrop": ports[0], "lastdrop-2": ports[1]}
    fake.aliases[HUB] = f"http://127.0.0.1:{ports[2]}"
    judge = sprites_evaluator(
        life,
        ROOT,
        authoriser_port=ports[2],
        settings=RuntimeSettings(
            bind_host="127.0.0.1", service=lambda lane: list(shop.items())[lane]
        ),
        http=lambda base: httpx.AsyncClient(base_url=base, transport=ServiceNetwork(shop)),
    )
    spec = make_spec(trials=1, base_commit=head(), mode=ExecutionMode.SPRITES)
    try:
        control, fixed = await both_shops(fake, life, judge, spec)
    finally:
        await judge.close()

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
    fake: FakeSprites, life: SpritesLifecycle, judge: LastDropEvaluator, spec: ExperimentSpec
) -> tuple[list[CaseResult], list[CaseResult]]:
    import os

    install = {name: os.environ[name] for name in INSTALL_VARIABLES if name in os.environ}
    builder = LinkedUv(life, ROOT, fixture_digest=judge.fixture_digest, install_env=install)
    lock = builder_lock(spec)
    built = await builder.prepare(spec.model_copy(update={"lockfile_digest": lock}))
    known = {c.case_id: c for c in [*judge.initial_cases(), *judge.heldout_cases()]}
    cases = [
        known[name]
        for name in ("flash-sale-two-workers", "steady-sale", "heldout-crash-with-spare-stock")
    ]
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
    from forkcast.lifecycle import lockfile_digest

    return lockfile_digest(ROOT, spec.base_commit)
