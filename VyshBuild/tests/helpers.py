"""Вспомогательный код тестов: сборка архивов в памяти, поддельные сервисы и запуск приложений без сети."""

from __future__ import annotations

import asyncio
import io
import tarfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from gateway.config import Settings as GatewaySettings
from gateway.main import create_app as create_gateway_app

Files = dict[str, bytes | str]


def make_zip(files: Files) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def make_tar_gz(files: Files) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content in files.items():
            data = content.encode() if isinstance(content, str) else content
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class SyncASGITransport(httpx.BaseTransport):
    """Отдаёт запрос настоящему ASGI-приложению в том же процессе, как если бы оно слушало порт."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        body = request.read()
        url = request.url
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": request.method,
            "scheme": url.scheme,
            "path": url.path,
            "raw_path": url.raw_path.split(b"?")[0],
            "query_string": url.query,
            "root_path": "",
            # ASGI требует имена заголовков в нижнем регистре, как это делает uvicorn
            "headers": [(name.lower(), value) for name, value in request.headers.raw],
        }
        started: list[tuple[int, list[tuple[bytes, bytes]]]] = []
        chunks: list[bytes] = []

        async def run() -> bytes:
            received = False

            async def receive() -> dict[str, Any]:
                nonlocal received
                if not received:
                    received = True
                    return {"type": "http.request", "body": body, "more_body": False}
                # Клиент не отключается: ждём, пока приложение не закончит ответ и не отменит этот await
                await asyncio.Event().wait()
                return {"type": "http.disconnect"}

            async def send(message: dict[str, Any]) -> None:
                if message["type"] == "http.response.start":
                    started.append((message["status"], message.get("headers", [])))
                elif message["type"] == "http.response.body":
                    chunks.append(message.get("body", b""))

            await self.app(scope, receive, send)
            return b"".join(chunks)

        content = asyncio.run(run())
        status, headers = started[0]
        return httpx.Response(status, headers=headers, content=content, request=request)


@contextmanager
def client_for(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@contextmanager
def gateway_client(
    settings: GatewaySettings,
    store: httpx.BaseTransport | UpstreamMock | None = None,
    analysis: httpx.BaseTransport | UpstreamMock | None = None,
) -> Iterator[TestClient]:
    store_transport = store.transport if isinstance(store, UpstreamMock) else store
    analysis_transport = (
        analysis.transport if isinstance(analysis, UpstreamMock) else analysis
    )
    app = create_gateway_app(
        settings, store_transport=store_transport, analysis_transport=analysis_transport
    )
    with client_for(app) as client:
        yield client


ARTIFACT = {
    "artifact_id": "a-1",
    "filename": "ok.zip",
    "content_type": "application/zip",
    "size": 8,
    "sha256": "ab" * 32,
    "created_at": "2026-12-07T19:00:00+00:00",
}
ARTIFACT_BYTES = b"zip-bytes"


def fake_report(
    success: bool = True, student: str = "Иванов Иван", assignment: str = "hw-1"
) -> dict[str, Any]:
    return {
        "report_id": "r-1",
        "submission_id": "s-1",
        "artifact_id": "a-1",
        "student": student,
        "assignment": assignment,
        "filename": "ok.zip",
        "created_at": "2026-12-07T19:00:00+00:00",
        "status": "success" if success else "failed",
        "success": success,
        "language": "python",
        "language_label": "Python",
        "summary": "Похоже на собираемый проект."
        if success
        else "Проверка не пройдена.",
        "checks": [
            {
                "id": "file_not_empty",
                "title": "Файл не пустой",
                "status": "passed",
                "required": True,
                "detail": "Размер файла 1.0 КБ",
            },
            {
                "id": "archive_valid",
                "title": "Архив открывается",
                "status": "skipped",
                "required": True,
                "detail": "Файл не является архивом",
            },
        ],
        "stats": {
            "size_bytes": 1024,
            "size_human": "1.0 КБ",
            "kind": "single",
            "format": "plain",
            "files_total": 1,
            "source_files": 1,
            "top_extensions": {},
        },
    }


class UpstreamMock:
    """Заменяет Store или Analysis на уровне HTTP: умеет падать, таймаутить и отвечать как настоящий сервис."""

    def __init__(self, mode: str = "ok", report: dict[str, Any] | None = None) -> None:
        self.mode = mode
        self.report = report or fake_report()
        self.requests: list[httpx.Request] = []
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.mode == "down":
            raise httpx.ConnectError("Connection refused", request=request)
        if self.mode == "timeout":
            raise httpx.ReadTimeout("read timed out", request=request)
        if self.mode == "http500":
            return httpx.Response(
                500,
                json={"error": {"code": "INTERNAL_ERROR", "message": "упал"}},
                request=request,
            )
        if self.mode == "too_large":
            return httpx.Response(
                413,
                json={
                    "error": {"code": "FILE_TOO_LARGE", "message": "Файл больше лимита"}
                },
                request=request,
            )
        if self.mode == "no_artifact":
            return httpx.Response(
                503,
                json={
                    "error": {
                        "code": "ARTIFACT_FETCH_FAILED",
                        "message": "Analysis не получил файл от Store",
                    }
                },
                request=request,
            )
        if self.mode == "garbage":
            return httpx.Response(200, text="not json", request=request)
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"}, request=request)
        if request.method == "POST" and path == "/internal/artifacts":
            return httpx.Response(201, json=ARTIFACT, request=request)
        if request.method == "POST" and path == "/internal/reports":
            return httpx.Response(201, json=self.report, request=request)
        if path == "/internal/artifacts/a-1/content":
            return httpx.Response(
                200,
                content=ARTIFACT_BYTES,
                headers={
                    "content-type": "application/octet-stream",
                    "content-disposition": 'attachment; filename="ok.zip"',
                },
                request=request,
            )
        if path == "/internal/artifacts/a-1":
            return httpx.Response(200, json=ARTIFACT, request=request)
        if path == "/internal/reports/r-1":
            return httpx.Response(200, json=self.report, request=request)
        return httpx.Response(
            404,
            json={"error": {"code": "NOT_FOUND", "message": "нет такого объекта"}},
            request=request,
        )


def submit(
    client: TestClient,
    student: str = "Иванов Иван",
    assignment: str = "hw-1",
    content: bytes = b"print(1)",
    filename: str = "main.py",
):
    return client.post(
        "/submissions",
        data={"student": student, "assignment": assignment},
        files={"file": (filename, content, "text/plain")},
    )
