from __future__ import annotations

from typing import Any

from ..contracts.models import CaseOrigin, InvariantId, ScenarioParams, WorkloadCase

ALL_INVARIANTS = list(InvariantId)

# A correct service may handle purchases one at a time. These keep that from timing out by itself.
MAX_REQUESTS = 100
MAX_SERIAL_MS = 3_000
MIN_TIMEOUT_LATENCY_MS = 100


def runnable(params: ScenarioParams) -> str | None:
    """Why a scenario inside the vocabulary would still be unfair or too expensive, or None."""
    requests = params.buyers * params.duplicates_per_request
    if requests > MAX_REQUESTS:
        return f"{requests} requests is more than {MAX_REQUESTS}"
    if requests * params.auth_latency_ms > MAX_SERIAL_MS:
        return "a service that handles one purchase at a time would time out"
    if params.duplicate_timing == "after_timeout":
        if params.auth_latency_ms < MIN_TIMEOUT_LATENCY_MS:
            return "the first attempt would be answered before the client gives up"
        if params.restart_during_auth:
            return "a client timeout and a restart in one case cannot be told apart"
    if params.quantity > params.initial_stock > 0 or params.initial_stock == 0:
        return "nobody could buy anything"
    if params.restart_during_auth and params.auth_decline_first + params.auth_error_first:
        return "a restart would use up the injected refusals unpredictably"
    return None


def _fixed(
    case_id: str, title: str, seeds: list[int], rationale: str, *, latency: bool = False, **p: Any
) -> WorkloadCase:
    return WorkloadCase(
        case_id=case_id,
        title=title,
        origin=CaseOrigin.FIXED,
        params=ScenarioParams(**p),
        seeds=seeds,
        invariants=ALL_INVARIANTS,
        latency_eligible=latency,
        rationale=rationale,
    )


def fixed_cases() -> list[WorkloadCase]:
    return [
        _fixed(
            "flash-sale",
            "Twenty buyers, one item, one process",
            [101, 211, 307, 401, 503],
            "The reported bug. Replies are held until every buyer who got past the stock check "
            "is waiting, so the interleaving does not depend on luck.",
            buyers=20,
            initial_stock=1,
            auth_hold_for=20,
        ),
        _fixed(
            "flash-sale-two-workers",
            "Twenty buyers, one item, two processes",
            [103, 223, 311, 409, 509],
            "The same race where memory is not shared between the processes serving it.",
            buyers=20,
            initial_stock=1,
            auth_hold_for=20,
            server_workers=2,
        ),
        _fixed(
            "steady-sale",
            "Forty buyers over a fifth of a second, twenty items",
            [107, 227, 313, 419, 521],
            "No hold and no fault, so its response times are comparable between candidates.",
            latency=True,
            buyers=40,
            initial_stock=20,
            arrival="shuffled",
            stagger_ms=200,
        ),
        _fixed(
            "double-click",
            "Three buyers send three copies at once",
            [109, 229, 317, 421, 523],
            "Copies of one request overlap and there is enough stock to fill all of them.",
            buyers=3,
            initial_stock=9,
            duplicates_per_request=3,
            duplicate_timing="concurrent",
            auth_hold_for=9,
        ),
        _fixed(
            "retry-after-timeout",
            "Two buyers give up waiting and ask again",
            [113, 233, 331, 431, 541],
            "The client stops waiting while the first attempt is still being authorised.",
            buyers=2,
            initial_stock=4,
            duplicates_per_request=2,
            duplicate_timing="after_timeout",
            auth_latency_ms=300,
        ),
        _fixed(
            "declined-then-next-buyer",
            "The first card is declined, the next buyer wants the same item",
            [127, 239, 337, 433, 547],
            "A refused purchase must leave the item for sale.",
            buyers=2,
            initial_stock=1,
            arrival="staggered",
            stagger_ms=150,
            auth_decline_first=1,
        ),
        _fixed(
            "authoriser-outage",
            "The authoriser fails once, the next buyer wants the same item",
            [131, 241, 347, 439, 557],
            "No decision means no order, no charge and no lost stock.",
            buyers=2,
            initial_stock=1,
            arrival="staggered",
            stagger_ms=150,
            auth_error_first=1,
        ),
    ]


def heldout_cases(raw: dict[str, Any]) -> list[WorkloadCase]:
    return [
        WorkloadCase(origin=CaseOrigin.HELDOUT, invariants=ALL_INVARIANTS, **case)
        for case in raw["cases"]
    ]
