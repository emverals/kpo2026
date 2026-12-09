"""Эвристика проверки на собираемость: ключевые требования к алгоритму."""

from __future__ import annotations

from file_analysis.heuristics import analyze_artifact
from tests.helpers import make_tar_gz, make_zip

GOOD_PY = {
    "main.py": "def main():\n    print('hi')\n\n\nif __name__ == '__main__':\n    main()\n",
    "requirements.txt": "fastapi==0.100.0\n",
}
README_ONLY = {
    "README.md": "# Домашняя работа\nвсё внутри\n",
    "task.pdf": b"%PDF-1.4 fake",
}
GO_MAIN = 'package main\n\nfunc main() {\n\tprintln("hi")\n}\n'
CMAKE_PROJECT = {
    "CMakeLists.txt": "cmake_minimum_required(VERSION 3.16)\nproject(hw)\nadd_executable(hw main.cpp)\n",
    "main.cpp": "#include <iostream>\nint main() {\n    std::cout << 1;\n}\n",
}


def checks_by_id(filename: str, data: bytes) -> dict[str, dict]:
    return {
        check["id"]: check
        for check in analyze_artifact(filename, data).to_dict()["checks"]
    }


def test_good_python_zip_passes():
    result = analyze_artifact("hw1.zip", make_zip(GOOD_PY))
    checks = {check.id: check for check in result.checks}
    assert result.success is True
    assert result.status == "success"
    assert result.language.name == "python"
    assert checks["archive_valid"].status == "passed"
    assert checks["source_code"].status == "passed"
    assert checks["build_descriptor"].status == "passed"
    assert "requirements.txt" in checks["build_descriptor"].detail
    assert checks["entry_point"].status == "passed"
    assert result.summary.startswith("Похоже на собираемый проект")


def test_single_main_py_passes_with_descriptor_warning():
    result = analyze_artifact("main.py", GOOD_PY["main.py"].encode())
    checks = {check.id: check for check in result.checks}
    assert result.success is True
    assert checks["archive_valid"].status == "skipped"
    assert checks["build_descriptor"].status == "warning"
    assert checks["build_descriptor"].required is False
    assert checks["entry_point"].status == "passed"


def test_readme_only_archive_fails_like_empty_project():
    checks = checks_by_id("hw1.zip", make_zip(README_ONLY))
    assert checks["source_code"]["status"] == "failed"
    assert "README.md" in checks["source_code"]["detail"]
    assert checks["entry_point"]["status"] == "failed"
    result = analyze_artifact("hw1.zip", make_zip(README_ONLY))
    assert result.success is False
    assert result.stats["top_extensions"] == {".md": 1, ".pdf": 1}
    assert result.summary.startswith("Проверка не пройдена")


def test_empty_file_fails():
    result = analyze_artifact("empty.py", b"")
    checks = {check.id: check for check in result.checks}
    assert checks["file_not_empty"].status == "failed"
    assert result.success is False


def test_go_without_go_mod_fails():
    checks = checks_by_id("go.zip", make_zip({"main.go": GO_MAIN}))
    assert checks["build_descriptor"]["status"] == "failed"
    assert "go.mod" in checks["build_descriptor"]["detail"]
    assert checks["entry_point"]["status"] == "passed"


def test_go_with_go_mod_passes():
    result = analyze_artifact(
        "go.zip",
        make_zip({"go.mod": "module example.com/hw\n\ngo 1.22\n", "main.go": GO_MAIN}),
    )
    assert result.success is True
    assert result.language.name == "go"


def test_cpp_cmake_without_target_fails():
    files = {
        "CMakeLists.txt": "cmake_minimum_required(VERSION 3.16)\nproject(hw)\n",
        "main.cpp": CMAKE_PROJECT["main.cpp"],
    }
    checks = checks_by_id("hw.zip", make_zip(files))
    assert checks["build_descriptor"]["status"] == "failed"
    assert "add_executable" in checks["build_descriptor"]["detail"]


def test_cpp_tar_gz_passes():
    result = analyze_artifact("hw.tar.gz", make_tar_gz(CMAKE_PROJECT))
    assert result.success is True
    assert result.language.name == "cpp"
    assert result.stats["format"] == "tar"


def test_broken_zip_fails_and_skips_inner_checks():
    checks = checks_by_id("broken.zip", b"this is not a zip")
    assert checks["archive_valid"]["status"] == "failed"
    assert checks["source_code"]["status"] == "skipped"
    assert checks["entry_point"]["status"] == "skipped"
    assert analyze_artifact("broken.zip", b"this is not a zip").success is False


def test_unsupported_archive_format_fails_with_hint():
    checks = checks_by_id("hw.rar", b"Rar!")
    assert checks["archive_valid"]["status"] == "failed"
    assert ".zip" in checks["archive_valid"]["detail"]


def test_suspicious_paths_fail():
    checks = checks_by_id("evil.zip", make_zip({**GOOD_PY, "../../etc/passwd": "root"}))
    assert checks["safe_paths"]["status"] == "failed"
    assert "../../etc/passwd" in checks["safe_paths"]["detail"]
    assert (
        analyze_artifact(
            "evil.zip", make_zip({**GOOD_PY, "../../etc/passwd": "root"})
        ).success
        is False
    )


def test_zip_bomb_is_rejected():
    checks = checks_by_id(
        "bomb.zip", make_zip({"zeros.bin": b"\x00" * (2 * 1024 * 1024)})
    )
    assert checks["archive_valid"]["status"] == "failed"
    assert "бомб" in checks["archive_valid"]["detail"]


def test_node_modules_is_ignored():
    files = {
        "package.json": '{"name": "hw", "main": "index.js"}',
        "node_modules/lib/index.js": "module.exports = 1;\n",
    }
    checks = checks_by_id("js.zip", make_zip(files))
    assert checks["source_code"]["status"] == "failed"
    assert checks["entry_point"]["status"] == "passed"
    assert analyze_artifact("js.zip", make_zip(files)).success is False


def test_invalid_package_json_fails_descriptor():
    checks = checks_by_id(
        "js.zip", make_zip({"package.json": "{broken", "index.js": "console.log(1)\n"})
    )
    assert checks["build_descriptor"]["status"] == "failed"
    assert "JSON" in checks["build_descriptor"]["detail"]


def test_invalid_pyproject_reports_toml_error():
    files = {"pyproject.toml": "[project\nname = 'x'\n", "main.py": GOOD_PY["main.py"]}
    checks = checks_by_id("py.zip", make_zip(files))
    assert checks["build_descriptor"]["status"] == "failed"
    assert "TOML" in checks["build_descriptor"]["detail"]


def test_entry_point_found_in_nested_file_with_dunder_main():
    files = {
        "src/solution/task.py": 'def run():\n    pass\n\nif __name__ == "__main__":\n    run()\n'
    }
    checks = checks_by_id("nested.zip", make_zip(files))
    assert checks["entry_point"]["status"] == "passed"
    assert "src/solution/task.py" in checks["entry_point"]["detail"]


def test_required_check_decides_verdict_but_warning_does_not():
    assert analyze_artifact("hw.zip", make_zip(GOOD_PY)).success is True
    no_entry = make_zip({"solution.py": "print('no entry')\n"})
    checks = checks_by_id("hw.zip", no_entry)
    assert checks["entry_point"]["status"] == "failed"
    assert analyze_artifact("hw.zip", no_entry).success is False


def test_to_dict_is_json_ready():
    payload = analyze_artifact("hw1.zip", make_zip(GOOD_PY)).to_dict()
    assert set(payload) == {
        "status",
        "success",
        "language",
        "language_label",
        "summary",
        "checks",
        "stats",
    }
    assert payload["checks"][0].keys() == {
        "id",
        "title",
        "status",
        "required",
        "detail",
    }
