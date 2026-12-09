"""Swagger UI шлюза не зависит от внешней сети: скрипты, стили, favicon и спецификация отдаются локально."""

from __future__ import annotations

import json
import re

from tests.helpers import UpstreamMock, gateway_client

EXTERNAL_URL = re.compile(r"https?://")
ASSET_TYPES = {"js": "javascript", "css": "text/css", "png": "image/png"}
# Методы, для которых Swagger UI показывает Try it out, если supportedSubmitMethods не задан
SWAGGER_DEFAULT_SUBMIT_METHODS = {
    "get",
    "put",
    "post",
    "delete",
    "options",
    "head",
    "patch",
    "trace",
}


def test_docs_page_uses_only_local_assets(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        page = client.get("/docs")
        assert page.status_code == 200
        assert page.headers["content-type"].startswith("text/html")
        # Внешний адрес в странице означает пустой UI без сети
        assert not EXTERNAL_URL.search(page.text)

        # Скрипт, стиль и favicon: все ресурсы страницы, каждый корневой и отдаётся шлюзом
        urls = re.findall(r'(?:src|href)="([^"]+)"', page.text)
        assert len(urls) == 3
        for url in urls:
            assert url.startswith("/") and not url.startswith("//")
            asset = client.get(url)
            assert asset.status_code == 200
            assert ASSET_TYPES[url.rsplit(".", 1)[-1]] in asset.headers["content-type"]


def test_served_swagger_ui_supports_openapi31(gateway_settings):
    # FastAPI отдаёт схему OpenAPI 3.1, Swagger UI младше 5 её не отображает
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        html = client.get("/docs").text
        script_url = re.search(r'<script src="([^"]+)"', html).group(1)
        bundle = client.get(script_url).text
        assert client.get("/openapi.json").json()["openapi"] == "3.1.0"
    major = int(re.search(r'PACKAGE_VERSION:"(\d+)\.', bundle).group(1))
    assert major >= 5


def test_try_it_out_is_allowed_for_every_operation(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        html = client.get("/docs").text
        spec_url = re.search(r"url:\s*'([^']+)'", html).group(1)
        paths = client.get(spec_url).json()["paths"]

    # Swagger UI прячет Try it out у операций, чей метод не входит в supportedSubmitMethods;
    # параметр не задан: действует список Swagger UI по умолчанию
    match = re.search(r'"supportedSubmitMethods":\s*(\[[^\]]*\])', html)
    allowed = (
        set(json.loads(match.group(1))) if match else SWAGGER_DEFAULT_SUBMIT_METHODS
    )
    assert {method for operations in paths.values() for method in operations} <= allowed


def test_redoc_with_cdn_resources_is_not_published(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        assert client.get("/redoc").status_code == 404
