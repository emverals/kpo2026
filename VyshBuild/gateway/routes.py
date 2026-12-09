"""Публичное JSON API Gateway: приём сдач, реестр, отчёты, файлы."""

from __future__ import annotations

import re
from collections import Counter
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import Response

from gateway.clients import ServiceError
from gateway.errors import ApiError
from gateway.repository import (
    STATUS_ANALYSIS_FAILED,
    STATUS_STORE_FAILED,
    SubmissionRecord,
    SubmissionRepository,
)
from gateway.schemas import (
    PENDING_STATUSES,
    STATUS_LABELS,
    ArtifactInfo,
    AssignmentReports,
    AssignmentSummary,
    Report,
    SubmissionCreated,
    SubmissionList,
    SubmissionOut,
    submission_out,
)
from gateway.util import sanitize_filename

router = APIRouter()

ASSIGNMENT_PATTERN = re.compile(r"^[\w.-]{1,100}$")


def require_field(name: str, value: str, pattern: re.Pattern[str] | None = None) -> str:
    value = value.strip()
    if not value:
        raise ApiError(422, "VALIDATION_ERROR", f"Поле {name} не заполнено")
    if pattern and not pattern.fullmatch(value):
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            f"Поле {name} допускает только буквы, цифры, точку, дефис и подчёркивание",
        )
    return value


def read_upload(file: UploadFile, limit: int) -> bytes:
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise ApiError(413, "FILE_TOO_LARGE", f"Файл больше лимита {limit} байт")
    return data


def upstream_error(err: ServiceError, **details: Any) -> ApiError:
    return ApiError(err.status_code, err.code, err.message, **details)


def submission_or_404(
    repo: SubmissionRepository, submission_id: str
) -> SubmissionRecord:
    record = repo.get(submission_id)
    if record is None:
        raise ApiError(404, "SUBMISSION_NOT_FOUND", f"Сдача {submission_id} не найдена")
    return record


def build_summary(assignment: str, counts: Counter[str]) -> AssignmentSummary:
    success, failed = counts["success"], counts["failed"]
    rated = success + failed
    return AssignmentSummary(
        assignment=assignment,
        total=sum(counts.values()),
        success=success,
        failed=failed,
        pending=sum(counts[status] for status in PENDING_STATUSES),
        store_failed=counts[STATUS_STORE_FAILED],
        analysis_failed=counts[STATUS_ANALYSIS_FAILED],
        success_rate=round(100 * success / rated, 1) if rated else 0.0,
    )


@router.post(
    "/submissions",
    response_model=SubmissionCreated,
    status_code=201,
    summary="Принять сдачу: сохранить файл, синхронно запустить анализ, вернуть отчёт",
    description=(
        "Сценарий: Gateway регистрирует сдачу, отправляет файл в Store, затем просит Analysis проверить файл. "
        "Если Store недоступен, ответ 503 STORE_UNAVAILABLE. Если недоступен Analysis, ответ 503 ANALYSIS_UNAVAILABLE, "
        "файл при этом уже сохранён и его идентификатор есть в ответе."
    ),
)
def create_submission(
    request: Request,
    student: Annotated[str, Form(max_length=100, description="Кто сдаёт")],
    assignment: Annotated[
        str, Form(max_length=100, description="Задание, например hw-1")
    ],
    file: Annotated[
        UploadFile, File(description="Файл со сдачей: архив или один исходник")
    ],
) -> SubmissionCreated:
    state = request.app.state
    student = require_field("student", student)
    assignment = require_field("assignment", assignment, ASSIGNMENT_PATTERN)
    data = read_upload(file, state.settings.max_upload_bytes)
    filename = sanitize_filename(file.filename)

    submission = state.submissions.add(student, assignment, filename)

    try:
        artifact = ArtifactInfo.model_validate(
            state.store.upload(
                filename, data, file.content_type or "application/octet-stream"
            )
        )
    except ServiceError as err:
        state.submissions.mark_failed(
            submission.id, STATUS_STORE_FAILED, err.code, err.message
        )
        raise upstream_error(err, submission_id=submission.id) from err
    except ValueError as err:
        state.submissions.mark_failed(
            submission.id,
            STATUS_STORE_FAILED,
            "UPSTREAM_BAD_RESPONSE",
            "Store вернул метаданные файла в неожиданном виде",
        )
        raise ApiError(
            502,
            "UPSTREAM_BAD_RESPONSE",
            "Store вернул метаданные файла в неожиданном виде",
            submission_id=submission.id,
        ) from err
    state.submissions.attach_artifact(submission.id, artifact.artifact_id)

    try:
        report = Report.model_validate(
            state.analysis.create_report(
                {
                    "submission_id": submission.id,
                    "artifact_id": artifact.artifact_id,
                    "filename": filename,
                    "student": student,
                    "assignment": assignment,
                }
            )
        )
    except ServiceError as err:
        state.submissions.mark_failed(
            submission.id, STATUS_ANALYSIS_FAILED, err.code, err.message
        )
        raise upstream_error(
            err, submission_id=submission.id, artifact_id=artifact.artifact_id
        ) from err
    except ValueError as err:
        state.submissions.mark_failed(
            submission.id,
            STATUS_ANALYSIS_FAILED,
            "UPSTREAM_BAD_RESPONSE",
            "Analysis вернул отчёт в неожиданном виде",
        )
        raise ApiError(
            502,
            "UPSTREAM_BAD_RESPONSE",
            "Analysis вернул отчёт в неожиданном виде",
            submission_id=submission.id,
            artifact_id=artifact.artifact_id,
        ) from err
    state.submissions.attach_report(
        submission.id, report.report_id, report.status, report.success
    )

    record = submission_or_404(state.submissions, submission.id)
    return submission_out(record, artifact=artifact, report=report)


@router.get(
    "/submissions",
    response_model=SubmissionList,
    summary="Реестр сдач с фильтрами и пагинацией",
)
def list_submissions(
    request: Request,
    assignment: str | None = None,
    student: str | None = None,
    status: str | None = Query(None, description=", ".join(STATUS_LABELS)),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SubmissionList:
    if status is not None and status not in STATUS_LABELS:
        raise ApiError(
            422,
            "VALIDATION_ERROR",
            f"Неизвестный статус {status}, допустимы: {', '.join(STATUS_LABELS)}",
        )
    total, records = request.app.state.submissions.list(
        assignment, student, status, limit, offset
    )
    return SubmissionList(
        total=total,
        limit=limit,
        offset=offset,
        items=[submission_out(r) for r in records],
    )


@router.get(
    "/submissions/{submission_id}", response_model=SubmissionOut, summary="Одна сдача"
)
def get_submission(request: Request, submission_id: str) -> SubmissionOut:
    return submission_out(
        submission_or_404(request.app.state.submissions, submission_id)
    )


@router.get(
    "/assignments/{assignment_id}/reports",
    response_model=AssignmentReports,
    summary="Статусы и признак успешной проверки по всем сдачам задания",
)
def assignment_reports(request: Request, assignment_id: str) -> AssignmentReports:
    records = request.app.state.submissions.list_all(assignment_id)
    return AssignmentReports(
        assignment=assignment_id,
        total=len(records),
        reports=[submission_out(r) for r in records],
    )


@router.get(
    "/assignments/{assignment_id}/summary",
    response_model=AssignmentSummary,
    summary="Сводка по заданию",
)
def assignment_summary(request: Request, assignment_id: str) -> AssignmentSummary:
    return build_summary(
        assignment_id, request.app.state.submissions.status_counts(assignment_id)
    )


@router.get(
    "/reports/{report_id}", response_model=Report, summary="Подробный отчёт Analysis"
)
def get_report(request: Request, report_id: str) -> Report:
    try:
        return Report.model_validate(request.app.state.analysis.get_report(report_id))
    except ServiceError as err:
        raise upstream_error(err) from err
    except ValueError as err:
        raise ApiError(
            502, "UPSTREAM_BAD_RESPONSE", "Analysis вернул отчёт в неожиданном виде"
        ) from err


@router.get(
    "/artifacts/{artifact_id}",
    response_model=ArtifactInfo,
    summary="Метаданные файла из Store",
)
def get_artifact(request: Request, artifact_id: str) -> ArtifactInfo:
    try:
        return ArtifactInfo.model_validate(
            request.app.state.store.metadata(artifact_id)
        )
    except ServiceError as err:
        raise upstream_error(err) from err
    except ValueError as err:
        raise ApiError(
            502,
            "UPSTREAM_BAD_RESPONSE",
            "Store вернул метаданные файла в неожиданном виде",
        ) from err


@router.get(
    "/artifacts/{artifact_id}/content", response_class=Response, summary="Скачать файл"
)
def download_artifact(request: Request, artifact_id: str) -> Response:
    try:
        upstream = request.app.state.store.content(artifact_id)
    except ServiceError as err:
        raise upstream_error(err) from err
    disposition = (
        upstream.headers.get("content-disposition")
        or f'attachment; filename="{artifact_id}"'
    )
    return Response(
        content=upstream.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
        },
    )
