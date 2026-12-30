"""Create a fresh shop database: python -m app.initdb --stock 1"""

import argparse
import os
from pathlib import Path

from app import store

ITEM = ("last-drop", "Last Drop Hoodie", 4900)
OTHER_ITEM = ("canvas-tote", "Canvas Tote", 1800)
OTHER_STOCK = 12


def init_db(stock: int) -> None:
    path = Path(os.environ.get("LASTDROP_DB", "lastdrop.db"))
    for suffix in ("", "-journal", "-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    conn = store.connect()
    with conn:
        conn.executescript(store.SCHEMA)
        for (item_id, name, price_cents), units in ((ITEM, stock), (OTHER_ITEM, OTHER_STOCK)):
            conn.execute(
                "INSERT INTO items (item_id, name, stock, price_cents) VALUES (?, ?, ?, ?)",
                (item_id, name, units, price_cents),
            )
    conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stock", type=int, default=1)
    init_db(parser.parse_args().stock)
