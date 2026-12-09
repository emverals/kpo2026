"""Точка входа API Gateway.

Фабрика приложения, middleware лимита тела запроса, здоровье зависимостей и Swagger UI без внешнего CDN.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi_offline import FastAPIOffline

from gateway.clients import AnalysisClient, ServiceError, StoreClient
from gateway.config import Settings
from gateway.db import init_db
from gateway.errors import (
    ApiError,
    api_error_handler,
    error_body,
    unhandled_error_handler,
    validation_error_handler,
)
from gateway.repository import SubmissionRepository
from gateway.routes import router as api_router
from gateway.schemas import HealthOut
from gateway.views import create_templates
from gateway.views import router as views_router

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)

MULTIPART_OVERHEAD_BYTES = 64 * 1024


def create_app(
    settings: Settings | None = None,
    store_transport: httpx.BaseTransport | None = None,
    analysis_transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Iterator[None]:
        init_db(settings.db_path)
        yield

    # Штатные /docs и /redoc тянут скрипты, стили, favicon и шрифты с внешнего CDN и пусты без сети;
    # Swagger UI отдаёт FastAPIOffline из установленного пакета fastapi-offline. ReDoc отключён:
    # его сборка всё равно запрашивает логотип с cdn.redoc.ly
    app = FastAPIOffline(
        title="VyshBuild API Gateway",
        version="1.0.0",
        description=(
            "Единственный публичный вход системы приёма домашних работ. Шлюз регистрирует сдачу, "
            "синхронно сохраняет файл в File Store, затем синхронно запускает проверку в File Analysis "
            "и возвращает отчёт. Внутренние сервисы наружу не публикуются."
        ),
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.submissions = SubmissionRepository(settings.db_path)
    app.state.store = StoreClient(
        settings.store_url,
        httpx.Timeout(settings.store_read_timeout, connect=settings.connect_timeout),
        store_transport,
    )
    app.state.analysis = AnalysisClient(
        settings.analysis_url,
        httpx.Timeout(settings.analysis_read_timeout, connect=settings.connect_timeout),
        analysis_transport,
    )
    app.state.templates = create_templates()

    @app.middleware("http")
    async def reject_oversized_uploads(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Отклоняем слишком большое тело до чтения multipart, чтобы не принимать гигабайты
        if request.method == "POST" and request.url.path == "/submissions":
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                length = 0
            if length > settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES:
                return JSONResponse(
                    status_code=413,
                    content=error_body(
                        "FILE_TOO_LARGE",
                        f"Тело запроса больше лимита {settings.max_upload_bytes} байт",
                    ),
                )
        return await call_next(request)

    @app.get(
        "/health",
        response_model=HealthOut,
        tags=["service"],
        summary="Живость шлюза и доступность сервисов",
    )
    def health(request: Request) -> HealthOut:
        dependencies: dict[str, str] = {}
        for name, client in (
            ("store", app.state.store),
            ("analysis", app.state.analysis),
        ):
            try:
                client.request("GET", "/health", timeout=settings.health_timeout)
            except ServiceError as err:
                dependencies[name] = f"down ({err.code})"
            else:
                dependencies[name] = "up"
        return HealthOut(status="ok", service="gateway", dependencies=dependencies)

    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
    app.include_router(api_router)
    app.include_router(views_router)
    return app


app = create_app()
