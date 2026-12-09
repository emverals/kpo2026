"""Настройки сервиса. Значения берутся из переменных окружения, по умолчанию подходят для локального запуска."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    db_path: Path
    store_url: str
    connect_timeout: float
    read_timeout: float
    max_download_bytes: int

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            db_path=Path(os.getenv("ANALYSIS_DB_PATH", "data/analysis/reports.db")),
            store_url=os.getenv("ANALYSIS_STORE_URL", "http://localhost:8001"),
            connect_timeout=float(os.getenv("ANALYSIS_CONNECT_TIMEOUT", "3")),
            read_timeout=float(os.getenv("ANALYSIS_READ_TIMEOUT", "20")),
            max_download_bytes=int(
                os.getenv(
                    "ANALYSIS_MAX_DOWNLOAD_BYTES", str(DEFAULT_MAX_DOWNLOAD_BYTES)
                )
            ),
        )
