"""File Analysis: отчёт создаётся и хранится, недоступный Store даёт понятную ошибку."""

from __future__ import annotations

import httpx
import pytest

from file_analysis.main import create_app
from tests.helpers import UpstreamMock, client_for, make_zip

GOOD_ZIP = make_zip(
    {
        "main.py": "print(1)\n\nif __name__ == '__main__':\n    print(2)\n",
        "requirements.txt": "requests\n",
    }
)
REQUEST = {
    "submission_id": "s-1",
    "artifact_id": "a-1",
    "filename": "hw.zip",
    "student": "Иванов Иван",
    "assignment": "hw-1",
}


@pytest.fixture
def open_analysis(analysis_settings):
    """Открывает клиент к Analysis, у которого Store заменён на поддельный транспорт."""

    def _open(upstream: UpstreamMock):
        return client_for(
            create_app(analysis_settings, store_transport=upstream.transport)
        )

    return _open


def store_serving(data: bytes) -> UpstreamMock:
    upstream = UpstreamMock()

    def handle(request: httpx.Request) -> httpx.Response:
        upstream.requests.append(request)
        if request.url.path == "/internal/artifacts/a-1/content":
            return httpx.Response(200, content=data, request=request)
        return httpx.Response(
            404,
            json={"error": {"code": "ARTIFACT_NOT_FOUND", "message": "нет файла"}},
            request=request,
        )

    upstream.transport = httpx.MockTransport(handle)
    return upstream


def test_create_report_downloads_artifact_from_store_and_persists(open_analysis):
    upstream = store_serving(GOOD_ZIP)
    with open_analysis(upstream) as client:
        created = client.post("/internal/reports", json=REQUEST)
        assert created.status_code == 201
        report = created.json()
        assert report["status"] == "success"
        assert report["success"] is True
        assert report["language"] == "python"
        assert report["submission_id"] == "s-1"
        assert report["artifact_id"] == "a-1"
        assert report["student"] == "Иванов Иван"
        assert report["assignment"] == "hw-1"
        assert len(report["checks"]) == 6

        fetched = client.get(f"/internal/reports/{report['report_id']}")
        assert fetched.status_code == 200
        assert fetched.json() == report

    assert [request.url.path for request in upstream.requests] == [
        "/internal/artifacts/a-1/content"
    ]


def test_failed_build_is_still_a_report(open_analysis):
    readme_zip = make_zip({"README.md": "# только отчёт\n"})
    with open_analysis(store_serving(readme_zip)) as client:
        report = client.post("/internal/reports", json=REQUEST).json()
    assert report["status"] == "failed"
    assert report["success"] is False
    assert {check["id"]: check["status"] for check in report["checks"]}[
        "source_code"
    ] == "failed"


def test_unknown_report_gives_404(open_analysis):
    with open_analysis(store_serving(GOOD_ZIP)) as client:
        response = client.get("/internal/reports/missing")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "REPORT_NOT_FOUND"


@pytest.mark.parametrize("mode", ["down", "timeout", "http500"])
def test_store_unavailable_gives_503_artifact_fetch_failed(open_analysis, mode):
    with open_analysis(UpstreamMock(mode)) as client:
        response = client.post("/internal/reports", json=REQUEST)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ARTIFACT_FETCH_FAILED"


def test_missing_artifact_in_store_gives_404(open_analysis):
    upstream = UpstreamMock()
    upstream.transport = httpx.MockTransport(
        lambda request: httpx.Response(
            404,
            json={"error": {"code": "ARTIFACT_NOT_FOUND", "message": "нет файла"}},
            request=request,
        )
    )
    with open_analysis(upstream) as client:
        response = client.post("/internal/reports", json=REQUEST)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "ARTIFACT_NOT_FOUND"


def test_request_validation_uses_unified_error_format(open_analysis):
    with open_analysis(store_serving(GOOD_ZIP)) as client:
        response = client.post("/internal/reports", json={"submission_id": "s-1"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert {item["field"] for item in error["details"]["errors"]} == {
        "body.artifact_id",
        "body.filename",
        "body.student",
        "body.assignment",
    }


def test_health(open_analysis):
    with open_analysis(store_serving(GOOD_ZIP)) as client:
        assert client.get("/health").json() == {
            "status": "ok",
            "service": "file-analysis",
        }
