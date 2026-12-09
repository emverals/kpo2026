"""Чтение артефакта без распаковки на диск: архив превращается в список виртуальных файлов в памяти.

Архив никуда не распаковывается: содержимое нужных членов читается напрямую из архива в памяти,
поэтому опасные пути и архивные бомбы не могут навредить сервису, а проверяются как признак
плохой сдачи.
"""

from __future__ import annotations

import io
import re
import tarfile
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial

MAX_ENTRIES = 5000
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_SCAN_BYTES = 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MIN_SUSPICIOUS_SIZE = 1024 * 1024

SUPPORTED_TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz")
UNSUPPORTED_ARCHIVE_SUFFIXES = (".rar", ".7z", ".gz", ".bz2", ".xz")
JUNK_PREFIXES = (
    "__MACOSX/",
    ".git/",
    ".venv/",
    "venv/",
    "node_modules/",
    "__pycache__/",
    ".idea/",
    "build/",
    "dist/",
    "target/",
)
JUNK_FILENAMES = (".DS_Store",)
WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")
READ_ERRORS = (
    OSError,
    RuntimeError,
    ValueError,
    EOFError,
    NotImplementedError,
    zipfile.BadZipFile,
    tarfile.TarError,
)


class ArchiveError(Exception):
    """Архив не удалось открыть или он превышает безопасные пределы."""


@dataclass(frozen=True)
class VirtualFile:
    name: str
    size: int
    reader: Callable[[], bytes] | None = None

    def read_bytes(self) -> bytes | None:
        """Возвращает содержимое небольшого файла или None, если файл большой или не читается."""
        if self.reader is None or self.size > MAX_SCAN_BYTES:
            return None
        try:
            return self.reader()[:MAX_SCAN_BYTES]
        except READ_ERRORS:
            return None


@dataclass(frozen=True)
class ArtifactInfo:
    kind: str
    format: str
    entries: int
    suspicious_paths: tuple[str, ...] = ()


def normalize_name(name: str) -> str:
    name = name.replace("\\", "/").lstrip("/")
    while name.startswith("./"):
        name = name[2:]
    return name


def is_junk(name: str) -> bool:
    lowered = name.lower()
    return lowered in JUNK_FILENAMES or any(
        lowered.startswith(prefix) for prefix in JUNK_PREFIXES
    )


def is_suspicious(name: str) -> bool:
    """Принимает исходное имя члена архива: normalize_name срезает ведущие слэши, вызывать до неё."""
    name = name.replace("\\", "/")
    return (
        ".." in name.split("/")
        or name.startswith("/")
        or bool(WINDOWS_DRIVE.match(name))
    )


def list_artifact_files(
    filename: str, data: bytes
) -> tuple[list[VirtualFile], ArtifactInfo]:
    """Открывает артефакт и возвращает его файлы. Для архива Raise ArchiveError, если он не читается."""
    lowered = filename.lower()
    if lowered.endswith(".zip"):
        return _list_zip(data)
    if lowered.endswith(SUPPORTED_TAR_SUFFIXES):
        return _list_tar(data)
    if lowered.endswith(UNSUPPORTED_ARCHIVE_SUFFIXES):
        raise ArchiveError(
            "формат архива не поддерживается, упакуйте работу в .zip или .tar.gz"
        )
    return [
        VirtualFile(normalize_name(filename), len(data), reader=lambda: data)
    ], ArtifactInfo("single", "plain", 1)


def _check_limits(sizes: list[tuple[int, int]]) -> None:
    if len(sizes) > MAX_ENTRIES:
        raise ArchiveError(f"в архиве больше {MAX_ENTRIES} файлов")
    if sum(size for size, _ in sizes) > MAX_UNPACKED_BYTES:
        raise ArchiveError(
            f"распакованный архив больше {MAX_UNPACKED_BYTES // (1024 * 1024)} МБ"
        )
    for size, packed in sizes:
        if (
            size > MIN_SUSPICIOUS_SIZE
            and packed > 0
            and size / packed > MAX_COMPRESSION_RATIO
        ):
            raise ArchiveError("подозрение на архивную бомбу: степень сжатия выше 100")


def _collect(
    archive_format: str,
    members: list[tuple[str, int, Callable[[], bytes]]],
    non_file_names: Iterable[str] = (),
) -> tuple[list[VirtualFile], ArtifactInfo]:
    # Опасные пути ищем в исходных именах всех членов, до normalize_name и отбраковки мусора:
    # нормализация срезает ведущие слэши, а путь вида node_modules/../../x пропускается как мусор
    suspicious = [
        name.replace("\\", "/")
        for name in (*non_file_names, *(member[0] for member in members))
        if is_suspicious(name)
    ]
    files: list[VirtualFile] = []
    for raw_name, size, reader in members:
        name = normalize_name(raw_name)
        if not is_junk(name):
            files.append(VirtualFile(name, size, reader=reader))
    info = ArtifactInfo(
        "archive", archive_format, len(files), suspicious_paths=tuple(suspicious)
    )
    return files, info


def _list_zip(data: bytes) -> tuple[list[VirtualFile], ArtifactInfo]:
    buffer = io.BytesIO(data)
    try:
        archive = zipfile.ZipFile(buffer)
    except (zipfile.BadZipFile, OSError, ValueError, EOFError) as exc:
        raise ArchiveError("ZIP-архив повреждён или защищён паролем") from exc
    try:
        all_infos = archive.infolist()
        infos = [info for info in all_infos if not info.is_dir()]
        _check_limits([(info.file_size, info.compress_size) for info in infos])
        if any(info.flag_bits & 0x1 for info in infos):
            raise ArchiveError("ZIP-архив защищён паролем")
        if not infos:
            raise ArchiveError("архив пуст")
        members = [
            (info.filename, info.file_size, partial(_read_zip_member, archive, info))
            for info in infos
        ]
    except (
        zipfile.BadZipFile,
        OSError,
        ValueError,
        EOFError,
        NotImplementedError,
    ) as exc:
        raise ArchiveError("ZIP-архив повреждён") from exc
    return _collect(
        "zip", members, [info.filename for info in all_infos if info.is_dir()]
    )


def _read_zip_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    with archive.open(info) as member:
        return member.read(MAX_SCAN_BYTES + 1)


def _list_tar(data: bytes) -> tuple[list[VirtualFile], ArtifactInfo]:
    buffer = io.BytesIO(data)
    try:
        archive = tarfile.open(fileobj=buffer, mode="r:*")
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ArchiveError(
            "TAR-архив повреждён или создан в нечитаемом формате"
        ) from exc
    try:
        all_members = archive.getmembers()
        members_meta = [member for member in all_members if member.isfile()]
        _check_limits([(member.size, 0) for member in members_meta])
        if not members_meta:
            raise ArchiveError("архив пуст")
        members = [
            (member.name, member.size, partial(_read_tar_member, archive, member))
            for member in members_meta
        ]
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ArchiveError("TAR-архив повреждён") from exc
    return _collect(
        "tar", members, [member.name for member in all_members if not member.isfile()]
    )


def _read_tar_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    stream = archive.extractfile(member)
    if stream is None:
        raise OSError(f"член архива {member.name} недоступен для чтения")
    with stream:
        return stream.read(MAX_SCAN_BYTES + 1)
