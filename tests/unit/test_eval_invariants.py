from __future__ import annotations

import pytest
from forkcast.contracts.models import (
    InvariantId,
    StoreCharge,
    StoreOrder,
    StoreState,
    Verdict,
)
from forkcast.evaluation import HarnessAssets
from forkcast.evaluation.invariants import Observation, Wish, check
from forkcast.evaluation.replay import DISCONNECTED, GAVE_UP, NO_ANSWER, Answer, Replay

I = InvariantId  # noqa: E741
SHOP = HarnessAssets().fixture()
HOODIE, TOTE = SHOP.item_id, SHOP.others[0]


def order(n: int, request: str, **changes: object) -> StoreOrder:
    usual = {"buyer_id": "b", "item_id": HOODIE, "quantity": 1, "status": "confirmed"}
    return StoreOrder(order_id=f"o{n}", request_id=request, **{**usual, **changes})


def charge(request: str, *, cents: int = 4900, captured: bool = True) -> StoreCharge:
    return StoreCharge(
        charge_id=f"c-{request}", request_id=request, amount_cents=cents, captured=captured
    )


def answer(outcome: str, request: str, body: dict[str, object] | None = None) -> Answer:
    return Answer("b", request, outcome, body, 1.0)


def bought(n: int, request: str, outcome: str = "201", **changes: object) -> Answer:
    usual = {"item_id": HOODIE, "buyer_id": "b", "quantity": 1, "status": "confirmed"}
    body = {"order_id": f"o{n}", "request_id": request, **usual, **changes}
    return answer(outcome, request, body)


SOLD_OUT = answer("409", "r2", {"error": "sold_out"})


def failing(
    *,
    stock: int = 0,
    initial: int = 1,
    orders: list[StoreOrder] | None = None,
    charges: list[StoreCharge] | None = None,
    answers: list[Answer] | None = None,
    totes: int = TOTE.stock,
    **extra: bool,
) -> dict[InvariantId, Verdict]:
    seen = Observation(
        fixture=SHOP,
        state=StoreState(
            initial_stock=initial,
            stock=stock,
            other_stock={TOTE.item_id: totes},
            orders=[order(1, "r1")] if orders is None else orders,
            charges=[charge("r1")] if charges is None else charges,
        ),
        answers=[bought(1, "r1"), SOLD_OUT] if answers is None else answers,
        requests={"r1": Wish("b", HOODIE, 1), "r2": Wish("b", HOODIE, 1)},
        **extra,
    )
    results = check(seen, list(InvariantId))
    return {r.invariant: r.verdict for r in results if r.verdict is not Verdict.PASS}


def test_a_correct_sale_passes() -> None:
    assert failing() == {}


def test_unfinished_orders_do_not_count_as_sales() -> None:
    assert failing(orders=[order(1, "r1"), order(2, "r2", status="pending")]) == {}


@pytest.mark.parametrize(
    ("change", "broken"),
    [
        ({"stock": -1, "initial": 0}, {I.STOCK_NEVER_NEGATIVE, I.SALES_WITHIN_STOCK}),
        ({"stock": 1}, {I.STOCK_RECONCILES}),
        ({"charges": []}, {I.CHARGES_MATCH_ORDERS}),
        ({"charges": [charge("r1", captured=False)]}, {I.CHARGES_MATCH_ORDERS}),
        ({"charges": [charge("r1"), charge("r2")]}, {I.CHARGES_MATCH_ORDERS}),
        ({"charges": [charge("r1", cents=1)]}, {I.CHARGES_MATCH_ORDERS}),
        ({"totes": TOTE.stock - 1}, {I.STOCK_RECONCILES}),
        ({"totes": -1}, {I.STOCK_NEVER_NEGATIVE, I.STOCK_RECONCILES}),
        ({"orders": [order(1, "r1", buyer_id="guest")]}, {I.NO_ORPHAN_ORDER}),
        ({"answers": [bought(1, "r1", buyer_id="guest")]}, {I.RESPONSES_TRUTHFUL}),
        ({"answers": [bought(1, "r1", item_id=TOTE.item_id)]}, {I.RESPONSES_TRUTHFUL}),
        (
            {"initial": 2, "orders": [order(1, "r1"), order(2, "r1")]},
            {I.IDEMPOTENT_REQUESTS, I.CHARGES_MATCH_ORDERS},
        ),
        (
            {"orders": [order(1, "ghost")], "charges": [charge("ghost")], "answers": [SOLD_OUT]},
            {I.NO_ORPHAN_ORDER, I.RESPONSES_TRUTHFUL},
        ),
        ({"answers": [bought(9, "r1")]}, {I.RESPONSES_TRUTHFUL}),
        ({"answers": [bought(1, "r1"), bought(1, "r2")]}, {I.RESPONSES_TRUTHFUL}),
        ({"answers": [SOLD_OUT]}, {I.RESPONSES_TRUTHFUL}),
        ({"answers": [bought(1, "r1"), answer("500", "r2")]}, {I.RESPONSES_TRUTHFUL}),
        (
            {"answers": [bought(1, "r1"), answer("409", "r2", {"error": "busy"})]},
            {I.RESPONSES_TRUTHFUL},
        ),
        ({"answers": [bought(1, "r1"), answer(NO_ANSWER, "r2")]}, {I.RESPONSES_TRUTHFUL}),
    ],
)
def test_each_violation_is_seen(change: dict[str, object], broken: set[InvariantId]) -> None:
    found = failing(**change)  # type: ignore[arg-type]
    assert set(found) == broken
    assert set(found.values()) == {Verdict.FAIL}


def test_unexplained_disconnect_is_unknown_not_a_pass() -> None:
    lost = [bought(1, "r1"), answer(DISCONNECTED, "r2")]
    assert failing(answers=lost) == {I.RESPONSES_TRUTHFUL: Verdict.UNKNOWN}


def test_after_a_restart_every_buyer_still_needs_an_answer() -> None:
    cut = [answer(DISCONNECTED, "r1"), answer(DISCONNECTED, "r2"), bought(1, "r1")]
    silent = failing(answers=cut, restarted=True, loses_answers=True)
    assert silent == {I.RESPONSES_TRUTHFUL: Verdict.FAIL}
    assert failing(answers=[*cut, SOLD_OUT], restarted=True, loses_answers=True) == {}


def test_status_counts_use_the_agreed_keys() -> None:
    outcomes = ["201", "409", "409", "418", GAVE_UP, NO_ANSWER, DISCONNECTED]
    replay = Replay(answers=[answer(o, "r1") for o in outcomes])
    assert replay.status_counts() == {
        "201": 1,
        "409": 2,
        "418": 1,
        "timeout": 2,
        "disconnected": 1,
    }
