"""SnackHub Aktau Mini App үшін aiohttp веб-сервері мен JSON API бағыттары."""

from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable

from aiohttp import web

from config import Config
from database import Database
from menu_loader import MenuRepository
from security import (
    AuthError,
    TelegramUser,
    ValidationError,
    calculate_order_on_server,
    validate_customer_payload,
    validate_telegram_init_data,
)

logger = logging.getLogger(__name__)

OrderCreatedCallback = Callable[[dict[str, Any]], Awaitable[None]]


@web.middleware
async def security_headers_middleware(
    request: web.Request,
    handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
) -> web.StreamResponse:
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        response = exc

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.path.startswith("/api/") or request.path in ("/", "/index.html", "/app.js", "/styles.css"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


def _authenticate_request(request: web.Request, config: Config) -> TelegramUser:
    init_data = request.headers.get("X-Telegram-Init-Data", "").strip()
    return validate_telegram_init_data(
        init_data=init_data,
        bot_token=config.bot_token,
        max_age_seconds=config.init_data_max_age,
    )


def create_web_app(
    *,
    config: Config,
    db: Database,
    menu_repo: MenuRepository,
    on_order_created: OrderCreatedCallback | None = None,
) -> web.Application:
    app = web.Application(
        middlewares=[security_headers_middleware],
        client_max_size=1024 * 256,
    )

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "service": "SnackHub Aktau"})

    async def handle_index(_request: web.Request) -> web.StreamResponse:
        index_file = config.webapp_dir / "index.html"
        if not index_file.exists():
            return web.Response(status=404, text="Mini App табылмады.")
        return web.FileResponse(path=index_file)

    async def handle_get_menu(_request: web.Request) -> web.Response:
        try:
            menu_data = menu_repo.get_full_menu()
        except Exception as exc:
            logger.exception("Мәзірді оқу қатесі: %s", exc)
            return web.json_response(
                {"ok": False, "error": "Мәзірді жүктеу кезінде қате шықты."},
                status=500,
            )
        return web.json_response({"ok": True, **menu_data})

    async def handle_my_orders(request: web.Request) -> web.Response:
        try:
            tg_user = _authenticate_request(request, config)
        except AuthError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        orders = await db.get_user_orders(user_id=tg_user.id, limit=30)
        return web.json_response({"ok": True, "orders": orders})

    async def handle_create_order(request: web.Request) -> web.Response:
        try:
            tg_user = _authenticate_request(request, config)
        except AuthError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=401)

        try:
            payload = await request.json()
        except (json.JSONDecodeError, ValueError):
            return web.json_response(
                {"ok": False, "error": "Сұраныс JSON пішімі дұрыс емес."},
                status=400,
            )

        try:
            customer = validate_customer_payload(payload)
            items, subtotal, delivery_fee, total_amount = calculate_order_on_server(
                raw_items=payload.get("items"),
                menu_repo=menu_repo,
            )
        except ValidationError as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

        order = await db.create_order(
            user_id=tg_user.id,
            username=tg_user.username,
            customer_name=customer["customer_name"],
            phone=customer["phone"],
            address=customer["address"],
            comment=customer["comment"],
            items=items,
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            total_amount=total_amount,
        )

        if on_order_created is not None:
            try:
                await on_order_created(order)
            except Exception as exc:
                logger.exception(
                    "Тапсырыс #%s бойынша Telegram хабарлама жіберу қатесі: %s",
                    order["id"],
                    exc,
                )

        return web.json_response({"ok": True, "order": order}, status=201)

    app.router.add_get("/api/health", handle_health)
    app.router.add_get("/api/menu", handle_get_menu)
    app.router.add_get("/api/orders/my", handle_my_orders)
    app.router.add_post("/api/orders", handle_create_order)

    app.router.add_get("/", handle_index)
    app.router.add_get("/index.html", handle_index)

    if (config.webapp_dir / "images").exists():
        app.router.add_static("/images/", path=config.webapp_dir / "images")

    async def handle_static_asset(request: web.Request) -> web.StreamResponse:
        filename = request.match_info["filename"]
        if filename not in ("styles.css", "app.js"):
            raise web.HTTPNotFound()
        file_path = config.webapp_dir / filename
        if not file_path.exists():
            raise web.HTTPNotFound()
        return web.FileResponse(path=file_path)

    app.router.add_get("/{filename:styles\\.css|app\\.js}", handle_static_asset)
    return app
