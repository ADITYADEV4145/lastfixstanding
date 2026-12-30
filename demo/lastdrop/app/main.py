import sqlite3
from typing import Annotated

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import authoriser_client, store

app = FastAPI(title="LastDrop")


class Purchase(BaseModel):
    item_id: Annotated[str, Field(min_length=1, max_length=64)]
    buyer_id: Annotated[str, Field(min_length=1, max_length=64)]
    request_id: Annotated[str, Field(min_length=1, max_length=64)]
    quantity: Annotated[int, Field(ge=1, le=10)] = 1


def error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


def order_json(order: sqlite3.Row, status: int = 200) -> JSONResponse:
    keys = ("order_id", "item_id", "buyer_id", "request_id", "quantity", "status")
    return JSONResponse({key: order[key] for key in keys}, status_code=status)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "api_version": "1"}


@app.get("/items/{item_id}")
def read_item(item_id: str) -> JSONResponse:
    conn = store.connect()
    try:
        item = store.get_item(conn, item_id)
    finally:
        conn.close()
    if item is None:
        return error(404, "unknown_item")
    return JSONResponse({key: item[key] for key in ("item_id", "name", "stock", "price_cents")})


@app.get("/orders/{order_id}")
def read_order(order_id: str) -> JSONResponse:
    conn = store.connect()
    try:
        order = store.get_order(conn, order_id)
    finally:
        conn.close()
    return error(404, "unknown_order") if order is None else order_json(order)


@app.post("/purchase")
def purchase(body: Purchase) -> JSONResponse:
    conn = store.connect()
    try:
        item = store.get_item(conn, body.item_id)
        if item is None:
            return error(404, "unknown_item")

        existing = store.find_order_by_request(conn, body.request_id)
        if existing is not None:
            return order_json(existing)

        if item["stock"] < body.quantity:
            return error(409, "sold_out")

        try:
            authoriser_client.authorise(body.request_id, item["price_cents"] * body.quantity)
        except authoriser_client.Declined:
            return error(402, "declined")
        except authoriser_client.AuthoriserUnavailable:
            return error(503, "authoriser_unavailable")

        order = store.add_order(conn, body.item_id, body.buyer_id, body.request_id, body.quantity)
        store.reduce_stock(conn, body.item_id, body.quantity)
        return order_json(order, 201)
    finally:
        conn.close()
