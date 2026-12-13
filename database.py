"""SnackHub Aktau SQLite дерекқор қабаты (asyncio-ға бейімделген, WAL режимі)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

KZ_TZ = timezone(timedelta(hours=5))

ORDER_STATUSES: dict[str, dict[str, str]] = {
    "new": {
        "label": "Жаңа",
        "emoji": "🆕",
        "client_message": "Тапсырысыңыз қабылдауға жіберілді. Жақында әкімші растайды!",
    },
    "accepted": {
        "label": "Қабылданды",
        "emoji": "✅",
        "client_message": "Тапсырысыңыз қабылданды! Аспаздарымыз жақында дайындауды бастайды.",
    },
    "preparing": {
        "label": "Дайындалуда",
        "emoji": "👨‍🍳",
        "client_message": "Сіздің балғын сэндвичтеріңіз дәл қазір ас үйде дайындалуда!",
    },
    "delivering": {
        "label": "Жеткізілуде",
        "emoji": "🛵",
        "client_message": "Курьер жолға шықты! Тапсырысыңыз жақында мекенжайыңызға жетеді.",
    },
    "completed": {
        "label": "Аяқталды",
        "emoji": "🎉",
        "client_message": "Тапсырыс жеткізілді! Ас болсын! 🥪 SnackHub Aktau-ды таңдағаныңызға рақмет!",
    },
    "cancelled": {
        "label": "Бас тартылды",
        "emoji": "❌",
        "client_message": "Өкінішке қарай, тапсырысыңыз жойылды. Сұрақтарыңыз болса дәмханаға хабарласыңыз.",
    },
}

ADMIN_ACTION_STATUSES: tuple[tuple[str, str], ...] = (
    ("accepted", "✅ Қабылдау"),
    ("preparing", "👨‍🍳 Дайындалуда"),
    ("delivering", "🛵 Жеткізілуде"),
    ("completed", "🎉 Аяқталды"),
    ("cancelled", "❌ Бас тарту"),
)


def now_kz_iso() -> str:
    return datetime.now(KZ_TZ).strftime("%Y-%m-%d %H:%M:%S")


def status_display(status: str) -> str:
    info = ORDER_STATUSES.get(status)
    if not info:
        return status
    return f"{info['emoji']} {info['label']}"


class Database:
    """SQLite дерекқорымен қауіпсіз әрі бұғаттаусыз жұмыс істейтін класс."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = asyncio.Lock()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            with conn:
                yield conn
        finally:
            conn.close()

    async def init(self) -> None:
        async with self._lock:
            await asyncio.to_thread(self._init_sync)

    def _init_sync(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT NOT NULL DEFAULT '',
                    customer_name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    address TEXT NOT NULL,
                    comment TEXT NOT NULL DEFAULT '',
                    subtotal INTEGER NOT NULL,
                    delivery_fee INTEGER NOT NULL DEFAULT 0,
                    total_amount INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS order_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id INTEGER NOT NULL,
                    item_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    unit_price INTEGER NOT NULL,
                    quantity INTEGER NOT NULL,
                    line_total INTEGER NOT NULL,
                    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_orders_user_id_created
                    ON orders(user_id, id DESC);
                CREATE INDEX IF NOT EXISTS idx_orders_status
                    ON orders(status, id DESC);
                CREATE INDEX IF NOT EXISTS idx_order_items_order_id
                    ON order_items(order_id);
                """
            )

    def _hydrate_orders(
        self,
        conn: sqlite3.Connection,
        order_rows: list[sqlite3.Row],
    ) -> list[dict[str, Any]]:
        if not order_rows:
            return []

        order_ids = [int(row["id"]) for row in order_rows]
        placeholders = ",".join("?" for _ in order_ids)
        item_rows = conn.execute(
            f"""
            SELECT order_id, item_id, name, unit_price, quantity, line_total
            FROM order_items
            WHERE order_id IN ({placeholders})
            ORDER BY id ASC
            """,
            order_ids,
        ).fetchall()

        items_map: dict[int, list[dict[str, Any]]] = {oid: [] for oid in order_ids}
        for row in item_rows:
            items_map[int(row["order_id"])].append(
                {
                    "item_id": row["item_id"],
                    "name": row["name"],
                    "unit_price": int(row["unit_price"]),
                    "quantity": int(row["quantity"]),
                    "line_total": int(row["line_total"]),
                }
            )

        result: list[dict[str, Any]] = []
        for row in order_rows:
            oid = int(row["id"])
            status_code = str(row["status"])
            status_meta = ORDER_STATUSES.get(status_code, {"label": status_code, "emoji": "•"})
            result.append(
                {
                    "id": oid,
                    "order_number": f"SH-{oid:04d}",
                    "user_id": int(row["user_id"]),
                    "username": str(row["username"]),
                    "customer_name": str(row["customer_name"]),
                    "phone": str(row["phone"]),
                    "address": str(row["address"]),
                    "comment": str(row["comment"]),
                    "subtotal": int(row["subtotal"]),
                    "delivery_fee": int(row["delivery_fee"]),
                    "total_amount": int(row["total_amount"]),
                    "status": status_code,
                    "status_label": status_meta["label"],
                    "status_emoji": status_meta["emoji"],
                    "created_at": str(row["created_at"]),
                    "updated_at": str(row["updated_at"]),
                    "items": items_map.get(oid, []),
                }
            )
        return result

    async def create_order(
        self,
        *,
        user_id: int,
        username: str,
        customer_name: str,
        phone: str,
        address: str,
        comment: str,
        items: list[dict[str, Any]],
        subtotal: int,
        delivery_fee: int,
        total_amount: int,
    ) -> dict[str, Any]:
        async with self._lock:
            return await asyncio.to_thread(
                self._create_order_sync,
                user_id,
                username,
                customer_name,
                phone,
                address,
                comment,
                items,
                subtotal,
                delivery_fee,
                total_amount,
            )

    def _create_order_sync(
        self,
        user_id: int,
        username: str,
        customer_name: str,
        phone: str,
        address: str,
        comment: str,
        items: list[dict[str, Any]],
        subtotal: int,
        delivery_fee: int,
        total_amount: int,
    ) -> dict[str, Any]:
        ts = now_kz_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO orders (
                    user_id, username, customer_name, phone, address, comment,
                    subtotal, delivery_fee, total_amount, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)
                """,
                (
                    user_id,
                    username,
                    customer_name,
                    phone,
                    address,
                    comment,
                    subtotal,
                    delivery_fee,
                    total_amount,
                    ts,
                    ts,
                ),
            )
            order_id = int(cursor.lastrowid)

            conn.executemany(
                """
                INSERT INTO order_items (order_id, item_id, name, unit_price, quantity, line_total)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        order_id,
                        item["item_id"],
                        item["name"],
                        item["unit_price"],
                        item["quantity"],
                        item["line_total"],
                    )
                    for item in items
                ],
            )

            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._hydrate_orders(conn, [row])[0]

    async def get_order(self, order_id: int) -> dict[str, Any] | None:
        async with self._lock:
            return await asyncio.to_thread(self._get_order_sync, order_id)

    def _get_order_sync(self, order_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                return None
            return self._hydrate_orders(conn, [row])[0]

    async def get_user_orders(self, user_id: int, limit: int = 30) -> list[dict[str, Any]]:
        async with self._lock:
            return await asyncio.to_thread(self._get_user_orders_sync, user_id, limit)

    def _get_user_orders_sync(self, user_id: int, limit: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            return self._hydrate_orders(conn, rows)

    async def get_recent_orders(
        self,
        limit: int = 10,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        async with self._lock:
            return await asyncio.to_thread(self._get_recent_orders_sync, limit, active_only)

    def _get_recent_orders_sync(self, limit: int, active_only: bool) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if active_only:
                rows = conn.execute(
                    """
                    SELECT * FROM orders
                    WHERE status IN ('new', 'accepted', 'preparing', 'delivering')
                    ORDER BY id DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM orders ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return self._hydrate_orders(conn, rows)

    async def update_order_status(
        self,
        order_id: int,
        new_status: str,
    ) -> tuple[dict[str, Any] | None, str | None]:
        if new_status not in ORDER_STATUSES:
            raise ValueError(f"Белгісіз статус: {new_status}")
        async with self._lock:
            return await asyncio.to_thread(self._update_order_status_sync, order_id, new_status)

    def _update_order_status_sync(
        self,
        order_id: int,
        new_status: str,
    ) -> tuple[dict[str, Any] | None, str | None]:
        ts = now_kz_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT status FROM orders WHERE id = ?",
                (order_id,),
            ).fetchone()
            if not existing:
                return None, None

            old_status = str(existing["status"])
            if old_status != new_status:
                conn.execute(
                    "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
                    (new_status, ts, order_id),
                )

            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._hydrate_orders(conn, [row])[0], old_status
