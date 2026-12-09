"""Правила для конкретных языков: разбор дескрипторов сборки и поиск точки входа.

Всё проверяется статически: код студента никогда не запускается, читаются только небольшие
текстовые файлы из артефакта.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Callable, Iterator

from file_analysis.archive import VirtualFile
from file_analysis.languages import (
    KNOWN_LABELS,
    UNKNOWN_LANGUAGE,
    LanguageSpec,
    basename,
    extension,
)

MAX_SCANNED_FILES = 300

IF_NAME_MAIN = re.compile(r"""if\s+__name__\s*==\s*['"]__main__['"]""")
GO_PACKAGE_MAIN = re.compile(r"^\s*package\s+main\b", re.MULTILINE)
GO_FUNC_MAIN = re.compile(r"\bfunc\s+main\s*\(")
C_MAIN = re.compile(r"^\s*(?:int|void|auto)?\s*main\s*\(", re.MULTILINE)
JAVA_MAIN = re.compile(r"\bstatic\s+void\s+main\s*\(|\bfun\s+main\s*\(")
GO_MODULE = re.compile(r"^module\s+(\S+)", re.MULTILINE)
MAKE_TARGET = re.compile(
    r"^[A-Za-z0-9_./-]+(?:\s+[A-Za-z0-9_./-]+)*\s*:(?!=)", re.MULTILINE
)

ENTRY_FILENAMES = {
    "python": ("main.py", "app.py", "__main__.py", "manage.py", "cli.py", "run.py"),
    "javascript": ("index.js", "index.ts", "main.js", "main.ts", "server.js", "app.js"),
}
SOURCE_MAIN_PATTERNS = {"python": IF_NAME_MAIN, "cpp": C_MAIN, "java": JAVA_MAIN}


def iter_source_texts(
    files: list[VirtualFile], spec: LanguageSpec
) -> Iterator[tuple[str, str]]:
    """Даёт текст исходников языка spec не длиннее лимита чтения; всего сканируется не больше MAX_SCANNED_FILES."""
    scanned = 0
    for file in files:
        if extension(file.name) not in spec.sources:
            continue
        data = file.read_bytes()
        if data is None:
            continue
        yield file.name, data.decode("utf-8", errors="replace")
        scanned += 1
        if scanned >= MAX_SCANNED_FILES:
            return


def _find_file(
    files: list[VirtualFile], predicate: Callable[[str], bool]
) -> VirtualFile | None:
    return next((file for file in files if predicate(file.name)), None)


def _find_named_entry(files: list[VirtualFile], spec: LanguageSpec) -> str | None:
    names = ENTRY_FILENAMES.get(spec.name, ())
    file = _find_file(files, lambda name: basename(name) in names)
    return f"найден {file.name}" if file else None


def _find_python_entry(files: list[VirtualFile], spec: LanguageSpec) -> str | None:
    named = _find_named_entry(files, spec)
    if named:
        return named
    for name, text in iter_source_texts(files, spec):
        if IF_NAME_MAIN.search(text):
            return f"блок if __name__ == '__main__' в {name}"
    descriptor = _find_file(files, lambda name: basename(name) == "pyproject.toml")
    if descriptor is not None:
        data = descriptor.read_bytes()
        if data is not None and b"[project.scripts]" in data:
            return "точка входа объявлена в pyproject.toml, секция [project.scripts]"
    return None


def _find_go_entry(files: list[VirtualFile], spec: LanguageSpec) -> str | None:
    for name, text in iter_source_texts(files, spec):
        if GO_PACKAGE_MAIN.search(text) and GO_FUNC_MAIN.search(text):
            return f"package main с функцией main() в {name}"
    return None


def _find_pattern_entry(
    pattern: re.Pattern[str],
) -> Callable[[list[VirtualFile], LanguageSpec], str | None]:
    def finder(files: list[VirtualFile], spec: LanguageSpec) -> str | None:
        for name, text in iter_source_texts(files, spec):
            if pattern.search(text):
                return f"функция main() в {name}"
        return None

    return finder


def _find_javascript_entry(files: list[VirtualFile], spec: LanguageSpec) -> str | None:
    descriptor = _find_file(files, lambda name: basename(name) == "package.json")
    if descriptor is not None:
        data = descriptor.read_bytes()
        try:
            document = json.loads(data) if data is not None else None
        except ValueError:
            document = None
        # Корректный JSON не обязан быть объектом: [] и null не должны ронять анализ
        if isinstance(document, dict) and document.get("main"):
            return "поле main в package.json"
    return _find_named_entry(files, spec)


def _find_rust_entry(files: list[VirtualFile], spec: LanguageSpec) -> str | None:
    for candidate, label in (
        ("src/main.rs", "исполняемый крейт src/main.rs"),
        ("src/lib.rs", "библиотечный крейт src/lib.rs"),
    ):
        if (
            _find_file(
                files, lambda name, c=candidate: name == c or name.endswith("/" + c)
            )
            is not None
        ):
            return label
    return None


ENTRY_POINT_FINDERS: dict[
    str, Callable[[list[VirtualFile], LanguageSpec], str | None]
] = {
    "python": _find_python_entry,
    "go": _find_go_entry,
    "cpp": _find_pattern_entry(C_MAIN),
    "java": _find_pattern_entry(JAVA_MAIN),
    "javascript": _find_javascript_entry,
    "rust": _find_rust_entry,
}

ENTRY_POINT_HINTS = {
    "python": "ожидается main.py, __main__.py или блок if __name__ == '__main__'",
    "go": "ожидается файл с package main и func main()",
    "cpp": "ожидается функция main() в файле .c или .cpp",
    "java": "ожидается public static void main() или fun main()",
    "javascript": "ожидается main в package.json или index.js, index.ts, main.js, server.js",
    "rust": "ожидается src/main.rs или src/lib.rs",
}


def find_entry_point(files: list[VirtualFile], spec: LanguageSpec) -> str | None:
    finder = ENTRY_POINT_FINDERS.get(spec.name)
    return finder(files, spec) if finder else None


def entry_point_hint(spec: LanguageSpec) -> str:
    return ENTRY_POINT_HINTS.get(spec.name, "язык не распознан, точка входа не ищется")


def _validate_pyproject(data: bytes) -> tuple[bool, str]:
    try:
        document = tomllib.loads(data.decode("utf-8", errors="replace"))
    except tomllib.TOMLDecodeError as exc:
        return False, f"ошибка синтаксиса TOML: {exc}"
    for section in ("project", "tool", "build-system"):
        if section in document:
            return True, f"секция [{section}] найдена"
    return False, "нет секций [project], [tool.poetry] или [build-system]"


def _validate_requirements(data: bytes) -> tuple[bool, str]:
    lines = [
        line.strip()
        for line in data.decode("utf-8", errors="replace").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    return (True, f"зависимостей: {len(lines)}") if lines else (False, "файл пуст")


JSON_KINDS: dict[type, str] = {
    type(None): "null",
    bool: "логическое значение",
    int: "число",
    float: "число",
    str: "строка",
    list: "массив",
}


def _validate_package_json(data: bytes) -> tuple[bool, str]:
    try:
        document = json.loads(data)
    except ValueError as exc:
        return False, f"JSON не разбирается: {exc}"
    if not isinstance(document, dict):
        kind = JSON_KINDS.get(type(document), "значение неожиданного типа")
        return (
            False,
            f"ожидался объект с полями name, main или scripts, а в файле {kind}",
        )
    if not ({"name", "main", "scripts"} & document.keys()):
        return False, "нет полей name, main или scripts"
    return True, f"имя пакета: {document.get('name', 'не указано')}"


def _validate_go_mod(data: bytes) -> tuple[bool, str]:
    match = GO_MODULE.search(data.decode("utf-8", errors="replace"))
    return (
        (True, f"module {match.group(1)}") if match else (False, "нет директивы module")
    )


def _validate_cargo(data: bytes) -> tuple[bool, str]:
    try:
        document = tomllib.loads(data.decode("utf-8", errors="replace"))
    except tomllib.TOMLDecodeError as exc:
        return False, f"ошибка синтаксиса TOML: {exc}"
    return (
        (True, "секция [package] найдена")
        if "package" in document
        else (False, "нет секции [package]")
    )


def _validate_pom(data: bytes) -> tuple[bool, str]:
    text = data.decode("utf-8", errors="replace")
    ok = "<project" in text and "<artifactId>" in text
    return (
        (True, "структура Maven на месте")
        if ok
        else (False, "нет <project> или <artifactId>")
    )


def _validate_gradle(data: bytes) -> tuple[bool, str]:
    text = data.decode("utf-8", errors="replace")
    ok = any(keyword in text for keyword in ("plugins", "apply", "dependencies"))
    return (
        (True, "блоки сборки найдены")
        if ok
        else (False, "нет блоков plugins, apply или dependencies")
    )


def _validate_cmake(data: bytes) -> tuple[bool, str]:
    text = data.decode("utf-8", errors="replace")
    if "project(" not in text:
        return False, "нет команды project()"
    if "add_executable(" not in text and "add_library(" not in text:
        return False, "нет add_executable() или add_library(): нечего собирать"
    return True, "project() и цель сборки найдены"


def _validate_makefile(data: bytes) -> tuple[bool, str]:
    text = data.decode("utf-8", errors="replace")
    return (
        (True, "цели сборки найдены")
        if MAKE_TARGET.search(text)
        else (False, "не найдено ни одной цели")
    )


DESCRIPTOR_VALIDATORS: dict[str, Callable[[bytes], tuple[bool, str]]] = {
    "pyproject.toml": _validate_pyproject,
    "requirements.txt": _validate_requirements,
    "package.json": _validate_package_json,
    "go.mod": _validate_go_mod,
    "cargo.toml": _validate_cargo,
    "pom.xml": _validate_pom,
    "build.gradle": _validate_gradle,
    "build.gradle.kts": _validate_gradle,
    "cmakelists.txt": _validate_cmake,
    "makefile": _validate_makefile,
    "gnumakefile": _validate_makefile,
}


def validate_descriptor(descriptor: VirtualFile) -> tuple[bool, str]:
    """Возвращает (успех, пояснение) для дескриптора сборки; неизвестные дескрипторы считаются корректными."""
    data = descriptor.read_bytes()
    if data is None:
        return False, "не удалось прочитать файл"
    validator = DESCRIPTOR_VALIDATORS.get(basename(descriptor.name))
    if validator is None:
        return True, "найден"
    return validator(data)


def describe_language(spec: LanguageSpec) -> str:
    return (
        spec.label
        if spec is not UNKNOWN_LANGUAGE
        else f"{spec.label} (поддерживаются: {KNOWN_LABELS})"
    )
