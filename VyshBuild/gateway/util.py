"""Вспомогательные функции: генерация идентификаторов, метка времени, безопасное имя файла."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

MAX_FILENAME_LENGTH = 120


def new_id() -> str:
    return uuid.uuid4().hex


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def sanitize_filename(name: str | None) -> str:
    """Оставляет только имя файла: без каталогов и управляющих символов."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(char for char in base if char.isprintable()).strip()
    return base[:MAX_FILENAME_LENGTH] or "upload.bin"
