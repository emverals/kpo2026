"""Gateway: Store ответил JSON с невалидными полями.

Клиент получает 502 UPSTREAM_BAD_RESPONSE с идентификатором сдачи, а сама сдача
сразу переходит в финальный store_failed с теми же кодом и сообщением и попадает в сводку.
"""

from __future__ import annotations

import httpx
import pytest

from tests.helpers import ARTIFACT, UpstreamMock, gateway_client, submit

BAD_MESSAGE = "Store вернул метаданные файла в неожиданном виде"


def store_answering(payload: dict[str, object]) -> UpstreamMock:
    """Store, который на загрузку файла отдаёт заданный JSON вместо метаданных."""

    fallback = UpstreamMock()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/internal/artifacts":
            return httpx.Response(201, json=payload, request=request)
        return fallback.handle(request)

    store = UpstreamMock()
    store.transport = httpx.MockTransport(handle)
    return store


@pytest.mark.parametrize(
    "payload",
    [
        {"artifact_id": "a-1"},
        {**ARTIFACT, "size": "not-a-number"},
        {**ARTIFACT, "artifact_id": None},
    ],
    ids=["missing-fields", "wrong-type", "null-id"],
)
def test_invalid_store_metadata_marks_submission_store_failed(
    gateway_settings, payload
):
    analysis = UpstreamMock()
    with gateway_client(gateway_settings, store_answering(payload), analysis) as client:
        response = submit(client)
        assert response.status_code == 502
        error = response.json()["error"]
        assert error["code"] == "UPSTREAM_BAD_RESPONSE"
        assert error["message"] == BAD_MESSAGE

        submission_id = error["details"]["submission_id"]
        record = client.get(f"/submissions/{submission_id}").json()
        assert record["submission_id"] == submission_id
        assert record["status"] == "store_failed"
        assert record["error_code"] == error["code"]
        assert record["error_message"] == error["message"]
        assert record["artifact_id"] is None
        assert record["report_id"] is None
        assert record["success"] is None

        summary = client.get("/assignments/hw-1/summary").json()
    assert summary["total"] == 1
    assert summary["store_failed"] == 1
    assert summary["pending"] == 0
    assert analysis.requests == []
