import os
import sqlite3
from datetime import UTC, datetime
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    stock INTEGER NOT NULL,
    price_cents INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES items(item_id),
    buyer_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(os.environ.get("LASTDROP_DB", "lastdrop.db"), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def get_item(conn: sqlite3.Connection, item_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM items WHERE item_id = ?", (item_id,)).fetchone()


def get_order(conn: sqlite3.Connection, order_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()


def find_order_by_request(conn: sqlite3.Connection, request_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM orders WHERE request_id = ?", (request_id,)).fetchone()


def add_order(
    conn: sqlite3.Connection, item_id: str, buyer_id: str, request_id: str, quantity: int
) -> sqlite3.Row:
    order_id = uuid4().hex
    with conn:
        conn.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, 'confirmed', ?)",
            (order_id, item_id, buyer_id, request_id, quantity, datetime.now(UTC).isoformat()),
        )
    order = get_order(conn, order_id)
    assert order is not None
    return order


def reduce_stock(conn: sqlite3.Connection, item_id: str, quantity: int) -> None:
    with conn:
        conn.execute("UPDATE items SET stock = stock - ? WHERE item_id = ?", (quantity, item_id))
