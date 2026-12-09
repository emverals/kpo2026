"""HTML-страницы Gateway: карточка отчёта и дашборд преподавателя. Все тексты экранируются Jinja2."""

from __future__ import annotations

from pathlib import Path

import jinja2
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from gateway.clients import ServiceError
from gateway.errors import ApiError
from gateway.repository import SubmissionRecord
from gateway.routes import build_summary
from gateway.schemas import (
    STATUS_LABELS,
    AssignmentSummary,
    Report,
    assignment_path,
    submission_out,
)

router = APIRouter()

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
HTML_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    "X-Content-Type-Options": "nosniff",
}
CHECK_MARKS = {"passed": "OK", "failed": "FAIL", "warning": "WARN", "skipped": "SKIP"}


def create_templates() -> Jinja2Templates:
    # autoescape=True обязательно: имя студента и детали проверок попадают в HTML из чужих данных
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATES_DIR), autoescape=True
    )
    return Jinja2Templates(env=env)


def _html(
    request: Request, templates: Jinja2Templates, name: str, context: dict
) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request, name=name, context=context, headers=HTML_HEADERS
    )


def _fetch_report(request: Request, report_id: str) -> Report:
    try:
        return Report.model_validate(request.app.state.analysis.get_report(report_id))
    except ServiceError as err:
        raise ApiError(err.status_code, err.code, err.message) from err
    except ValueError as err:
        raise ApiError(
            502, "UPSTREAM_BAD_RESPONSE", "Analysis вернул отчёт в неожиданном виде"
        ) from err


def _summary(request: Request, assignment: str | None) -> AssignmentSummary:
    return build_summary(
        assignment or "все задания",
        request.app.state.submissions.status_counts(assignment),
    )


def _rows(request: Request, records: list[SubmissionRecord]) -> list[dict]:
    return [
        {"out": submission_out(record), "status_label": STATUS_LABELS[record.status]}
        for record in records
    ]


@router.get(
    "/reports/{report_id}/card",
    response_class=HTMLResponse,
    summary="Карточка отчёта в HTML",
)
def report_card(request: Request, report_id: str) -> HTMLResponse:
    report = _fetch_report(request, report_id)
    return _html(
        request,
        request.app.state.templates,
        "report_card.html",
        {
            "report": report,
            "marks": CHECK_MARKS,
            "verdict": "СБОРКА ПРОЙДЕНА" if report.success else "СБОРКА НЕ ПРОЙДЕНА",
        },
    )


@router.get(
    "/dashboard",
    response_class=HTMLResponse,
    summary="Дашборд преподавателя по всем заданиям",
)
def dashboard(request: Request) -> HTMLResponse:
    repo = request.app.state.submissions
    records = repo.list_all()
    assignments = [
        {
            "summary": build_summary(name, counts),
            "dashboard_url": assignment_path(name, "dashboard"),
        }
        for name, counts in sorted(repo.assignment_status_counts().items())
    ]
    return _html(
        request,
        request.app.state.templates,
        "dashboard.html",
        {
            "title": "ВышBuild: все сдачи",
            "summary": _summary(request, None),
            "rows": _rows(request, records),
            "assignments": assignments,
        },
    )


@router.get(
    "/assignments/{assignment_id}/dashboard",
    response_class=HTMLResponse,
    summary="Дашборд преподавателя по заданию",
)
def assignment_dashboard(request: Request, assignment_id: str) -> HTMLResponse:
    records = request.app.state.submissions.list_all(assignment_id)
    return _html(
        request,
        request.app.state.templates,
        "dashboard.html",
        {
            "title": f"ВышBuild: задание {assignment_id}",
            "summary": _summary(request, assignment_id),
            "rows": _rows(request, records),
            "assignments": [],
        },
    )
