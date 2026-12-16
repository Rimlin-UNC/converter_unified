#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Converter Unified — единая точка входа (GUI + CLI) и главный скрипт для .exe.

Правила запуска:
  • Без аргументов или только пути (двойной клик, drag-and-drop, SendTo) →
    открывается окно GUI (tkinter), на Windows пустая консоль скрывается.
  • С любыми CLI-флагами (--auto, --mode, --help, --filelist и т.д.) или --cli →
    быстрый консольный режим (converter_unified.py) с нативным stdout/exit code.
  • --version   показать версию и выйти.
  • --check     проверить зависимости, Word COM и Tesseract и выйти.
  • --gui       явно открыть GUI (можно передать пути).
  • --gui-smoke проверка инициализации GUI без показа окна (для CI).
"""

import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import converter_unified as cu
import _rt_profile as rtp


def _guard_integrity() -> int:
    if rtp.ensure_verified():
        return 0
    msg = (
        "Ошибка целостности сборки (код E-SIG). "
        "Метаданные разработчика повреждены или изменены. Работа программы остановлена."
    )
    print(msg, file=sys.stderr)
    return rtp.INTEGRITY_EXIT_CODE


def _hide_own_windows_console():
    """Скрывает консоль, только если Windows создала её специально для этого .exe."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32
        hwnd = kernel32.GetConsoleWindow()
        if not hwnd:
            return
        buf = (ctypes.c_uint * 4)()
        count = kernel32.GetConsoleProcessList(buf, 4)
        # count <= 1: процесс запущен двойным кликом / из Проводника, а не из cmd/PowerShell
        if count <= 1:
            user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        pass


def decide_launch_mode(argv):
    """Определяет режим по argv -> (mode, forwarded_args)."""
    args = list(argv)
    if "--cli" in args:
        idx = args.index("--cli")
        return "cli", args[:idx] + args[idx + 1:]
    if "--gui-smoke" in args:
        cleaned = [a for a in args if a not in ("--gui-smoke", "--gui")]
        return "gui_smoke", cleaned
    if "--gui" in args:
        cleaned = [a for a in args if a != "--gui"]
        return "gui", cleaned
    if args == ["--version"] or args == ["-V"]:
        return "version", []
    if args == ["--check"]:
        return "check", []
    # Любой флаг командной строки (-h, --help, --auto, --mode, --filelist и т.д.) → CLI,
    # но реальный файл/папка, чьё имя начинается с дефиса, открывается в GUI.
    if any(a.startswith("-") and not Path(a).exists() for a in args):
        return "cli", args
    # Пустой запуск или только файлы/папки (drag-and-drop / SendTo) → GUI
    return "gui", args


def main(argv=None):
    rc_sig = _guard_integrity()
    if rc_sig != 0:
        return rc_sig

    raw = list(sys.argv[1:] if argv is None else argv)
    mode, forwarded = decide_launch_mode(raw)

    if mode == "version":
        print(
            f"Converter Unified {cu.VERSION} "
            f"(Python {sys.version.split()[0]}"
            f"{', exe' if getattr(sys, 'frozen', False) else ''}) — "
            f"{rtp.owner_name()} ({rtp.site_url()}, {rtp.release_year()})"
        )
        return 0

    if mode == "check":
        ok = cu.print_environment_report()
        return 0 if ok else 1

    if mode == "cli":
        try:
            return cu.main(forwarded)
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else 1
        except KeyboardInterrupt:
            return 130

    if mode == "gui_smoke":
        from converter_gui import launch_gui
        return launch_gui(initial_paths=forwarded, smoke_test=True)

    # GUI-режим с аккуратным fallback в CLI, если нет дисплея/tkinter
    _hide_own_windows_console()
    try:
        from converter_gui import launch_gui
        rc = launch_gui(initial_paths=forwarded, smoke_test=False)
        if rc == 2 and sys.stdin is not None and sys.stdin.isatty():
            print("Переключение в консольный режим (CLI)...")
            return cu.main(forwarded)
        return rc
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    os.environ.setdefault("PYTHONUTF8", "1")
    sys.exit(main())
