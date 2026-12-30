"""Databases that a patched shop could leave for the evaluator to read."""

# ruff: noqa: S608

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from forkcast.evaluation import HarnessAssets, StoreContractError, read_store
from forkcast.evaluation.store import READ_LIMIT_S

SHOP = HarnessAssets().fixture()
ITEMS = "CREATE TABLE items(item_id, name, stock, price_cents);"
ORDERS = (
    "CREATE TABLE orders(order_id, item_id, buyer_id, request_id, quantity, status, created_at);"
)
SEED = """
INSERT INTO items VALUES ('last-drop', 'Last Drop Hoodie', 1, 4900);
INSERT INTO items VALUES ('canvas-tote', 'Canvas Tote', 12, 1800);
"""
ENDLESS = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) "
ORDER = "'o' || i, 'last-drop', 'b', 'r' || i, 1, 'confirmed', ''"

HOSTILE = {
    "endless view": f"CREATE VIEW items AS {ENDLESS} SELECT 'last-drop' AS item_id, 1 AS stock, "
    f"'x' AS name, 1 AS price_cents FROM n; {ORDERS}",
    "endless view of orders": f"{ITEMS}{SEED} CREATE VIEW orders AS {ENDLESS} SELECT i AS order_id,"
    " 'x' AS item_id, 'b' AS buyer_id, i AS request_id, 1 AS quantity, 'x' AS status,"
    " '' AS created_at FROM n;",
    "column that is computed": "CREATE TABLE items(item_id, stock, price_cents, "
    f"name AS (hex(zeroblob(400000000))));{ORDERS}INSERT INTO items VALUES ('last-drop', 1, 4900);",
    "virtual table": f"CREATE VIRTUAL TABLE items USING fts5(item_id, name, stock, price_cents);"
    f"{ORDERS}",
    "too many orders": f"{ITEMS}{ORDERS}{SEED} INSERT INTO orders WITH RECURSIVE n(i) AS "
    f"(SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 1500) SELECT {ORDER} FROM n;",
    "one huge value": f"{ITEMS}{ORDERS}{SEED} UPDATE items SET name = hex(zeroblob(5000000));",
    "huge file": f"{ITEMS}{ORDERS}{SEED} CREATE TABLE fill(x); "
    "INSERT INTO fill VALUES (zeroblob(25000000));",
    "extra item": f"{ITEMS}{ORDERS}{SEED} INSERT INTO items VALUES ('x', 'x', 1, 1);",
    "wrong type": f"{ITEMS}{ORDERS}{SEED} UPDATE items SET stock = 'many';",
}


@pytest.mark.parametrize("name", HOSTILE)
def test_it_is_refused_quickly_and_in_little_memory(tmp_path: Path, name: str) -> None:
    """In a process of its own with little memory, because a failure would eat all of it."""
    path = tmp_path / "shop.db"
    conn = sqlite3.connect(path)
    conn.executescript(HOSTILE[name])
    conn.close()
    script = textwrap.dedent(
        """
        import resource, sys
        from pathlib import Path
        from forkcast.evaluation import HarnessAssets, StoreContractError, read_store
        resource.setrlimit(resource.RLIMIT_AS, (700_000_000, 700_000_000))
        try:
            read_store(Path(sys.argv[1]), HarnessAssets().fixture(), 1)
        except StoreContractError as exc:
            sys.exit(str(exc))
        """
    )
    started = time.monotonic()
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script, str(path)], capture_output=True, timeout=30, check=False
    )
    said = done.stderr.decode()
    assert done.returncode == 1 and "Traceback" not in said, said[-500:]
    assert time.monotonic() - started < 2 * READ_LIMIT_S


def test_the_clock_stops_a_read_that_returns_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows and sizes are capped, so this takes a table that is slow to look through."""
    path = tmp_path / "shop.db"
    conn = sqlite3.connect(path)
    conn.executescript(f"{ITEMS}{ORDERS}{SEED}")
    conn.close()
    monkeypatch.setattr("forkcast.evaluation.store.READ_LIMIT_S", 0.2)
    monkeypatch.setattr(
        "forkcast.evaluation.store._check_table",
        lambda conn, *_: conn.execute(f"{ENDLESS} SELECT count(*) FROM n").fetchone(),
    )
    started = time.monotonic()
    with pytest.raises(StoreContractError, match="within"):
        read_store(path, SHOP, 1)
    assert time.monotonic() - started < 2


@pytest.mark.parametrize("kind", ["pipe", "link", "nothing"])
def test_something_that_is_not_a_file(tmp_path: Path, kind: str) -> None:
    path = tmp_path / "shop.db"
    if kind == "pipe":
        os.mkfifo(path)
    elif kind == "link":
        path.symlink_to("/etc/passwd")
    with pytest.raises(StoreContractError):
        read_store(path, SHOP, 1)


def test_a_table_without_row_numbers_and_with_extras_is_fine(tmp_path: Path) -> None:
    path = tmp_path / "shop.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        f"{ITEMS}CREATE TABLE orders(order_id TEXT PRIMARY KEY, item_id, buyer_id, request_id, "
        "quantity, status, created_at, lease, note AS (status || 'x')) WITHOUT ROWID;"
        f"CREATE UNIQUE INDEX one ON orders(request_id);{SEED}"
        "INSERT INTO orders VALUES ('o1', 'last-drop', 'b', 'r1', 1, 'confirmed', '', 9);"
    )
    conn.close()
    state = read_store(path, SHOP, 2)
    assert (state.stock, state.other_stock) == (1, {"canvas-tote": 12})
    assert [o.order_id for o in state.orders] == ["o1"]
