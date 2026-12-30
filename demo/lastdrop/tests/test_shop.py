from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import authoriser_client, initdb, main


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("LASTDROP_DB", str(tmp_path / "shop.db"))
    monkeypatch.setattr(authoriser_client, "authorise", lambda request_id, cents: "ch_1")
    monkeypatch.setattr(authoriser_client, "void", lambda charge_id: None)
    initdb.init_db(stock=1)
    with TestClient(main.app) as client:
        yield client


def buy(shop: TestClient, request_id: str, buyer: str = "ana", quantity: int = 1):
    body = {
        "item_id": "last-drop",
        "buyer_id": buyer,
        "request_id": request_id,
        "quantity": quantity,
    }
    return shop.post("/purchase", json=body)


def stock(shop: TestClient) -> int:
    return shop.get("/items/last-drop").json()["stock"]


def test_health_and_lookup(shop: TestClient) -> None:
    assert shop.get("/health").json() == {"status": "ok", "api_version": "1"}
    assert shop.get("/items/last-drop").json()["price_cents"] == 4900
    assert shop.get("/items/nope").status_code == 404


def test_buy_the_last_one(shop: TestClient) -> None:
    first = buy(shop, "r1")
    assert first.status_code == 201
    assert first.json()["status"] == "confirmed"
    assert stock(shop) == 0
    assert shop.get(f"/orders/{first.json()['order_id']}").json() == first.json()

    second = buy(shop, "r2", buyer="bo")
    assert second.status_code == 409
    assert second.json() == {"error": "sold_out"}


def test_repeating_a_request_returns_the_same_order(shop: TestClient) -> None:
    first = buy(shop, "r1")
    again = buy(shop, "r1")
    assert again.status_code == 200
    assert again.json() == first.json()


@pytest.mark.parametrize(
    ("raised", "status", "code"),
    [
        (authoriser_client.Declined, 402, "declined"),
        (authoriser_client.AuthoriserUnavailable, 503, "authoriser_unavailable"),
    ],
)
def test_no_sale_without_authorisation(
    shop: TestClient, monkeypatch: pytest.MonkeyPatch, raised: type, status: int, code: str
) -> None:
    def refuse(request_id: str, cents: int) -> str:
        raise raised

    monkeypatch.setattr(authoriser_client, "authorise", refuse)
    reply = buy(shop, "r1")
    assert (reply.status_code, reply.json()) == (status, {"error": code})
    assert stock(shop) == 1


def test_invalid_input(shop: TestClient) -> None:
    assert buy(shop, "r1", quantity=0).status_code == 422
