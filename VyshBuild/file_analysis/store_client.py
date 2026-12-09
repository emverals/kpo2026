"""Клиент к File Store: Analysis сам забирает артефакт по HTTP, общего диска у сервисов нет."""

from __future__ import annotations

import httpx


class StoreUnavailableError(Exception):
    """Store не отвечает или отвечает ошибкой."""


class ArtifactNotFoundError(Exception):
    """Store отвечает, что файла нет."""


class ArtifactTooLargeError(Exception):
    """Файл больше лимита, который Analysis готов читать в память."""


class StoreClient:
    def __init__(
        self,
        base_url: str,
        timeout: httpx.Timeout,
        max_bytes: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.transport = transport

    def download(self, artifact_id: str) -> bytes:
        try:
            # trust_env=False: вызов идёт напрямую к Store, прокси из переменных окружения не используются
            with httpx.Client(
                base_url=self.base_url,
                timeout=self.timeout,
                transport=self.transport,
                trust_env=False,
            ) as client:
                response = client.get(f"/internal/artifacts/{artifact_id}/content")
        except httpx.TimeoutException as exc:
            raise StoreUnavailableError(
                "Store не отдал файл за отведённое время"
            ) from exc
        except httpx.TransportError as exc:
            raise StoreUnavailableError("Store недоступен") from exc
        if response.status_code == 404:
            raise ArtifactNotFoundError(artifact_id)
        if response.status_code >= 400:
            raise StoreUnavailableError(
                f"Store ответил статусом {response.status_code}"
            )
        if len(response.content) > self.max_bytes:
            raise ArtifactTooLargeError(len(response.content))
        return response.content
