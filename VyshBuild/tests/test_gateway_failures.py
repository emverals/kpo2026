"""Gateway: недоступность Store и Analysis, таймауты, валидация.

Клиент всегда получает понятный ответ, а сдача остаётся в реестре с честным статусом.
"""

from __future__ import annotations

import httpx
import pytest

from tests.helpers import (
    ARTIFACT_BYTES,
    UpstreamMock,
    fake_report,
    gateway_client,
    submit,
)


def test_store_down_gives_503_and_keeps_submission_in_registry(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock("down"), UpstreamMock()
    ) as client:
        response = submit(client)
        assert response.status_code == 503
        assert response.headers["retry-after"] == "5"
        error = response.json()["error"]
        assert error["code"] == "STORE_UNAVAILABLE"
        assert "Сервис хранения файлов недоступен" in error["message"]

        record = client.get(f"/submissions/{error['details']['submission_id']}").json()
        assert record["status"] == "store_failed"
        assert record["artifact_id"] is None
        assert record["report_id"] is None
        assert record["error_code"] == "STORE_UNAVAILABLE"


def test_store_timeout_gives_503_with_timeout_code(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock("timeout"), UpstreamMock()
    ) as client:
        response = submit(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "STORE_TIMEOUT"
    assert "5 с" in response.json()["error"]["message"]


def test_store_internal_error_is_reported_as_unavailable(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock("http500"), UpstreamMock()
    ) as client:
        response = submit(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"


def test_store_size_limit_is_passed_through(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock("too_large"), UpstreamMock()
    ) as client:
        response = submit(client)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_analysis_down_gives_503_but_file_is_saved(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock(), UpstreamMock("down")
    ) as client:
        response = submit(client)
        assert response.status_code == 503
        error = response.json()["error"]
        assert error["code"] == "ANALYSIS_UNAVAILABLE"
        assert error["details"]["artifact_id"] == "a-1"

        record = client.get(f"/submissions/{error['details']['submission_id']}").json()
        assert record["status"] == "analysis_failed"
        assert record["success"] is None
        assert record["artifact_id"] == "a-1"
        assert record["error_code"] == "ANALYSIS_UNAVAILABLE"

        content = client.get("/artifacts/a-1/content")
        assert content.status_code == 200
        assert content.content == ARTIFACT_BYTES

        summary = client.get("/assignments/hw-1/summary").json()
        assert summary["analysis_failed"] == 1
        assert summary["success_rate"] == 0.0


@pytest.mark.parametrize(
    ("mode", "status"), [("timeout", 503), ("http500", 503), ("garbage", 502)]
)
def test_analysis_failures_have_clear_codes(gateway_settings, mode, status):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock(mode)) as client:
        response = submit(client)
        assert response.status_code == status
        code = response.json()["error"]["code"]
        record = client.get(
            f"/submissions/{response.json()['error']['details']['submission_id']}"
        ).json()
    assert record["status"] == "analysis_failed"
    assert (
        code
        == {
            "timeout": "ANALYSIS_TIMEOUT",
            "http500": "INTERNAL_ERROR",
            "garbage": "UPSTREAM_BAD_RESPONSE",
        }[mode]
    )


def test_analysis_without_artifact_passes_through_its_code(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock(), UpstreamMock("no_artifact")
    ) as client:
        response = submit(client)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ARTIFACT_FETCH_FAILED"


def test_malformed_report_is_rejected_as_bad_upstream_response(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock(), UpstreamMock(report={"report_id": "r-1"})
    ) as client:
        response = submit(client)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "UPSTREAM_BAD_RESPONSE"


@pytest.mark.parametrize(
    ("student", "assignment"),
    [
        ("   ", "hw-1"),
        ("Иванов", ""),
        ("Иванов", "hw/1"),
        ("Иванов", "hw 1"),
        ("Иванов", "a" * 101),
    ],
)
def test_invalid_form_fields_give_422(gateway_settings, student, assignment):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        response = submit(client, student=student, assignment=assignment)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_missing_fields_give_422_without_touching_services(gateway_settings):
    store, analysis = UpstreamMock(), UpstreamMock()
    with gateway_client(gateway_settings, store, analysis) as client:
        response = client.post(
            "/submissions", data={"student": "Иванов"}, files={"file": ("a.py", b"")}
        )
        assert response.status_code == 422
        response = client.post(
            "/submissions", data={"student": "Иванов", "assignment": "hw-1"}
        )
        assert response.status_code == 422
    assert store.requests == []
    assert analysis.requests == []


def test_oversized_upload_is_rejected_before_store_call(gateway_settings):
    store = UpstreamMock()
    with gateway_client(gateway_settings, store, UpstreamMock()) as client:
        response = submit(
            client, content=b"x" * (gateway_settings.max_upload_bytes + 1)
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert store.requests == []


def test_report_endpoints_report_analysis_outage(gateway_settings):
    with gateway_client(
        gateway_settings, UpstreamMock(), UpstreamMock("down")
    ) as client:
        response = client.get("/reports/r-1")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "ANALYSIS_UNAVAILABLE"
        assert client.get("/reports/r-1/card").status_code == 503
        assert client.get("/artifacts/a-1/content").status_code == 200


def test_submission_is_registered_before_any_network_call(gateway_settings):
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    store = httpx.MockTransport(refuse)
    analysis = httpx.MockTransport(
        lambda request: httpx.Response(201, json=fake_report(), request=request)
    )
    with gateway_client(gateway_settings, store, analysis) as client:
        assert client.get("/submissions").json()["total"] == 0
        submit(client)
        listed = client.get("/submissions").json()
    assert listed["total"] == 1
    assert listed["items"][0]["status"] == "store_failed"
