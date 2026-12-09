"""Точка входа File Store: фабрика приложения и объект app для uvicorn."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from file_store.config import Settings
from file_store.db import init_db
from file_store.errors import (
    ApiError,
    api_error_handler,
    unhandled_error_handler,
    validation_error_handler,
)
from file_store.repository import ArtifactRepository
from file_store.routes import router

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Iterator[None]:
        init_db(settings.db_path)
        settings.files_dir.mkdir(parents=True, exist_ok=True)
        yield

    app = FastAPI(
        title="VyshBuild File Store",
        version="1.0.0",
        description="Внутренний сервис хранения файлов сдач. Публично доступен только через API Gateway.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.artifacts = ArtifactRepository(settings.db_path)
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
    app.include_router(router)
    return app


app = create_app()
