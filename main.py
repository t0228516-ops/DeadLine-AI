"""SnackHub Aktau: aiohttp Mini App сервері мен aiogram 3 Telegram ботын бірге іске қосу."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramConflictError
from aiohttp import web

from bot import OrderNotifier, create_bot_router, setup_bot_commands
from config import load_config
from database import Database
from menu_loader import MenuRepository
from webapp_api import create_web_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("snackhub_aktau")


async def run() -> None:
    try:
        config = load_config()
    except ValueError as exc:
        logger.error("Конфигурация қатесі: %s", exc)
        sys.exit(1)

    db = Database(config.db_path)
    await db.init()

    menu_repo = MenuRepository(config.menu_path)

    bot: Bot | None = None
    notifier: OrderNotifier | None = None
    dp: Dispatcher | None = None

    if config.bot_token:
        bot = Bot(
            token=config.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        notifier = OrderNotifier(bot=bot, config=config, db=db)
        dp = Dispatcher()
        dp.include_router(create_bot_router(config=config, db=db, notifier=notifier))

    web_app = create_web_app(
        config=config,
        db=db,
        menu_repo=menu_repo,
        on_order_created=notifier.notify_new_order if notifier else None,
        on_order_status_changed=notifier.notify_client_status_changed if notifier else None,
    )

    runner = web.AppRunner(web_app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host=config.host, port=config.port)
    await site.start()

    logger.info(
        "SnackHub Aktau Mini App сервері іске қосылды: http://%s:%s",
        config.host,
        config.port,
    )
    logger.info("Mini App HTTPS мекенжайы (WEBAPP_URL): %s", config.webapp_url)
    logger.info("SQLite дерекқоры: %s", config.db_path)
    logger.info(
        "Әкімшілер: ID=[%s], username=[%s]",
        ", ".join(map(str, config.admin_ids)),
        ", ".join(f"@{u}" for u in config.admin_usernames),
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _request_shutdown(sig_name: str) -> None:
        if not stop_event.is_set():
            logger.info("Сигнал алынды (%s), тоқтатылуда...", sig_name)
            stop_event.set()
            if dp is not None:
                loop.create_task(dp.stop_polling())

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown, sig.name)
        except (NotImplementedError, RuntimeError):
            pass

    try:
        if bot is None or dp is None:
            logger.warning(
                "BOT_TOKEN орнатылмаған — Telegram бот өшірулі. "
                "Mini App сервері жұмыс істеп тұр; жаңа BOT_TOKEN қосқан соң бот қосылады."
            )
            await stop_event.wait()
        else:
            await setup_bot_commands(bot, config, db)
            await bot.delete_webhook(drop_pending_updates=True)
            logger.info("Telegram бот long-polling режимінде іске қосылды...")

            while not stop_event.is_set():
                try:
                    await dp.start_polling(
                        bot,
                        allowed_updates=dp.resolve_used_update_types(),
                        handle_signals=False,
                    )
                    break
                except TelegramConflictError:
                    logger.warning(
                        "TelegramConflictError: алдыңғы инстанс тоқтауын күтуде (3 сек)..."
                    )
                    await asyncio.sleep(3)
    finally:
        logger.info("Сервер мен бот тоқтатылуда...")
        await runner.cleanup()
        if bot is not None:
            await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("SnackHub Aktau тоқтатылды.")
