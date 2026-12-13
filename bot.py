"""SnackHub Aktau Telegram боты (aiogram 3): клиент және әкімші/диспетчер логикасы."""

from __future__ import annotations

import html
import logging
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    MenuButtonWebApp,
    User,
    WebAppInfo,
)

from config import Config
from database import ADMIN_ACTION_STATUSES, ORDER_STATUSES, Database, status_display

logger = logging.getLogger(__name__)

START_TEXT = (
    "Сәлеметсіз бе! SnackHub Aktau-ға қош келдіңіз! 🥪\n"
    "Бізде сізді дәмді сэндвичтер, сүйікті тағамдар және керемет көңіл күй күтеді! ❤️\n"
    "Мәзірмен танысып, өзіңізге ұнаған тағамды таңдап, тапсырысыңызды оңай рәсімдеңіз!\n"
    "Қажетті бөлімді таңдаңыз:"
)


def format_tenge(amount: int) -> str:
    return f"{int(amount):,}".replace(",", " ") + " ₸"


def build_start_keyboard(webapp_url: str, is_admin: bool = False) -> InlineKeyboardMarkup:
    base = webapp_url.rstrip("/")
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="🥪 Мәзір",
                web_app=WebAppInfo(url=f"{base}/?section=menu"),
            ),
            InlineKeyboardButton(
                text="🛒 Тапсырыс беру",
                web_app=WebAppInfo(url=f"{base}/?section=cart"),
            ),
        ],
        [
            InlineKeyboardButton(
                text="💰 Бағалар",
                web_app=WebAppInfo(url=f"{base}/?section=prices"),
            ),
            InlineKeyboardButton(
                text="📍 Мекенжай",
                web_app=WebAppInfo(url=f"{base}/?section=address"),
            ),
        ],
        [
            InlineKeyboardButton(
                text="📞 Байланыс",
                web_app=WebAppInfo(url=f"{base}/?section=contact"),
            ),
        ],
    ]
    if is_admin:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🎛️ Диспетчер панелі",
                    web_app=WebAppInfo(url=f"{base}/?section=admin"),
                ),
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_admin_order_keyboard(
    order_id: int,
    current_status: str,
    webapp_url: str = "",
    include_back_to_list: bool = False,
) -> InlineKeyboardMarkup:
    buttons: list[InlineKeyboardButton] = []
    for status_code, label in ADMIN_ACTION_STATUSES:
        text = f"• {label} •" if status_code == current_status else label
        buttons.append(
            InlineKeyboardButton(
                text=text,
                callback_data=f"status:{order_id}:{status_code}",
            )
        )

    rows: list[list[InlineKeyboardButton]] = [
        [buttons[0], buttons[1]],
        [buttons[2], buttons[3]],
        [buttons[4]],
    ]
    if webapp_url:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🎛️ Диспетчер панелін ашу",
                    web_app=WebAppInfo(url=f"{webapp_url.rstrip('/')}/?section=admin"),
                )
            ]
        )
    if include_back_to_list:
        rows.append(
            [
                InlineKeyboardButton(
                    text="⬅️ Тапсырыстар тізіміне оралу",
                    callback_data="orders_list:all",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_orders_list_keyboard(
    orders: list[dict[str, Any]],
    mode: str,
    webapp_url: str = "",
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for order in orders:
        btn_text = (
            f"#{order['order_number']} • {order['status_emoji']} {order['status_label']} "
            f"• {format_tenge(order['total_amount'])}"
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=btn_text,
                    callback_data=f"order_view:{order['id']}",
                )
            ]
        )

    all_label = "• 📋 Барлығы •" if mode == "all" else "📋 Барлығы"
    active_label = "• 🔥 Белсенділер •" if mode == "active" else "🔥 Белсенділер"
    rows.append(
        [
            InlineKeyboardButton(text=all_label, callback_data="orders_list:all"),
            InlineKeyboardButton(text=active_label, callback_data="orders_list:active"),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔄 Жаңарту",
                callback_data=f"orders_list:{mode}",
            )
        ]
    )
    if webapp_url:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🎛️ Диспетчер панелін ашу",
                    web_app=WebAppInfo(url=f"{webapp_url.rstrip('/')}/?section=admin"),
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def format_admin_order_text(order: dict[str, Any], is_new: bool = False) -> str:
    header = (
        f"🆕 <b>ЖАҢА ТАПСЫРЫС #{html.escape(order['order_number'])}</b>"
        if is_new
        else f"📦 <b>ТАПСЫРЫС #{html.escape(order['order_number'])}</b>"
    )

    name_safe = html.escape(order["customer_name"])
    phone_safe = html.escape(order["phone"])
    address_safe = html.escape(order["address"])
    comment_safe = html.escape(order.get("comment", ""))
    note_safe = html.escape(order.get("dispatcher_note", ""))
    username = order.get("username", "")

    if username:
        user_ref = f"@{html.escape(username)} (ID: <code>{order['user_id']}</code>)"
    else:
        user_ref = f'<a href="tg://user?id={order["user_id"]}">Профиль</a> (ID: <code>{order["user_id"]}</code>)'

    item_lines: list[str] = []
    for idx, item in enumerate(order["items"], start=1):
        item_name = html.escape(item["name"])
        item_lines.append(
            f"{idx}. {item_name} × {item['quantity']} — <b>{format_tenge(item['line_total'])}</b>"
        )

    delivery_line = (
        "Тегін 🎉" if order["delivery_fee"] == 0 else format_tenge(order["delivery_fee"])
    )

    lines = [
        header,
        f"🕒 Уақыты: <code>{html.escape(order['created_at'])}</code>",
        f"📌 Статус: <b>{html.escape(status_display(order['status']))}</b>",
        "",
        f"👤 Клиент: <b>{name_safe}</b>",
        f"🔗 Telegram: {user_ref}",
        f"📞 Телефон: <code>{phone_safe}</code>",
        f"📍 Мекенжай: {address_safe}",
    ]

    if comment_safe:
        lines.append(f"💬 Клиент түсініктемесі: {comment_safe}")
    if note_safe:
        lines.append(f"📝 Диспетчер ескертпесі: {note_safe}")

    lines.extend(
        [
            "",
            "🥪 <b>Тапсырыс құрамы:</b>",
            *item_lines,
            "",
            f"🧾 Тағамдар сомасы: {format_tenge(order['subtotal'])}",
            f"🛵 Жеткізу: {delivery_line}",
            f"💰 <b>Жалпы сома: {format_tenge(order['total_amount'])}</b>",
        ]
    )
    return "\n".join(lines)


def format_orders_list_text(orders: list[dict[str, Any]], mode: str) -> str:
    title = (
        "🔥 <b>Белсенді тапсырыстар</b>"
        if mode == "active"
        else "📋 <b>Соңғы тапсырыстар</b>"
    )
    if not orders:
        empty_note = (
            "Қазір белсенді тапсырыстар жоқ."
            if mode == "active"
            else "Әзірге тапсырыстар түскен жоқ."
        )
        return f"{title}\n\n{empty_note}"

    lines = [
        f"{title} ({len(orders)} дана):",
        "Басқару үшін төмендегі тапсырысты таңдаңыз:",
        "",
    ]
    for order in orders:
        customer = html.escape(order["customer_name"])
        lines.append(
            f"• <b>#{html.escape(order['order_number'])}</b> — "
            f"{order['status_emoji']} {html.escape(order['status_label'])} | "
            f"{customer} | <b>{format_tenge(order['total_amount'])}</b>"
        )
    return "\n".join(lines)


def format_panel_summary_text(summary: dict[str, Any]) -> str:
    c = summary["counts"]
    t = summary["today"]
    return (
        f"🎛️ <b>SnackHub Aktau — Диспетчер панелі</b>\n\n"
        f"📊 <b>Қазіргі кезек:</b>\n"
        f"• 🆕 Жаңа: <b>{c['new']}</b>\n"
        f"• ✅ Қабылданды: <b>{c['accepted']}</b>\n"
        f"• 👨‍🍳 Дайындалуда: <b>{c['preparing']}</b>\n"
        f"• 🛵 Жеткізілуде: <b>{c['delivering']}</b>\n\n"
        f"📅 <b>Бүгін ({html.escape(t['date'])}):</b>\n"
        f"• Барлық тапсырыс: <b>{t['total_orders']}</b>\n"
        f"• Аяқталды: <b>{t['completed_orders']}</b>\n"
        f"• Түсім: <b>{format_tenge(t['revenue'])}</b>\n\n"
        f"Барлық тапсырыстарды ыңғайлы экраннан басқару үшін төмендегі батырманы басыңыз:"
    )


def format_client_new_order_text(order: dict[str, Any]) -> str:
    items_preview = "\n".join(
        f"• {html.escape(item['name'])} × {item['quantity']} — {format_tenge(item['line_total'])}"
        for item in order["items"]
    )
    return (
        f"✅ <b>Тапсырысыңыз қабылдауға жіберілді!</b>\n\n"
        f"🧾 Нөмірі: <b>#{html.escape(order['order_number'])}</b>\n"
        f"📌 Статус: <b>{html.escape(status_display(order['status']))}</b>\n\n"
        f"<b>Тапсырыс құрамы:</b>\n{items_preview}\n\n"
        f"💰 Барлығы: <b>{format_tenge(order['total_amount'])}</b>\n"
        f"📍 Мекенжай: {html.escape(order['address'])}\n\n"
        f"Статус өзгерген сайын сізге осы чатқа хабарлама жібереміз! 🥪"
    )


def format_client_status_update_text(order: dict[str, Any]) -> str:
    meta = ORDER_STATUSES.get(order["status"], {})
    note = meta.get("client_message", "Тапсырысыңыздың статусы жаңартылды.")
    dispatcher_note = (order.get("dispatcher_note") or "").strip()
    extra_line = (
        f"\n💬 <b>Диспетчер хабарламасы:</b> {html.escape(dispatcher_note)}\n"
        if dispatcher_note
        else ""
    )
    return (
        f"🔔 <b>Тапсырыс статусы жаңартылды!</b>\n\n"
        f"🧾 Тапсырыс: <b>#{html.escape(order['order_number'])}</b>\n"
        f"📌 Жаңа статус: <b>{html.escape(status_display(order['status']))}</b>\n"
        f"💰 Сомасы: <b>{format_tenge(order['total_amount'])}</b>\n"
        f"{extra_line}\n"
        f"{html.escape(note)}"
    )


class OrderNotifier:
    """Жаңа тапсырыстар мен статус өзгерістерін Telegram арқылы жібереді."""

    def __init__(self, bot: Bot, config: Config, db: Database) -> None:
        self.bot = bot
        self.config = config
        self.db = db

    async def notify_new_order(self, order: dict[str, Any]) -> None:
        admin_text = format_admin_order_text(order, is_new=True)
        admin_kb = build_admin_order_keyboard(
            order["id"],
            order["status"],
            webapp_url=self.config.webapp_url,
        )

        target_admin_ids = await self.db.get_known_admin_chat_ids(
            self.config.admin_ids,
            self.config.admin_usernames,
        )
        for admin_id in target_admin_ids:
            try:
                await self.bot.send_message(
                    chat_id=admin_id,
                    text=admin_text,
                    reply_markup=admin_kb,
                )
            except (TelegramBadRequest, TelegramForbiddenError) as exc:
                logger.warning("Әкімшіге (%s) хабарлама жіберілмеді: %s", admin_id, exc)
            except Exception as exc:
                logger.exception("Әкімшіге (%s) жіберу қатесі: %s", admin_id, exc)

        client_text = format_client_new_order_text(order)
        try:
            await self.bot.send_message(
                chat_id=order["user_id"],
                text=client_text,
            )
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            logger.warning(
                "Клиентке (%s) жаңа тапсырыс растауы жіберілмеді: %s",
                order["user_id"],
                exc,
            )

    async def notify_client_status_changed(self, order: dict[str, Any]) -> bool:
        text = format_client_status_update_text(order)
        try:
            await self.bot.send_message(chat_id=order["user_id"], text=text)
            return True
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            logger.warning(
                "Клиентке (%s) статус хабарламасы жіберілмеді: %s",
                order["user_id"],
                exc,
            )
            return False


async def _set_admin_chat_commands(bot: Bot, chat_id: int) -> None:
    try:
        await bot.set_my_commands(
            commands=[
                BotCommand(command="start", description="Басты мәзір мен Mini App"),
                BotCommand(command="panel", description="🎛️ Диспетчер панелі"),
                BotCommand(command="orders", description="📋 Соңғы тапсырыстар (Әкімші)"),
            ],
            scope=BotCommandScopeChat(chat_id=chat_id),
        )
    except Exception as exc:
        logger.debug("Әкімші (%s) командаларын орнату: %s", chat_id, exc)


async def setup_bot_commands(bot: Bot, config: Config, db: Database) -> None:
    """Бот командаларын және WebApp мәзір батырмасын баптайды."""
    await bot.set_my_commands(
        commands=[
            BotCommand(command="start", description="Басты мәзір мен Mini App"),
        ],
        scope=BotCommandScopeDefault(),
    )

    known_admins = await db.get_known_admin_chat_ids(
        config.admin_ids,
        config.admin_usernames,
    )
    for admin_id in known_admins:
        await _set_admin_chat_commands(bot, admin_id)

    try:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(
                text="🥪 Мәзір",
                web_app=WebAppInfo(url=f"{config.webapp_url.rstrip('/')}/?section=menu"),
            )
        )
    except Exception as exc:
        logger.warning("Chat Menu Button орнату қатесі: %s", exc)


def create_bot_router(
    *,
    config: Config,
    db: Database,
    notifier: OrderNotifier,
) -> Router:
    router = Router(name="snackhub_router")

    def is_admin_user(user: User | None) -> bool:
        if not user:
            return False
        return config.is_admin(user.id, user.username)

    async def remember_admin(user: User, bot: Bot) -> None:
        full_name = " ".join(filter(None, [user.first_name, user.last_name])).strip()
        await db.register_admin_chat(user.id, user.username or "", full_name)
        await _set_admin_chat_commands(bot, user.id)

    @router.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        admin_flag = is_admin_user(message.from_user)
        if admin_flag and message.from_user and message.bot:
            await remember_admin(message.from_user, message.bot)

        await message.answer(
            text=START_TEXT,
            reply_markup=build_start_keyboard(config.webapp_url, is_admin=admin_flag),
        )

    @router.message(Command("panel"))
    async def cmd_panel(message: Message) -> None:
        if not is_admin_user(message.from_user):
            await message.answer(
                "⛔ Кешіріңіз, диспетчер панелі тек SnackHub Aktau әкімшілеріне ғана ашық."
            )
            return

        if message.from_user and message.bot:
            await remember_admin(message.from_user, message.bot)

        summary = await db.get_dispatcher_summary()
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="🎛️ Диспетчер панелін ашу",
                        web_app=WebAppInfo(url=f"{config.webapp_url.rstrip('/')}/?section=admin"),
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="🔥 Белсенді тапсырыстар (чатта)",
                        callback_data="orders_list:active",
                    )
                ],
            ]
        )
        await message.answer(text=format_panel_summary_text(summary), reply_markup=kb)

    @router.message(Command("orders"))
    async def cmd_orders(message: Message) -> None:
        if not is_admin_user(message.from_user):
            await message.answer(
                "⛔ Кешіріңіз, /orders командасы тек SnackHub Aktau әкімшісіне ғана қолжетімді."
            )
            return

        if message.from_user and message.bot:
            await remember_admin(message.from_user, message.bot)

        orders = await db.get_recent_orders(limit=10, active_only=False)
        await message.answer(
            text=format_orders_list_text(orders, mode="all"),
            reply_markup=build_orders_list_keyboard(
                orders,
                mode="all",
                webapp_url=config.webapp_url,
            ),
        )

    @router.callback_query(F.data.startswith("orders_list:"))
    async def cb_orders_list(callback: CallbackQuery) -> None:
        if not is_admin_user(callback.from_user):
            await callback.answer("⛔ Бұл бөлім тек әкімшіге ашық.", show_alert=True)
            return

        if callback.bot:
            await remember_admin(callback.from_user, callback.bot)

        mode = callback.data.split(":", 1)[1] if callback.data else "all"
        active_only = mode == "active"
        orders = await db.get_recent_orders(limit=10, active_only=active_only)
        text = format_orders_list_text(orders, mode="active" if active_only else "all")
        kb = build_orders_list_keyboard(
            orders,
            mode="active" if active_only else "all",
            webapp_url=config.webapp_url,
        )

        if callback.message:
            try:
                await callback.message.edit_text(text=text, reply_markup=kb)
            except TelegramBadRequest:
                pass
        await callback.answer("Тізім жаңартылды")

    @router.callback_query(F.data.startswith("order_view:"))
    async def cb_order_view(callback: CallbackQuery) -> None:
        if not is_admin_user(callback.from_user):
            await callback.answer("⛔ Бұл бөлім тек әкімшіге ашық.", show_alert=True)
            return

        raw_id = callback.data.split(":", 1)[1] if callback.data else ""
        if not raw_id.isdigit():
            await callback.answer("Тапсырыс нөмірі дұрыс емес.", show_alert=True)
            return

        order = await db.get_order(int(raw_id))
        if not order:
            await callback.answer("Тапсырыс табылмады.", show_alert=True)
            return

        if callback.message:
            try:
                await callback.message.edit_text(
                    text=format_admin_order_text(order, is_new=False),
                    reply_markup=build_admin_order_keyboard(
                        order["id"],
                        order["status"],
                        webapp_url=config.webapp_url,
                        include_back_to_list=True,
                    ),
                )
            except TelegramBadRequest:
                pass
        await callback.answer()

    @router.callback_query(F.data.startswith("status:"))
    async def cb_change_status(callback: CallbackQuery) -> None:
        if not is_admin_user(callback.from_user):
            await callback.answer(
                "⛔ Статусты тек әкімші ғана өзгерте алады.",
                show_alert=True,
            )
            return

        if callback.bot:
            await remember_admin(callback.from_user, callback.bot)

        parts = (callback.data or "").split(":")
        if len(parts) != 3 or not parts[1].isdigit():
            await callback.answer("Жарамсыз сұраныс.", show_alert=True)
            return

        order_id = int(parts[1])
        new_status = parts[2]
        if new_status not in ORDER_STATUSES:
            await callback.answer("Белгісіз статус.", show_alert=True)
            return

        order, old_status = await db.update_order_status(order_id, new_status)
        if not order:
            await callback.answer("Тапсырыс дерекқорда табылмады.", show_alert=True)
            return

        if old_status == new_status:
            await callback.answer(
                f"Тапсырыс қазірдің өзінде «{order['status_label']}» статусында."
            )
            return

        has_back_button = False
        if callback.message and callback.message.reply_markup:
            for row in callback.message.reply_markup.inline_keyboard:
                if any(btn.callback_data == "orders_list:all" for btn in row):
                    has_back_button = True
                    break

        if callback.message:
            try:
                await callback.message.edit_text(
                    text=format_admin_order_text(order, is_new=False),
                    reply_markup=build_admin_order_keyboard(
                        order["id"],
                        order["status"],
                        webapp_url=config.webapp_url,
                        include_back_to_list=has_back_button,
                    ),
                )
            except TelegramBadRequest as exc:
                logger.debug("Хабарламаны өңдеу өткізілді: %s", exc)

        sent = await notifier.notify_client_status_changed(order)
        if sent:
            await callback.answer(
                f"Статус өзгертілді: {status_display(new_status)}. Клиентке хабарланды!"
            )
        else:
            await callback.answer(
                f"Статус өзгертілді: {status_display(new_status)} (клиент чатты бұғаттаған болуы мүмкін).",
                show_alert=True,
            )

    return router
