"""Отдельные проверки артефакта. Каждая возвращает (status, detail), где status: passed | failed | warning | skipped."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Literal

from file_analysis.archive import ArtifactInfo, VirtualFile
from file_analysis.languages import (
    UNKNOWN_LANGUAGE,
    LanguageSpec,
    count_sources,
    extension,
    find_descriptor,
)
from file_analysis.rules import (
    describe_language,
    entry_point_hint,
    find_entry_point,
    validate_descriptor,
)

CheckStatus = Literal["passed", "failed", "warning", "skipped"]


@dataclass(frozen=True)
class CheckResult:
    id: str
    title: str
    status: CheckStatus
    required: bool
    detail: str


@dataclass(frozen=True)
class AnalysisContext:
    data: bytes
    info: ArtifactInfo
    files: list[VirtualFile]
    language: LanguageSpec
    archive_error: str | None


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} Б"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} КБ"
    return f"{size / (1024 * 1024):.1f} МБ"


def _describe_contents(files: list[VirtualFile]) -> str:
    if not files:
        return "внутри нет файлов"
    names = ", ".join(file.name.rsplit("/", 1)[-1] for file in files[:5])
    suffix = f" и ещё {len(files) - 5}" if len(files) > 5 else ""
    return f"внутри: {names}{suffix}"


def check_not_empty(context: AnalysisContext) -> tuple[CheckStatus, str]:
    size = len(context.data)
    return (
        ("passed", f"Размер файла {format_size(size)}")
        if size > 0
        else ("failed", "Файл пустой (0 байт)")
    )


def check_archive(context: AnalysisContext) -> tuple[CheckStatus, str]:
    if context.archive_error:
        return "failed", sentence(context.archive_error)
    if context.info.kind != "archive":
        return "skipped", "Файл не является архивом"
    return (
        "passed",
        f"{context.info.format.upper()} открывается, файлов внутри: {context.info.entries}",
    )


def check_safe_paths(context: AnalysisContext) -> tuple[CheckStatus, str]:
    if context.info.kind != "archive":
        return "skipped", "Файл не является архивом"
    if context.info.suspicious_paths:
        return "failed", "Опасные пути в архиве: " + ", ".join(
            context.info.suspicious_paths[:3]
        )
    return "passed", "Путей с .. и абсолютных путей нет"


def check_source_code(context: AnalysisContext) -> tuple[CheckStatus, str]:
    if context.archive_error:
        return "skipped", "Архив не открылся, проверка невозможна"
    count = count_sources(context.files, context.language)
    if count > 0:
        return (
            "passed",
            f"Исходных файлов: {count} ({', '.join(context.language.sources)})",
        )
    detail = f"Не найден исходный код. {describe_language(context.language)}, {_describe_contents(context.files)}"
    return "failed", detail


def check_build_descriptor(context: AnalysisContext) -> tuple[CheckStatus, str]:
    if context.archive_error:
        return "skipped", "Архив не открылся, проверка невозможна"
    descriptor = find_descriptor(context.files, context.language)
    if descriptor is None:
        expected = " или ".join(context.language.descriptors[:3]) or "дескриптор сборки"
        if context.language.descriptor_required:
            return "failed", f"Не найден дескриптор сборки, ожидается {expected}"
        return (
            "warning",
            "Дескриптор не найден: скрипт запустится, но зависимости не описаны",
        )
    ok, detail = validate_descriptor(descriptor)
    return (
        "passed" if ok else "failed"
    ), f"{descriptor.name.rsplit('/', 1)[-1]}: {detail}"


def sentence(text: str) -> str:
    """Поднимает первую букву, не трогая регистр в именах файлов и кода."""
    return text[0].upper() + text[1:]


def check_entry_point(context: AnalysisContext) -> tuple[CheckStatus, str]:
    if context.archive_error:
        return "skipped", "Архив не открылся, проверка невозможна"
    found = find_entry_point(context.files, context.language)
    if found:
        return "passed", sentence(found)
    return "failed", f"Точка входа не найдена, {entry_point_hint(context.language)}"


def is_required(check_id: str, language: LanguageSpec) -> bool:
    """Дескриптор сборки обязателен для компилируемых языков; для Python это только рекомендация."""
    return check_id != "build_descriptor" or language.descriptor_required


def unsupported_language_files(context: AnalysisContext) -> Counter[str]:
    """Считает расширения файлов, когда язык не распознан: помогает объяснить, что прислал студент."""
    return Counter(extension(file.name) or "(без расширения)" for file in context.files)


def language_is_unknown(language: LanguageSpec) -> bool:
    return language is UNKNOWN_LANGUAGE
