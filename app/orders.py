"""Order persistence in SQLite (stdlib ``sqlite3`` only).

Orders are stored with a timestamp, the purchased item, the customer
info collected by the conversation engine and a status. The store is
deliberately small: save an order, read it back, list orders. A real
shop would add an admin panel on top of the same table.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Order:
    product_id: str
    product_name: str
    price_toman: int
    customer_name: str
    phone: str
    address: str
    status: str = "ثبت‌شده"
    chat_id: str | None = None
    id: int | None = None
    created_at: str | None = None


class OrderStore:
    """SQLite-backed order log.

    ``path`` may be a file path or ``":memory:"`` (used by the tests).
    """

    def __init__(self, path: str | Path = "orders.db") -> None:
        self.path = str(path)
        # check_same_thread=False: the polling loop is single-threaded,
        # but this keeps the store usable from a demo/test thread too.
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at    TEXT NOT NULL,
                product_id    TEXT NOT NULL,
                product_name  TEXT NOT NULL,
                price_toman   INTEGER NOT NULL,
                customer_name TEXT NOT NULL,
                phone         TEXT NOT NULL,
                address       TEXT NOT NULL,
                status        TEXT NOT NULL DEFAULT 'ثبت‌شده',
                chat_id       TEXT
            )
            """
        )
        self._conn.commit()

    def save(self, order: Order) -> Order:
        """Insert *order*, fill in ``id``/``created_at`` and return it."""
        created_at = order.created_at or datetime.now(timezone.utc).isoformat(
            timespec="seconds")
        cursor = self._conn.execute(
            """
            INSERT INTO orders (created_at, product_id, product_name,
                                price_toman, customer_name, phone,
                                address, status, chat_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (created_at, order.product_id, order.product_name,
             order.price_toman, order.customer_name, order.phone,
             order.address, order.status, order.chat_id),
        )
        self._conn.commit()
        order.id = cursor.lastrowid
        order.created_at = created_at
        return order

    @staticmethod
    def _row_to_order(row: sqlite3.Row) -> Order:
        return Order(
            id=row["id"], created_at=row["created_at"],
            product_id=row["product_id"], product_name=row["product_name"],
            price_toman=row["price_toman"],
            customer_name=row["customer_name"], phone=row["phone"],
            address=row["address"], status=row["status"],
            chat_id=row["chat_id"],
        )

    def get(self, order_id: int) -> Order | None:
        row = self._conn.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return self._row_to_order(row) if row else None

    def list_orders(self, limit: int = 100) -> list[Order]:
        rows = self._conn.execute(
            "SELECT * FROM orders ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [self._row_to_order(row) for row in rows]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "OrderStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
