"""File Store: хранит, выдаёт, защищает имя файла, ограничивает размер."""

from __future__ import annotations

import hashlib

from tests.helpers import make_zip


def test_upload_returns_metadata_and_sanitizes_filename(store_client):
    data = make_zip({"main.py": "print(1)\n"})
    response = store_client.post(
        "/internal/artifacts",
        files={"file": ("../../evil name.py", data, "text/x-python")},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "evil name.py"
    assert body["size"] == len(data)
    assert body["sha256"] == hashlib.sha256(data).hexdigest()
    assert body["content_type"] == "text/x-python"


def test_metadata_and_content_are_served_back(store_client, store_settings):
    data = b"print(42)\n"
    created = store_client.post(
        "/internal/artifacts", files={"file": ("main.py", data, "text/plain")}
    ).json()
    artifact_id = created["artifact_id"]

    metadata = store_client.get(f"/internal/artifacts/{artifact_id}")
    assert metadata.status_code == 200
    assert metadata.json() == created

    content = store_client.get(f"/internal/artifacts/{artifact_id}/content")
    assert content.status_code == 200
    assert content.content == data
    assert content.headers["content-disposition"] == 'attachment; filename="main.py"'
    assert content.headers["x-content-type-options"] == "nosniff"
    assert (store_settings.files_dir / artifact_id).read_bytes() == data


def test_unknown_artifact_gives_clear_404(store_client):
    for path in ("/internal/artifacts/nope", "/internal/artifacts/nope/content"):
        response = store_client.get(path)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "ARTIFACT_NOT_FOUND"


def test_oversized_file_is_rejected_and_not_stored(store_client, store_settings):
    response = store_client.post(
        "/internal/artifacts",
        files={"file": ("big.bin", b"x" * (store_settings.max_upload_bytes + 1))},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert list(store_settings.files_dir.iterdir()) == []


def test_missing_file_field_gives_unified_validation_error(store_client):
    response = store_client.post("/internal/artifacts", files={})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["errors"][0]["field"] == "body.file"


def test_health(store_client):
    response = store_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "file-store"}
