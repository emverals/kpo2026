"""Настройки сервиса. Значения берутся из переменных окружения, по умолчанию подходят для локального запуска."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    db_path: Path
    files_dir: Path
    max_upload_bytes: int

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            db_path=Path(os.getenv("STORE_DB_PATH", "data/store/store.db")),
            files_dir=Path(os.getenv("STORE_FILES_DIR", "data/store/files")),
            max_upload_bytes=int(
                os.getenv("STORE_MAX_UPLOAD_BYTES", str(DEFAULT_MAX_UPLOAD_BYTES))
            ),
        )
