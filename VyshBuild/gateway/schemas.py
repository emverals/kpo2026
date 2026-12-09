"""Модели ответов Gateway.

Report и ArtifactInfo повторяют контракты Analysis и Store: так шлюз проверяет,
что сервисы вернули ожидаемую структуру.
"""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from gateway.repository import SubmissionRecord

SubmissionStatus = Literal[
    "received", "stored", "success", "failed", "store_failed", "analysis_failed"
]
CheckStatus = Literal["passed", "failed", "warning", "skipped"]

STATUS_LABELS: dict[str, str] = {
    "received": "принята, файл ещё не сохранён",
    "stored": "файл сохранён, анализ не завершён",
    "success": "собралось",
    "failed": "не собралось",
    "store_failed": "файл не сохранён",
    "analysis_failed": "анализ не выполнен",
}
PENDING_STATUSES: tuple[str, ...] = ("received", "stored")
ERROR_STATUSES: tuple[str, ...] = ("store_failed", "analysis_failed")


class ArtifactInfo(BaseModel):
    artifact_id: str
    filename: str
    content_type: str
    size: int
    sha256: str
    created_at: str


class Check(BaseModel):
    id: str
    title: str
    status: CheckStatus
    required: bool = Field(
        description="Обязательная проверка ломает сборку при провале"
    )
    detail: str


class Report(BaseModel):
    report_id: str
    submission_id: str
    artifact_id: str
    student: str
    assignment: str
    filename: str
    created_at: str
    status: Literal["success", "failed"]
    success: bool
    language: str
    language_label: str
    summary: str
    checks: list[Check]
    stats: dict[str, Any]


class SubmissionOut(BaseModel):
    submission_id: str
    student: str
    assignment: str
    created_at: str
    status: SubmissionStatus
    success: bool | None = Field(
        None, description="Признак успешной проверки; null, пока отчёта нет"
    )
    filename: str
    artifact_id: str | None
    report_id: str | None
    error_code: str | None
    error_message: str | None
    links: dict[str, str]


class SubmissionCreated(SubmissionOut):
    artifact: ArtifactInfo | None = None
    report: Report | None = None


class SubmissionList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[SubmissionOut]


class AssignmentReports(BaseModel):
    assignment: str
    total: int
    reports: list[SubmissionOut]


class AssignmentSummary(BaseModel):
    assignment: str
    total: int
    success: int
    failed: int
    pending: int
    store_failed: int
    analysis_failed: int
    success_rate: float = Field(
        description="Доля успешных сдач среди тех, где анализ дошёл до отчёта, в процентах"
    )


class HealthOut(BaseModel):
    status: str
    service: str
    dependencies: dict[str, str]


def submission_out(
    record: SubmissionRecord,
    artifact: ArtifactInfo | None = None,
    report: Report | None = None,
) -> SubmissionCreated:
    links = {"self": f"/submissions/{record.id}"}
    if record.artifact_id:
        links["artifact"] = f"/artifacts/{record.artifact_id}"
        links["artifact_content"] = f"/artifacts/{record.artifact_id}/content"
    if record.report_id:
        links["report"] = f"/reports/{record.report_id}"
        links["report_card"] = f"/reports/{record.report_id}/card"
    return SubmissionCreated(
        submission_id=record.id,
        student=record.student,
        assignment=record.assignment,
        created_at=record.created_at,
        status=record.status,
        success=record.success,
        filename=record.filename,
        artifact_id=record.artifact_id,
        report_id=record.report_id,
        error_code=record.error_code,
        error_message=record.error_message,
        links=links,
        artifact=artifact,
        report=report,
    )


def assignment_path(assignment: str, suffix: str) -> str:
    return f"/assignments/{quote(assignment, safe='')}/{suffix}"
