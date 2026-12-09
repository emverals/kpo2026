"""Работа с файлами на диске: безопасное имя файла и запись потока с лимитом размера."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import BinaryIO

CHUNK_SIZE = 1024 * 1024
MAX_FILENAME_LENGTH = 120


class FileTooLargeError(Exception):
    def __init__(self, limit: int) -> None:
        super().__init__(f"Размер файла превышает лимит {limit} байт")
        self.limit = limit


def sanitize_filename(name: str | None) -> str:
    """Оставляет только имя файла: без каталогов и управляющих символов."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(char for char in base if char.isprintable()).strip()
    return base[:MAX_FILENAME_LENGTH] or "upload.bin"


def save_stream(stream: BinaryIO, target: Path, limit: int) -> tuple[int, str]:
    """Пишет поток в файл target и возвращает (размер, sha256). При превышении лимита файл удаляется."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    digest = hashlib.sha256()
    size = 0
    try:
        with open(partial, "wb") as out:
            while chunk := stream.read(CHUNK_SIZE):
                size += len(chunk)
                if size > limit:
                    raise FileTooLargeError(limit)
                digest.update(chunk)
                out.write(chunk)
        partial.replace(target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return size, digest.hexdigest()
