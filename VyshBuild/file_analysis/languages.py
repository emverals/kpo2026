"""Описание поддерживаемых языков: по каким дескрипторам и расширениям узнать язык проекта."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from file_analysis.archive import VirtualFile


@dataclass(frozen=True)
class LanguageSpec:
    name: str
    label: str
    descriptors: tuple[str, ...]
    sources: tuple[str, ...]
    descriptor_required: bool


LANGUAGES: tuple[LanguageSpec, ...] = (
    LanguageSpec("go", "Go", ("go.mod",), (".go",), True),
    LanguageSpec("rust", "Rust", ("Cargo.toml",), (".rs",), True),
    LanguageSpec(
        "java",
        "Java / Kotlin",
        (
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
            "settings.gradle",
            "settings.gradle.kts",
        ),
        (".java", ".kt"),
        True,
    ),
    LanguageSpec(
        "cpp",
        "C / C++",
        ("CMakeLists.txt", "Makefile", "GNUmakefile", "meson.build"),
        (".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh"),
        True,
    ),
    LanguageSpec(
        "javascript",
        "JavaScript / TypeScript",
        ("package.json",),
        (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"),
        True,
    ),
    LanguageSpec(
        "python",
        "Python",
        (
            "pyproject.toml",
            "setup.py",
            "setup.cfg",
            "requirements.txt",
            "Pipfile",
            "environment.yml",
        ),
        (".py",),
        False,
    ),
)

UNKNOWN_LANGUAGE = LanguageSpec("unknown", "язык не распознан", (), (), True)
KNOWN_LABELS = ", ".join(spec.label for spec in LANGUAGES)


def basename(path: str) -> str:
    return path.rsplit("/", 1)[-1].lower()


def extension(path: str) -> str:
    base = basename(path)
    return f".{base.rsplit('.', 1)[-1]}" if "." in base else ""


def count_sources(files: Iterable[VirtualFile], spec: LanguageSpec) -> int:
    return sum(1 for file in files if extension(file.name) in spec.sources)


def find_descriptor(
    files: Iterable[VirtualFile], spec: LanguageSpec
) -> VirtualFile | None:
    """Ищет дескриптор сборки в порядке приоритета из spec.descriptors."""
    by_name = {basename(file.name): file for file in files}
    for name in spec.descriptors:
        if name.lower() in by_name:
            return by_name[name.lower()]
    return None


def detect_language(files: list[VirtualFile]) -> LanguageSpec:
    """Дескриптор сборки даёт 10 баллов, каждый исходный файл один балл; берётся язык с максимумом."""

    def score(spec: LanguageSpec) -> int:
        return (10 if find_descriptor(files, spec) else 0) + count_sources(files, spec)

    best = max(LANGUAGES, key=score)
    return best if score(best) > 0 else UNKNOWN_LANGUAGE
