"""Внутреннее API File Analysis. Его вызывает только Gateway."""

from __future__ import annotations

from fastapi import APIRouter, Request

from file_analysis.errors import ApiError
from file_analysis.heuristics import analyze_artifact
from file_analysis.repository import ReportRepository
from file_analysis.schemas import Report, ReportRequest
from file_analysis.store_client import (
    ArtifactNotFoundError,
    ArtifactTooLargeError,
    StoreClient,
    StoreUnavailableError,
)
from file_analysis.util import new_id, utc_now_iso

router = APIRouter(tags=["reports"])


@router.get(
    "/internal/reports/{report_id}",
    response_model=Report,
    summary="Выдать отчёт по идентификатору",
)
def get_report(report_id: str, request: Request) -> Report:
    report = request.app.state.reports.get(report_id)
    if report is None:
        raise ApiError(404, "REPORT_NOT_FOUND", f"Отчёт {report_id} не найден")
    return Report.model_validate(report)


@router.post(
    "/internal/reports",
    response_model=Report,
    status_code=201,
    summary="Проверить артефакт и сохранить отчёт",
)
def create_report(payload: ReportRequest, request: Request) -> Report:
    store: StoreClient = request.app.state.store
    reports: ReportRepository = request.app.state.reports
    try:
        content = store.download(payload.artifact_id)
    except ArtifactNotFoundError as exc:
        raise ApiError(
            404, "ARTIFACT_NOT_FOUND", f"Файл {payload.artifact_id} не найден в Store"
        ) from exc
    except ArtifactTooLargeError as exc:
        raise ApiError(
            413, "ARTIFACT_TOO_LARGE", "Файл слишком большой для анализа"
        ) from exc
    except StoreUnavailableError as exc:
        raise ApiError(
            503, "ARTIFACT_FETCH_FAILED", f"Analysis не получил файл от Store: {exc}"
        ) from exc

    result = analyze_artifact(payload.filename, content)
    report = {
        **result.to_dict(),
        "report_id": new_id(),
        "submission_id": payload.submission_id,
        "artifact_id": payload.artifact_id,
        "student": payload.student,
        "assignment": payload.assignment,
        "filename": payload.filename,
        "created_at": utc_now_iso(),
    }
    reports.add(report)
    return Report.model_validate(report)


@router.get("/health", tags=["service"], summary="Проверка живости")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "file-analysis"}
