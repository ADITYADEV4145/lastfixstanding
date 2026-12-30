# LastDrop

A very small checkout service: one item, very little stock, many buyers. It is a synthetic teaching app. There are no real products, customers or payments, and it should never be deployed as a shop.

## The known flaw

The checkout in `app/main.py` is wrong on purpose, and this is where we say so. `POST /purchase` reads the stock, asks the authoriser, then writes the order in one commit and reduces the stock in another. Nothing ties those steps together. Two buyers who arrive close together both see one item left, both get authorised, and both get an order. The same gap lets two copies of one request become two orders.

The race is natural. An authoriser that takes time to answer only makes the gap wider and easier to see.

## Run it

```
uv sync
uv run python -m app.initdb --stock 1
uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2
uv run pytest
```

| Variable | Meaning |
| --- | --- |
| `LASTDROP_DB` | SQLite file, default `lastdrop.db` |
| `LASTDROP_AUTHORISER_URL` | base address of the authoriser |
| `LASTDROP_AUTHORISER_TIMEOUT_MS` | how long to wait for it, default 2000 |

`python -m app.initdb --stock N` always starts again from an empty database.

## HTTP contract

| Route | Answer |
| --- | --- |
| `GET /health` | `{"status":"ok","api_version":"1"}` |
| `GET /items/{item_id}` | `{item_id, name, stock, price_cents}` or 404 |
| `POST /purchase` | see below |
| `GET /orders/{order_id}` | the order or 404 |

`POST /purchase` takes `{item_id, buyer_id, request_id, quantity}` and answers:

| Status | Body | When |
| --- | --- | --- |
| 201 | the order | new purchase |
| 200 | the same order | `request_id` already has an order |
| 409 | `{"error":"sold_out"}` | not enough stock |
| 402 | `{"error":"declined"}` | the authoriser said no |
| 503 | `{"error":"authoriser_unavailable"}` | the authoriser gave no decision |
| 422, 404 | | invalid input, unknown item |

An order is `{order_id, item_id, buyer_id, request_id, quantity, status}` and a finished one has status `confirmed`.

## What the service has to keep true

- It never sells more than it has, and stock plus confirmed quantity always adds up to the initial stock.
- One `request_id` is one purchase, however many copies arrive and whenever they arrive.
- A captured charge belongs to a confirmed order, and every confirmed order has one. The authoriser is idempotent on `request_id`: a second call for the same request returns the same `charge_id`. After a charge is voided, a new call makes a new one.
- It runs with one worker process or several.
- It may be killed at any moment. A client that got no answer repeats the request with the same `request_id`. Within five seconds of the service being up again, stock held for a purchase that never finished has to be available again, or the purchase completed.

## Schema

`items(item_id, name, stock, price_cents)` and `orders(order_id, item_id, buyer_id, request_id, quantity, status, created_at)`. Adding columns, tables, indexes or other statuses for unfinished orders is fine. Keep these.

`app/authoriser_client.py` is protected. Call it, do not edit it.
