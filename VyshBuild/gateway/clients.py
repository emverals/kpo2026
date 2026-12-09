"""Синхронные HTTP-клиенты к Store и Analysis с конечными таймаутами.

Любой исход вызова превращается здесь в ServiceError с готовым HTTP-статусом, кодом и текстом,
поэтому обработчики Gateway работают по одной схеме: поймать ServiceError и вернуть его клиенту.
"""

from __future__ import annotations

from typing import Any

import httpx


class ServiceError(Exception):
    """Сервис недоступен, не успел или ответил ошибкой. Поля уже готовы для ответа клиенту."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        upstream_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.upstream_status = upstream_status


def parse_error_body(response: httpx.Response) -> tuple[str | None, str | None]:
    """Достаёт code и message из ответа сервиса в едином формате {error: {code, message}}."""
    try:
        error = response.json().get("error")
    except ValueError:
        return None, None
    if not isinstance(error, dict):
        return None, None
    code, message = error.get("code"), error.get("message")
    return (
        (code, message)
        if isinstance(code, str) and isinstance(message, str)
        else (None, None)
    )


class UpstreamClient:
    service: str = "SERVICE"
    label: str = "Сервис"

    def __init__(
        self,
        base_url: str,
        timeout: httpx.Timeout,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            # trust_env=False: вызов идёт напрямую к сервису, прокси из переменных окружения не используются
            with httpx.Client(
                base_url=self.base_url,
                timeout=self.timeout,
                transport=self.transport,
                trust_env=False,
            ) as client:
                response = client.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise ServiceError(
                503,
                f"{self.service}_TIMEOUT",
                f"{self.label} не ответил за {self.timeout.read:g} с",
            ) from exc
        except httpx.TransportError as exc:
            raise ServiceError(
                503, f"{self.service}_UNAVAILABLE", f"{self.label} недоступен"
            ) from exc
        if response.status_code >= 500:
            code, message = parse_error_body(response)
            raise ServiceError(
                503,
                code or f"{self.service}_UNAVAILABLE",
                message or f"{self.label} ответил ошибкой {response.status_code}",
                response.status_code,
            )
        if response.status_code >= 400:
            code, message = parse_error_body(response)
            raise ServiceError(
                response.status_code,
                code or "UPSTREAM_ERROR",
                message or f"{self.label} отклонил запрос",
                response.status_code,
            )
        return response

    def json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = self.request(method, path, **kwargs)
        try:
            body = response.json()
        except ValueError as exc:
            raise ServiceError(
                502, "UPSTREAM_BAD_RESPONSE", f"{self.label} вернул ответ не в JSON"
            ) from exc
        if not isinstance(body, dict):
            raise ServiceError(
                502, "UPSTREAM_BAD_RESPONSE", f"{self.label} вернул JSON не объектом"
            )
        return body


class StoreClient(UpstreamClient):
    service = "STORE"
    label = "Сервис хранения файлов"

    def upload(
        self, filename: str, content: bytes, content_type: str
    ) -> dict[str, Any]:
        return self.json(
            "POST",
            "/internal/artifacts",
            files={"file": (filename, content, content_type)},
        )

    def metadata(self, artifact_id: str) -> dict[str, Any]:
        return self.json("GET", f"/internal/artifacts/{artifact_id}")

    def content(self, artifact_id: str) -> httpx.Response:
        return self.request("GET", f"/internal/artifacts/{artifact_id}/content")


class AnalysisClient(UpstreamClient):
    service = "ANALYSIS"
    label = "Сервис анализа"

    def create_report(self, payload: dict[str, str]) -> dict[str, Any]:
        return self.json("POST", "/internal/reports", json=payload)

    def get_report(self, report_id: str) -> dict[str, Any]:
        return self.json("GET", f"/internal/reports/{report_id}")
