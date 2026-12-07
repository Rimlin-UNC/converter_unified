#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Converter Unified — единый терминальный запуск.

Всё, что нужно, чтобы начать пользоваться приложением:
  • автоматически ставит зависимости (pip) при первом запуске;
  • проверяет окружение (обязательные и опциональные модули, OCR);
  • запускает GUI — или передаёт аргументы исходному CLI
    (converter_unified.py) через --cli.

Использование
-------------
  python run.py                    установить зависимости (если нужны)
                                   и запустить GUI
  python run.py --cli --auto       запустить CLI: автоконвертация в cwd
  python run.py --cli report       список/статус конвертаций (как раньше)
  python run.py --check            только диагностика окружения
  python run.py --install          только установка зависимостей
  python run.py --no-install       не ставить ничего, только запустить
  python run.py --version          версия приложения

Коды возврата: 0 — успех, 1 — не хватает зависимостей,
               2 — нет дисплея (GUI невозможно, используйте --cli).
"""

import argparse
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REQ_GUI = SCRIPT_DIR / "requirements_gui.txt"
REQ_OCR = SCRIPT_DIR / "requirements_ocr_extra.txt"
CORE = SCRIPT_DIR / "converter_unified.py"

IS_WIN = sys.platform.startswith("win")
IS_LINUX = sys.platform.startswith("linux")


# ------------------------------------------------------------
# Консоль
# ------------------------------------------------------------
def _utf8_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def cprint(msg, color=None):
    colors = {
        "green": "\033[92m", "yellow": "\033[93m",
        "red": "\033[91m", "blue": "\033[94m",
        "cyan": "\033[96m", "bold": "\033[1m",
    }
    if color and os.environ.get("TERM") != "dumb" \
            and sys.stdout.isatty():
        msg = colors[color] + msg + "\033[0m"
    print(msg)


def banner(version):
    cprint("", "bold")
    cprint("  ╔══════════════════════════════════════════════════════╗", "blue")
    cprint(f"  ║   CONVERTER UNIFIED  v{version:<45}║", "blue")
    cprint("  ║   Конвертер документов: Word / PDF / HTML → PDF·MD ║", "blue")
    cprint("  ╚══════════════════════════════════════════════════════╝", "blue")
    cprint("")


def read_version():
    """Версия ядра из converter_unified.py (без импорта тяжёлых модулей)."""
    try:
        text = CORE.read_text(encoding="utf-8")
        m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']',
                      text, re.M)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "unknown"


# ------------------------------------------------------------
# Диагностика
# ------------------------------------------------------------
# (имя модуля, подпись, обязательный ли для GUI)
REQUIRED = [
    ("PySide6", "PySide6 (Qt GUI)", True),
    ("fitz", "PyMuPDF (PDF)", True),
    ("cv2", "OpenCV (OpenCV-python)", True),
    ("numpy", "NumPy", True),
    ("PIL", "Pillow (изображения)", True),
    ("markitdown", "MarkItDown (Word→MD, MS)", False),
    ("pymupdf4llm", "PyMuPDF4LLM (PDF→MD)", False),
]
OPTIONAL_WIN = [
    ("win32com", "pywin32 (Word COM, Windows-only)", IS_WIN),
]
OCR_ENGINES = [
    ("pytesseract", "pytesseract (обёртка Tesseract)",
     "pip install pytesseract + бинарник Tesseract (см. README)"),
    ("easyocr", "easyocr (нейросетевой OCR)", "pip install easyocr"),
    ("rapidocr_onnxruntime", "rapidocr (PaddleOCR, ONNX)",
     "pip install rapidocr_onnxruntime"),
]


def module_available(name):
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def tesseract_available():
    exe = shutil.which("tesseract")
    if not exe:
        return None, None
    try:
        out = subprocess.run([exe, "--list-langs"],
                             capture_output=True, text=True, timeout=10)
        langs = [l for l in out.stdout.splitlines()[1:] if l.strip()]
        return exe, langs
    except Exception:
        return exe, []


def run_checks(verbose=True):
    """Печатает отчёт. Возвращает (missing_required, missing_any)."""
    missing_required, missing_any = [], []

    if verbose:
        cprint("  Обязательные зависимости:")

    for mod, label, fatal in REQUIRED + OPTIONAL_WIN:
        ok = module_available(mod)
        if not ok:
            (missing_required if fatal else missing_any).append(label)
        if verbose:
            cprint(f"    [{'✓' if ok else '✗'}] {label}")

    if verbose:
        cprint("")
        cprint("  OCR-движки (опционально, но нужны для распознавания):")

    texec, tlangs = tesseract_available()
    for mod, label, hint in OCR_ENGINES:
        ok = module_available(mod)
        extra = ""
        if mod == "pytesseract":
            extra = f" | бинарник: {'✓ ' + str(tlangs) if texec else '✗'}"
        if not ok:
            missing_any.append(f"{label} ({hint})")
        if verbose:
            cprint(f"    [{'✓' if ok else '✗'}] {label}{extra}")

    if verbose:
        cprint("")
        cprint(f"  Папка данных: {_data_dir_hint()}")
        cprint(f"  Каталог: {SCRIPT_DIR}")
        if missing_required:
            cprint("")
            cprint("  ❌ Не хватает обязательных пакетов: "
                   + ", ".join(missing_required), "red")
            cprint("     Запустите:  python run.py --install", "yellow")
        elif missing_any:
            cprint("")
            cprint("  ⚠ Базовый запуск готов; опциональные пакеты: "
                   + ", ".join(m.split(' (')[0] for m in missing_any),
                   "yellow")
        else:
            cprint("")
            cprint("  ✅ Всё готово к запуску", "green")
    return missing_required, missing_any


def _data_dir_hint():
    if IS_WIN:
        return os.path.join(os.environ.get("APPDATA", "~"),
                            "ConverterUnified")
    if IS_LINUX:
        return os.path.join(os.path.expanduser("~"),
                            ".config", "ConverterUnified")
    return "~/Library/Application Support/ConverterUnified"


# ------------------------------------------------------------
# Установка
# ------------------------------------------------------------
def install_requires(requirement, label, extra_args=()):
    if not requirement.exists():
        cprint(f"  ⚠ Нет файла {requirement.name} — пропускаю ({label})",
               "yellow")
        return False
    cmd = [sys.executable, "-m", "pip", "install", "-r", str(requirement),
           *extra_args]
    cprint(f"  Установка: {label}")
    cprint(f"    $ {' '.join(cmd)}", "cyan")
    try:
        proc = subprocess.run(cmd)
        return proc.returncode == 0
    except Exception as e:
        cprint(f"  ✗ Ошибка установки: {e}", "red")
        return False


def do_install():
    cprint("📦 Установка зависимостей…", "bold")
    ok_gui = install_requires(REQ_GUI, "основа (GUI + ядро)")
    if not ok_gui:
        # перепыт: --user (система без прав)
        if IS_LINUX and os.geteuid() != 0 if hasattr(os, "geteuid") \
                else False:
            cprint("  Повтор с --user …", "yellow")
            ok_gui = install_requires(REQ_GUI, "основа (--user)",
                                      extra_args=("--user",))
    if ok_gui:
        # OCR — опционально, но ставим, чтобы «Быстрый OCR» работал из коробки
        install_requires(REQ_OCR, "OCR-движки (опционально)",
                         extra_args=("--user",) if IS_LINUX else ())
    cprint("")
    return ok_gui


# ------------------------------------------------------------
# Запуск
# ------------------------------------------------------------
def has_display():
    if IS_WIN:
        return True
    if IS_LINUX:
        return bool(os.environ.get("DISPLAY")
                    or os.environ.get("WAYLAND_DISPLAY"))
    return True


def launch_gui():
    sys.path.insert(0, str(SCRIPT_DIR))
    from gui.main import main as gui_main
    return gui_main()


def launch_cli(extra_args):
    sys.path.insert(0, str(SCRIPT_DIR))
    import converter_unified as cu
    sys.argv = ["converter_unified.py", *extra_args]
    try:
        cu.main()
        return 0
    except SystemExit as e:
        code = e.code
        return code if isinstance(code, int) else 1
    except KeyboardInterrupt:
        return 130


# ------------------------------------------------------------
def split_cli_args(argv):
    """Всё, что стоит ПОСЛЕ --cli, передаётся в CLI как есть.

    argparse сам прокидывать опции после флага не умеет, поэтому
    разделяем вручную:
      (есть --cli?, аргументы run.py, аргументы CLI)
    """
    if "--cli" in argv:
        i = argv.index("--cli")
        # до --cli — флаги run.py, после — аргументы CLI
        return True, argv[:i], argv[i + 1:]
    return False, argv, []


def build_parser():
    p = argparse.ArgumentParser(
        prog="run.py",
        description="Converter Unified — запуск GUI или CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("Использование")[-1] if __doc__ else None)
    p.add_argument("--version", action="store_true",
                   help="показать версию и выйти")
    p.add_argument("--check", action="store_true",
                   help="только диагностика окружения")
    p.add_argument("--install", action="store_true",
                   help="установить зависимости и выйти")
    p.add_argument("--no-install", action="store_true",
                   help="не устанавливать зависимости автоматически")
    p.add_argument("--cli", action="store_true",
                   help="всё, что после --cli, передаётся CLI "
                        "(converter_unified.py)")
    return p


def main(argv=None):
    _utf8_stdio()
    raw = list(sys.argv[1:] if argv is None else argv)
    cli_mode, launcher_argv, cli_args = split_cli_args(raw)
    parser = build_parser()
    args = parser.parse_args(launcher_argv)
    version = read_version()
    banner(version)

    if args.version:
        print(f"Converter Unified {version} (Python {sys.version.split()[0]}, "
              f"pip: {sys.executable})")
        return 0

    if args.check:
        missing_required, _ = run_checks()
        return 1 if missing_required else 0

    if args.install:
        do_install()
        return 0

    if args.cli or cli_mode:
        return launch_cli(cli_args)

    # ---- GUI ----
    missing_required, _ = run_checks()
    if missing_required and not args.no_install:
        cprint("📦 Автоустановка зависимостей…", "bold")
        if not do_install():
            cprint("❌ Автоустановка не удалась. Попробуйте вручную:", "red")
            cprint(f"    {sys.executable} -m pip install -r "
                   f"{REQ_GUI.name}", "yellow")
            return 1
        missing_required, _ = run_checks(verbose=False)
        if missing_required:
            cprint("❌ Всё ещё не хватает: "
                   + ", ".join(missing_required), "red")
            return 1

    if missing_required:
        cprint("❌ Не хватает: " + ", ".join(missing_required)
               + " (запуск без установки запрещён --no-install)", "red")
        return 1

    if not has_display():
        cprint("❌ GUI-режим невозможен: нет дисплея "
               "(DISPLAY/WAYLAND_DISPLAY не заданы).", "red")
        cprint("   Используйте CLI, например:  python run.py --cli --auto",
               "yellow")
        return 2

    cprint("🚀 Запуск GUI… (Ctrl+C в окне приложения — выход)\n", "bold")
    try:
        code = launch_gui()
        return code if isinstance(code, int) else 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())