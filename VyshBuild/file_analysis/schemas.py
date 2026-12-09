"""Модели запроса и ответа File Analysis. Отчёт это контракт с Gateway, поэтому описан явно."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

CheckStatus = Literal["passed", "failed", "warning", "skipped"]


class ReportRequest(BaseModel):
    submission_id: str = Field(
        min_length=1, max_length=64, description="Идентификатор сдачи из Gateway"
    )
    artifact_id: str = Field(
        min_length=1, max_length=64, description="Идентификатор файла в File Store"
    )
    filename: str = Field(max_length=120, description="Исходное имя файла")
    student: str = Field(max_length=100, description="Кто сдаёт")
    assignment: str = Field(max_length=100, description="Задание")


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
