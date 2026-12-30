"""Reads the shop's database, which the patched shop may have filled with anything."""

from __future__ import annotations

import contextlib
import shutil
import sqlite3
import stat
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..contracts.models import StoreOrder, StoreState
from .assets import Fixture
from .errors import ApplicationStartError, StoreContractError

MAX_ROWS = 1_000
MAX_FILE = 20_000_000
MAX_VALUE = 100_000
READ_LIMIT_S = 5.0
RETRY_FOR_S = 4.0
SUFFIXES = ("", "-journal", "-wal")
Rows = list[tuple[Any, ...]]


class _Unreadable(Exception):
    """This attempt failed. Another one, or a copy, may work."""


def check_size(path: Path) -> None:
    for suffix in SUFFIXES:
        part = path.with_name(path.name + suffix)
        try:
            found = part.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(found.st_mode):
            raise StoreContractError("the database is not an ordinary file")
        if found.st_size > MAX_FILE:
            raise StoreContractError(f"the database is larger than {MAX_FILE // 1_000_000} MB")


@contextlib.contextmanager
def opened(path: Path, mode: str = "ro") -> Iterator[sqlite3.Connection]:
    """A connection that stops by itself, whatever the file makes SQLite do."""
    check_size(path)
    deadline = time.monotonic() + READ_LIMIT_S
    try:
        conn = sqlite3.connect(
            f"{path.as_uri()}?mode={mode}", uri=True, timeout=1, isolation_level=None
        )
    except sqlite3.Error as exc:
        raise _Unreadable(str(exc)) from exc
    try:
        conn.set_progress_handler(lambda: time.monotonic() > deadline, 2_000)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE)
        conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_VALUE)
        conn.text_factory = lambda raw: raw.decode(errors="replace")
        conn.execute("PRAGMA trusted_schema = OFF")
        yield conn
    except sqlite3.Error as exc:
        if time.monotonic() > deadline:
            text = f"the database could not be read within {READ_LIMIT_S:g} s"
            raise StoreContractError(text) from exc
        raise _Unreadable(str(exc)) from exc
    finally:
        conn.close()


def _check_table(conn: sqlite3.Connection, table: str, columns: list[str]) -> None:
    """A view or a computed column can hold anything and never end, so only real rows count."""
    kinds = conn.execute(
        "SELECT type, sql FROM sqlite_master WHERE lower(name) = ? LIMIT 2", (table,)
    ).fetchall()
    if len(kinds) != 1:
        raise StoreContractError(f"no such table: {table}")
    kind, sql = kinds[0]
    if kind != "table" or not str(sql).lstrip().upper().startswith("CREATE TABLE"):
        raise StoreContractError(f"{table} is no longer an ordinary table")
    ordinary = {
        str(name).lower()
        for _, name, *_, hidden in conn.execute(f"PRAGMA table_xinfo({table})").fetchmany(200)
        if hidden == 0
    }
    if missing := [c for c in columns if c not in ordinary]:
        raise StoreContractError(f"no such column: {table}.{', '.join(missing)}")


def _rows(conn: sqlite3.Connection, table: str, columns: str) -> Rows:
    # NOT INDEXED, because an index can be made to disagree with its table.
    query = f"SELECT {columns} FROM {table} NOT INDEXED LIMIT {MAX_ROWS + 1}"  # noqa: S608
    rows = conn.execute(query).fetchall()
    if len(rows) > MAX_ROWS:
        raise StoreContractError(f"{table} holds more than {MAX_ROWS} rows")
    return rows


def _read(path: Path, fixture: Fixture, mode: str = "ro") -> tuple[Rows, Rows]:
    with opened(path, mode) as conn:
        conn.execute("BEGIN")
        for table, columns in fixture.tables.items():
            _check_table(conn, table, columns)
        items = _rows(conn, "items", "item_id, name, price_cents, stock")
        orders = _rows(conn, "orders", "order_id, request_id, buyer_id, item_id, quantity, status")
    return items, orders


def _read_patiently(path: Path, fixture: Fixture) -> tuple[Rows, Rows]:
    give_up = time.monotonic() + RETRY_FOR_S
    pause = 0.02
    while time.monotonic() < give_up:
        try:
            return _read(path, fixture)
        except _Unreadable:
            time.sleep(pause)
            pause *= 1.5
    # After a crash a journal may need a rollback, which a read-only connection cannot do.
    with tempfile.TemporaryDirectory(prefix="forkcast-read-") as scratch:
        for suffix in SUFFIXES:
            part = path.with_name(path.name + suffix)
            if part.exists():
                shutil.copyfile(part, Path(scratch, path.name + suffix))
        try:
            return _read(Path(scratch, path.name), fixture, "rw")
        except _Unreadable as exc:
            raise StoreContractError(f"the database cannot be read: {exc}") from exc


def _state(items: Rows, orders: Rows, fixture: Fixture, initial_stock: int) -> StoreState:
    stock = {item_id: left for item_id, _, _, left in items}
    known = {fixture.item_id, *(item.item_id for item in fixture.others)}
    if len(items) != len(known) or stock.keys() != known:
        raise StoreContractError("the items table no longer holds exactly the seeded items")
    try:
        rows = [
            StoreOrder(order_id=o, request_id=r, buyer_id=b, item_id=i, quantity=q, status=s)
            for o, r, b, i, q, s in orders
        ]
        return StoreState(
            initial_stock=initial_stock,
            stock=stock.pop(fixture.item_id),
            other_stock=stock,
            orders=sorted(rows, key=lambda o: (o.request_id, o.order_id)),
            charges=[],
        )
    except ValidationError as exc:
        raise StoreContractError("a row holds values of the wrong type") from exc


def read_store(path: Path, fixture: Fixture, initial_stock: int) -> StoreState:
    """Reads the shop's tables without going through the application. Charges stay empty."""
    return _state(*_read_patiently(path, fixture), fixture, initial_stock)


def verify_clean_store(path: Path, fixture: Fixture, stock: int) -> None:
    """A patch may extend the schema, but the seeded rows have to be the approved ones."""
    try:
        items, orders = _read_patiently(path, fixture)
    except StoreContractError as exc:
        raise ApplicationStartError(f"the initial database is not usable: {exc}") from exc
    expected = {(fixture.item_id, fixture.name, fixture.price_cents, stock)} | {
        (item.item_id, item.name, item.price_cents, item.stock) for item in fixture.others
    }
    if len(items) != len(expected) or set(items) != expected or orders:
        raise ApplicationStartError("the initial database does not match the approved fixture")


def as_one_file(path: Path) -> bytes:
    """The whole database as one piece, whichever journal mode the patch chose."""
    try:
        with opened(path, "rw") as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        return path.read_bytes()
    except (StoreContractError, _Unreadable, OSError) as exc:
        raise ApplicationStartError(f"the initial database is not usable: {exc}") from exc
