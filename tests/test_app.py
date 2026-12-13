"""SnackHub Aktau: қауіпсіздік, серверлік баға есептеу, SQLite және HTTP API тесттері."""

from __future__ import annotations

import hashlib
import hmac
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

from aiohttp.test_utils import AioHTTPTestCase

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from config import Config
from database import Database
from menu_loader import MenuRepository
from security import (
    AuthError,
    ValidationError,
    calculate_order_on_server,
    normalize_kz_phone,
    validate_customer_payload,
    validate_telegram_init_data,
)
from webapp_api import create_web_app

TEST_BOT_TOKEN = "123456:TEST_TOKEN_FOR_SNACKHUB_AKTAU"


def make_valid_init_data(
    bot_token: str = TEST_BOT_TOKEN,
    user_id: int = 777001,
    username: str = "aktau_client",
    first_name: str = "Айгерім",
    auth_date: int | None = None,
) -> str:
    user_json = json.dumps(
        {
            "id": user_id,
            "first_name": first_name,
            "last_name": "Тест",
            "username": username,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    fields = {
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": user_json,
    }
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    sig = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    fields["hash"] = sig
    return urlencode(fields)


class SecurityAndPricingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.menu_repo = MenuRepository(PROJECT_ROOT / "menu.json")

    def test_valid_init_data(self) -> None:
        raw = make_valid_init_data(user_id=555123, username="nurlan")
        user = validate_telegram_init_data(raw, TEST_BOT_TOKEN)
        self.assertEqual(user.id, 555123)
        self.assertEqual(user.username, "nurlan")
        self.assertEqual(user.first_name, "Айгерім")

    def test_tampered_init_data_rejected(self) -> None:
        raw = make_valid_init_data(user_id=555123)
        tampered = raw.replace("555123", "999999")
        with self.assertRaises(AuthError):
            validate_telegram_init_data(tampered, TEST_BOT_TOKEN)

    def test_expired_init_data_rejected(self) -> None:
        old_ts = int(time.time()) - 100000
        raw = make_valid_init_data(auth_date=old_ts)
        with self.assertRaises(AuthError):
            validate_telegram_init_data(raw, TEST_BOT_TOKEN, max_age_seconds=3600)

    def test_kz_phone_normalization(self) -> None:
        self.assertEqual(normalize_kz_phone("87075551445"), "+7 (707) 555-14-45")
        self.assertEqual(normalize_kz_phone("+7 777 111 22 33"), "+7 (777) 111-22-33")
        with self.assertRaises(ValidationError):
            normalize_kz_phone("12345")

    def test_server_side_price_calculation(self) -> None:
        # Клиент жалған price: 1 жіберсе де сервер menu.json бағасымен есептейді
        items, subtotal, delivery_fee, total = calculate_order_on_server(
            [
                {"id": "club-chicken", "qty": 2, "price": 1},
                {"id": "crispy-fries", "qty": 1, "price": 0},
            ],
            self.menu_repo,
        )
        self.assertEqual(len(items), 2)
        self.assertEqual(subtotal, 1850 * 2 + 950)  # 4650
        self.assertEqual(delivery_fee, 700)  # < 5000
        self.assertEqual(total, 5350)

    def test_free_delivery_threshold(self) -> None:
        _, subtotal, delivery_fee, total = calculate_order_on_server(
            [{"id": "club-chicken", "qty": 3}],
            self.menu_repo,
        )
        self.assertEqual(subtotal, 5550)
        self.assertEqual(delivery_fee, 0)
        self.assertEqual(total, 5550)

    def test_unknown_item_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            calculate_order_on_server([{"id": "nonexistent", "qty": 1}], self.menu_repo)

    def test_customer_validation(self) -> None:
        data = validate_customer_payload(
            {
                "customer_name": "  Данияр Әлиев ",
                "phone": "8 (701) 234 56 78",
                "address": "14-шағынаудан, 45-үй, 12-пәтер",
                "comment": "Кетчуп қосыңыз",
            }
        )
        self.assertEqual(data["customer_name"], "Данияр Әлиев")
        self.assertEqual(data["phone"], "+7 (701) 234-56-78")


class WebAppApiTests(AioHTTPTestCase):
    async def get_application(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "test.db"
        self.config = Config(
            bot_token=TEST_BOT_TOKEN,
            admin_ids=(111222,),
            admin_usernames=("qurmangazykyzyy",),
            webapp_url="https://example.trycloudflare.com",
            host="127.0.0.1",
            port=8080,
            db_path=self.db_path,
            menu_path=PROJECT_ROOT / "menu.json",
            webapp_dir=PROJECT_ROOT / "webapp",
            init_data_max_age=86400,
        )
        self.db = Database(self.db_path)
        await self.db.init()
        self.menu_repo = MenuRepository(self.config.menu_path)
        self.notified_orders = []
        self.status_notifications = []

        async def fake_notify(order):
            self.notified_orders.append(order)

        async def fake_status_notify(order):
            self.status_notifications.append(order)
            return True

        return create_web_app(
            config=self.config,
            db=self.db,
            menu_repo=self.menu_repo,
            on_order_created=fake_notify,
            on_order_status_changed=fake_status_notify,
        )

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmpdir.cleanup()

    async def test_health_and_static_assets(self) -> None:
        resp = await self.client.get("/api/health")
        self.assertEqual(resp.status, 200)
        body = await resp.json()
        self.assertTrue(body["ok"])

        for asset in ("/", "/styles.css", "/app.js", "/images/club-chicken.jpg"):
            r = await self.client.get(asset)
            self.assertEqual(r.status, 200, f"Asset failed: {asset}")

    async def test_get_menu(self) -> None:
        resp = await self.client.get("/api/menu")
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["cafe"]["name"], "SnackHub Aktau")
        self.assertGreaterEqual(len(data["items"]), 10)

    async def test_orders_require_valid_init_data(self) -> None:
        resp = await self.client.get("/api/orders/my")
        self.assertEqual(resp.status, 401)

        resp2 = await self.client.post("/api/orders", json={"items": []})
        self.assertEqual(resp2.status, 401)

    async def test_full_order_lifecycle(self) -> None:
        init_data_u1 = make_valid_init_data(user_id=10001, username="user_one")
        init_data_u2 = make_valid_init_data(user_id=20002, username="user_two")

        create_resp = await self.client.post(
            "/api/orders",
            headers={"X-Telegram-Init-Data": init_data_u1},
            json={
                "customer_name": "Аружан Қасым",
                "phone": "87075551445",
                "address": "11-шағынаудан, 7-үй, 18-пәтер",
                "comment": "Қоңырау шалыңыз",
                "items": [
                    {"id": "club-chicken", "qty": 2},
                    {"id": "berry-lemonade", "qty": 1},
                ],
            },
        )
        self.assertEqual(create_resp.status, 201)
        created = await create_resp.json()
        self.assertTrue(created["ok"])
        order = created["order"]
        self.assertEqual(order["order_number"], "SH-0001")
        self.assertEqual(order["subtotal"], 1850 * 2 + 900)  # 4600
        self.assertEqual(order["delivery_fee"], 700)
        self.assertEqual(order["total_amount"], 5300)
        self.assertEqual(len(self.notified_orders), 1)

        # Пайдаланушы 1 өз тапсырысын көреді
        my_resp = await self.client.get(
            "/api/orders/my",
            headers={"X-Telegram-Init-Data": init_data_u1},
        )
        self.assertEqual(my_resp.status, 200)
        my_data = await my_resp.json()
        self.assertEqual(len(my_data["orders"]), 1)
        self.assertEqual(my_data["orders"][0]["order_number"], "SH-0001")

        # Пайдаланушы 2 басқаның тапсырысын көрмейді
        other_resp = await self.client.get(
            "/api/orders/my",
            headers={"X-Telegram-Init-Data": init_data_u2},
        )
        self.assertEqual(other_resp.status, 200)
        other_data = await other_resp.json()
        self.assertEqual(len(other_data["orders"]), 0)

        # Статусты жаңарту
        updated, old = await self.db.update_order_status(order["id"], "preparing")
        self.assertEqual(old, "new")
        self.assertIsNotNone(updated)
        self.assertEqual(updated["status"], "preparing")
        self.assertEqual(updated["status_label"], "Дайындалуда")

    async def test_dispatcher_panel_access_and_workflow(self) -> None:
        client_init = make_valid_init_data(user_id=50001, username="regular_client")
        dispatcher_init = make_valid_init_data(
            user_id=900999,
            username="Qurmangazykyzyy",
            first_name="Диспетчер",
        )

        # 1. Клиент тапсырыс береді
        resp = await self.client.post(
            "/api/orders",
            headers={"X-Telegram-Init-Data": client_init},
            json={
                "customer_name": "Марат",
                "phone": "+7 700 272 36 29",
                "address": "14-ш/а, 10-үй, 3-пәтер",
                "items": [{"id": "club-chicken", "qty": 2}],
            },
        )
        self.assertEqual(resp.status, 201)
        order_id = (await resp.json())["order"]["id"]

        # 2. Қарапайым клиент диспетчер панеліне кіре алмайды (403)
        me_client = await self.client.get(
            "/api/me",
            headers={"X-Telegram-Init-Data": client_init},
        )
        self.assertFalse((await me_client.json())["is_admin"])

        forbidden = await self.client.get(
            "/api/admin/orders",
            headers={"X-Telegram-Init-Data": client_init},
        )
        self.assertEqual(forbidden.status, 403)

        # 3. @qurmangazykyzyy әкімші ретінде танылады және admin_chats-қа тіркеледі
        me_disp = await self.client.get(
            "/api/me",
            headers={"X-Telegram-Init-Data": dispatcher_init},
        )
        self.assertEqual(me_disp.status, 200)
        self.assertTrue((await me_disp.json())["is_admin"])

        known_admins = await self.db.get_known_admin_chat_ids(
            self.config.admin_ids,
            self.config.admin_usernames,
        )
        self.assertEqual(known_admins, [111222, 900999])

        # 4. Диспетчер тапсырыстарды көреді және "delivering" статусына ауыстырады
        list_resp = await self.client.get(
            "/api/admin/orders?status=active",
            headers={"X-Telegram-Init-Data": dispatcher_init},
        )
        self.assertEqual(list_resp.status, 200)
        list_data = await list_resp.json()
        self.assertEqual(list_data["counts"]["new"], 1)
        self.assertEqual(len(list_data["orders"]), 1)

        upd_resp = await self.client.post(
            f"/api/admin/orders/{order_id}/status",
            headers={"X-Telegram-Init-Data": dispatcher_init},
            json={
                "status": "delivering",
                "dispatcher_note": "Курьер жолға шықты, 15 минутта жетеді",
            },
        )
        self.assertEqual(upd_resp.status, 200)
        upd_data = await upd_resp.json()
        self.assertEqual(upd_data["order"]["status"], "delivering")
        self.assertEqual(
            upd_data["order"]["dispatcher_note"],
            "Курьер жолға шықты, 15 минутта жетеді",
        )
        self.assertTrue(upd_data["notified"])
        self.assertEqual(len(self.status_notifications), 1)
        self.assertEqual(upd_data["counts"]["delivering"], 1)
        self.assertEqual(upd_data["counts"]["new"], 0)


if __name__ == "__main__":
    unittest.main()
