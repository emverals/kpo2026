"""Сквозной тест: три настоящих приложения общаются через HTTP-семантику в одном процессе, без Docker."""

from __future__ import annotations

import hashlib

import httpx

from file_analysis.main import create_app as create_analysis_app
from file_store.main import create_app as create_store_app
from gateway.main import create_app as create_gateway_app
from tests.helpers import SyncASGITransport, client_for, make_zip, submit

GOOD_ZIP = make_zip(
    {
        "main.py": "print(1)\n\nif __name__ == '__main__':\n    print(2)\n",
        "requirements.txt": "requests\n",
    }
)
README_ZIP = make_zip(
    {"README.md": "# Домашняя работа\n", "report.docx": b"PK fake docx"}
)


def test_full_chain_store_then_analyze_then_report(
    store_settings, analysis_settings, gateway_settings
):
    store_app = create_store_app(store_settings)
    analysis_app = create_analysis_app(
        analysis_settings, store_transport=SyncASGITransport(store_app)
    )
    gateway_app = create_gateway_app(
        gateway_settings,
        store_transport=SyncASGITransport(store_app),
        analysis_transport=SyncASGITransport(analysis_app),
    )
    with (
        client_for(store_app),
        client_for(analysis_app),
        client_for(gateway_app) as client,
    ):
        assert client.get("/health").json()["dependencies"] == {
            "store": "up",
            "analysis": "up",
        }

        ok = submit(
            client,
            student="Иванов Иван",
            assignment="hw-1",
            content=GOOD_ZIP,
            filename="hw1.zip",
        )
        assert ok.status_code == 201, ok.text
        body = ok.json()
        assert body["status"] == "success"
        assert body["artifact"]["sha256"] == hashlib.sha256(GOOD_ZIP).hexdigest()
        assert body["report"]["language"] == "python"
        assert {check["id"]: check["status"] for check in body["report"]["checks"]}[
            "entry_point"
        ] == "passed"

        bad = submit(
            client,
            student="Сидоров Сидор",
            assignment="hw-1",
            content=README_ZIP,
            filename="ДЗ_финал.zip",
        )
        assert bad.status_code == 201
        assert bad.json()["status"] == "failed"
        assert bad.json()["report"]["summary"].startswith("Проверка не пройдена")

        summary = client.get("/assignments/hw-1/summary").json()
        assert (summary["total"], summary["success"], summary["failed"]) == (2, 1, 1)
        assert summary["success_rate"] == 50.0

        card = client.get(f"/reports/{body['report_id']}/card")
        assert card.status_code == 200
        assert "СБОРКА ПРОЙДЕНА" in card.text
        assert "Иванов Иван" in card.text

        bad_card = client.get(f"/reports/{bad.json()['report_id']}/card")
        assert "СБОРКА НЕ ПРОЙДЕНА" in bad_card.text
        assert "README.md" in bad_card.text

        dashboard = client.get("/assignments/hw-1/dashboard")
        assert "Иванов Иван" in dashboard.text and "Сидоров Сидор" in dashboard.text

        downloaded = client.get(f"/artifacts/{body['artifact_id']}/content")
        assert downloaded.status_code == 200
        assert downloaded.content == GOOD_ZIP

        assert (store_settings.files_dir / body["artifact_id"]).read_bytes() == GOOD_ZIP
        assert analysis_settings.db_path.exists()
        assert gateway_settings.db_path.exists()


def test_analysis_down_keeps_file_in_store(
    store_settings, analysis_settings, gateway_settings
):
    store_app = create_store_app(store_settings)
    gateway_app = create_gateway_app(
        gateway_settings,
        store_transport=SyncASGITransport(store_app),
        analysis_transport=httpx.MockTransport(_refuse),
    )
    with client_for(store_app), client_for(gateway_app) as client:
        response = submit(client, content=GOOD_ZIP, filename="hw1.zip")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "ANALYSIS_UNAVAILABLE"
        artifact_id = response.json()["error"]["details"]["artifact_id"]
        assert client.get(f"/artifacts/{artifact_id}/content").content == GOOD_ZIP
        record = client.get(
            f"/submissions/{response.json()['error']['details']['submission_id']}"
        ).json()
    assert record["status"] == "analysis_failed"
    assert record["artifact_id"] == artifact_id


def test_store_down_from_analysis_perspective_is_reported_clearly(
    store_settings, analysis_settings, gateway_settings
):
    store_app = create_store_app(store_settings)
    analysis_app = create_analysis_app(
        analysis_settings, store_transport=httpx.MockTransport(_refuse)
    )
    gateway_app = create_gateway_app(
        gateway_settings,
        store_transport=SyncASGITransport(store_app),
        analysis_transport=SyncASGITransport(analysis_app),
    )
    with (
        client_for(store_app),
        client_for(analysis_app),
        client_for(gateway_app) as client,
    ):
        response = submit(client, content=GOOD_ZIP, filename="hw1.zip")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "ARTIFACT_FETCH_FAILED"
        artifact_id = response.json()["error"]["details"]["artifact_id"]
        assert (store_settings.files_dir / artifact_id).exists()


def _refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("Connection refused", request=request)
