"""Внутреннее API File Store. Его вызывает только Gateway и File Analysis."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import FileResponse

from file_store.config import Settings
from file_store.errors import ApiError
from file_store.repository import ArtifactRecord, ArtifactRepository
from file_store.schemas import ArtifactOut
from file_store.storage import FileTooLargeError, sanitize_filename, save_stream
from file_store.util import new_id

router = APIRouter(tags=["artifacts"])


def _artifact_out(record: ArtifactRecord) -> ArtifactOut:
    return ArtifactOut(
        artifact_id=record.id,
        filename=record.filename,
        content_type=record.content_type,
        size=record.size,
        sha256=record.sha256,
        created_at=record.created_at,
    )


@router.post(
    "/internal/artifacts",
    response_model=ArtifactOut,
    status_code=201,
    summary="Сохранить файл",
)
def upload_artifact(
    request: Request, file: Annotated[UploadFile, File(description="Файл со сдачей")]
) -> ArtifactOut:
    settings: Settings = request.app.state.settings
    artifacts: ArtifactRepository = request.app.state.artifacts
    artifact_id = new_id()
    filename = sanitize_filename(file.filename)
    try:
        size, sha256 = save_stream(
            file.file, settings.files_dir / artifact_id, settings.max_upload_bytes
        )
    except FileTooLargeError as exc:
        raise ApiError(
            413,
            "FILE_TOO_LARGE",
            f"Файл больше лимита {settings.max_upload_bytes} байт",
        ) from exc
    record = artifacts.add(
        artifact_id,
        filename,
        file.content_type or "application/octet-stream",
        size,
        sha256,
    )
    return _artifact_out(record)


@router.get(
    "/internal/artifacts/{artifact_id}",
    response_model=ArtifactOut,
    summary="Метаданные файла",
)
def get_artifact(request: Request, artifact_id: str) -> ArtifactOut:
    record: ArtifactRecord | None = request.app.state.artifacts.get(artifact_id)
    if record is None:
        raise ApiError(404, "ARTIFACT_NOT_FOUND", f"Файл {artifact_id} не найден")
    return _artifact_out(record)


@router.get(
    "/internal/artifacts/{artifact_id}/content",
    response_class=FileResponse,
    summary="Выдать содержимое файла",
)
def download_artifact(request: Request, artifact_id: str) -> FileResponse:
    settings: Settings = request.app.state.settings
    record: ArtifactRecord | None = request.app.state.artifacts.get(artifact_id)
    if record is None:
        raise ApiError(404, "ARTIFACT_NOT_FOUND", f"Файл {artifact_id} не найден")
    return FileResponse(
        settings.files_dir / record.id,
        media_type="application/octet-stream",
        filename=record.filename,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/health", tags=["service"], summary="Проверка живости")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "file-store"}
