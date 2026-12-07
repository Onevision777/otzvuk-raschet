"""Сборка автономной папки Windows без установки Python (PyInstaller --onedir).

Запуск: python build_app.py  (или build.bat)
Результат: dist\\OtzvukRaschet\\OtzvukRaschet.exe
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "OtzvukRaschet"
PRICE = "price_dubbing_public.xlsx"
ICON = "app.ico"


def ensure_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401

        return
    except ImportError:
        pass

    print("PyInstaller не найден. Устанавливаем...")
    commands = [
        [sys.executable, "-m", "pip", "install", "pyinstaller"],
        [sys.executable, "-m", "pip", "install", "--user", "pyinstaller"],
    ]
    for command in commands:
        if subprocess.run(command, cwd=ROOT).returncode == 0:
            return
    raise RuntimeError(
        "Не удалось установить PyInstaller. Выполните вручную: "
        "python -m pip install pyinstaller"
    )


def build() -> Path:
    ensure_pyinstaller()
    missing = [name for name in (PRICE, ICON, "main.py", "web/index.html", "web/styles.css", "web/app.js", "web/mark.svg") if not (ROOT / name).is_file()]
    if missing:
        raise FileNotFoundError("Отсутствуют файлы для сборки: " + ", ".join(missing))

    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", NAME,
        "--icon", ICON,
        "--add-data", f"{PRICE}{os.pathsep}.",
        "--add-data", f"web{os.pathsep}web",
        "main.py",
    ]
    subprocess.run(command, cwd=ROOT, check=True)

    output = ROOT / "dist" / NAME
    shutil.copy2(ROOT / PRICE, output / PRICE)
    shutil.copy2(ROOT / ICON, output / ICON)
    if (ROOT / "README.md").is_file():
        shutil.copy2(ROOT / "README.md", output / "README.md")

    launcher = output / "Запуск_Отзвук_Расчёт.bat"
    launcher_content = (
        "@echo off\r\n"
        'cd /d "%~dp0"\r\n'
        f'start "" "{NAME}.exe"\r\n'
    )
    launcher.write_bytes(launcher_content.encode("ascii"))
    return output


if __name__ == "__main__":
    try:
        result = build()
    except Exception as exc:
        print(f"Ошибка сборки: {exc}")
        sys.exit(1)
    print(f"\nГотово! Автономная папка: {result}")
    print(f"Запуск: {result / (NAME + '.exe')}")
