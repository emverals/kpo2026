"""Генерирует учебные примеры сдач в examples/samples для демонстрации и Postman-коллекции.

Запуск: python examples/make_samples.py

Примеры:
  ok_python.zip      зелёный билд: main.py с точкой входа и requirements.txt
  ok_cpp.tar.gz      зелёный билд: CMakeLists.txt с целью сборки и main.cpp
  readme_only.zip    красный билд: архив из одного README
  go_no_mod.zip      красный билд: Go без дескриптора go.mod
  broken.zip         красный билд: повреждённый архив
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent / "samples"

MAIN_PY = """def main() -> None:
    print("Домашняя работа собрана")


if __name__ == "__main__":
    main()
"""
CMAKE = """cmake_minimum_required(VERSION 3.16)
project(hw)
add_executable(hw main.cpp)
"""
MAIN_CPP = """#include <iostream>

int main() {
    std::cout << "ok" << std::endl;
    return 0;
}
"""
GO_MAIN = """package main

func main() {
    println("ok")
}
"""


def make_zip(path: Path, files: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def make_tar_gz(path: Path, files: dict[str, str]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    make_zip(
        OUT_DIR / "ok_python.zip",
        {"main.py": MAIN_PY, "requirements.txt": "requests==2.32.0\n"},
    )
    make_tar_gz(
        OUT_DIR / "ok_cpp.tar.gz", {"hw/CMakeLists.txt": CMAKE, "hw/main.cpp": MAIN_CPP}
    )
    make_zip(
        OUT_DIR / "readme_only.zip",
        {"README.md": "# Домашняя работа\n\nВсё объясню на защите.\n"},
    )
    make_zip(OUT_DIR / "go_no_mod.zip", {"main.go": GO_MAIN})
    (OUT_DIR / "broken.zip").write_bytes(b"this is not a zip archive")
    (OUT_DIR / "main.py").write_text(MAIN_PY, encoding="utf-8")
    for path in sorted(OUT_DIR.iterdir()):
        print(f"{path.name}: {path.stat().st_size} байт")


if __name__ == "__main__":
    main()
