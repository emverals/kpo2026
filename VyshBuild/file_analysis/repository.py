"""Репозиторий отчётов: SQL только здесь. Отчёт хранится JSON-документом, служебные колонки индексируются."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from file_analysis.db import transaction

Row = dict[str, Any]


class ReportRepository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def add(self, report: Row) -> None:
        with transaction(self.db_path) as conn:
            conn.execute(
                "INSERT INTO reports (id, submission_id, artifact_id, assignment, status, success, created_at, payload)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report["report_id"],
                    report["submission_id"],
                    report["artifact_id"],
                    report["assignment"],
                    report["status"],
                    int(report["success"]),
                    report["created_at"],
                    json.dumps(report, ensure_ascii=False),
                ),
            )

    def get(self, report_id: str) -> Row | None:
        with transaction(self.db_path) as conn:
            row: sqlite3.Row | None = conn.execute(
                "SELECT payload FROM reports WHERE id = ?", (report_id,)
            ).fetchone()
        return json.loads(row["payload"]) if row else None
