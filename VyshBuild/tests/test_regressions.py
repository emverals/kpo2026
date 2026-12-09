"""Регрессии по замечаниям критика: сдачи после 200, package.json не-объект, опасные пути в архиве."""

from __future__ import annotations

import io
import tarfile
import zipfile
from collections import Counter

import httpx
import pytest
from fastapi.testclient import TestClient

from file_analysis.heuristics import analyze_artifact
from file_analysis.main import create_app as create_analysis_app
from gateway.schemas import STATUS_LABELS
from tests.helpers import (
    UpstreamMock,
    client_for,
    gateway_client,
    make_tar_gz,
    make_zip,
)

SAFE_FILES = {
    "main.py": "print(1)\n\nif __name__ == '__main__':\n    print(2)\n",
    "requirements.txt": "requests\n",
}
STATUSES = ("success", "failed", "stored", "store_failed", "analysis_failed")
SEEDED = 205
ROW_MARKER = '<span class="badge '
REQUEST = {
    "submission_id": "s-1",
    "artifact_id": "a-1",
    "filename": "js.zip",
    "student": "Иванов Иван",
    "assignment": "hw-1",
}


def seed(client: TestClient, count: int, assignment: str) -> dict[str, str]:
    """Создаёт сдачи с разными статусами прямо в реестре и возвращает {id: статус}."""
    repo = client.app.state.submissions
    seeded: dict[str, str] = {}
    for index in range(count):
        record = repo.add(f"{assignment}-student-{index:04d}", assignment, "main.py")
        status = STATUSES[index % len(STATUSES)]
        if status == "stored":
            repo.attach_artifact(record.id, "a-1")
        elif status in ("success", "failed"):
            repo.attach_report(record.id, "r-1", status, status == "success")
        else:
            repo.mark_failed(record.id, status, "UPSTREAM", "сервис недоступен")
        seeded[record.id] = status
    return seeded


def checks_by_id(filename: str, data: bytes) -> dict[str, dict]:
    return {
        check["id"]: check
        for check in analyze_artifact(filename, data).to_dict()["checks"]
    }


def make_tar_gz_with_symlink(name: str, target: str, files: dict) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        link = tarfile.TarInfo(name)
        link.type = tarfile.SYMTYPE
        link.linkname = target
        archive.addfile(link)
        for file_name, content in files.items():
            info = tarfile.TarInfo(file_name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content.encode()))
    return buffer.getvalue()


def test_reports_and_summary_cover_every_submission_after_200(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        seeded = seed(client, SEEDED, "hw-1")
        body = client.get("/assignments/hw-1/reports").json()
        summary = client.get("/assignments/hw-1/summary").json()
    expected = Counter(seeded.values())
    assert body["total"] == SEEDED
    assert {item["submission_id"]: item["status"] for item in body["reports"]} == seeded
    assert summary["total"] == SEEDED
    assert (
        summary["success"],
        summary["failed"],
        summary["pending"],
        summary["store_failed"],
        summary["analysis_failed"],
    ) == (
        expected["success"],
        expected["failed"],
        expected["stored"] + expected["received"],
        expected["store_failed"],
        expected["analysis_failed"],
    )


def test_dashboards_render_every_submission_with_its_status(gateway_settings):
    with gateway_client(gateway_settings, UpstreamMock(), UpstreamMock()) as client:
        seed(client, SEEDED, "hw-1")
        seed(client, 103, "hw-2")
        assignment_page = client.get("/assignments/hw-1/dashboard")
        common_page = client.get("/dashboard")
    assert assignment_page.status_code == common_page.status_code == 200
    assert assignment_page.text.count(ROW_MARKER) == SEEDED
    assert common_page.text.count(ROW_MARKER) == SEEDED + 103
    assert "hw-1-student-0000" in assignment_page.text
    assert "hw-2-student-0000" not in assignment_page.text
    assert "hw-1-student-0000" in common_page.text
    assert "hw-2-student-0102" in common_page.text
    assert all(STATUS_LABELS[status] in assignment_page.text for status in STATUSES)


@pytest.mark.parametrize("content", ["[]", "null", '"main"', "42", "true"])
def test_non_object_package_json_is_reported_not_crashed(content):
    data = make_zip({"package.json": content, "index.js": "console.log(1)\n"})
    result = analyze_artifact("js.zip", data)
    checks = {check.id: check for check in result.checks}
    assert result.success is False
    assert result.language.name == "javascript"
    assert checks["build_descriptor"].status == "failed"
    assert "объект" in checks["build_descriptor"].detail
    assert checks["entry_point"].status == "passed"
    assert result.summary.startswith("Проверка не пройдена")


@pytest.fixture
def analysis_of(analysis_settings):
    """Открывает клиент к Analysis, у которого Store отдаёт заданный архив."""

    def _open(data: bytes):
        def handle(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/internal/artifacts/a-1/content":
                return httpx.Response(200, content=data, request=request)
            return httpx.Response(
                404,
                json={"error": {"code": "ARTIFACT_NOT_FOUND", "message": "нет файла"}},
                request=request,
            )

        upstream = UpstreamMock()
        upstream.transport = httpx.MockTransport(handle)
        return client_for(
            create_analysis_app(analysis_settings, store_transport=upstream.transport)
        )

    return _open


def test_non_object_package_json_produces_report_over_http(analysis_of):
    data = make_zip({"package.json": "[]", "index.js": "console.log(1)\n"})
    with analysis_of(data) as client:
        response = client.post("/internal/reports", json=REQUEST)
    assert response.status_code == 201
    report = response.json()
    assert report["status"] == "failed"
    assert "объект" in checks_by_id("js.zip", data)["build_descriptor"]["detail"]


@pytest.mark.parametrize(
    ("member", "expected"),
    [
        ({"/etc/passwd": "root"}, "/etc/passwd"),
        ({"\\Windows\\win.ini": "[windows]"}, "/Windows/win.ini"),
        ({"node_modules/../../etc/passwd": "root"}, "node_modules/../../etc/passwd"),
    ],
    ids=["absolute", "windows-absolute", "junk-with-traversal"],
)
def test_unsafe_member_names_are_flagged(member, expected):
    checks = checks_by_id("evil.zip", make_zip({**SAFE_FILES, **member}))
    assert checks["safe_paths"]["status"] == "failed"
    assert expected in checks["safe_paths"]["detail"]


def test_unsafe_non_file_members_are_not_filtered_out():
    zip_checks = checks_by_id("evil.zip", make_zip({**SAFE_FILES, "/etc/evil/": ""}))
    tar_checks = checks_by_id(
        "evil.tar.gz",
        make_tar_gz_with_symlink("../../etc/passwd", "/etc/passwd", SAFE_FILES),
    )
    assert zip_checks["safe_paths"]["status"] == "failed"
    assert "/etc/evil/" in zip_checks["safe_paths"]["detail"]
    assert tar_checks["safe_paths"]["status"] == "failed"
    assert "../../etc/passwd" in tar_checks["safe_paths"]["detail"]


def test_archive_is_never_extracted_to_disk(monkeypatch):
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("архив не должен распаковываться на диск")

    for owner, name in (
        (zipfile.ZipFile, "extract"),
        (zipfile.ZipFile, "extractall"),
        (tarfile.TarFile, "extract"),
        (tarfile.TarFile, "extractall"),
    ):
        monkeypatch.setattr(owner, name, forbidden)
    evil = make_zip({**SAFE_FILES, "../../etc/passwd": "root"})
    assert analyze_artifact("evil.zip", evil).success is False
    assert analyze_artifact("hw.tar.gz", make_tar_gz(SAFE_FILES)).success is True
