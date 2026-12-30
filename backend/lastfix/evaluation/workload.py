from __future__ import annotations

import random
from dataclasses import asdict, dataclass

from ..contracts.models import WorkloadCase
from ..security.hashing import canonical_json, sha256_bytes


@dataclass(frozen=True, slots=True)
class HarnessTiming:
    """Waits used by the harness. They are part of the workload digest."""

    hold_limit_ms: int = 500
    client_timeout_ms: int = 15_000
    settle_ms: int = 600
    settle_after_restart_ms: int = 5_000
    quiet_ms: int = 60
    crash_wait_ms: int = 2_000
    # One uvicorn worker can accept a whole burst before the others wake up. A small gap between
    # connections lets all of them take part.
    worker_gap_ms: int = 4


@dataclass(frozen=True, slots=True)
class Buyer:
    buyer_id: str
    request_id: str
    start_ms: float


@dataclass(frozen=True, slots=True)
class Invalid:
    """A request that a shop has to refuse, sent before the workload."""

    what: str
    quantity: int
    status: int
    unknown_item: bool = False


INVALID = (
    Invalid("a quantity of 0", 0, 422),
    Invalid("a quantity of -1", -1, 422),
    Invalid("an unknown item", 1, 404, unknown_item=True),
)
# After the workload one buyer takes this many of an item that nobody else wanted.
OTHER_QUANTITY = 2


@dataclass(frozen=True, slots=True)
class Trace:
    """Everything the replayer will send, fixed by the case and the seed before it starts."""

    buyers: tuple[Buyer, ...]
    quantity: int
    copies: int
    copy_gap_ms: int
    duplicate_timing: str
    give_up_ms: int | None
    probe_request_id: str
    digest: str


def build_trace(case: WorkloadCase, seed: int, timing: HarnessTiming) -> Trace:
    p = case.params
    rng = random.Random(f"{seed}:{case.case_id}")  # noqa: S311
    ids = [f"{rng.getrandbits(64):016x}" for _ in range(2 * p.buyers + 1)]
    gap = timing.worker_gap_ms if p.server_workers > 1 else 0
    copies_at_once = p.duplicates_per_request if p.duplicate_timing == "concurrent" else 1
    starts = [float(i * gap * copies_at_once) for i in range(p.buyers)]
    if p.arrival == "staggered":
        starts = [float(i * p.stagger_ms) for i in range(p.buyers)]
    elif p.arrival == "shuffled":
        starts = [round(rng.uniform(0, p.stagger_ms), 3) for _ in range(p.buyers)]
    buyers = tuple(
        Buyer(f"b-{ids[2 * i]}", f"r-{ids[2 * i + 1]}", start) for i, start in enumerate(starts)
    )
    give_up = p.auth_latency_ms // 2 if p.duplicate_timing == "after_timeout" else None
    payload = {
        "case_id": case.case_id,
        "params": p.model_dump(mode="json"),
        "invariants": [i.value for i in case.invariants],
        "seed": seed,
        "timing": asdict(timing),
        "buyers": [asdict(b) for b in buyers],
        "give_up_ms": give_up,
        "probe": ids[-1],
        "invalid": [asdict(i) for i in INVALID],
        "other_quantity": OTHER_QUANTITY,
    }
    return Trace(
        buyers=buyers,
        quantity=p.quantity,
        copies=p.duplicates_per_request,
        copy_gap_ms=gap,
        duplicate_timing=p.duplicate_timing,
        give_up_ms=give_up,
        probe_request_id=f"r-{ids[-1]}",
        digest=sha256_bytes(canonical_json(payload)),
    )
