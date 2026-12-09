"""Точка входа File Analysis: фабрика приложения и объект app для uvicorn."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from file_analysis.config import Settings
from file_analysis.db import init_db
from file_analysis.errors import (
    ApiError,
    api_error_handler,
    unhandled_error_handler,
    validation_error_handler,
)
from file_analysis.repository import ReportRepository
from file_analysis.routes import router
from file_analysis.store_client import StoreClient

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)


def create_app(
    settings: Settings | None = None, store_transport: httpx.BaseTransport | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Iterator[None]:
        init_db(settings.db_path)
        yield

    timeout = httpx.Timeout(settings.read_timeout, connect=settings.connect_timeout)
    app = FastAPI(
        title="VyshBuild File Analysis",
        version="1.0.0",
        description="Внутренний сервис проверки сдач на собираемость. Публично доступен только через API Gateway.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.reports = ReportRepository(settings.db_path)
    app.state.store = StoreClient(
        settings.store_url, timeout, settings.max_download_bytes, store_transport
    )
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
    app.include_router(router)
    return app


app = create_app()
