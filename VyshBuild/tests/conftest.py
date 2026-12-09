"""Фикстуры: настройки сервисов во временный каталог и приложения для тестов."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from file_analysis.config import Settings as AnalysisSettings
from file_analysis.main import create_app as create_analysis_app
from file_store.config import Settings as StoreSettings
from file_store.main import create_app as create_store_app
from gateway.config import Settings as GatewaySettings
from tests.helpers import client_for

MIB = 1024 * 1024


@pytest.fixture
def store_settings(tmp_path) -> StoreSettings:
    return StoreSettings(
        db_path=tmp_path / "store" / "store.db",
        files_dir=tmp_path / "store" / "files",
        max_upload_bytes=MIB,
    )


@pytest.fixture
def analysis_settings(tmp_path) -> AnalysisSettings:
    return AnalysisSettings(
        db_path=tmp_path / "analysis" / "reports.db",
        store_url="http://file-store:8000",
        connect_timeout=3,
        read_timeout=20,
        max_download_bytes=64 * MIB,
    )


@pytest.fixture
def gateway_settings(tmp_path) -> GatewaySettings:
    return GatewaySettings(
        db_path=tmp_path / "gateway" / "gateway.db",
        store_url="http://file-store:8000",
        analysis_url="http://file-analysis:8000",
        connect_timeout=3,
        store_read_timeout=5,
        analysis_read_timeout=5,
        health_timeout=2,
        max_upload_bytes=MIB,
    )


@pytest.fixture
def store_client(store_settings) -> Iterator[TestClient]:
    with client_for(create_store_app(store_settings)) as client:
        yield client


@pytest.fixture
def analysis_app(analysis_settings):
    return create_analysis_app(analysis_settings)
