"""Gateway: успешный сценарий сдачи, реестр, сводка, отчёты, файлы и HTML-страницы."""

from __future__ import annotations

from tests.helpers import (
    ARTIFACT,
    ARTIFACT_BYTES,
    UpstreamMock,
    fake_report,
    gateway_client,
    submit,
)


def test_submission_returns_full_result_with_links(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        response = submit(client)
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "success"
        assert body["success"] is True
        assert body["student"] == "Иванов Иван"
        assert body["assignment"] == "hw-1"
        assert body["filename"] == "main.py"
        assert body["artifact"] == ARTIFACT
        assert body["report"]["report_id"] == "r-1"
        assert body["error_code"] is None
        assert body["links"]["self"] == f"/submissions/{body['submission_id']}"
        assert body["links"]["report_card"] == "/reports/r-1/card"
        assert body["links"]["artifact_content"] == "/artifacts/a-1/content"

        one = client.get(body["links"]["self"])
        assert one.status_code == 200
        assert one.json()["submission_id"] == body["submission_id"]


def test_failed_build_is_still_accepted_submission(gateway_settings):
    with gateway_client(
        gateway_settings,
        UpstreamMock(),
        UpstreamMock(report=fake_report(False)),
    ) as client:
        response = submit(client)
    assert response.status_code == 201
    assert response.json()["status"] == "failed"
    assert response.json()["success"] is False


def test_registry_lists_filters_and_summarizes(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        first = submit(client, student="Иванов Иван", assignment="hw-1").json()
        second = submit(client, student="Петров Пётр", assignment="hw-1").json()
        third = submit(client, student="Петров Пётр", assignment="hw-2").json()

        everything = client.get("/submissions").json()
        assert everything["total"] == 3
        assert [item["submission_id"] for item in everything["items"]] == [
            third["submission_id"],
            second["submission_id"],
            first["submission_id"],
        ]

        filtered = client.get(
            "/submissions", params={"assignment": "hw-1", "student": "Петров Пётр"}
        ).json()
        assert [item["submission_id"] for item in filtered["items"]] == [
            second["submission_id"]
        ]

        page = client.get("/submissions", params={"limit": 2, "offset": 2}).json()
        assert page["total"] == 3
        assert [item["submission_id"] for item in page["items"]] == [
            first["submission_id"]
        ]

        assert client.get("/submissions", params={"status": "nope"}).status_code == 422
        assert client.get("/submissions", params={"limit": 0}).status_code == 422

        reports = client.get("/assignments/hw-1/reports").json()
        assert reports["total"] == 2
        assert {item["student"] for item in reports["reports"]} == {
            "Иванов Иван",
            "Петров Пётр",
        }
        assert all(item["success"] is True for item in reports["reports"])
        assert all(item["report_id"] == "r-1" for item in reports["reports"])

        summary = client.get("/assignments/hw-1/summary").json()
        assert summary == {
            "assignment": "hw-1",
            "total": 2,
            "success": 2,
            "failed": 0,
            "pending": 0,
            "store_failed": 0,
            "analysis_failed": 0,
            "success_rate": 100.0,
        }
        assert client.get("/assignments/hw-9/summary").json()["total"] == 0


def test_unknown_submission_gives_404(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        response = client.get("/submissions/missing")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SUBMISSION_NOT_FOUND"


def test_report_and_artifact_are_proxied_from_services(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        report = client.get("/reports/r-1")
        assert report.status_code == 200
        assert report.json()["report_id"] == "r-1"

        metadata = client.get("/artifacts/a-1")
        assert metadata.status_code == 200
        assert metadata.json() == ARTIFACT

        content = client.get("/artifacts/a-1/content")
        assert content.status_code == 200
        assert content.content == ARTIFACT_BYTES
        assert content.headers["content-disposition"] == 'attachment; filename="ok.zip"'
        assert content.headers["x-content-type-options"] == "nosniff"

        assert client.get("/reports/missing").status_code == 404
        assert client.get("/artifacts/missing").status_code == 404


def test_report_card_is_escaped_html_with_csp(gateway_settings):
    hostile = UpstreamMock(report=fake_report(student="<script>alert('x')</script>"))
    with gateway_client(gateway_settings, UpstreamMock(), hostile) as client:
        response = client.get("/reports/r-1/card")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert (
        response.headers["content-security-policy"]
        == "default-src 'none'; style-src 'unsafe-inline'"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "<script>" not in response.text
    assert "&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;" in response.text
    assert "СБОРКА ПРОЙДЕНА" in response.text


def test_dashboard_lists_submissions_with_statuses(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        submit(client, student="<b>Иванов</b>", assignment="hw-1")
        submit(client, student="Петров Пётр", assignment="hw-2")
        response = client.get("/dashboard")
        assert response.status_code == 200
        assert "<b>Иванов</b>" not in response.text
        assert "&lt;b&gt;Иванов&lt;/b&gt;" in response.text
        assert "собралось" in response.text
        assert "/reports/r-1/card" in response.text
        assert 'href="/assignments/hw-1/dashboard"' in response.text

        one = client.get("/assignments/hw-1/dashboard")
        assert one.status_code == 200
        assert "Иванов" in one.text
        assert "Петров" not in one.text


def test_health_reports_dependencies(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        assert client.get("/health").json()["dependencies"] == {
            "store": "up",
            "analysis": "up",
        }
    with gateway_client(
        gateway_settings, UpstreamMock("down"), UpstreamMock("timeout")
    ) as client:
        health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["dependencies"] == {
        "store": "down (STORE_UNAVAILABLE)",
        "analysis": "down (ANALYSIS_TIMEOUT)",
    }


def test_swagger_and_openapi_are_available(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        assert client.get("/docs").status_code == 200
        paths = client.get("/openapi.json").json()["paths"]
    assert {
        "/submissions",
        "/assignments/{assignment_id}/reports",
        "/reports/{report_id}/card",
        "/dashboard",
    } <= set(paths)
