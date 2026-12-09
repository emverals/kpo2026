"""Репозиторий метаданных артефактов: SQL только здесь."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from file_store.db import transaction
from file_store.util import utc_now_iso


@dataclass(frozen=True)
class ArtifactRecord:
    id: str
    filename: str
    content_type: str
    size: int
    sha256: str
    created_at: str


class ArtifactRepository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def add(
        self, artifact_id: str, filename: str, content_type: str, size: int, sha256: str
    ) -> ArtifactRecord:
        record = ArtifactRecord(
            id=artifact_id,
            filename=filename,
            content_type=content_type,
            size=size,
            sha256=sha256,
            created_at=utc_now_iso(),
        )
        with transaction(self.db_path) as conn:
            conn.execute(
                "INSERT INTO artifacts (id, filename, content_type, size, sha256, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                tuple(record.__dict__.values()),
            )
        return record

    def get(self, artifact_id: str) -> ArtifactRecord | None:
        with transaction(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM artifacts WHERE id = ?", (artifact_id,)
            ).fetchone()
        return self._to_record(row) if row else None

    @staticmethod
    def _to_record(row: sqlite3.Row) -> ArtifactRecord:
        return ArtifactRecord(**dict(row))
