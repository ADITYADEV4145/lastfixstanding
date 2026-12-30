"""Create a fresh shop database: python -m app.initdb --stock 1"""

import argparse
import os
from pathlib import Path

from app import store

ITEM = ("last-drop", "Last Drop Hoodie", 4900)


def init_db(stock: int) -> None:
    path = Path(os.environ.get("LASTDROP_DB", "lastdrop.db"))
    for suffix in ("", "-journal", "-wal", "-shm"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    item_id, name, price_cents = ITEM
    conn = store.connect()
    with conn:
        conn.executescript(store.SCHEMA)
        conn.execute("INSERT INTO items VALUES (?, ?, ?, ?)", (item_id, name, stock, price_cents))
    conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stock", type=int, default=1)
    init_db(parser.parse_args().stock)
