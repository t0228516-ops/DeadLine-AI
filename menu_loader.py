"""menu.json файлын оқу, кэштеу (өзгерісті автоматты байқау) және іздеу модулі."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class MenuRepository:
    """menu.json файлы өзгерсе автоматты түрде қайта жүктейтін репозиторий."""

    def __init__(self, menu_path: Path) -> None:
        self._menu_path = menu_path
        self._mtime: float | None = None
        self._data: dict[str, Any] = {}
        self._items_by_id: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        if not self._menu_path.exists():
            raise FileNotFoundError(f"Мәзір файлы табылмады: {self._menu_path}")

        stat = self._menu_path.stat()
        with self._menu_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)

        if not isinstance(data, dict) or "items" not in data or "cafe" not in data:
            raise ValueError("menu.json құрылымы дұрыс емес ('cafe' және 'items' міндетті).")

        items_by_id: dict[str, dict[str, Any]] = {}
        for item in data.get("items", []):
            item_id = str(item.get("id", "")).strip()
            if not item_id:
                raise ValueError("menu.json ішінде id-сі жоқ тағам бар.")
            price = item.get("price")
            if not isinstance(price, int) or price <= 0:
                raise ValueError(f"Тағам бағасы оң бүтін сан болуы керек: {item_id}")
            items_by_id[item_id] = item

        self._data = data
        self._items_by_id = items_by_id
        self._mtime = stat.st_mtime

    def _ensure_fresh(self) -> None:
        if self._menu_path.exists():
            current_mtime = self._menu_path.stat().st_mtime
            if self._mtime != current_mtime:
                self.reload()

    def get_full_menu(self) -> dict[str, Any]:
        """Барлық дәмхана ақпаратын, санаттарды және қолжетімді тағамдарды қайтарады."""
        self._ensure_fresh()
        available_items = [
            item for item in self._data.get("items", []) if item.get("available", True)
        ]
        return {
            "cafe": self._data.get("cafe", {}),
            "categories": self._data.get("categories", []),
            "items": available_items,
        }

    def get_cafe_info(self) -> dict[str, Any]:
        self._ensure_fresh()
        return dict(self._data.get("cafe", {}))

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        self._ensure_fresh()
        item = self._items_by_id.get(item_id)
        if item and item.get("available", True):
            return item
        return None
