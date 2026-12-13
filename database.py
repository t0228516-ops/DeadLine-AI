"""SnackHub Aktau SQLite дерекқор қабаты (asyncio-ға бейімделген, WAL режимі)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

KZ_TZ = timezone(timedelta(hours=5))

ACTIVE_STATUSES: tuple[str, ...] = ("new", "accepted", "preparing", "delivering")

ORDER_STATUSES: dict[str, dict[str, str]] = {
    "new": {
        "label": "Жаңа",
        "emoji": "🆕",
        "client_message": "Тапсырысыңыз қабылдауға жіберілді. Жақында диспетчер растайды!",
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


def today_kz_prefix() -> str:
    return datetime.now(KZ_TZ).strftime("%Y-%m-%d")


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
                    dispatcher_note TEXT NOT NULL DEFAULT '',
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

                CREATE TABLE IF NOT EXISTS admin_chats (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    full_name TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_orders_user_id_created
                    ON orders(user_id, id DESC);
                CREATE INDEX IF NOT EXISTS idx_orders_status
                    ON orders(status, id DESC);
                CREATE INDEX IF NOT EXISTS idx_order_items_order_id
                    ON order_items(order_id);
                """
            )

            # Бар дерекқорды жаңарту (миграция: dispatcher_note бағаны жоқ болса қосу)
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(orders)").fetchall()
            }
            if "dispatcher_note" not in cols:
                conn.execute(
                    "ALTER TABLE orders ADD COLUMN dispatcher_note TEXT NOT NULL DEFAULT '';"
                )

    async def register_admin_chat(
        self,
        user_id: int,
        username: str = "",
        full_name: str = "",
    ) -> None:
        """Әкімшінің Telegram chat_id-ін сақтайды (username бойынша танылған әкімшілерге де хабарлама жіберу үшін)."""
        async with self._lock:
            await asyncio.to_thread(
                self._register_admin_chat_sync,
                user_id,
                username.strip().lstrip("@").lower(),
                full_name.strip()[:120],
            )

    def _register_admin_chat_sync(
        self,
        user_id: int,
        username: str,
        full_name: str,
    ) -> None:
        ts = now_kz_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO admin_chats (user_id, username, full_name, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    full_name = excluded.full_name,
                    updated_at = excluded.updated_at
                """,
                (user_id, username, full_name, ts),
            )

    async def get_known_admin_chat_ids(
        self,
        admin_ids: tuple[int, ...],
        admin_usernames: tuple[str, ...],
    ) -> list[int]:
        async with self._lock:
            return await asyncio.to_thread(
                self._get_known_admin_chat_ids_sync,
                admin_ids,
                admin_usernames,
            )

    def _get_known_admin_chat_ids_sync(
        self,
        admin_ids: tuple[int, ...],
        admin_usernames: tuple[str, ...],
    ) -> list[int]:
        result = set(admin_ids)
        if admin_usernames:
            placeholders = ",".join("?" for _ in admin_usernames)
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT user_id FROM admin_chats WHERE lower(username) IN ({placeholders})",
                    list(admin_usernames),
                ).fetchall()
                for row in rows:
                    result.add(int(row["user_id"]))
        return sorted(result)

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
                    "dispatcher_note": str(row["dispatcher_note"] or ""),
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
                    dispatcher_note, subtotal, delivery_fee, total_amount,
                    status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, 'new', ?, ?)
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
        status_filter: str | None = None,
    ) -> list[dict[str, Any]]:
        async with self._lock:
            return await asyncio.to_thread(
                self._get_recent_orders_sync,
                limit,
                active_only,
                status_filter,
            )

    def _get_recent_orders_sync(
        self,
        limit: int,
        active_only: bool,
        status_filter: str | None,
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status_filter and status_filter in ORDER_STATUSES:
                rows = conn.execute(
                    "SELECT * FROM orders WHERE status = ? ORDER BY id DESC LIMIT ?",
                    (status_filter, limit),
                ).fetchall()
            elif active_only or status_filter == "active":
                rows = conn.execute(
                    """
                    SELECT * FROM orders
                    WHERE status IN ('new', 'accepted', 'preparing', 'delivering')
                    ORDER BY
                        CASE status
                            WHEN 'new' THEN 1
                            WHEN 'accepted' THEN 2
                            WHEN 'preparing' THEN 3
                            WHEN 'delivering' THEN 4
                            ELSE 5
                        END ASC,
                        id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM orders ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return self._hydrate_orders(conn, rows)

    async def get_dispatcher_summary(self) -> dict[str, Any]:
        """Диспетчер панелі үшін статустар саны мен бүгінгі статистиканы қайтарады."""
        async with self._lock:
            return await asyncio.to_thread(self._get_dispatcher_summary_sync)

    def _get_dispatcher_summary_sync(self) -> dict[str, Any]:
        today_prefix = f"{today_kz_prefix()}%"
        counts: dict[str, int] = {k: 0 for k in ORDER_STATUSES}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM orders GROUP BY status"
            ).fetchall()
            for row in rows:
                st = str(row["status"])
                if st in counts:
                    counts[st] = int(row["cnt"])

            counts["active"] = sum(counts[s] for s in ACTIVE_STATUSES)
            counts["all"] = sum(counts[s] for s in ORDER_STATUSES)

            today_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_orders,
                    SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_orders,
                    SUM(CASE WHEN status != 'cancelled' THEN total_amount ELSE 0 END) AS revenue
                FROM orders
                WHERE created_at LIKE ?
                """,
                (today_prefix,),
            ).fetchone()

        return {
            "counts": counts,
            "today": {
                "date": today_kz_prefix(),
                "total_orders": int(today_row["total_orders"] or 0),
                "completed_orders": int(today_row["completed_orders"] or 0),
                "revenue": int(today_row["revenue"] or 0),
            },
        }

    async def update_order_status(
        self,
        order_id: int,
        new_status: str,
        dispatcher_note: str | None = None,
    ) -> tuple[dict[str, Any] | None, str | None]:
        if new_status not in ORDER_STATUSES:
            raise ValueError(f"Белгісіз статус: {new_status}")
        async with self._lock:
            return await asyncio.to_thread(
                self._update_order_status_sync,
                order_id,
                new_status,
                dispatcher_note,
            )

    def _update_order_status_sync(
        self,
        order_id: int,
        new_status: str,
        dispatcher_note: str | None,
    ) -> tuple[dict[str, Any] | None, str | None]:
        ts = now_kz_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT status, dispatcher_note FROM orders WHERE id = ?",
                (order_id,),
            ).fetchone()
            if not existing:
                return None, None

            old_status = str(existing["status"])
            clean_note = (
                str(existing["dispatcher_note"] or "")
                if dispatcher_note is None
                else dispatcher_note.strip()[:200]
            )

            if old_status != new_status or clean_note != str(existing["dispatcher_note"] or ""):
                conn.execute(
                    """
                    UPDATE orders
                    SET status = ?, dispatcher_note = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_status, clean_note, ts, order_id),
                )

            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            return self._hydrate_orders(conn, [row])[0], old_status
