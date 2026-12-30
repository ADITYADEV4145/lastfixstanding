from __future__ import annotations

from dataclasses import dataclass, field

from ..contracts.models import HardConstraint, InvariantId, Objective


@dataclass(frozen=True, slots=True)
class TargetProfile:
    """The owner's fixed facts about the system under test. No model can change them."""

    fixture_id: str
    fixture_digest: str
    lockfile_digest: str
    summary: str
    constraints: tuple[HardConstraint, ...]
    allowed_paths: tuple[str, ...]
    forbidden_paths: tuple[str, ...]
    app_dir: str
    test_command: tuple[str, ...]
    objective: Objective = field(default_factory=Objective)
    trials: int = 3


@dataclass(frozen=True, slots=True)
class ApprovedRequirement:
    """A requirement the owner has already reviewed, with where it came from."""

    text: str
    provenance: str


LASTDROP_SUMMARY = """\
LastDrop is a small checkout API in FastAPI with SQLite. It sells a hoodie that has one unit in \
stock, and a tote bag that nobody fights over. POST /purchase takes item_id, buyer_id, \
request_id and quantity. The baseline reads the stock, then calls an external authoriser through \
app/authoriser_client.py, then writes the order and the new stock in separate steps. The \
authoriser captures a charge for a request_id, can decline or fail, repeats its answer for a \
repeated request_id, and can void a captured charge. The service may run with several worker \
processes that share one database file, and it may be killed and restarted while an \
authorisation is outstanding. Answers: 201 for a new order, 200 with the same order for a \
repeated request_id, 409 sold out, 402 declined, 503 authoriser unavailable, 422 for a quantity \
below 1, 404 for an unknown item. The columns of the items and orders tables must stay; new \
columns, tables and indexes are allowed."""

_INVARIANTS = {
    InvariantId.STOCK_NEVER_NEGATIVE: "Final stock is zero or more.",
    InvariantId.SALES_WITHIN_STOCK: "Confirmed quantity never exceeds the initial stock.",
    InvariantId.STOCK_RECONCILES: (
        "For every item, initial stock equals final stock plus confirmed quantity once recovery "
        "has settled."
    ),
    InvariantId.IDEMPOTENT_REQUESTS: "Each request_id has at most one confirmed order.",
    InvariantId.NO_ORPHAN_ORDER: (
        "Every confirmed order belongs to a request that was sent, with its buyer, item and "
        "quantity."
    ),
    InvariantId.CHARGES_MATCH_ORDERS: (
        "Captured charges that were not voided match confirmed orders one to one by request_id, "
        "each for the item's price times the quantity."
    ),
    InvariantId.RESPONSES_TRUTHFUL: (
        "Every 200 or 201 shows an order as it is confirmed in the database. Repeating a finished "
        "request returns 200 with its order, a lone buyer is served while stock is left, and a "
        "quantity below 1 or an unknown item is refused with 422 or 404 and changes nothing."
    ),
}


def lastdrop_profile(
    *,
    fixture_digest: str,
    lockfile_digest: str,
    fixture_id: str = "lastdrop-v2",
    test_command: tuple[str, ...] = (".venv/bin/python", "-m", "pytest", "-q"),
    trials: int = 3,
) -> TargetProfile:
    return TargetProfile(
        fixture_id=fixture_id,
        fixture_digest=fixture_digest,
        lockfile_digest=lockfile_digest,
        summary=LASTDROP_SUMMARY,
        constraints=tuple(
            HardConstraint(
                constraint_id=invariant.value.replace("_", "-"),
                description=description,
                invariant=invariant,
            )
            for invariant, description in _INVARIANTS.items()
        ),
        allowed_paths=("demo/lastdrop/app/**",),
        forbidden_paths=("demo/lastdrop/app/authoriser_client.py",),
        app_dir="demo/lastdrop",
        test_command=test_command,
        trials=trials,
    )
