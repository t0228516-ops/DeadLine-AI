"""SnackHub Aktau баптауларын .env файлынан немесе Railway айнымалыларынан жүктеу."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv_file(env_path: Path) -> None:
    """python-dotenv бар болса соны, болмаса кіріктірілген .env оқығышты қолданады."""
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(dotenv_path=env_path, override=False)
        return
    except ImportError:
        pass

    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _parse_admin_ids(raw: str) -> tuple[int, ...]:
    ids: list[int] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        if not cleaned.lstrip("-").isdigit():
            raise ValueError(
                f"ADMIN_ID дұрыс сан болуы керек, табылғаны: {cleaned!r}"
            )
        ids.append(int(cleaned))
    if not ids:
        raise ValueError(
            "ADMIN_ID (немесе ADMIN_CHAT_ID) бос болмауы керек."
        )
    return tuple(dict.fromkeys(ids))


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: tuple[int, ...]
    webapp_url: str
    host: str
    port: int
    db_path: Path
    menu_path: Path
    webapp_dir: Path
    init_data_max_age: int

    @property
    def primary_admin_id(self) -> int:
        return self.admin_ids[0]


def load_config(env_path: Path | None = None) -> Config:
    """Конфигурацияны жүктейді және міндетті өрістерді тексереді."""
    target_env = env_path or (BASE_DIR / ".env")
    _load_dotenv_file(target_env)

    bot_token = (
        os.getenv("BOT_TOKEN", "").strip()
        or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    )
    if not bot_token:
        raise ValueError(
            "BOT_TOKEN (немесе TELEGRAM_BOT_TOKEN) көрсетілмеген."
        )

    admin_raw = (
        os.getenv("ADMIN_ID", "").strip()
        or os.getenv("ADMIN_CHAT_ID", "").strip()
    )
    admin_ids = _parse_admin_ids(admin_raw)

    railway_domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip().rstrip("/")
    webapp_url = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
    if not webapp_url and railway_domain:
        webapp_url = f"https://{railway_domain}"
    if not webapp_url:
        raise ValueError("WEBAPP_URL көрсетілмеген (.env немесе Railway Variables тексеріңіз).")
    if not webapp_url.startswith("https://"):
        raise ValueError(
            "WEBAPP_URL міндетті түрде https:// түрінде болуы керек."
        )

    host = os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0"

    port_raw = os.getenv("PORT", "8080").strip()
    try:
        port = int(port_raw)
        if not (1 <= port <= 65535):
            raise ValueError
    except ValueError as exc:
        raise ValueError(f"PORT 1..65535 аралығында болуы керек: {port_raw!r}") from exc

    db_path_raw = os.getenv("DB_PATH", "").strip()
    if db_path_raw:
        db_path = Path(db_path_raw)
        if not db_path.is_absolute():
            db_path = BASE_DIR / db_path
    elif Path("/data").is_dir() and os.access("/data", os.W_OK):
        db_path = Path("/data/snackhub.db")
    else:
        db_path = BASE_DIR / "snackhub.db"

    max_age_raw = os.getenv("INIT_DATA_MAX_AGE", "86400").strip()
    try:
        init_data_max_age = int(max_age_raw)
        if init_data_max_age <= 0:
            raise ValueError
    except ValueError as exc:
        raise ValueError(
            f"INIT_DATA_MAX_AGE оң сан болуы керек: {max_age_raw!r}"
        ) from exc

    return Config(
        bot_token=bot_token,
        admin_ids=admin_ids,
        webapp_url=webapp_url,
        host=host,
        port=port,
        db_path=db_path,
        menu_path=BASE_DIR / "menu.json",
        webapp_dir=BASE_DIR / "webapp",
        init_data_max_age=init_data_max_age,
    )
