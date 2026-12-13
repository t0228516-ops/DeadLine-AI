"""Telegram Mini App қауіпсіздігі: initData HMAC-SHA256 тексеру және деректерді валидациялау."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl

from menu_loader import MenuRepository


class AuthError(Exception):
    """Telegram initData тексеруінен өтпегенде туындайтын қате."""


class ValidationError(Exception):
    """Клиент жіберген деректер дұрыс болмағанда туындайтын қате."""


@dataclass(frozen=True)
class TelegramUser:
    id: int
    first_name: str
    last_name: str
    username: str

    @property
    def display_name(self) -> str:
        full = f"{self.first_name} {self.last_name}".strip()
        return full or (f"@{self.username}" if self.username else str(self.id))


def validate_telegram_init_data(
    init_data: str,
    bot_token: str,
    max_age_seconds: int = 86400,
    now_ts: int | None = None,
) -> TelegramUser:
    """
    Telegram WebApp initData жолын ресми HMAC-SHA256 алгоритмімен тексереді.
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
    """
    if not bot_token or not isinstance(bot_token, str):
        raise AuthError("Серверде BOT_TOKEN бапталмаған.")
    if not init_data or not isinstance(init_data, str):
        raise AuthError("Telegram аутентификация деректері жіберілмеді. Mini App-ты Telegram ішінен ашыңыз.")

    parsed_pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=False)
    if not parsed_pairs:
        raise AuthError("Telegram initData пішімі жарамсыз.")

    data_dict: dict[str, str] = {}
    for key, value in parsed_pairs:
        data_dict[key] = value

    received_hash = data_dict.pop("hash", None)
    if not received_hash or len(received_hash) != 64:
        raise AuthError("Telegram деректерінің қолтаңбасы табылмады немесе бұзылған.")

    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(data_dict.items(), key=lambda item: item[0])
    )

    secret_key = hmac.new(
        key=b"WebAppData",
        msg=bot_token.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).digest()

    calculated_hash = hmac.new(
        key=secret_key,
        msg=data_check_string.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(calculated_hash, received_hash):
        raise AuthError("Telegram қолтаңбасы сәйкес келмеді. Қосымшаны қайта ашыңыз.")

    auth_date_raw = data_dict.get("auth_date", "")
    try:
        auth_date = int(auth_date_raw)
    except ValueError as exc:
        raise AuthError("Telegram сессия уақыты жарамсыз.") from exc

    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if auth_date > current_ts + 300:
        raise AuthError("Telegram сессия уақыты дұрыс емес.")
    if current_ts - auth_date > max_age_seconds:
        raise AuthError("Telegram сессиясы ескірді. Mini App-ты жауып, қайта ашыңыз.")

    user_raw = data_dict.get("user")
    if not user_raw:
        raise AuthError("Пайдаланушы деректері табылмады.")

    try:
        user_obj = json.loads(user_raw)
    except json.JSONDecodeError as exc:
        raise AuthError("Пайдаланушы JSON деректері жарамсыз.") from exc

    if not isinstance(user_obj, dict):
        raise AuthError("Пайдаланушы деректерінің құрылымы дұрыс емес.")

    user_id = user_obj.get("id")
    if not isinstance(user_id, int) or user_id <= 0:
        raise AuthError("Пайдаланушының Telegram ID-і жарамсыз.")

    return TelegramUser(
        id=user_id,
        first_name=str(user_obj.get("first_name", "") or "").strip()[:100],
        last_name=str(user_obj.get("last_name", "") or "").strip()[:100],
        username=str(user_obj.get("username", "") or "").strip().lstrip("@")[:64],
    )


_NAME_LETTER_RE = re.compile(r"[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]")


def normalize_kz_phone(raw_phone: str) -> str:
    """Қазақстан телефон нөмірін тексереді және +7 (7XX) XXX-XX-XX пішіміне келтіреді."""
    digits = re.sub(r"\D", "", raw_phone or "")
    if len(digits) == 10 and digits.startswith("7"):
        digits = "7" + digits
    elif len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]

    if len(digits) != 11 or not digits.startswith("77"):
        raise ValidationError(
            "Телефон нөмірін дұрыс енгізіңіз (мысалы: +7 707 123 45 67)."
        )

    return f"+7 ({digits[1:4]}) {digits[4:7]}-{digits[7:9]}-{digits[9:11]}"


def validate_customer_payload(payload: dict[str, Any]) -> dict[str, str]:
    """Клиенттің аты-жөні, телефоны, мекенжайы және түсініктемесін тексереді."""
    if not isinstance(payload, dict):
        raise ValidationError("Тапсырыс деректері дұрыс пішімде емес.")

    customer_name = str(payload.get("customer_name", "") or "").strip()
    customer_name = re.sub(r"\s+", " ", customer_name)
    if len(customer_name) < 2 or len(customer_name) > 80:
        raise ValidationError("Аты-жөніңіз 2 мен 80 таңба аралығында болуы керек.")
    if len(_NAME_LETTER_RE.findall(customer_name)) < 2:
        raise ValidationError("Аты-жөніңізді әріптермен дұрыс жазыңыз.")

    phone = normalize_kz_phone(str(payload.get("phone", "") or ""))

    address = str(payload.get("address", "") or "").strip()
    address = re.sub(r"\s+", " ", address)
    if len(address) < 5 or len(address) > 250:
        raise ValidationError(
            "Жеткізу мекенжайын толық көрсетіңіз (кемінде 5 таңба, мысалы: 14-ш/а, 12-үй, 5-пәтер)."
        )

    comment = str(payload.get("comment", "") or "").strip()
    comment = re.sub(r"\s+", " ", comment)
    if len(comment) > 300:
        raise ValidationError("Түсініктеме 300 таңбадан аспауы керек.")

    return {
        "customer_name": customer_name,
        "phone": phone,
        "address": address,
        "comment": comment,
    }


def calculate_order_on_server(
    raw_items: Any,
    menu_repo: MenuRepository,
) -> tuple[list[dict[str, Any]], int, int, int]:
    """
    Тапсырыс құнын ТӨТЕ СЕРВЕРДЕ menu.json деректеріне сүйеніп есептейді.
    Клиенттен келген ешқандай баға немесе сома ескерілмейді.
    """
    if not isinstance(raw_items, list) or not raw_items:
        raise ValidationError("Себет бос. Тапсырыс беру үшін кемінде бір тағам таңдаңыз.")

    if len(raw_items) > 50:
        raise ValidationError("Бір тапсырыста тағам түрі тым көп.")

    aggregated_qty: dict[str, int] = {}
    for entry in raw_items:
        if not isinstance(entry, dict):
            raise ValidationError("Тағам деректерінің пішімі дұрыс емес.")

        item_id = str(entry.get("id", "") or "").strip()
        qty = entry.get("qty")

        if not item_id:
            raise ValidationError("Тағам идентификаторы көрсетілмеген.")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1 or qty > 30:
            raise ValidationError("Әр тағамның саны 1 мен 30 аралығында болуы керек.")

        aggregated_qty[item_id] = aggregated_qty.get(item_id, 0) + qty
        if aggregated_qty[item_id] > 30:
            raise ValidationError("Бір тағамнан 30 данадан артық тапсырыс беруге болмайды.")

    total_count = sum(aggregated_qty.values())
    if total_count > 100:
        raise ValidationError("Бір тапсырыстағы жалпы тағам саны 100-ден аспауы керек.")

    verified_items: list[dict[str, Any]] = []
    subtotal = 0

    for item_id, qty in aggregated_qty.items():
        menu_item = menu_repo.get_item(item_id)
        if not menu_item:
            raise ValidationError(
                f"Таңдалған тағам мәзірде табылмады немесе қазір қолжетімсіз ({item_id})."
            )

        unit_price = int(menu_item["price"])
        line_total = unit_price * qty
        subtotal += line_total

        verified_items.append(
            {
                "item_id": item_id,
                "name": str(menu_item["name"]),
                "unit_price": unit_price,
                "quantity": qty,
                "line_total": line_total,
            }
        )

    cafe = menu_repo.get_cafe_info()
    min_order_amount = int(cafe.get("min_order_amount", 0))
    if min_order_amount > 0 and subtotal < min_order_amount:
        raise ValidationError(
            f"Ең төменгі тапсырыс сомасы — {min_order_amount:,} ₸. Тағы тағам қосыңыз.".replace(",", " ")
        )

    base_delivery_fee = max(0, int(cafe.get("delivery_fee", 0)))
    free_delivery_from = max(0, int(cafe.get("free_delivery_from", 0)))
    if free_delivery_from > 0 and subtotal >= free_delivery_from:
        delivery_fee = 0
    else:
        delivery_fee = base_delivery_fee

    total_amount = subtotal + delivery_fee
    return verified_items, subtotal, delivery_fee, total_amount
