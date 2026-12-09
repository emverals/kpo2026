"""Настройки Gateway. Значения берутся из переменных окружения, по умолчанию подходят для локального запуска."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_UPLOAD_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    db_path: Path
    store_url: str
    analysis_url: str
    connect_timeout: float
    store_read_timeout: float
    analysis_read_timeout: float
    health_timeout: float
    max_upload_bytes: int

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            db_path=Path(os.getenv("GATEWAY_DB_PATH", "data/gateway/gateway.db")),
            store_url=os.getenv("GATEWAY_STORE_URL", "http://localhost:8001"),
            analysis_url=os.getenv("GATEWAY_ANALYSIS_URL", "http://localhost:8002"),
            connect_timeout=float(os.getenv("GATEWAY_CONNECT_TIMEOUT", "3")),
            store_read_timeout=float(os.getenv("GATEWAY_STORE_TIMEOUT", "30")),
            analysis_read_timeout=float(os.getenv("GATEWAY_ANALYSIS_TIMEOUT", "60")),
            health_timeout=float(os.getenv("GATEWAY_HEALTH_TIMEOUT", "2")),
            max_upload_bytes=int(
                os.getenv("GATEWAY_MAX_UPLOAD_BYTES", str(DEFAULT_MAX_UPLOAD_BYTES))
            ),
        )
