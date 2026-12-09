"""Реестр сдач: кто, когда, по какому заданию, какой файл и какой отчёт. SQL только здесь."""

from __future__ import annotations

import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from gateway.db import transaction
from gateway.util import new_id, utc_now_iso

STATUS_RECEIVED = "received"
STATUS_STORED = "stored"
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_STORE_FAILED = "store_failed"
STATUS_ANALYSIS_FAILED = "analysis_failed"


@dataclass(frozen=True)
class SubmissionRecord:
    id: str
    student: str
    assignment: str
    created_at: str
    filename: str
    artifact_id: str | None
    report_id: str | None
    status: str
    success: bool | None
    error_code: str | None
    error_message: str | None


class SubmissionRepository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def add(self, student: str, assignment: str, filename: str) -> SubmissionRecord:
        record = SubmissionRecord(
            id=new_id(),
            student=student,
            assignment=assignment,
            created_at=utc_now_iso(),
            filename=filename,
            artifact_id=None,
            report_id=None,
            status=STATUS_RECEIVED,
            success=None,
            error_code=None,
            error_message=None,
        )
        with transaction(self.db_path) as conn:
            conn.execute(
                "INSERT INTO submissions (id, student, assignment, created_at, filename, status)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record.id,
                    record.student,
                    record.assignment,
                    record.created_at,
                    record.filename,
                    record.status,
                ),
            )
        return record

    def get(self, submission_id: str) -> SubmissionRecord | None:
        with transaction(self.db_path) as conn:
            row: sqlite3.Row | None = conn.execute(
                "SELECT * FROM submissions WHERE id = ?", (submission_id,)
            ).fetchone()
        return self._to_record(row) if row else None

    def list(
        self,
        assignment: str | None = None,
        student: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[SubmissionRecord]]:
        clauses: list[str] = []
        params: list[str] = []
        for column, value in (
            ("assignment", assignment),
            ("student", student),
            ("status", status),
        ):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with transaction(self.db_path) as conn:
            total: int = conn.execute(
                f"SELECT COUNT(*) FROM submissions {where}", params
            ).fetchone()[0]
            rows: list[sqlite3.Row] = conn.execute(
                f"SELECT * FROM submissions {where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return total, [self._to_record(row) for row in rows]

    def list_all(self, assignment: str | None = None) -> list[SubmissionRecord]:
        """Все сдачи задания или все подряд без лимита: для отчётов и дашбордов, где терять строки нельзя."""
        where, params = (
            ("WHERE assignment = ?", [assignment]) if assignment else ("", [])
        )
        with transaction(self.db_path) as conn:
            rows: list[sqlite3.Row] = conn.execute(
                f"SELECT * FROM submissions {where} ORDER BY created_at DESC, rowid DESC",
                params,
            ).fetchall()
        return [self._to_record(row) for row in rows]

    def status_counts(self, assignment: str | None = None) -> Counter[str]:
        where, params = (
            ("WHERE assignment = ?", [assignment]) if assignment else ("", [])
        )
        with transaction(self.db_path) as conn:
            rows: list[sqlite3.Row] = conn.execute(
                f"SELECT status, COUNT(*) AS n FROM submissions {where} GROUP BY status",
                params,
            ).fetchall()
        return Counter({row["status"]: row["n"] for row in rows})

    def assignment_status_counts(self) -> dict[str, Counter[str]]:
        with transaction(self.db_path) as conn:
            rows: list[sqlite3.Row] = conn.execute(
                "SELECT assignment, status, COUNT(*) AS n FROM submissions GROUP BY assignment, status"
                " ORDER BY assignment",
            ).fetchall()
        result: dict[str, Counter[str]] = {}
        for row in rows:
            result.setdefault(row["assignment"], Counter())[row["status"]] = row["n"]
        return result

    def attach_artifact(self, submission_id: str, artifact_id: str) -> None:
        self._update(
            submission_id, "status = ?, artifact_id = ?", STATUS_STORED, artifact_id
        )

    def attach_report(
        self, submission_id: str, report_id: str, status: str, success: bool
    ) -> None:
        self._update(
            submission_id,
            "status = ?, success = ?, report_id = ?",
            status,
            int(success),
            report_id,
        )

    def mark_failed(
        self, submission_id: str, status: str, error_code: str, error_message: str
    ) -> None:
        self._update(
            submission_id,
            "status = ?, error_code = ?, error_message = ?",
            status,
            error_code,
            error_message,
        )

    def _update(self, submission_id: str, assignments: str, *params: object) -> None:
        with transaction(self.db_path) as conn:
            conn.execute(
                f"UPDATE submissions SET {assignments} WHERE id = ?",
                [*params, submission_id],
            )

    @staticmethod
    def _to_record(row: sqlite3.Row) -> SubmissionRecord:
        data = dict(row)
        data["success"] = None if data["success"] is None else bool(data["success"])
        return SubmissionRecord(**data)
