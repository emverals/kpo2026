"""Оркестратор эвристики: открыть артефакт, определить язык, выполнить проверки, вынести вердикт.

Правило вердикта простое: сборка считается успешной, когда все обязательные проверки пройдены.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from file_analysis.archive import (
    ArchiveError,
    ArtifactInfo,
    VirtualFile,
    list_artifact_files,
)
from file_analysis.checks import (
    AnalysisContext,
    CheckResult,
    CheckStatus,
    check_archive,
    check_build_descriptor,
    check_entry_point,
    check_not_empty,
    check_safe_paths,
    check_source_code,
    format_size,
    is_required,
    unsupported_language_files,
)
from file_analysis.languages import (
    UNKNOWN_LANGUAGE,
    LanguageSpec,
    count_sources,
    detect_language,
)

CheckFunction = Callable[[AnalysisContext], tuple[CheckStatus, str]]

CHECKS: tuple[tuple[str, str, CheckFunction], ...] = (
    ("file_not_empty", "Файл не пустой", check_not_empty),
    ("archive_valid", "Архив открывается", check_archive),
    ("safe_paths", "Нет опасных путей", check_safe_paths),
    ("source_code", "Есть исходный код", check_source_code),
    ("build_descriptor", "Дескриптор сборки", check_build_descriptor),
    ("entry_point", "Есть точка входа", check_entry_point),
)

MAX_SUMMARY_LENGTH = 600


class AnalysisResult:
    """Итог проверки: статус, набор проверок с пояснениями, сводка для человека и статистика."""

    def __init__(
        self, language: LanguageSpec, checks: list[CheckResult], stats: dict[str, Any]
    ) -> None:
        self.language = language
        self.checks = checks
        self.stats = stats
        self.success = not any(
            check.status == "failed" and check.required for check in checks
        )
        self.status: str = "success" if self.success else "failed"
        self.summary = self._build_summary()

    def _build_summary(self) -> str:
        by_id = {check.id: check for check in self.checks}
        if self.success:
            parts = [
                f"Похоже на собираемый проект: {self.language.label}, исходных файлов: {self.stats['source_files']}"
            ]
            descriptor = by_id["build_descriptor"]
            if descriptor.status == "passed":
                parts.append(descriptor.detail)
            parts.append(by_id["entry_point"].detail)
            return ". ".join(parts) + "."
        failed = [
            check
            for check in self.checks
            if check.status == "failed" and check.required
        ]
        text = "Проверка не пройдена: " + "; ".join(
            f"{check.title.lower()}: {check.detail}" for check in failed
        )
        return text[:MAX_SUMMARY_LENGTH]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "success": self.success,
            "language": self.language.name,
            "language_label": self.language.label,
            "summary": self.summary,
            "checks": [asdict(check) for check in self.checks],
            "stats": self.stats,
        }


def _run_check(
    context: AnalysisContext, check_id: str, title: str, function: CheckFunction
) -> CheckResult:
    status, detail = function(context)
    return CheckResult(
        id=check_id,
        title=title,
        status=status,
        required=is_required(check_id, context.language),
        detail=detail,
    )


def analyze_artifact(filename: str, data: bytes) -> AnalysisResult:
    """Статически проверяет артефакт. Ничего не исполняет и ничего не пишет на диск."""
    files: list[VirtualFile] = []
    info = ArtifactInfo(kind="unknown", format="unknown", entries=0)
    archive_error: str | None = None
    try:
        files, info = list_artifact_files(filename, data)
    except ArchiveError as exc:
        archive_error = str(exc)

    language = detect_language(files)
    context = AnalysisContext(
        data=data,
        info=info,
        files=files,
        language=language,
        archive_error=archive_error,
    )
    checks = [
        _run_check(context, check_id, title, function)
        for check_id, title, function in CHECKS
    ]

    extensions = (
        unsupported_language_files(context)
        if language is UNKNOWN_LANGUAGE
        else Counter()
    )
    stats: dict[str, Any] = {
        "size_bytes": len(data),
        "size_human": format_size(len(data)),
        "kind": info.kind,
        "format": info.format,
        "files_total": len(files),
        "source_files": count_sources(files, language),
        "top_extensions": dict(extensions.most_common(5)),
    }
    return AnalysisResult(language, checks, stats)
