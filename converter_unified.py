#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pywin32; sys_platform == 'win32'",
#   "PyMuPDF>=1.24",
#   "Pillow",
#   "pytesseract",
# ]
# ///
"""
converter_unified.py  —  v4.0.0

Единый конвертер документов в PDF и Markdown.

Новое в 4.0.0:
  * Лёгкое ядро без тяжёлых зависимостей (−75..78% размера Python .exe: ~180 МБ → ~36–45 МБ):
    opencv-python-headless (46 МБ), onnxruntime (16 МБ), magika (13 МБ), numpy (12 МБ),
    lxml/cryptography (8 МБ), markitdown и python-docx перенесены в опциональные
    (requirements-extra.txt)
  * Встроенные быстрые конвертеры в Markdown на stdlib + PyMuPDF:
    .docx (ZIP+XML: заголовки, списки, жирный/курсив, таблицы), .html/.htm, .epub,
    .csv, .json, .xml, .rtf (CP1251 + \\uN), .txt и текстовые .pdf
  * Чистый Pillow-движок эффектов сканера (apply_scanner_artifacts через C-функцию
    Image.effect_noise без NumPy/OpenBLAS) и Pillow-fallback для препроцессинга сканов
    (при установленных OpenCV+NumPy сохраняется прежний точный путь OpenCV)
  * Нативная Windows-версия на C# (.NET Framework 4.8 WinForms + CLI) в папке native/:
    ~0.15–0.25 МБ сам .exe (~4.0–4.5 МБ единый .exe со встроенным pdfium.dll),
    старт ~0.1 с, нативные галочки, drag-and-drop прямо в окно, сборка через встроенный csc.exe

Новое в 3.6.0:
  * GUI (converter_gui.py): режим по умолчанию — Word / RTF → PDF с эффектами сканера (scan);
    таблица файлов с галочками (☑/☐) при выборе папок и отдельных файлов, кнопки «Выбрать все» /
    «Снять все», фильтр «Только подходящие» и поиск; явная индикация несовместимых форматов и
    предложение в один клик переключить режим при несовпадении (фикс «Нет подходящих файлов» из 3.5.0);
    безопасный разбор путей из filedialog, санитизация non-BMP эмодзи и отказоустойчивая очередь UI
  * Word COM (convert_word_to_pdf): исправлен параметр ExportFormat в ExportAsFixedFormat,
    изолированный запуск через DispatchEx (не трогает открытый Word), каскад ExportAsFixedFormat →
    SaveAs2 → SaveAs и диагностика защищённого просмотра / пустого PDF
  * Бенчмарк качества и скорости OCR (benchmarks/ocr_benchmark.py):
    точные метрики CER / WER и мс/стр., сравнение профилей и контроль регрессий
  * Детерминированный обезличенный корпус сканов (benchmarks/ocr_corpus.py):
    6 сценариев (чистый, наклон +4°, шум/малый контраст, коды 0/O и 1/I/l, таблица, смешанный PDF)
  * Облегчённая сборка PyInstaller (исключены pymupdf/layout, mupdf-devel, networkx, pypdfium2,
    лишние подмодули onnxruntime) + быстрая портативная --onedir сборка без распаковки при старте
  * Локальный сценарий сборки Windows-релиза (scripts/build-windows.ps1)

Новое в 3.5.0:
  * Сжатие PDF без потери качества (--mode compress) с атомарной записью и откатом
  * Умная постраничная конвертация смешанных PDF (точный текст + OCR только для сканов)
  * Быстрый старт и ленивая загрузка зависимостей (--help, --version, --check работают всегда)
  * Потокобезопасный вывод, атомарное резервирование имён и запись .md, ускорение пакета
    (thread-local MarkItDown, прямой путь для .txt, кэш проверки Tesseract, SQLite WAL)
  * Безопасный Word COM (ReadOnly=True, SaveChanges=False, AutomationSecurity=3)
  * Поддержка --source-file, исправлены parse_rules (range/single), apply_corrections,
    smart_ocr_with_fallback, smart_clean_markdown, автопоиск Tesseract и tessdata
  * Поддержка отмены и прогресса для встроенного GUI (converter_gui.py)

Новое в 3.4.0:
  * Автообучение из исходников (.docx/.doc/.rtf) через diff с OCR
  * Препроцессинг для Tesseract отключён по умолчанию (--preprocess-tesseract)

Новое в 3.3.0:
  * База исправлений OCR (.converter_corrections.db), интерактивное обучение

Новое в 3.2.0:
  * Умный препроцессинг, оценка OCR, автоматический fallback
"""

import builtins
import importlib.util
import sys
import io
import warnings

if sys.stdout is not None:
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass
    elif hasattr(sys.stdout, 'buffer'):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8',
                                      errors='replace')
if sys.stderr is not None and hasattr(sys.stderr, 'reconfigure'):
    try:
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

import bisect
import csv
import html as html_lib
from html.parser import HTMLParser
import io
import json
import math
import os
import random
import shutil
import time
import argparse
import re
import tempfile
import sqlite3
import threading
import logging
import subprocess
import difflib
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from cache_store import CacheStore
from result_validation import validate_output
from file_safety import atomic_write_text, reserve_markdown_path, reserve_output_path
from ocr_engine_pool import LanguageModelPool

# TextIOWrapper is not thread-safe; keep worker and progress lines intact.
_print_lock = threading.Lock()
_IMPORT_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()
_TESSERACT_READY = None
_TESSERACT_CONFIGURED = False


def print(*values, **kwargs):
    with _print_lock:
        builtins.print(*values, **kwargs)


def _spec_exists(module_name):
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


def _app_base_dir():
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# sensitive-start
# Ленивые ссылки на тяжёлые и платформенные зависимости (загружаются по требованию)
win32com = None
pythoncom = None
fitz = None
Image = None
ImageFilter = None
ImageDraw = None
ImageEnhance = None
ImageOps = None
np = None
cv2 = None
# sensitive-end

MarkItDown = None
pymupdf4llm = None
pytesseract = None
easyocr = None
RapidOCR = None
LangRec = LangDet = OCRVersion = EngineType = ModelType = None

# Быстрая проверка наличия опциональных модулей без тяжёлого импорта на старте
HAS_MARKITDOWN = _spec_exists("markitdown")
HAS_PYMUPDF4LLM = _spec_exists("pymupdf4llm")
HAS_PYTESSERACT = _spec_exists("pytesseract")
HAS_EASYOCR = _spec_exists("easyocr")
HAS_RAPIDOCR = _spec_exists("rapidocr")
HAS_RAPIDOCR_ENUMS = False


class OcrEngineError(RuntimeError):
    """Фатальная ошибка OCR-движка (нет бинарника, нет языковой модели и т.п.)."""


def _ensure_fitz():
    global fitz
    if fitz is not None:
        return fitz
    with _IMPORT_LOCK:
        if fitz is None:
            try:
                import pymupdf as _fitz
                fitz = _fitz
            except ImportError as exc:
                raise RuntimeError(
                    "Не установлен PyMuPDF (установите: pip install PyMuPDF>=1.24)"
                ) from exc
    return fitz


def _ensure_pil():
    global Image, ImageFilter, ImageDraw, ImageEnhance, ImageOps
    if Image is not None:
        return Image
    with _IMPORT_LOCK:
        if Image is None:
            try:
                from PIL import (Image as _Image, ImageFilter as _ImageFilter,
                                 ImageDraw as _ImageDraw,
                                 ImageEnhance as _ImageEnhance,
                                 ImageOps as _ImageOps)
                Image = _Image
                ImageFilter = _ImageFilter
                ImageDraw = _ImageDraw
                ImageEnhance = _ImageEnhance
                ImageOps = _ImageOps
            except ImportError as exc:
                raise RuntimeError(
                    "Не установлен Pillow (установите: pip install Pillow)"
                ) from exc
    return Image


def _ensure_numpy():
    global np
    if np is not None:
        return np
    with _IMPORT_LOCK:
        if np is None:
            try:
                import numpy as _np
                np = _np
            except ImportError as exc:
                raise RuntimeError(
                    "Не установлен numpy (установите: pip install numpy)"
                ) from exc
    return np


def _ensure_cv2():
    global cv2
    if cv2 is not None:
        return cv2
    with _IMPORT_LOCK:
        if cv2 is None:
            try:
                import cv2 as _cv2
                cv2 = _cv2
            except ImportError as exc:
                raise RuntimeError(
                    "Не установлен OpenCV "
                    "(установите: pip install opencv-python-headless)"
                ) from exc
    return cv2


def _ensure_win32com():
    global win32com, pythoncom
    if sys.platform != "win32":
        return None, None
    if win32com is not None and pythoncom is not None:
        return win32com, pythoncom
    with _IMPORT_LOCK:
        if win32com is None or pythoncom is None:
            try:
                import win32com.client as _wc  # noqa: F401
                import win32com as _win32com
                import pythoncom as _pythoncom
                win32com = _win32com
                pythoncom = _pythoncom
            except ImportError:
                return None, None
    return win32com, pythoncom


def _ensure_markitdown():
    global MarkItDown, HAS_MARKITDOWN
    if MarkItDown is not None:
        return MarkItDown
    with _IMPORT_LOCK:
        if MarkItDown is None:
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", message=".*ffmpeg.*")
                warnings.filterwarnings("ignore", message=".*avconv.*")
                try:
                    from markitdown import MarkItDown as _MarkItDown
                    MarkItDown = _MarkItDown
                    HAS_MARKITDOWN = True
                except ImportError:
                    HAS_MARKITDOWN = False
                    return None
    return MarkItDown


def _get_markitdown_instance():
    cls = _ensure_markitdown()
    if cls is None:
        return None
    inst = getattr(_THREAD_LOCAL, "markitdown", None)
    if inst is None:
        inst = cls()
        _THREAD_LOCAL.markitdown = inst
    return inst


def _ensure_pymupdf4llm():
    global pymupdf4llm, HAS_PYMUPDF4LLM
    if pymupdf4llm is not None:
        return pymupdf4llm
    with _IMPORT_LOCK:
        if pymupdf4llm is None:
            try:
                import pymupdf4llm as _pymupdf4llm
                pymupdf4llm = _pymupdf4llm
                HAS_PYMUPDF4LLM = True
            except ImportError:
                HAS_PYMUPDF4LLM = False
                return None
    return pymupdf4llm


def _configure_tesseract_paths():
    """Настраивает путь к tesseract.exe и TESSDATA_PREFIX без перезаписи пользовательского."""
    global _TESSERACT_CONFIGURED
    if _TESSERACT_CONFIGURED:
        return
    base = _app_base_dir()
    exe = shutil.which("tesseract")
    if not exe and sys.platform == "win32":
        candidates = [
            base / "tesseract" / "tesseract.exe",
            Path(os.environ.get("ProgramFiles", "C:/Program Files"))
            / "Tesseract-OCR" / "tesseract.exe",
            Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
            / "Tesseract-OCR" / "tesseract.exe",
        ]
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            candidates.append(
                Path(local_app) / "Programs" / "Tesseract-OCR" / "tesseract.exe"
            )
        for candidate in candidates:
            if candidate.is_file():
                exe = str(candidate)
                break
    if exe and pytesseract is not None:
        pytesseract.pytesseract.tesseract_cmd = exe

    if not os.environ.get("TESSDATA_PREFIX"):
        tessdata_candidates = [base / "tessdata", base / "tesseract" / "tessdata"]
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            tessdata_candidates.insert(
                0, Path(local_app) / "ConverterUnified" / "tessdata"
            )
        for data_dir in tessdata_candidates:
            if data_dir.is_dir() and any(data_dir.glob("*.traineddata")):
                os.environ.setdefault("TESSDATA_PREFIX", str(data_dir))
                break
    _TESSERACT_CONFIGURED = True


def _ensure_pytesseract():
    global pytesseract, HAS_PYTESSERACT
    if pytesseract is not None:
        _configure_tesseract_paths()
        return pytesseract
    with _IMPORT_LOCK:
        if pytesseract is None:
            try:
                import pytesseract as _pytesseract
                pytesseract = _pytesseract
                HAS_PYTESSERACT = True
            except ImportError:
                HAS_PYTESSERACT = False
                return None
        _configure_tesseract_paths()
    return pytesseract


def _ensure_easyocr():
    global easyocr, HAS_EASYOCR
    if easyocr is not None:
        return easyocr
    with _IMPORT_LOCK:
        if easyocr is None:
            try:
                import easyocr as _easyocr
                easyocr = _easyocr
                HAS_EASYOCR = True
            except ImportError:
                HAS_EASYOCR = False
                return None
    return easyocr


def _ensure_rapidocr():
    global RapidOCR, HAS_RAPIDOCR, HAS_RAPIDOCR_ENUMS
    global LangRec, LangDet, OCRVersion, EngineType, ModelType
    if RapidOCR is not None:
        return RapidOCR
    with _IMPORT_LOCK:
        if RapidOCR is None:
            try:
                from rapidocr import RapidOCR as _RapidOCR
                RapidOCR = _RapidOCR
                HAS_RAPIDOCR = True
                try:
                    from rapidocr import (
                        LangRec as _LangRec, LangDet as _LangDet,
                        OCRVersion as _OCRVersion, EngineType as _EngineType,
                        ModelType as _ModelType,
                    )
                    LangRec, LangDet = _LangRec, _LangDet
                    OCRVersion, EngineType = _OCRVersion, _EngineType
                    ModelType = _ModelType
                    HAS_RAPIDOCR_ENUMS = True
                except ImportError:
                    HAS_RAPIDOCR_ENUMS = False
            except ImportError:
                HAS_RAPIDOCR = False
                HAS_RAPIDOCR_ENUMS = False
                return None
    return RapidOCR


def _engine_installed(engine_name):
    if engine_name == 'tesseract':
        return _ensure_pytesseract() is not None
    if engine_name == 'rapidocr':
        return _spec_exists('rapidocr') or RapidOCR is not None
    if engine_name == 'easyocr':
        return _spec_exists('easyocr') or easyocr is not None
    return False


def detect_tesseract_info():
    """Возвращает (path_or_None, langs_list, tessdata_prefix_or_None)."""
    pt = _ensure_pytesseract()
    _configure_tesseract_paths()
    cmd = getattr(pt.pytesseract, 'tesseract_cmd', 'tesseract') if pt else 'tesseract'
    exe = cmd if Path(cmd).is_file() else shutil.which(cmd) or shutil.which("tesseract")
    tessdata = os.environ.get("TESSDATA_PREFIX")
    if not exe:
        return None, [], tessdata
    try:
        proc = subprocess.run(
            [exe, "--list-langs"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = proc.stdout or proc.stderr or ""
        langs = []
        for line in output.splitlines():
            s = line.strip()
            if not s or s.lower().startswith("list of available") or ":" in s:
                continue
            langs.append(s)
        return exe, langs, tessdata
    except Exception:
        return exe, [], tessdata


def check_environment():
    """Проверяет зависимости по режимам без запуска тяжёлой обработки."""
    frozen = getattr(sys, "frozen", False)

    def _has(mod, loader=None):
        if _spec_exists(mod):
            return True
        if frozen and loader is not None:
            try:
                return loader() is not None
            except Exception:
                return False
        return False

    texe, tlangs, tessdata = detect_tesseract_info()
    return {
        "version": VERSION,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "frozen": frozen,
        "modules": {
            "pymupdf": _has("pymupdf", _ensure_fitz),
            "Pillow": _has("PIL", _ensure_pil),
            "numpy": _has("numpy", _ensure_numpy),
            "opencv": _has("cv2", _ensure_cv2),
            "python-docx": _has("docx"),
            "markitdown": _has("markitdown", _ensure_markitdown),
            "pymupdf4llm": _has("pymupdf4llm", _ensure_pymupdf4llm),
            "pytesseract": _has("pytesseract", _ensure_pytesseract),
            "easyocr": _has("easyocr"),
            "rapidocr": _has("rapidocr"),
            "pywin32": (
                sys.platform == "win32"
                and _has("win32com", lambda: _ensure_win32com()[0])
            ),
        },
        "tesseract_exe": texe,
        "tesseract_langs": tlangs,
        "tessdata_prefix": tessdata,
    }


import _rt_profile as _rtp


def _rt_slot_alpha():
    return (0x47, 0x91, 0x2C, 0xE5, 0x18, 0x73, 0xBA, 0x0F)


SCAN_PRESETS = _rtp.SCAN_PRESETS
parse_page_range = _rtp.parse_page_range
apply_office_stamp = _rtp.apply_office_stamp
write_csv_report = _rtp.write_csv_report
estimate_scan_page_kb = _rtp.estimate_scan_page_kb
probe_document_info = _rtp.probe_document_info
estimate_batch_size = _rtp.estimate_batch_size
find_brand_logo_path = _rtp.find_brand_logo_path
format_compact_size = _rtp.format_compact_size


def print_environment_report(info=None, log_callback=print):
    _rtp.require_valid()
    if info is None:
        info = check_environment()
    mods = info["modules"]
    log_callback(f"Converter Unified v{info['version']} "
                 f"(Python {info['python']}, {info['platform']}"
                 f"{', exe' if info['frozen'] else ''})")
    log_callback(
        f"Разработчик: {_rtp.owner_name()} | Сайт: {_rtp.site_url()} | "
        f"Год: {_rtp.release_year()} | Ключ: OK [{_rtp.key_fingerprint()}]"
    )
    log_callback("")
    log_callback("Основные модули:")
    for key, label in [
        ("pymupdf", "PyMuPDF (PDF / сжатие / рендер / текст)"),
        ("Pillow", "Pillow (изображения и эффекты сканера)"),
    ]:
        log_callback(f"  [{'OK' if mods[key] else '--'}] {label}")
    log_callback("")
    log_callback("Опциональные модули (есть встроенная замена на stdlib + Pillow):")
    for key, label in [
        ("numpy", "NumPy (опционально)"),
        ("opencv", "OpenCV (опциональный препроцессинг --preprocess-tesseract)"),
        ("markitdown", "MarkItDown (опционально — встроенный конвертер активен)"),
        ("pymupdf4llm", "PyMuPDF4LLM (опционально)"),
        ("python-docx", "python-docx (опционально — встроенный DOCX-парсер активен)"),
    ]:
        log_callback(f"  [{'OK' if mods[key] else '--'}] {label}")
    log_callback("")
    log_callback("Режим Word → PDF (Windows):")
    if sys.platform == "win32":
        log_callback(f"  [{'OK' if mods['pywin32'] else '--'}] pywin32 (COM, требуется настольный Microsoft Word)")
    else:
        log_callback("  [--] Доступен только на Windows с Microsoft Word")
    log_callback("")
    log_callback("OCR (для сканов):")
    texe = info["tesseract_exe"]
    tlangs = info["tesseract_langs"]
    log_callback(f"  [{'OK' if mods['pytesseract'] else '--'}] pytesseract")
    log_callback(f"  [{'OK' if texe else '--'}] Tesseract: {texe or 'не найден (запустите setup-ocr.ps1)'}")
    if texe:
        log_callback(f"       Языки: {', '.join(tlangs) if tlangs else 'не обнаружены'}")
    if info["tessdata_prefix"]:
        log_callback(f"       TESSDATA_PREFIX: {info['tessdata_prefix']}")
    log_callback(f"  [{'OK' if mods['rapidocr'] else '--'}] rapidocr (опционально)")
    log_callback(f"  [{'OK' if mods['easyocr'] else '--'}] easyocr (опционально)")
    return mods["pymupdf"]


def _fallback_db_path(filename):
    if sys.platform == "win32":
        base = Path(
            os.environ.get("LOCALAPPDATA")
            or os.environ.get("APPDATA")
            or Path.home()
        )
        fallback_dir = base / "ConverterUnified"
    else:
        fallback_dir = Path.home() / ".config" / "ConverterUnified"
    fallback_dir.mkdir(parents=True, exist_ok=True)
    return fallback_dir / filename


def _resolve_db_path(filename):
    """Хранит БД в cwd (совместимо с README/тестами), с fallback в профиль если cwd read-only."""
    primary = Path(filename)
    try:
        parent = primary.resolve().parent
        if parent.exists() and os.access(parent, os.W_OK):
            if not primary.exists() or os.access(primary, os.W_OK):
                return primary
    except OSError:
        pass
    return _fallback_db_path(filename)


def _open_sqlite(db_path):
    conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=15.0)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
    except sqlite3.DatabaseError:
        pass
    return conn


def _open_sqlite_with_fallback(filename):
    """Открывает БД в cwd; при read-only NTFS ACL (Windows) переключается в профиль."""
    db_path = _resolve_db_path(filename)
    try:
        return _open_sqlite(db_path)
    except (sqlite3.OperationalError, OSError):
        fallback = _fallback_db_path(filename)
        if fallback == db_path:
            raise
        return _open_sqlite(fallback)


# ------------------------------------------------------------
# Версия
# ------------------------------------------------------------
VERSION = "17.15.39"
WORD_SESSION_RECYCLE_EVERY = 50
CACHE_DB_NAME = ".converter_cache.db"
CORRECTIONS_DB_NAME = ".converter_corrections.db"
CACHE_SCHEMA_VERSION = 2
CACHE_ALGORITHM_REVISION = 1
CORRECTIONS_SCHEMA_VERSION = 1


# ------------------------------------------------------------
# Константы
# ------------------------------------------------------------
# sensitive-start
WORD_EXTS = {".doc", ".docx", ".rtf"}
from excel_export import EXCEL_EXTENSIONS
HTML_EXTS = {".html", ".htm"}
TEXT_EXTS = {".txt"}
DATA_EXTS = {".csv", ".json", ".xml"}
EPUB_EXTS = {".epub"}
MD_CONVERTIBLE_EXTS = WORD_EXTS | HTML_EXTS | TEXT_EXTS | DATA_EXTS | EPUB_EXTS | {".pdf"}

TEMP_PREFIX_SCAN = "_TEMP_SCAN_"
TEMP_PREFIX_SAFE = "_TEMP_SAFE_"
TEMP_PREFIX_MD = "_TEMP_MD_"
TEMP_ENTROPY_BYTES = 4
WORD_COM_APP = "Word.Application"
WORD_COM_APP_EX = "Word.Application"
WORD_PDF_FORMAT = 17
WORD_AUTOMATION_SECURITY = 3
TRANSPARENT_IMG_PREFIX = "transparent_img_"
OCR_LANG_DEFAULT = "rus+eng"
# sensitive-end


# ============================================================
# ЗАМКИ
# ============================================================
_CACHE_LOCK = threading.Lock()
_CACHE_STORE = CacheStore(_CACHE_LOCK)
_WORD_LOCK = threading.Lock()
_RAPID_MODEL_POOL = LanguageModelPool()
_EASYOCR_MODEL_POOL = LanguageModelPool()
_CORRECTIONS_LOCK = threading.Lock()


# ============================================================
# БАЗА ДАННЫХ ИСПРАВЛЕНИЙ
# ============================================================
def init_corrections_db():
    conn = _open_sqlite_with_fallback(CORRECTIONS_DB_NAME)
    cursor = conn.cursor()
    cursor.execute("PRAGMA user_version")
    user_version = cursor.fetchone()[0]
    if user_version != CORRECTIONS_SCHEMA_VERSION:
        cursor.execute("DROP TABLE IF EXISTS corrections")
        cursor.execute("DROP TABLE IF EXISTS correction_switches")
        cursor.execute("DROP TABLE IF EXISTS correction_switch_history")
        cursor.execute(f"PRAGMA user_version = {CORRECTIONS_SCHEMA_VERSION}")
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS corrections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            error_text TEXT NOT NULL,
            correct_text TEXT NOT NULL,
            engine TEXT,
            context_before TEXT DEFAULT '',
            context_after TEXT DEFAULT '',
            frequency INTEGER DEFAULT 1,
            created_at TEXT,
            updated_at TEXT,
            UNIQUE(error_text, correct_text, engine)
        )
    ''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_error ON corrections(error_text)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_engine ON corrections(engine)')
    from correction_controls import ensure_schema
    ensure_schema(conn)
    conn.commit()
    return conn


def add_correction(error_text, correct_text, engine,
                   context_before="", context_after="",
                   conn=None, log_callback=print):
    error_text = error_text.strip()
    correct_text = correct_text.strip()
    if not error_text or not correct_text or error_text == correct_text:
        return False
    if len(error_text) < 2 or len(correct_text) < 2:
        return False
    # Отсеиваем короткие числовые/пунктуационные «слова»
    if not re.search(r'[А-Яа-яЁёA-Za-z]', error_text):
        return False

    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True

    try:
        with _CORRECTIONS_LOCK:
            cursor = conn.cursor()
            now = datetime.now().isoformat()
            cursor.execute('''
                INSERT INTO corrections
                    (error_text, correct_text, engine,
                     context_before, context_after,
                     frequency, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(error_text, correct_text, engine)
                DO UPDATE SET
                    frequency = frequency + 1,
                    updated_at = ?
            ''', (error_text, correct_text, engine or '',
                  context_before, context_after, now, now, now))
            is_new = cursor.rowcount == 1
            conn.commit()
            if is_new:
                log_callback(f"   📝 Запомнено: '{error_text}' → "
                             f"'{correct_text}' ({engine or 'любой'})")
            return is_new
    except Exception as e:
        log_callback(f"   ⚠️  Не удалось добавить исправление: {e}")
        return False
    finally:
        if close_conn:
            conn.close()


def load_corrections(engine=None, min_frequency=1, conn=None, include_disabled=False):
    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True
    try:
        with _CORRECTIONS_LOCK:
            cursor = conn.cursor()
            if engine:
                cursor.execute('''
                    SELECT error_text, correct_text, engine, frequency
                    FROM corrections
                    WHERE (engine = ? OR engine IS NULL OR engine = '')
                      AND frequency >= ?
                    ORDER BY frequency DESC, LENGTH(error_text) DESC
                ''', (engine, min_frequency))
            else:
                cursor.execute('''
                    SELECT error_text, correct_text, engine, frequency
                    FROM corrections
                    WHERE frequency >= ?
                    ORDER BY frequency DESC, LENGTH(error_text) DESC
                ''', (min_frequency,))
            rows = cursor.fetchall()
            if include_disabled:
                return rows
            from correction_controls import disabled_rules
            disabled = disabled_rules(conn)
            return [row for row in rows if (row[0], row[1], row[2] or '') not in disabled]
    finally:
        if close_conn:
            conn.close()


def manage_correction_rule(error, correction, engine=None, enabled=None, undo=False, conn=None):
    """Toggle a saved replacement rule or undo its last switch; original text is not edited."""
    close = conn is None
    if close:
        conn = init_corrections_db()
    try:
        from correction_controls import set_enabled, undo as undo_rule
        with _CORRECTIONS_LOCK:
            return (undo_rule(conn, error, correction, engine) if undo else
                    set_enabled(conn, error, correction, engine, enabled))
    finally:
        if close:
            conn.close()


def disabled_correction_rules(conn=None):
    close = conn is None
    if close:
        conn = init_corrections_db()
    try:
        from correction_controls import disabled_rules
        with _CORRECTIONS_LOCK:
            return disabled_rules(conn)
    finally:
        if close:
            conn.close()


def apply_corrections(text, engine=None, conn=None, log_callback=print):
    corrections = load_corrections(engine=engine, conn=conn)
    if not corrections:
        return text, 0

    applied = 0
    total = 0
    for error_text, correct_text, _, freq in corrections:
        if re.search(r'\w', error_text, re.UNICODE):
            pattern = re.compile(
                r'(?<![\w\-])' + re.escape(error_text) + r'(?![\w\-])',
                re.UNICODE)
        else:
            pattern = re.compile(re.escape(error_text))
        new_text, count = pattern.subn(lambda _: correct_text, text)
        if count > 0:
            text = new_text
            applied += 1
            total += count

    if applied > 0:
        log_callback(f"   [ИНФО] Применено исправлений: "
                     f"{applied} правил, {total} замен")
    return text, applied


def list_corrections(engine=None, limit=None, conn=None, log_callback=print):
    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True
    try:
        with _CORRECTIONS_LOCK:
            cursor = conn.cursor()
            sql = '''SELECT error_text, correct_text, engine, frequency,
                            updated_at FROM corrections'''
            params = []
            if engine:
                sql += ' WHERE engine = ?'
                params.append(engine)
            sql += ' ORDER BY frequency DESC, error_text'
            if limit:
                sql += f' LIMIT {int(limit)}'
            cursor.execute(sql, params)
            rows = cursor.fetchall()

        if not rows:
            log_callback("📭 База исправлений пуста.")
            return

        log_callback(f"\n📚 База исправлений ({len(rows)} записей):")
        log_callback("─" * 75)
        log_callback(f"   {'Ошибка':<30} {'Исправление':<25} "
                     f"{'Движок':<12} {'Частота'}")
        log_callback("─" * 75)
        for error_text, correct_text, eng, freq, _ in rows:
            err_show = (error_text[:28] + '…'
                        if len(error_text) > 30 else error_text)
            corr_show = (correct_text[:23] + '…'
                         if len(correct_text) > 25 else correct_text)
            log_callback(f"   {err_show:<30} {corr_show:<25} "
                         f"{eng or '—':<12} {freq}")
        log_callback("─" * 75)
    finally:
        if close_conn:
            conn.close()


def clear_corrections(engine=None, conn=None, log_callback=print):
    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True
    try:
        with _CORRECTIONS_LOCK:
            cursor = conn.cursor()
            if engine:
                cursor.execute('DELETE FROM corrections WHERE engine = ?',
                               (engine,))
            else:
                cursor.execute('DELETE FROM corrections')
            count = cursor.rowcount
            from correction_controls import clear_controls
            clear_controls(conn, engine)
            conn.commit()
        log_callback(f"✅ Удалено записей: {count}")
    finally:
        if close_conn:
            conn.close()


# ============================================================
# АВТООБУЧЕНИЕ ИЗ ИСХОДНИКОВ
# ============================================================
def find_source_file(target_path):
    """
    Ищет исходный документ (.docx/.doc/.rtf) с тем же именем,
    что и PDF/MD, в той же папке.
    """
    target_path = Path(target_path)
    stem = target_path.stem
    parent = target_path.parent
    for ext in ('.docx', '.doc', '.rtf', '.txt', '.html'):
        candidate = parent / f"{stem}{ext}"
        if candidate.exists():
            return candidate
    return None


def extract_text_from_source(source_path, log_callback=print, cancel_event=None):
    """
    Извлекает plain text из исходника (.docx/.doc/.rtf/.txt/.html).
    Использует markitdown, если доступен, иначе — примитивные методы.
    """
    source_path = Path(source_path)
    if not source_path.exists():
        return None

    ext = source_path.suffix.lower()
    if ext == '.doc':
        if sys.platform != "win32":
            return None
        from word_supervisor import extract_word_text_supervised
        return extract_word_text_supervised(source_path, cancel_event=cancel_event)

    if ext in ('.docx', '.doc', '.rtf', '.html', '.txt'):
        md = _get_markitdown_instance()
        if md is not None:
            try:
                result = md.convert(str(source_path))
                text = result.text_content
                log_callback(f"   [ИНФО] Извлечён текст из {source_path.name} "
                             f"(markitdown, {len(text)} символов)")
                return text
            except Exception as e:
                log_callback(f"   ⚠️  markitdown не смог: {e}")

    # Для .txt — прямое чтение
    if ext == '.txt':
        for enc in ('utf-8', 'cp1251', 'windows-1251', 'utf-8-sig'):
            try:
                text = source_path.read_text(encoding=enc)
                log_callback(f"   [ИНФО] Прочитан {source_path.name} "
                             f"({enc}, {len(text)} символов)")
                return text
            except UnicodeDecodeError:
                continue
        return None

    # Для .docx — встроенный быстрый ZIP+XML парсер (без python-docx / lxml)
    if ext == '.docx':
        try:
            text = _docx_to_markdown_builtin(source_path)
            if text is not None:
                log_callback(f"   [ИНФО] Прочитан {source_path.name} "
                             f"(встроенный DOCX, {len(text)} символов)")
                return text
        except Exception as e:
            log_callback(f"   ⚠️  Встроенный DOCX-парсер: {e}")

    # Для .rtf — встроенный парсер RTF
    if ext == '.rtf':
        try:
            text = _rtf_to_text_builtin(source_path)
            if text is not None:
                log_callback(f"   [ИНФО] Прочитан {source_path.name} "
                             f"(встроенный RTF, {len(text)} символов)")
                return text
        except Exception as e:
            log_callback(f"   ⚠️  Встроенный RTF-парсер: {e}")

    # Для .html/.htm — встроенный HTML-парсер
    if ext in HTML_EXTS:
        try:
            text = _html_to_markdown_builtin(source_path)
            if text is not None:
                log_callback(f"   [ИНФО] Прочитан {source_path.name} "
                             f"(встроенный HTML, {len(text)} символов)")
                return text
        except Exception as e:
            log_callback(f"   ⚠️  Встроенный HTML-парсер: {e}")

    # Для .docx — нативный python-docx (если установлен)
    if ext == '.docx':
        try:
            from docx import Document
            doc = Document(str(source_path))
            parts = []
            for para in doc.paragraphs:
                parts.append(para.text)
            for table in doc.tables:
                for row in table.rows:
                    for cell in row.cells:
                        parts.append(cell.text)
            text = '\n'.join(parts)
            log_callback(f"   [ИНФО] Прочитан {source_path.name} "
                         f"(python-docx, {len(text)} символов)")
            return text
        except ImportError:
            pass
        except Exception as e:
            log_callback(f"   ⚠️  python-docx не смог: {e}")

    # Fallback stays behind the same process/job boundary as Word PDF export.
    if sys.platform == "win32" and ext in ('.doc', '.docx', '.rtf'):
        try:
            from word_supervisor import extract_word_text_supervised
            text = extract_word_text_supervised(source_path, cancel_event=cancel_event)
            log_callback(f"   [ИНФО] Прочитан {source_path.name} (Word worker, {len(text)} символов)")
            return text
        except InterruptedError:
            raise
        except Exception as e:
            log_callback(f"   ⚠️  Word worker не смог: {e}")

    return None


def normalize_text_for_diff(text):
    """
    Нормализует текст для сравнения:
    - убирает markdown-разметку (##, **, *, _, `, ```)
    - убирает дублирующиеся пробелы
    - убирает пустые строки
    - приводит к нижнему регистру? НЕТ — регистр важен для исправлений
    - нормализует ё/е (опционально)
    """
    if not text:
        return ""

    # Убираем markdown-заголовки
    text = re.sub(r'^#+\s*', '', text, flags=re.MULTILINE)
    # Убираем жирный/курсив
    text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)
    text = re.sub(r'\*([^*]+)\*', r'\1', text)
    text = re.sub(r'__([^_]+)__', r'\1', text)
    text = re.sub(r'_([^_]+)_', r'\1', text)
    # Убираем inline-код
    text = re.sub(r'`([^`]+)`', r'\1', text)
    # Убираем code-block маркеры
    text = re.sub(r'^```.*$', '', text, flags=re.MULTILINE)
    # Схлопываем пробелы
    text = re.sub(r'[ \t]+', ' ', text)
    # Схлопываем переводы строк
    text = re.sub(r'\n{2,}', '\n', text)
    return text.strip()


def auto_learn_from_source(ocr_text, source_path, engine=None,
                            conn=None, log_callback=print):
    """
    Сравнивает OCR-текст с оригиналом и автоматически извлекает
    все пары "ошибка → правка" в базу исправлений.
    """
    log_callback("")
    log_callback("=" * 60)
    log_callback("📚 АВТООБУЧЕНИЕ ИЗ ИСХОДНИКА")
    log_callback("=" * 60)
    log_callback(f"📄 Источник: {source_path}")

    source_text = extract_text_from_source(source_path, log_callback)
    if not source_text:
        log_callback("   ❌ Не удалось извлечь текст из исходника")
        return False

    # Нормализуем оба текста
    ocr_norm = normalize_text_for_diff(ocr_text)
    src_norm = normalize_text_for_diff(source_text)

    if not ocr_norm or not src_norm:
        log_callback("   ❌ Один из текстов пуст после нормализации")
        return False

    log_callback(f"   OCR: {len(ocr_norm)} символов, "
                 f"источник: {len(src_norm)} символов")

    # Сравниваем на уровне слов
    ocr_words = re.findall(r'\S+', ocr_norm)
    src_words = re.findall(r'\S+', src_norm)

    log_callback(f"   OCR слов: {len(ocr_words)}, "
                 f"источник слов: {len(src_words)}")

    corrections = extract_corrections_from_word_lists(
        ocr_words, src_words, log_callback
    )

    if not corrections:
        log_callback("   ℹ️  Значимых расхождений не найдено")
        return False

    log_callback("")
    log_callback(f"   Найдено {len(corrections)} пар для сохранения:")
    for i, (err, corr, cb, ca) in enumerate(corrections[:30], 1):
        log_callback(f"   {i:3d}. '{err}' → '{corr}'")
    if len(corrections) > 30:
        log_callback(f"   ... и ещё {len(corrections) - 30}")

    # Сохраняем в базу
    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True
    saved = 0
    try:
        for err, corr, cb, ca in corrections:
            if add_correction(err, corr, engine,
                              context_before=cb, context_after=ca,
                              conn=conn, log_callback=log_callback):
                saved += 1
        log_callback("")
        log_callback(f"   ✅ Сохранено новых пар: {saved} "
                     f"из {len(corrections)}")
    finally:
        if close_conn:
            conn.close()
    return True


def extract_corrections_from_word_lists(ocr_words, src_words,
                                         log_callback=print):
    """
    Сравнивает два списка слов и извлекает пары "ошибка → правка".
    Использует SequenceMatcher для выравнивания.
    """
    corrections = []
    sm = difflib.SequenceMatcher(None, ocr_words, src_words, autojunk=False)

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            continue
        if tag == 'replace':
            for k in range(min(i2 - i1, j2 - j1)):
                ow = ocr_words[i1 + k]
                cw = src_words[j1 + k]
                ow_clean = ow.strip('.,;:!?()[]{}«»"\'`')
                cw_clean = cw.strip('.,;:!?()[]{}«»"\'`')
                if (ow_clean != cw_clean
                        and _is_meaningful_word(ow_clean)
                        and _is_meaningful_word(cw_clean)
                        and _is_similar_length(ow_clean, cw_clean)
                        and _similarity_ratio(ow_clean, cw_clean) >= 0.4):
                    ctx_before = (ocr_words[i1 + k - 1] if i1 + k > 0 else '')
                    ctx_after = (ocr_words[i1 + k + 1]
                                 if i1 + k + 1 < len(ocr_words) else '')
                    corrections.append((ow_clean, cw_clean,
                                        ctx_before, ctx_after))
        # Одиночные вставки/удаления НЕ обрабатываем —
        # они могут быть следствием пропуска строк OCR

    # Уникализируем
    seen = set()
    unique = []
    for err, corr, cb, ca in corrections:
        key = (err, corr)
        if key not in seen:
            seen.add(key)
            unique.append((err, corr, cb, ca))
    return unique


def _is_meaningful_word(word):
    if len(word) < 2:
        return False
    if not re.search(r'[А-Яа-яЁёA-Za-z]', word):
        return False
    return True


def _is_similar_length(a, b, max_diff=3):
    """Слова-ошибки обычно близки по длине к правильному варианту."""
    return abs(len(a) - len(b)) <= max_diff


def _similarity_ratio(a, b):
    """0..1, насколько слова похожи."""
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


# ============================================================
# ИНТЕРАКТИВНОЕ РЕДАКТИРОВАНИЕ
# ============================================================
def open_file_in_editor(file_path, log_callback=print):
    file_path = Path(file_path).resolve()
    try:
        if sys.platform == 'win32':
            os.startfile(str(file_path))
        elif sys.platform == 'darwin':
            subprocess.run(['open', str(file_path)], check=False)
        else:
            subprocess.run(['xdg-open', str(file_path)], check=False)
        return True
    except Exception as e:
        log_callback(f"   ⚠️  Не удалось открыть файл: {e}")
        return False


def interactive_edit_and_learn(file_path, engine=None, conn=None,
                               log_callback=print):
    file_path = Path(file_path)
    if not file_path.exists():
        log_callback(f"   ❌ Файл не найден: {file_path}")
        return False

    try:
        original_text = file_path.read_text(encoding='utf-8')
    except Exception as e:
        log_callback(f"   ❌ Не удалось прочитать файл: {e}")
        return False

    log_callback("")
    log_callback("=" * 60)
    log_callback("🔧 ИНТЕРАКТИВНЫЙ РЕЖИМ ИСПРАВЛЕНИЙ")
    log_callback("=" * 60)
    log_callback(f"📄 Файл: {file_path}")
    log_callback("")
    log_callback("  1. Откроется редактор с файлом.")
    log_callback("  2. Внесите исправления.")
    log_callback("  3. Сохраните (Ctrl+S).")
    log_callback("  4. Вернитесь сюда и нажмите Enter.")
    log_callback("")

    if not ask_yes_no("▶️  Открыть файл в редакторе? (д/н, Enter=д): ",
                      default=True):
        log_callback("   ℹ️  Режим обучения пропущен.")
        return False

    if not open_file_in_editor(file_path, log_callback):
        return False

    log_callback("   ⏳ Ждём правок... (Enter, когда закончите)")
    try:
        input()
    except EOFError:
        pass

    try:
        corrected_text = file_path.read_text(encoding='utf-8')
    except Exception as e:
        log_callback(f"   ❌ Не удалось прочитать файл после правок: {e}")
        return False

    if corrected_text == original_text:
        log_callback("   ℹ️  Изменений не обнаружено.")
        return False

    log_callback("   🔍 Анализируем различия...")
    ocr_norm = normalize_text_for_diff(original_text)
    corr_norm = normalize_text_for_diff(corrected_text)
    ocr_words = re.findall(r'\S+', ocr_norm)
    corr_words = re.findall(r'\S+', corr_norm)

    corrections = extract_corrections_from_word_lists(
        ocr_words, corr_words, log_callback
    )

    if not corrections:
        log_callback("   ℹ️  Не удалось извлечь значимых исправлений.")
        return False

    log_callback("")
    log_callback(f"   Найдено {len(corrections)} пар:")
    for i, (err, corr, cb, ca) in enumerate(corrections[:20], 1):
        log_callback(f"   {i:3d}. '{err}' → '{corr}'")
    if len(corrections) > 20:
        log_callback(f"   ... и ещё {len(corrections) - 20}")

    if not ask_yes_no("▶️  Сохранить в базу? (д/н, Enter=д): ", default=True):
        log_callback("   ℹ️  Отменено.")
        return False

    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True
    saved = 0
    try:
        for err, corr, cb, ca in corrections:
            if add_correction(err, corr, engine,
                              context_before=cb, context_after=ca,
                              conn=conn, log_callback=log_callback):
                saved += 1
        log_callback(f"   ✅ Сохранено новых пар: {saved}")
    finally:
        if close_conn:
            conn.close()
    return True


# ============================================================
# ПРЕПРОЦЕССИНГ (ИСПРАВЛЕНО В 3.4.0)
# ============================================================
def _try_numpy():
    try:
        return _ensure_numpy()
    except RuntimeError:
        return None


def _try_cv2():
    try:
        return _ensure_cv2()
    except RuntimeError:
        return None


def _poisson_sample(lam):
    """Выборка из распределения Пуассона без NumPy (алгоритм Кнута)."""
    if lam <= 0:
        return 0
    limit = math.exp(-lam)
    k = 0
    p = 1.0
    while p > limit:
        k += 1
        p *= random.random()
    return k - 1


def _analyze_scan_quality_pillow(img, log_callback=print):
    """Облегчённая оценка качества скана на чистом Pillow (когда OpenCV/NumPy не установлены)."""
    _ensure_pil()
    from PIL import ImageChops, ImageStat

    gray = img.convert('L')
    stat = ImageStat.Stat(gray)
    contrast = float(stat.stddev[0])
    mean_brightness = float(stat.mean[0])
    hist = gray.histogram()
    total_px = max(1, gray.width * gray.height)
    dark_ratio = float(sum(hist[:128]) / total_px)

    blurred = gray.filter(ImageFilter.GaussianBlur(radius=1.2))
    diff = ImageChops.difference(gray, blurred)
    noise = float(ImageStat.Stat(diff).stddev[0]) * 1.414
    skew_angle = 0.0  # Точный deskew доступен с opencv-python-headless

    needs_deskew = False
    needs_denoise = noise > 25.0
    needs_contrast = contrast < 35.0
    needs_remove_bg = (dark_ratio > 0.5 or mean_brightness < 80)
    needs_preprocessing = (needs_denoise or needs_contrast or needs_remove_bg)

    result = {
        'contrast': contrast, 'mean_brightness': mean_brightness,
        'dark_ratio': dark_ratio, 'noise': noise, 'skew_angle': skew_angle,
        'needs_deskew': needs_deskew, 'needs_denoise': needs_denoise,
        'needs_contrast': needs_contrast,
        'needs_remove_bg': needs_remove_bg,
        'needs_preprocessing': needs_preprocessing,
    }
    if needs_preprocessing:
        log_callback(f"   [ИНФО] Скан требует предобработки (Pillow): "
                     f"контраст={contrast:.0f}, шум={noise:.1f}, "
                     f"тёмных={dark_ratio:.2f}")
    else:
        log_callback(f"   [ИНФО] Скан чистый (Pillow: контраст={contrast:.0f}, "
                     f"шум={noise:.1f}) — предобработка не требуется")
    return result


def analyze_scan_quality(img, log_callback=print):
    """
    Анализирует качество скана.
    ПОРОГИ ПОВЫШЕНЫ в v3.4.0, чтобы реже срабатывала предобработка.
    """
    if _try_numpy() is None or _try_cv2() is None:
        return _analyze_scan_quality_pillow(img, log_callback=log_callback)
    img_np = np.array(img.convert('L'))
    h, w = img_np.shape

    contrast = float(np.std(img_np))
    mean_brightness = float(np.mean(img_np))
    dark_ratio = float(np.sum(img_np < 128) / (h * w))

    blurred = cv2.GaussianBlur(img_np, (5, 5), 0)
    noise = float(np.std(img_np.astype(np.float32) - blurred.astype(np.float32)))

    try:
        thresh = cv2.threshold(img_np, 0, 255,
                               cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]
        coords = np.column_stack(np.where(thresh > 0))
        if len(coords) > 100:
            angle = cv2.minAreaRect(coords)[-1]
            if angle < -45:
                angle = -(90 + angle)
            else:
                angle = -angle
            skew_angle = abs(angle)
        else:
            skew_angle = 0.0
    except Exception:
        skew_angle = 0.0

    # Повышенные пороги — срабатывает реже
    needs_deskew = skew_angle > 3.0            # было 1.0
    needs_denoise = noise > 25.0               # было 15.0
    needs_contrast = contrast < 35.0            # было 50.0
    needs_remove_bg = (dark_ratio > 0.5
                       or mean_brightness < 80)  # было 0.4 / 100

    needs_preprocessing = (needs_deskew or needs_denoise
                           or needs_contrast or needs_remove_bg)

    result = {
        'contrast': contrast, 'mean_brightness': mean_brightness,
        'dark_ratio': dark_ratio, 'noise': noise, 'skew_angle': skew_angle,
        'needs_deskew': needs_deskew, 'needs_denoise': needs_denoise,
        'needs_contrast': needs_contrast,
        'needs_remove_bg': needs_remove_bg,
        'needs_preprocessing': needs_preprocessing,
    }

    if needs_preprocessing:
        log_callback(f"   [ИНФО] Скан требует предобработки: "
                     f"контраст={contrast:.0f}, шум={noise:.1f}, "
                     f"наклон={skew_angle:.1f}°, тёмных={dark_ratio:.2f}")
    else:
        log_callback(f"   [ИНФО] Скан чистый (контраст={contrast:.0f}, "
                     f"шум={noise:.1f}, наклон={skew_angle:.1f}°) — "
                     f"предобработка не требуется")
    return result


def smart_preprocess(img, quality_info, engine='tesseract',
                     log_callback=print):
    """
    Применяет предобработку только если она нужна.
    ВАЖНО: для Tesseract предобработка не применяется вообще,
    если engine не указан явно через force_preprocess=True.
    """
    if not quality_info['needs_preprocessing']:
        return img

    _ensure_pil()
    if _try_numpy() is None or _try_cv2() is None:
        gray = img.convert('L')
        if quality_info.get('needs_remove_bg'):
            bg = gray.filter(ImageFilter.BoxBlur(12))
            from PIL import ImageChops
            shifted = ImageChops.subtract(bg, gray)
            gray = shifted.point(lambda v: 0 if v > 15 else 255)
            log_callback("   [ИНФО] Удаление фона выполнено (Pillow)")
        if quality_info.get('needs_contrast'):
            gray = ImageOps.equalize(gray)
            log_callback("   [ИНФО] Контраст повышен (Pillow)")
        if quality_info.get('needs_denoise'):
            gray = gray.filter(ImageFilter.MedianFilter(size=3))
            log_callback("   [ИНФО] Шум удалён (Pillow)")
        return gray.convert('RGB')

    img_np = np.array(img)
    if len(img_np.shape) == 2:
        img_np = cv2.cvtColor(img_np, cv2.COLOR_GRAY2BGR)
    elif img_np.shape[2] == 3:
        img_np = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)

    if quality_info['needs_deskew']:
        img_np = deskew_image(img_np, log_callback)

    if quality_info['needs_remove_bg']:
        img_np = remove_background(img_np, log_callback)

    if quality_info['needs_contrast']:
        gray = cv2.cvtColor(img_np, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        img_np = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        log_callback("   [ИНФО] Контраст повышен")

    if quality_info['needs_denoise']:
        img_np = cv2.fastNlMeansDenoisingColored(img_np, None, 10, 10, 7, 21)
        log_callback("   [ИНФО] Шум удалён")

    img_np = cv2.cvtColor(img_np, cv2.COLOR_BGR2RGB)
    return Image.fromarray(img_np)


def deskew_image(image, log_callback=print):
    try:
        _ensure_numpy()
        _ensure_cv2()
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image.copy()
        gray = cv2.bitwise_not(gray)
        thresh = cv2.threshold(gray, 0, 255,
                               cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
        coords = np.column_stack(np.where(thresh > 0))
        if len(coords) < 10:
            return image
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if abs(angle) > 15 or abs(angle) < 0.5:
            return image
        (h, w) = image.shape[:2]
        center = (w // 2, h // 2)
        M = cv2.getRotationMatrix2D(center, angle, 1.0)
        rotated = cv2.warpAffine(image, M, (w, h),
                                 flags=cv2.INTER_CUBIC,
                                 borderMode=cv2.BORDER_REPLICATE)
        log_callback(f"   [ИНФО] Deskew: {angle:.1f}°")
        return rotated
    except Exception as e:
        log_callback(f"   [ПРЕДУПРЕЖДЕНИЕ] Deskew: {e}")
        return image


def remove_background(image, log_callback=print):
    try:
        _ensure_numpy()
        _ensure_cv2()
        if len(image.shape) == 3:
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        else:
            gray = image.copy()
        binary = cv2.adaptiveThreshold(
            gray, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            25, 15
        )
        kernel = np.ones((2, 2), np.uint8)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
        result = cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)
        log_callback("   [ИНФО] Удаление фона выполнено")
        return result
    except Exception as e:
        log_callback(f"   [ПРЕДУПРЕЖДЕНИЕ] Удаление фона: {e}")
        return image


# ============================================================
# ОЦЕНКА КАЧЕСТВА OCR
# ============================================================
def score_ocr_result(text, log_callback=print):
    if not text or len(text.strip()) < 10:
        return 0.0

    text_clean = text.strip()
    cyrillic = len(re.findall(r'[А-Яа-яЁё]', text_clean))
    latin = len(re.findall(r'[A-Za-z]', text_clean))
    total_letters = cyrillic + latin
    if total_letters == 0:
        return 0.0
    cyrillic_ratio = cyrillic / total_letters

    garbage = len(re.findall(
        r'[^\w\s.,;:!?()\[\]«»\-—–/\\@#№%°\'"+=*<>|~`$&]', text_clean))
    garbage_ratio = garbage / max(len(text_clean), 1)

    words = re.findall(r'\b[А-Яа-яЁёA-Za-z]{2,}\b', text_clean)
    if words:
        avg_word_len = sum(len(w) for w in words) / len(words)
        word_len_score = 1.0 if 4 <= avg_word_len <= 8 else 0.5
    else:
        avg_word_len = 0.0
        word_len_score = 0.0

    all_tokens = text_clean.split()
    single_char_ratio = (sum(1 for t in all_tokens if len(t) == 1)
                         / len(all_tokens)) if all_tokens else 1.0

    garbage_words = len(re.findall(r'\b[а-яё]{1,2}[А-ЯЁ]\w*', text_clean))
    garbage_word_ratio = garbage_words / max(len(all_tokens), 1)

    score = (
        cyrillic_ratio * 0.35 +
        (1 - min(garbage_ratio * 10, 1.0)) * 0.25 +
        word_len_score * 0.15 +
        (1 - single_char_ratio) * 0.15 +
        (1 - min(garbage_word_ratio * 5, 1.0)) * 0.10
    )
    log_callback(f"   [ИНФО] Оценка OCR: score={score:.2f}")
    return score


# ============================================================
# КЭШИРОВАНИЕ
# ============================================================
def get_params_hash(**kwargs):
    return _CACHE_STORE.params_hash(**kwargs)


def resolve_actual_engine(requested_engine):
    has_tess = _engine_installed('tesseract')
    has_rapid = _engine_installed('rapidocr')
    has_easy = _engine_installed('easyocr')
    if requested_engine == 'rapidocr' and not has_rapid:
        return 'tesseract' if has_tess else ('easyocr' if has_easy else None)
    if requested_engine == 'easyocr' and not has_easy:
        return 'tesseract' if has_tess else ('rapidocr' if has_rapid else None)
    if requested_engine == 'tesseract' and not has_tess:
        if has_rapid:
            return 'rapidocr'
        if has_easy:
            return 'easyocr'
        return None
    return requested_engine


def init_cache_db():
    conn = _open_sqlite_with_fallback(CACHE_DB_NAME)
    return _CACHE_STORE.initialize(conn, CACHE_SCHEMA_VERSION)


def clear_cache():
    return _CACHE_STORE.clear(_resolve_db_path(CACHE_DB_NAME))


def get_file_hash(file_path):
    return _CACHE_STORE.file_hash(file_path)


def check_cache(conn, file_hash, params_hash, mode, word_mode, ocr_engine):
    return _CACHE_STORE.check(
        conn, file_hash, params_hash, mode, word_mode, ocr_engine)


def save_to_cache(conn, file_hash, params_hash, file_path, file_size, mode,
                  word_mode, ocr_engine, output_path):
    return _CACHE_STORE.save(
        conn, file_hash, params_hash, file_path, file_size, mode,
        word_mode, ocr_engine, output_path)


# ============================================================
# ПОСТОБРАБОТКА MARKDOWN
# ============================================================
# Примечание: частные/доменные замены храните в .converter_corrections.db
# (--learn / --auto-source / --source-file), а не в глобальных regex.
OCR_CLEANUP_PATTERNS = [
    (r'(?<!\d[\s\u00a0])\b000\b(?=\s+[«"\']?[А-ЯЁ])', 'ООО'),
    (r'(?<!\d[\s\u00a0])\bOOO\b(?=\s+[«"\']?[А-ЯЁ])', 'ООО'),
    (r'\bОО0\b', 'ООО'),
    (r'\b0ОО\b', 'ООО'),
    (r'^(\s*)[eе]\s+', r'\1• '),
    (r'^(\s*)[»›>]\s+', r'\1• '),
    (r'(\S)\s+@\s*(\S)', r'\1@\2'),
    (r'т[еe]л\.', 'тел.'),
    (r'ИНН\s+(\d)', r'ИНН \1'),
    (r'КПП\s+(\d)', r'КПП \1'),
    (r'[«»""'']{2,}', '"'),
    (r'\.{4,}', '...'),
    (r'-{4,}', '—'),
    (r'\s{3,}', ' '),
    (r'[\x00-\x08\x0b\x0c\x0e-\x1f]', ''),
    (r'[■□▪▫●○◆◇★☆]', ''),
    (r'([а-яё])([А-ЯЁ])', r'\1 \2'),
    (r'([a-z])([A-Z])', r'\1 \2'),
    (r'\[([A-Za-zА-Яа-я])\]([A-Za-zА-Яа-я])', r'\1\2'),
    (r'^(\s*)[-•*](\S)', r'\1- \2'),
    (r'^(\s*)(\d+)\.(\S)', r'\1\2. \3'),
    (r'\.{2,}\s*$', '.', re.MULTILINE),
    (r'\s+([,.;:!?])', r'\1'),
    (r'([,.;:!?])([^\s\d])', r'\1 \2'),
    (r'\n{3,}', '\n\n'),
]


def smart_clean_markdown(text, log_callback=print):
    problems = 0
    if re.search(r'(?<!\d[\s\u00a0])\b(?:000|OOO)\b(?=\s+[«"\']?[А-ЯЁ])|\b(?:ОО0|0ОО)\b', text):
        problems += 1
    if re.search(r'^[eе»›>]\s+', text, re.MULTILINE):
        problems += 1
    if re.search(r'\S\s+@\s*\S', text):
        problems += 1
    if re.search(r'тeл\.', text):
        problems += 1

    if problems == 0:
        log_callback("   [ИНФО] Regex-очистка: проблем нет")
        return text

    log_callback(f"   [ИНФО] Regex-очистка: {problems} типов проблем")
    original_len = len(text)
    for pattern, replacement, *flags in OCR_CLEANUP_PATTERNS:
        flag = flags[0] if flags else 0
        try:
            text = re.sub(pattern, replacement, text, flags=flag)
        except re.error:
            pass

    lines = text.split('\n')
    clean_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped and not re.search(r'[A-Za-zА-Яа-я0-9]', stripped):
            continue
        clean_lines.append(line)
    text = '\n'.join(clean_lines)
    removed = original_len - len(text)
    if removed > 0:
        log_callback(f"   [ИНФО] Regex-очистка: удалено {removed} символов")
    return text


# ============================================================
# OCR-ДВИЖКИ
# ============================================================
def _ensure_tesseract_ready():
    global _TESSERACT_READY
    pt = _ensure_pytesseract()
    if pt is None:
        raise OcrEngineError("pytesseract не установлен.")
    if _TESSERACT_READY is None:
        with _IMPORT_LOCK:
            if _TESSERACT_READY is None:
                try:
                    pt.get_tesseract_version()
                    _TESSERACT_READY = True
                except Exception as exc:
                    _TESSERACT_READY = False
                    raise OcrEngineError(
                        "Tesseract OCR не найден. Установите его (setup-ocr.ps1)."
                    ) from exc
    if not _TESSERACT_READY:
        raise OcrEngineError(
            "Tesseract OCR не найден. Установите его (setup-ocr.ps1)."
        )
    return pt


def ocr_with_tesseract(img, lang=OCR_LANG_DEFAULT, log_callback=print):
    try:
        pt = _ensure_tesseract_ready()
        return pt.image_to_string(img, lang=lang)
    except OcrEngineError as e:
        log_callback(f"   ❌ {e}")
        raise
    except Exception as e:
        log_callback(f"   ❌ Ошибка Tesseract: {e}")
        raise OcrEngineError(f"Ошибка Tesseract ({lang}): {e}") from e


def ocr_with_easyocr(img, lang=None, log_callback=print):
    eo = _ensure_easyocr()
    if eo is None:
        log_callback("   ❌ easyocr не установлен.")
        return ""
    try:
        _ensure_numpy()
        if lang is None:
            langs = ['ru', 'en']
        else:
            lang_map = {'rus': 'ru', 'eng': 'en', 'ukr': 'uk',
                        'deu': 'de', 'fra': 'fr'}
            langs = []
            for l in lang.split('+'):
                l = l.strip().lower()
                if l in lang_map:
                    langs.append(lang_map[l])
            if not langs:
                langs = ['ru', 'en']
        reader_key = tuple(langs)
        img_np = np.array(img)

        def create_reader():
            log_callback("   [ИНФО] Загрузка EasyOCR: " + "+".join(reader_key))
            reader = eo.Reader(list(reader_key), gpu=False, verbose=False)
            log_callback("   ✅ EasyOCR загружен")
            return reader

        result = _EASYOCR_MODEL_POOL.run(
            reader_key, create_reader,
            lambda reader: reader.readtext(img_np, detail=0))
        return '\n'.join(result or [])
    except Exception as e:
        log_callback(f"   ❌ Ошибка EasyOCR: {e}")
        return ""


def _init_rapidocr(lang='ru', log_callback=print):
    if _ensure_rapidocr() is None:
        return None
    for logger_name in ('rapidocr', 'onnxruntime', 'RapidOCR'):
        try:
            logging.getLogger(logger_name).setLevel(logging.WARNING)
        except Exception:
            pass

    if lang in ('ru', 'rus', 'rus+eng', 'ru+en', 'eslav', 'eslav_mobile'):
        lang_key = 'eslav'
    elif lang in ('en', 'eng', 'en_mobile'):
        lang_key = 'en'
    elif lang in ('uk', 'ukr'):
        lang_key = 'eslav'
    else:
        lang_key = 'eslav'

    if HAS_RAPIDOCR_ENUMS:
        try:
            lang_rec_enum = {
                'eslav': LangRec.ESLAV,
                'en': LangRec.EN,
            }.get(lang_key, LangRec.ESLAV)
            params = {
                "Det.lang_type": LangDet.CH,
                "Det.model_type": ModelType.MOBILE,
                "Det.ocr_version": OCRVersion.PPOCRV5,
                "Det.engine_type": EngineType.ONNXRUNTIME,
                "Rec.lang_type": lang_rec_enum,
                "Rec.model_type": ModelType.MOBILE,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.engine_type": EngineType.ONNXRUNTIME,
            }
            return RapidOCR(params=params)
        except Exception as e:
            log_callback(f"   ⚠️  RapidOCR enum: {e}")

    try:
        params = {
            "Det.lang_type": "ch",
            "Det.model_type": "mobile",
            "Det.ocr_version": "PP-OCRv5",
            "Rec.lang_type": lang_key,
            "Rec.model_type": "mobile",
            "Rec.ocr_version": "PP-OCRv5",
        }
        return RapidOCR(params=params)
    except Exception as e:
        log_callback(f"   ⚠️  RapidOCR fallback: {e}")
        try:
            return RapidOCR()
        except Exception as e2:
            log_callback(f"   ❌ RapidOCR: {e2}")
            return None


def ocr_with_rapidocr(img, lang='ru', log_callback=print):
    if _ensure_rapidocr() is None:
        log_callback("   ❌ rapidocr не установлен.")
        return ""
    try:
        _ensure_numpy()
        rapid_lang = ('en' if lang in ('en', 'eng') else
                      'uk' if lang in ('uk', 'ukr') else 'ru')
        img_np = np.array(img)

        def create_engine():
            log_callback(f"   [ИНФО] Загрузка RapidOCR (язык: {rapid_lang})...")
            engine = _init_rapidocr(rapid_lang, log_callback)
            if engine is not None:
                log_callback("   ✅ RapidOCR загружен")
            return engine

        result = _RAPID_MODEL_POOL.run(
            rapid_lang, create_engine, lambda engine: engine(img_np))
        if result is None:
            return ""
        lines = []
        if result is None:
            return ""
        if hasattr(result, 'txts'):
            for t in (result.txts or []):
                if t:
                    lines.append(str(t))
        elif isinstance(result, tuple) and len(result) == 2:
            ocr_result, _ = result
            if ocr_result is None:
                return ""
            if hasattr(ocr_result, 'txts'):
                for t in (ocr_result.txts or []):
                    if t:
                        lines.append(str(t))
            elif isinstance(ocr_result, list):
                for line in ocr_result:
                    if line and len(line) >= 2:
                        info = line[1]
                        if isinstance(info, (list, tuple)) and info:
                            lines.append(str(info[0]))
        elif isinstance(result, list):
            for line in result:
                if line and len(line) >= 2:
                    info = line[1]
                    if isinstance(info, (list, tuple)) and info:
                        lines.append(str(info[0]))
                    elif isinstance(info, str):
                        lines.append(info)
        return '\n'.join(lines)
    except Exception as e:
        log_callback(f"   ❌ Ошибка RapidOCR: {e}")
        return ""


def perform_ocr(img, engine='tesseract', lang=OCR_LANG_DEFAULT,
                log_callback=print):
    if engine == 'rapidocr':
        if not _engine_installed('rapidocr'):
            log_callback("   ❌ RapidOCR не установлен → Tesseract.")
            engine = 'tesseract'
        else:
            return ocr_with_rapidocr(img, lang=lang, log_callback=log_callback)
    if engine == 'easyocr':
        if not _engine_installed('easyocr'):
            log_callback("   ❌ EasyOCR не установлен → Tesseract.")
            engine = 'tesseract'
        else:
            return ocr_with_easyocr(img, lang=lang, log_callback=log_callback)
    if engine == 'tesseract':
        if not _engine_installed('tesseract'):
            raise OcrEngineError("pytesseract не установлен.")
        return ocr_with_tesseract(img, lang=lang, log_callback=log_callback)
    raise OcrEngineError(f"Неизвестный OCR-движок: {engine}")


def smart_ocr_with_fallback(img, primary_engine, lang=OCR_LANG_DEFAULT,
                            quality_threshold=0.5, log_callback=print):
    log_callback(f"   [ИНФО] Попытка 1: {primary_engine}")
    primary_error = None
    try:
        text = perform_ocr(img, engine=primary_engine, lang=lang,
                           log_callback=log_callback)
        score = score_ocr_result(text, log_callback)
    except OcrEngineError as exc:
        primary_error = exc
        text, score = "", 0.0

    if score >= quality_threshold:
        return text, primary_engine, score

    alternatives = [e for e in ['tesseract', 'rapidocr', 'easyocr']
                    if e != primary_engine and _engine_installed(e)]
    if not alternatives:
        if primary_error is not None:
            raise primary_error
        return text, primary_engine, score

    log_callback(f"   ⚠️  score={score:.2f} < {quality_threshold}, "
                 f"пробуем альтернативы: {', '.join(alternatives)}...")
    best_text, best_engine, best_score = text, primary_engine, score
    succeeded = primary_error is None
    for i, alt_engine in enumerate(alternatives, start=2):
        log_callback(f"   [ИНФО] Попытка {i}: {alt_engine}")
        try:
            alt_text = perform_ocr(img, engine=alt_engine, lang=lang,
                                   log_callback=log_callback)
            alt_score = score_ocr_result(alt_text, log_callback)
            succeeded = True
            if alt_score > best_score:
                best_text, best_engine, best_score = alt_text, alt_engine, alt_score
                log_callback(f"   ✅ {alt_engine} лучше ({alt_score:.2f})")
        except Exception as e:
            log_callback(f"   ⚠️  {alt_engine}: {e}")
    if not succeeded and primary_error is not None:
        raise primary_error
    log_callback(f"   📊 Итог: {best_engine} ({best_score:.2f})")
    return best_text, best_engine, best_score


# ============================================================
# УТИЛИТЫ ВВОДА
# ============================================================
def ask_yes_no(prompt, default=True):
    yes_set = {'y', 'yes', 'д', 'да', '+', '1'}
    no_set = {'n', 'no', 'н', 'нет', '-', '0'}
    while True:
        try:
            raw = input(prompt).strip().lower()
        except EOFError:
            return default
        if not raw:
            return default
        if raw in yes_set:
            return True
        if raw in no_set:
            return False
        print("⚠️  Ответьте 'д' или 'н'.")


def ask_choice(prompt, valid_choices, default, error_msg=None):
    valid_set = set(str(c).lower() for c in valid_choices)
    while True:
        try:
            raw = input(prompt).strip().lower()
        except EOFError:
            return default
        if not raw:
            return default
        if raw in valid_set:
            return raw
        if error_msg:
            print(f"⚠️  {error_msg}")
        else:
            print(f"⚠️  Варианты: {', '.join(sorted(valid_set))}")


def ask_int(prompt, default, min_val=None, max_val=None):
    while True:
        try:
            raw = input(prompt).strip()
        except EOFError:
            return default
        if not raw:
            return default
        try:
            val = int(raw)
        except ValueError:
            print("⚠️  Введите целое число.")
            continue
        if min_val is not None and val < min_val:
            print(f"⚠️  Минимум: {min_val}")
            continue
        if max_val is not None and val > max_val:
            print(f"⚠️  Максимум: {max_val}")
            continue
        return val


def ask_float(prompt, default, min_val=None, max_val=None):
    while True:
        try:
            raw = input(prompt).strip().replace(',', '.')
        except EOFError:
            return default
        if not raw:
            return default
        try:
            val = float(raw)
        except ValueError:
            print("⚠️  Введите число.")
            continue
        if min_val is not None and val < min_val:
            print(f"⚠️  Минимум: {min_val}")
            continue
        if max_val is not None and val > max_val:
            print(f"⚠️  Максимум: {max_val}")
            continue
        return val


# ============================================================
# ВЫБОР ФАЙЛОВ
# ============================================================
def parse_file_selection(selection, total):
    selection = selection.strip().lower()
    if not selection or selection in ('all', 'все', 'a', '*'):
        return list(range(total))
    indices = set()
    parts = re.split(r'[,;\s]+', selection)
    for part in parts:
        if not part:
            continue
        if '-' in part:
            try:
                start_s, end_s = part.split('-', 1)
                start = int(start_s.strip())
                end = int(end_s.strip())
            except (ValueError, AttributeError):
                raise ValueError(f"Некорректный диапазон: '{part}'")
            if start < 1 or end > total:
                raise ValueError(f"Диапазон '{part}' вне границ 1..{total}")
            if start > end:
                raise ValueError(f"Диапазон '{part}': начало > конца")
            for i in range(start, end + 1):
                indices.add(i - 1)
        else:
            try:
                n = int(part)
            except ValueError:
                raise ValueError(f"Некорректный номер: '{part}'")
            if n < 1 or n > total:
                raise ValueError(f"Номер {n} вне 1..{total}")
            indices.add(n - 1)
    return sorted(indices)


def ask_file_selection(files, action_label):
    if not files:
        return []
    if len(files) == 1:
        print(f"\n📋 {action_label}")
        print(f"   Файл: {files[0].name}")
        return list(files)
    print(f"\n📋 {action_label}")
    print(f"   Всего файлов: {len(files)}")
    print()
    for i, f in enumerate(files, 1):
        print(f"   {i:3d}. {f.name}")
    print()
    print("   Как выбрать:")
    print("     • Enter или 'все'  — все файлы")
    print("     • '3'              — только №3")
    print("     • '1,3,5'          — 1, 3 и 5")
    print("     • '1-5'            — с 1 по 5")
    print("     • '1-2, 5-8, 9'    — комбинация")
    print()
    while True:
        raw = input("   Ваш выбор (Enter=все): ").strip()
        try:
            indices = parse_file_selection(raw, len(files))
            if not indices:
                print("   ⚠️  Ничего не выбрано.")
                continue
            selected = [files[i] for i in indices]
            if len(selected) == len(files):
                print(f"   ✅ Выбрано: все {len(files)} файлов")
            elif len(selected) <= 5:
                print(f"   ✅ Выбрано ({len(selected)}):")
                for f in selected:
                    print(f"      • {f.name}")
            else:
                print(f"   ✅ Выбрано: {len(selected)} файлов")
                print("      (первые 5):")
                for f in selected[:5]:
                    print(f"      • {f.name}")
                print(f"      ... и ещё {len(selected) - 5}")
            return selected
        except ValueError as e:
            print(f"   ⚠️  {e}. Попробуйте снова.")


# ============================================================
# ВАЛИДАЦИЯ
# ============================================================
def is_valid_word_file(file_path):
    p = Path(file_path)
    if not p.is_file() or p.name.startswith('~$'):
        return False
    return p.suffix.lower() in WORD_EXTS | EXCEL_EXTENSIONS


def is_valid_pdf_file(file_path):
    p = Path(file_path)
    if not p.is_file() or p.name.startswith('~$'):
        return False
    return p.suffix.lower() == '.pdf'


def make_temp_dir(base_dir, prefix):
    # sensitive-start
    suffix = os.urandom(TEMP_ENTROPY_BYTES).hex()
    work_dir = Path(base_dir) / f"{prefix}{suffix}"
    # sensitive-end
    work_dir.mkdir(exist_ok=True)
    return work_dir


# ============================================================
# SCAN
# ============================================================
def process_image(*args, **kwargs):
    """Обрабатывает JPEG/PNG без изменения оригинала."""
    from image_ops import process_image as _process_image
    return _process_image(*args, **kwargs)


def classify_file_category(file_path):
    """Возвращает категорию файла ('word'|'pdf'|'image'|'html'|'text'|'data'|'epub') или None."""
    p = Path(file_path)
    if p.name.startswith('~$'):
        return None
    ext = p.suffix.lower()
    if ext in EXCEL_EXTENSIONS:
        return 'excel'
    if ext in WORD_EXTS:
        return 'word'
    if ext == '.pdf':
        return 'pdf'
    if ext in {'.jpg', '.jpeg', '.png'}:
        return 'image'
    if ext in HTML_EXTS:
        return 'html'
    if ext in TEXT_EXTS:
        return 'text'
    if ext in DATA_EXTS:
        return 'data'
    if ext in EPUB_EXTS:
        return 'epub'
    return None


def is_generated_scan_pdf(file_path):
    """True для PDF, созданных режимом PDF → PDF с эффектами скана (*_скан_123KB.pdf)."""
    return bool(re.search(r'_скан_\d+KB(?:_\d+)?\.pdf$', Path(file_path).name, re.I))


def is_generated_image(file_path):
    """True для выходных файлов режима изображений при обходе папок."""
    return bool(re.search(r'_(?:сжатый|jpg|png)(?:_\d+)?\.(?:jpg|jpeg|png)$', Path(file_path).name, re.I))


def is_compressed_pdf(file_path):
    """True для PDF, созданных режимом compress (*_сжатый.pdf)."""
    p = Path(file_path)
    return p.suffix.lower() == '.pdf' and p.stem.lower().endswith('_сжатый')


def _iter_dir_files_safe(root_dir, on_error=None):
    """Рекурсивно перечисляет файлы, не прерывая обход при ошибке доступа в подпапке."""
    def _handle_err(err):
        if on_error is not None:
            on_error(err)

    for dirpath, _dirnames, filenames in os.walk(str(root_dir), onerror=_handle_err):
        base = Path(dirpath)
        for name in filenames:
            candidate = base / name
            try:
                if candidate.is_file():
                    yield candidate
            except OSError:
                continue


def scan_paths(paths, compress=False):
    result = {'word': [], 'excel': [], 'pdf': [], 'image': [], 'html': [], 'text': [],
              'data': [], 'epub': []}
    seen = set()
    for p_str in paths:
        p = Path(p_str)
        if not p.exists():
            print(f"⚠️  Путь не существует: {p}")
            continue
        is_dir = p.is_dir()
        if p.is_file():
            files = [p]
        elif is_dir:
            files = _iter_dir_files_safe(
                p, on_error=lambda err: print(f"⚠️  Нет доступа: {getattr(err, 'filename', p)}")
            )
        else:
            continue
        for f in files:
            if compress and is_dir and is_compressed_pdf(f):
                continue
            if is_dir and is_generated_scan_pdf(f):
                continue  # Не сканировать результат PDF → PDF повторно при обходе папки.
            if is_dir and is_generated_image(f):
                continue
            try:
                rp_key = os.path.normcase(str(f.resolve()))
            except OSError:
                rp_key = os.path.normcase(os.path.abspath(str(f)))
            if rp_key in seen:
                continue
            seen.add(rp_key)
            category = classify_file_category(f)
            if category is not None:
                result[category].append(f)
    for k in result:
        result[k].sort(key=lambda x: str(x).lower())
    return result


def print_scan_report(scan_result):
    print("\n" + "─" * 60)
    print("📊 РЕЗУЛЬТАТЫ СКАНИРОВАНИЯ")
    print("─" * 60)
    labels = {
        'word': '📄 Word/RTF', 'excel': '📊 Excel', 'pdf': '📕 PDF', 'image': '🖼️ JPEG/PNG', 'html': '🌐 HTML',
        'text': '📝 Текст', 'data': '📊 Данные (CSV/JSON/XML)',
        'epub': '📖 EPUB',
    }
    total = 0
    for key, label in labels.items():
        count = len(scan_result[key])
        total += count
        if count > 0:
            print(f"   {label}: {count}")
    if total == 0:
        print("   (файлов не найдено)")
    for key, label in labels.items():
        files = scan_result[key]
        if files and len(files) <= 5:
            print(f"\n   {label}:")
            for f in files:
                print(f"      • {f.name}")
        elif files:
            print(f"\n   {label} (первые 5 из {len(files)}):")
            for f in files[:5]:
                print(f"      • {f.name}")
            print(f"      ... и ещё {len(files) - 5}")
    print("─" * 60)


# ============================================================
# MARKDOWN
# ============================================================
def _read_plain_text_fast(input_file):
    raw = Path(input_file).read_bytes()
    if b'\x00' in raw:
        return None
    for enc in ('utf-8-sig', 'utf-8', 'cp1251'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


_MAX_ZIP_ENTRY_BYTES = 50 * 1024 * 1024
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _read_text_best_encoding(input_file):
    raw = Path(input_file).read_bytes()
    for enc in ('utf-8-sig', 'utf-8', 'cp1251', 'windows-1251', 'latin-1'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', errors='replace')


def _read_zip_member_limited(zf, member_name, limit=_MAX_ZIP_ENTRY_BYTES):
    info = zf.getinfo(member_name)
    if info.file_size > limit:
        raise ValueError(f"Слишком большой XML внутри архива: {member_name}")
    with zf.open(info, 'r') as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Превышен лимит распаковки для {member_name}")
    return data


def _md_escape_cell(text):
    cleaned = re.sub(r'\s+', ' ', str(text or '')).strip()
    return cleaned.replace('|', '\\|')


def _format_md_table(rows):
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    norm = [list(r) + [''] * (width - len(r)) for r in rows]
    header = "| " + " | ".join(_md_escape_cell(c) for c in norm[0]) + " |"
    sep = "| " + " | ".join("---" for _ in range(width)) + " |"
    body = [
        "| " + " | ".join(_md_escape_cell(c) for c in row) + " |"
        for row in norm[1:]
    ]
    return "\n".join([header, sep, *body])


def _docx_paragraph_to_md(p_elem):
    style_val = ""
    is_list = False
    ppr = p_elem.find(_W_NS + "pPr")
    if ppr is not None:
        pstyle = ppr.find(_W_NS + "pStyle")
        if pstyle is not None:
            style_val = (pstyle.attrib.get(_W_NS + "val") or "").strip()
        if ppr.find(_W_NS + "numPr") is not None:
            is_list = True

    parts = []
    for child in p_elem.iter():
        tag = child.tag
        if tag == _W_NS + "r":
            rpr = child.find(_W_NS + "rPr")
            bold = italic = False
            if rpr is not None:
                b_el = rpr.find(_W_NS + "b")
                if b_el is not None:
                    val = (b_el.attrib.get(_W_NS + "val") or "1").lower()
                    bold = val not in ("0", "false", "none")
                i_el = rpr.find(_W_NS + "i")
                if i_el is not None:
                    val = (i_el.attrib.get(_W_NS + "val") or "1").lower()
                    italic = val not in ("0", "false", "none")
            run_chunks = []
            for sub in child:
                if sub.tag == _W_NS + "t" and sub.text:
                    run_chunks.append(sub.text)
                elif sub.tag == _W_NS + "tab":
                    run_chunks.append("\t")
                elif sub.tag in (_W_NS + "br", _W_NS + "cr"):
                    run_chunks.append("\n")
            chunk = "".join(run_chunks)
            if not chunk:
                continue
            if chunk.strip() and (bold or italic):
                lead = chunk[:len(chunk) - len(chunk.lstrip())]
                trail = chunk[len(chunk.rstrip()):]
                core = chunk.strip()
                if bold and italic:
                    chunk = f"{lead}***{core}***{trail}"
                elif bold:
                    chunk = f"{lead}**{core}**{trail}"
                else:
                    chunk = f"{lead}*{core}*{trail}"
            parts.append(chunk)

    text = "".join(parts).strip()
    if not text:
        return ""

    heading_match = re.match(
        r'^(?:heading|заголовок|title)[\s_-]*([1-6])?$', style_val, re.I
    )
    if heading_match:
        level = int(heading_match.group(1) or 1)
        clean_head = text.replace("**", "").strip()
        return f"{'#' * max(1, min(6, level))} {clean_head}"
    if is_list:
        return f"- {text}"
    return text


def _docx_to_markdown_builtin(input_file):
    """Быстрый встроенный DOCX → Markdown на stdlib (zipfile + ElementTree, без ONNX/lxml)."""
    with zipfile.ZipFile(str(input_file), 'r') as zf:
        if 'word/document.xml' not in zf.namelist():
            raise ValueError("Некорректный DOCX: отсутствует word/document.xml")
        xml_bytes = _read_zip_member_limited(zf, 'word/document.xml')
    root = ET.fromstring(xml_bytes)
    body = root.find(_W_NS + "body")
    if body is None:
        return ""
    blocks = []
    for child in body:
        if child.tag == _W_NS + "p":
            line = _docx_paragraph_to_md(child)
            if line:
                blocks.append(line)
        elif child.tag == _W_NS + "tbl":
            rows = []
            for tr in child.findall(_W_NS + "tr"):
                cells = []
                for tc in tr.findall(_W_NS + "tc"):
                    cell_lines = [
                        _docx_paragraph_to_md(p)
                        for p in tc.findall(_W_NS + "p")
                    ]
                    cells.append(" ".join(x for x in cell_lines if x))
                if cells:
                    rows.append(cells)
            table_md = _format_md_table(rows)
            if table_md:
                blocks.append(table_md)
    return "\n\n".join(blocks).strip() + ("\n" if blocks else "")


class _SimpleHtmlToMarkdown(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._skip_depth = 0
        self._in_pre = False
        self._link_href = None
        self._link_buf = None
        self._in_table = False
        self._table_rows = []
        self._cur_row = None
        self._cur_cell = None

    def _emit(self, text):
        if self._skip_depth > 0:
            return
        if self._cur_cell is not None:
            self._cur_cell.append(text)
        elif self._link_buf is not None:
            self._link_buf.append(text)
        else:
            self.parts.append(text)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr_map = dict(attrs)
        if tag in ('script', 'style', 'noscript', 'head', 'svg'):
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
            level = int(tag[1])
            self._emit(f"\n\n{'#' * level} ")
        elif tag in ('p', 'div', 'section', 'article', 'blockquote'):
            self._emit("\n\n")
            if tag == 'blockquote':
                self._emit("> ")
        elif tag == 'br':
            self._emit("\n")
        elif tag == 'hr':
            self._emit("\n\n---\n\n")
        elif tag == 'li':
            self._emit("\n- ")
        elif tag in ('strong', 'b'):
            self._emit("**")
        elif tag in ('em', 'i'):
            self._emit("*")
        elif tag == 'pre':
            self._in_pre = True
            self._emit("\n\n```\n")
        elif tag == 'code' and not self._in_pre:
            self._emit("`")
        elif tag == 'a':
            href = (attr_map.get('href') or '').strip()
            if href and not href.lower().startswith('javascript:'):
                self._link_href = href
                self._link_buf = []
        elif tag == 'table':
            self._in_table = True
            self._table_rows = []
        elif tag == 'tr' and self._in_table:
            self._cur_row = []
        elif tag in ('td', 'th') and self._cur_row is not None:
            self._cur_cell = []

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ('script', 'style', 'noscript', 'head', 'svg'):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if tag in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'ul', 'ol'):
            self._emit("\n\n")
        elif tag in ('strong', 'b'):
            self._emit("**")
        elif tag in ('em', 'i'):
            self._emit("*")
        elif tag == 'pre':
            self._in_pre = False
            self._emit("\n```\n\n")
        elif tag == 'code' and not self._in_pre:
            self._emit("`")
        elif tag == 'a' and self._link_buf is not None:
            label = "".join(self._link_buf).strip()
            href = self._link_href
            self._link_buf = None
            self._link_href = None
            if label and href and label != href:
                self._emit(f"[{label}]({href})")
            elif label or href:
                self._emit(label or href)
        elif tag in ('td', 'th') and self._cur_cell is not None:
            self._cur_row.append("".join(self._cur_cell).strip())
            self._cur_cell = None
        elif tag == 'tr' and self._cur_row is not None:
            if any(c.strip() for c in self._cur_row):
                self._table_rows.append(self._cur_row)
            self._cur_row = None
        elif tag == 'table' and self._in_table:
            self._in_table = False
            md_tbl = _format_md_table(self._table_rows)
            self._table_rows = []
            if md_tbl:
                self.parts.append(f"\n\n{md_tbl}\n\n")

    def handle_data(self, data):
        if self._skip_depth > 0 or not data:
            return
        if self._in_pre:
            self._emit(data)
        else:
            collapsed = re.sub(r'[ \t\r\n]+', ' ', data)
            if collapsed:
                self._emit(collapsed)

    def get_markdown(self):
        raw = "".join(self.parts)
        lines = [line.rstrip() for line in raw.splitlines()]
        text = "\n".join(lines)
        text = re.sub(r'\n{3,}', '\n\n', text).strip()
        return text + ("\n" if text else "")


def _html_text_to_markdown(html_str):
    parser = _SimpleHtmlToMarkdown()
    parser.feed(html_str)
    parser.close()
    return parser.get_markdown()


def _html_to_markdown_builtin(input_file):
    return _html_text_to_markdown(_read_text_best_encoding(input_file))


def _epub_to_markdown_builtin(input_file):
    """Встроенный EPUB → Markdown (ZIP + OPF spine + HTMLParser)."""
    with zipfile.ZipFile(str(input_file), 'r') as zf:
        names = set(zf.namelist())
        spine_files = []
        if 'META-INF/container.xml' in names:
            c_root = ET.fromstring(_read_zip_member_limited(zf, 'META-INF/container.xml'))
            rf = None
            for el in c_root.iter():
                if el.tag.endswith('rootfile') and 'full-path' in el.attrib:
                    rf = el.attrib['full-path']
                    break
            if rf and rf in names:
                opf_dir = os.path.dirname(rf)
                opf_root = ET.fromstring(_read_zip_member_limited(zf, rf))
                manifest = {}
                for el in opf_root.iter():
                    if el.tag.endswith('item'):
                        iid = el.attrib.get('id')
                        href = el.attrib.get('href')
                        if iid and href:
                            full = f"{opf_dir}/{href}" if opf_dir else href
                            manifest[iid] = full.lstrip('./')
                for el in opf_root.iter():
                    if el.tag.endswith('itemref'):
                        ref = manifest.get(el.attrib.get('idref', ''))
                        if ref and ref in names:
                            spine_files.append(ref)
        if not spine_files:
            spine_files = sorted(
                n for n in names if n.lower().endswith(('.xhtml', '.html', '.htm'))
            )
        sections = []
        for member in spine_files:
            raw = _read_zip_member_limited(zf, member)
            md_part = _html_text_to_markdown(raw.decode('utf-8', errors='replace')).strip()
            if md_part:
                sections.append(md_part)
    return "\n\n".join(sections) + ("\n" if sections else "")


def _csv_to_markdown_builtin(input_file):
    text = _read_text_best_encoding(input_file)
    sample = text[:4096]
    delimiter = ','
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
        delimiter = dialect.delimiter
    except csv.Error:
        if sample.count(';') > sample.count(','):
            delimiter = ';'
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    if not rows:
        return ""
    return _format_md_table(rows) + "\n"


def _json_to_markdown_builtin(input_file):
    text = _read_text_best_encoding(input_file)
    try:
        parsed = json.loads(text)
        pretty = json.dumps(parsed, ensure_ascii=False, indent=2)
    except Exception:
        pretty = text.strip()
    return f"```json\n{pretty}\n```\n"


def _xml_to_markdown_builtin(input_file):
    text = _read_text_best_encoding(input_file).strip()
    return f"```xml\n{text}\n```\n"


def _rtf_to_text_builtin(input_file):
    """Лёгкий разбор RTF в текст с поддержкой CP1251 (\\'hh) и Unicode (\\uN)."""
    raw = Path(input_file).read_bytes().decode('latin-1', errors='ignore')
    skip_groups = {
        'fonttbl', 'colortbl', 'stylesheet', 'info', 'pict', 'object',
        'header', 'footer', 'headerl', 'headerr', 'headerf',
        'footerl', 'footerr', 'footerf', 'listtable', 'listoverridetable',
        'rsidtbl', 'generator', 'themedata', 'colorschememapping',
    }
    stack = []
    ignorable = False
    ucskip = 1
    curskip = 0
    out = []
    hex_buf = bytearray()
    token_re = re.compile(
        r"\\([a-zA-Z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|(.)",
        re.S,
    )

    def flush_hex():
        if hex_buf:
            out.append(hex_buf.decode('cp1251', errors='replace'))
            hex_buf.clear()

    for m in token_re.finditer(raw):
        word, arg, hexch, special, brace, char = m.groups()
        if hexch:
            if not ignorable:
                if curskip > 0:
                    curskip -= 1
                else:
                    hex_buf.append(int(hexch, 16))
            continue
        flush_hex()
        if brace == '{':
            stack.append((ucskip, ignorable))
        elif brace == '}':
            if stack:
                ucskip, ignorable = stack.pop()
            curskip = 0
        elif special:
            if special == '*':
                ignorable = True
            elif not ignorable:
                if special == '~':
                    out.append(' ')
                elif special in ('\\', '{', '}'):
                    out.append(special)
                elif special == '_':
                    out.append('-')
                elif special in ('\r', '\n'):
                    out.append('\n')
        elif word:
            if word in skip_groups:
                ignorable = True
            elif word == 'uc' and arg is not None:
                ucskip = max(0, int(arg))
            elif ignorable:
                continue
            elif word in ('par', 'line'):
                out.append('\n')
            elif word == 'tab':
                out.append('\t')
            elif word == 'u' and arg is not None:
                code = int(arg)
                if code < 0:
                    code += 65536
                if 0 <= code <= 0x10FFFF:
                    out.append(chr(code))
                curskip = ucskip
            elif word in ('emdash', 'endash'):
                out.append('—' if word == 'emdash' else '–')
            elif word in ('lquote', 'rquote'):
                out.append("'")
            elif word in ('ldblquote', 'rdblquote'):
                out.append('"')
        elif char:
            if not ignorable:
                if curskip > 0:
                    curskip -= 1
                else:
                    out.append(char)
    flush_hex()
    text = html_lib.unescape("".join(out))
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    return text + ("\n" if text else "")


def _pdf_to_markdown_fitz_builtin(input_pdf, output_md, log_callback=print):
    """Быстрое прямое извлечение текстового PDF в Markdown через PyMuPDF (без ONNX/markitdown)."""
    try:
        fz = _ensure_fitz()
        parts = []
        with fz.open(str(input_pdf)) as doc:
            multi = len(doc) > 1
            for idx, page in enumerate(doc, 1):
                page_text = page.get_text(sort=True).strip()
                if not page_text:
                    continue
                if multi:
                    parts.append(f"## Страница {idx}\n\n{page_text}")
                else:
                    parts.append(page_text)
        if not parts:
            return False
        atomic_write_text(output_md, "\n\n".join(parts) + "\n", encoding='utf-8')
        log_callback(f"   ✅ Markdown сохранён: {Path(output_md).name}")
        return True
    except Exception as e:
        log_callback(f"   ❌ Ошибка извлечения текста PDF: {e}")
        return False


def convert_to_markdown_builtin(input_file, output_md, log_callback=print, cancel_event=None):
    """Встроенная конвертация документов в Markdown на stdlib + PyMuPDF."""
    input_path = Path(input_file)
    ext = input_path.suffix.lower()
    try:
        if ext in TEXT_EXTS:
            text = _read_plain_text_fast(input_path)
            if text is None:
                text = _read_text_best_encoding(input_path)
        elif ext == '.docx':
            log_callback(f"   [ИНФО] DOCX → MD (встроенный): {input_path.name}")
            text = _docx_to_markdown_builtin(input_path)
        elif ext in HTML_EXTS:
            log_callback(f"   [ИНФО] HTML → MD (встроенный): {input_path.name}")
            text = _html_to_markdown_builtin(input_path)
        elif ext in EPUB_EXTS:
            log_callback(f"   [ИНФО] EPUB → MD (встроенный): {input_path.name}")
            text = _epub_to_markdown_builtin(input_path)
        elif ext == '.csv':
            text = _csv_to_markdown_builtin(input_path)
        elif ext == '.json':
            text = _json_to_markdown_builtin(input_path)
        elif ext == '.xml':
            text = _xml_to_markdown_builtin(input_path)
        elif ext == '.rtf':
            log_callback(f"   [ИНФО] RTF → MD (встроенный): {input_path.name}")
            text = _rtf_to_text_builtin(input_path)
        elif ext == '.pdf':
            return _pdf_to_markdown_fitz_builtin(input_path, output_md, log_callback)
        elif ext == '.doc':
            text = extract_text_from_source(input_path, log_callback=log_callback, cancel_event=cancel_event)
            if text is None:
                log_callback(
                    f"   ❌ Для старого формата .doc нужен Microsoft Word (Windows): {input_path.name}"
                )
                return False
        else:
            log_callback(f"   ❌ Неподдерживаемый формат для Markdown: {input_path.name}")
            return False
        atomic_write_text(output_md, text, encoding='utf-8')
        log_callback(f"   ✅ Markdown сохранён: {Path(output_md).name}")
        return True
    except Exception as e:
        log_callback(f"   ❌ Ошибка встроенной конвертации ({ext}): {e}")
        return False


def convert_to_markdown_markitdown(input_file, output_md, log_callback=print, cancel_event=None):
    input_path = Path(input_file)
    if input_path.suffix.lower() == '.doc':
        return convert_to_markdown_builtin(input_path, output_md, log_callback, cancel_event)
    if input_path.suffix.lower() in TEXT_EXTS:
        try:
            text = _read_plain_text_fast(input_path)
            if text is not None:
                atomic_write_text(output_md, text, encoding='utf-8')
                log_callback(f"   ✅ Markdown сохранён: {Path(output_md).name}")
                return True
        except Exception:
            pass
    md = _get_markitdown_instance()
    if md is not None:
        try:
            log_callback(f"   [ИНФО] MarkItDown: {input_path.name}")
            result = md.convert(str(input_path))
            atomic_write_text(output_md, result.text_content, encoding='utf-8')
            log_callback(f"   ✅ Markdown сохранён: {Path(output_md).name}")
            return True
        except Exception as e:
            log_callback(f"   ⚠️  MarkItDown ({e}) → встроенный конвертер")
    return convert_to_markdown_builtin(input_path, output_md, log_callback=log_callback, cancel_event=cancel_event)


def detect_pdf_type(pdf_path, sample_pages=3, min_chars=50):
    try:
        fz = _ensure_fitz()
        with fz.open(str(pdf_path)) as doc:
            count = min(sample_pages, len(doc))
            total_chars = sum(len(doc[i].get_text().strip()) for i in range(count))
        return 'text' if count and total_chars >= min_chars * count else 'scanned'
    except Exception:
        return 'scanned'


def pdf_to_markdown_pymupdf(input_pdf, output_md, log_callback=print):
    p4l = _ensure_pymupdf4llm()
    if p4l is None:
        log_callback("   ❌ pymupdf4llm не установлен.")
        return False
    try:
        log_callback("   [ИНФО] pymupdf4llm...")
        md_text = p4l.to_markdown(str(input_pdf))
        atomic_write_text(output_md, md_text, encoding='utf-8')
        log_callback(f"   ✅ Markdown сохранён: {Path(output_md).name}")
        return True
    except Exception as e:
        log_callback(f"   ❌ Ошибка pymupdf4llm: {e}")
        return False


def pdf_to_markdown_ocr(input_pdf, output_md, dpi=300,
                        lang=OCR_LANG_DEFAULT, preprocess=True,
                        ocr_engine='tesseract', smart_ocr=False,
                        corrections_conn=None,
                        preprocess_tesseract=False,
                        log_callback=print, native_pages=None,
                        cancel_event=None):
    input_pdf = Path(input_pdf)
    if ocr_engine == 'rapidocr' and not _engine_installed('rapidocr'):
        log_callback("   ❌ RapidOCR → Tesseract.")
        ocr_engine = 'tesseract'
    if ocr_engine == 'easyocr' and not _engine_installed('easyocr'):
        log_callback("   ❌ EasyOCR → Tesseract.")
        ocr_engine = 'tesseract'
    if ocr_engine == 'tesseract' and not _engine_installed('tesseract'):
        log_callback("   ❌ pytesseract не установлен.")
        return False
    try:
        fz = _ensure_fitz()
        pil_img = _ensure_pil()
        log_callback(f"   [ИНФО] OCR через {ocr_engine.upper()} "
                     f"(языки: {lang})...")
        with fz.open(str(input_pdf)) as doc:
            if doc.needs_pass:
                log_callback("   ❌ PDF защищён паролем.")
                return False
            md_parts = []
            recognized = False
            for page_num in range(len(doc)):
                if cancel_event is not None and cancel_event.is_set():
                    log_callback("   ⏹️  Операция отменена пользователем.")
                    return False
                if native_pages is not None and native_pages[page_num] is not None:
                    recognized = True
                    md_parts.append(
                        f"## Страница {page_num + 1}\n\n{native_pages[page_num]}\n"
                    )
                    continue
                page = doc.load_page(page_num)
                zoom = dpi / 72.0
                mat = fz.Matrix(zoom, zoom)
                pix = page.get_pixmap(matrix=mat, alpha=False)
                img = pil_img.frombytes("RGB", [pix.width, pix.height], pix.samples)

                # Для Tesseract пропускаем препроцессинг по умолчанию
                # (он работает лучше на чистых сканах).
                should_preprocess = preprocess
                if ocr_engine == 'tesseract' and not preprocess_tesseract:
                    should_preprocess = False

                original_image = img.copy() if should_preprocess else None
                if should_preprocess:
                    quality = analyze_scan_quality(img, log_callback)
                    img = smart_preprocess(img, quality, engine=ocr_engine,
                                           log_callback=log_callback)

                if smart_ocr:
                    text, engine_used, _ = smart_ocr_with_fallback(
                        img, ocr_engine, lang=lang, log_callback=log_callback
                    )
                else:
                    text = perform_ocr(img, engine=ocr_engine, lang=lang,
                                       log_callback=log_callback)
                    engine_used = ocr_engine

                if original_image is not None and not text.strip():
                    log_callback(f"   ⚠️ Страница {page_num + 1}: препроцессинг дал пустой OCR; повтор без препроцессинга.")
                    if smart_ocr:
                        text, engine_used, _ = smart_ocr_with_fallback(
                            original_image, ocr_engine, lang=lang, log_callback=log_callback)
                    else:
                        text = perform_ocr(original_image, engine=ocr_engine, lang=lang, log_callback=log_callback)
                        engine_used = ocr_engine
                if original_image is not None:
                    original_image.close()

                if corrections_conn is not None:
                    text, _ = apply_corrections(text, engine=engine_used,
                                                conn=corrections_conn,
                                                log_callback=log_callback)

                from ocr_quality import text_warnings
                for warning in text_warnings(text):
                    log_callback(f"   ⚠️ Страница {page_num + 1}: {warning}")
                if native_pages is not None and not text.strip() and page.get_image_info():
                    log_callback(f"   ❌ Страница {page_num + 1}: "
                                 f"OCR не извлёк текст из изображения.")
                    return False
                recognized |= bool(text.strip())
                md_parts.append(f"## Страница {page_num + 1}\n\n{text.strip()}\n")
                if (page_num + 1) % 5 == 0:
                    log_callback(f"   [ИНФО] Страниц: {page_num + 1}/{len(doc)}")
        if not recognized:
            log_callback("   ❌ OCR не распознал текст. Проверьте скан, движок и языки.")
            return False
        atomic_write_text(output_md, "\n".join(md_parts), encoding='utf-8')
        log_callback(f"   ✅ Markdown (OCR) сохранён: {Path(output_md).name}")
        return True
    except OcrEngineError:
        return False
    except Exception as e:
        log_callback(f"   ❌ Ошибка OCR: {e}")
        return False


def process_pdf_to_md(input_pdf, output_md, force_ocr=False,
                      dpi=300, lang=OCR_LANG_DEFAULT,
                      preprocess=True, ocr_engine='tesseract',
                      smart_ocr=False, corrections_conn=None,
                      preprocess_tesseract=False,
                      log_callback=print, cancel_event=None):
    input_pdf = Path(input_pdf)
    if not is_valid_pdf_file(input_pdf):
        log_callback(f"[ОШИБКА] Некорректный PDF: {input_pdf}")
        return False
    if force_ocr:
        return pdf_to_markdown_ocr(
            input_pdf, output_md, dpi=dpi, lang=lang,
            preprocess=preprocess, ocr_engine=ocr_engine,
            smart_ocr=smart_ocr, corrections_conn=corrections_conn,
            preprocess_tesseract=preprocess_tesseract,
            log_callback=log_callback, cancel_event=cancel_event)
    try:
        fz = _ensure_fitz()
        with fz.open(input_pdf) as doc:
            if doc.needs_pass:
                log_callback(f"   ❌ PDF защищён паролем: {input_pdf.name}")
                return False
            native_pages = []
            for page in doc:
                text = page.get_text(sort=True).strip()
                # Короткая подпись поверх скана — не полноценный текстовый слой.
                useful = any(c.isalnum() for c in text) and '\ufffd' not in text
                if useful and (len(text) >= 50 or not page.get_image_info()):
                    native_pages.append(text)
                else:
                    native_pages.append(None)
    except Exception as exc:
        log_callback(f"   ❌ Не удалось прочитать PDF: {exc}")
        return False

    direct = sum(text is not None for text in native_pages)
    if direct and direct < len(native_pages):
        log_callback(f"   [ИНФО] Смешанный PDF: текст — {direct} стр., "
                     f"OCR — {len(native_pages) - direct} стр.")
        return pdf_to_markdown_ocr(
            input_pdf, output_md, dpi=dpi, lang=lang, preprocess=preprocess,
            ocr_engine=ocr_engine, smart_ocr=smart_ocr,
            corrections_conn=corrections_conn,
            preprocess_tesseract=preprocess_tesseract,
            log_callback=log_callback, native_pages=native_pages,
            cancel_event=cancel_event)
    if direct:
        log_callback("   [ИНФО] PDF текстовый")
        if _ensure_markitdown() is not None:
            if convert_to_markdown_markitdown(input_pdf, output_md,
                                              log_callback):
                return True
        if _ensure_pymupdf4llm() is not None:
            if pdf_to_markdown_pymupdf(input_pdf, output_md, log_callback):
                return True
        if _pdf_to_markdown_fitz_builtin(input_pdf, output_md, log_callback):
            return True
        log_callback("   [ИНФО] Прямое извлечение конвертером не удалось → OCR")
    else:
        log_callback("   [ИНФО] PDF сканированный → OCR")
    return pdf_to_markdown_ocr(
        input_pdf, output_md, dpi=dpi, lang=lang,
        preprocess=preprocess, ocr_engine=ocr_engine,
        smart_ocr=smart_ocr, corrections_conn=corrections_conn,
        preprocess_tesseract=preprocess_tesseract,
        log_callback=log_callback, cancel_event=cancel_event)


def process_file_to_md(input_file, output_md, force_ocr=False,
                       dpi=300, lang=OCR_LANG_DEFAULT,
                       preprocess=True, ocr_engine='tesseract',
                       smart_ocr=False, corrections_conn=None,
                       preprocess_tesseract=False,
                       log_callback=print, cancel_event=None):
    input_file = Path(input_file)
    if input_file.suffix.lower() == '.pdf':
        return process_pdf_to_md(
            input_file, output_md, force_ocr=force_ocr,
            dpi=dpi, lang=lang, preprocess=preprocess,
            ocr_engine=ocr_engine, smart_ocr=smart_ocr,
            corrections_conn=corrections_conn,
            preprocess_tesseract=preprocess_tesseract,
            log_callback=log_callback, cancel_event=cancel_event)
    ok = convert_to_markdown_markitdown(input_file, output_md, log_callback, cancel_event)
    if ok and corrections_conn is not None:
        try:
            text = Path(output_md).read_text(encoding='utf-8')
            text, _ = apply_corrections(text, engine='markitdown',
                                        conn=corrections_conn,
                                        log_callback=log_callback)
            atomic_write_text(output_md, text, encoding='utf-8')
        except Exception:
            pass
    return ok


# ============================================================
# Word → PDF
# ============================================================
class _WordComPool:
    """Compatibility facade: export now owns a supervised process per document.

    Reuse of an in-process COM session is intentionally disabled; it cannot
    provide bounded cancellation when Word blocks inside Documents.Open/Quit.
    """
    def __init__(self, recycle_every=WORD_SESSION_RECYCLE_EVERY):
        self.recycle_every = max(5, int(recycle_every))

    def convert(self, input_file, output_pdf, retries=3, use_export=False):
        return convert_word_to_pdf(input_file, output_pdf, retries, use_export)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def convert_word_to_pdf(input_file, output_pdf, retries=3, use_export=False,
                        timeout=180.0, cancel_event=None):
    from word_supervisor import convert_word_supervised
    return convert_word_supervised(input_file, output_pdf, retries, use_export,
                                   timeout, cancel_event)


def _convert_word_to_pdf_in_process(input_file, output_pdf, retries=3, use_export=False,
                                    claim_word=None):
    wc, _ = _ensure_win32com()
    if wc is None:
        raise RuntimeError(
            "Экспорт Word → PDF требует Windows, pywin32 и настольный Microsoft Word."
        )
    input_file = Path(input_file).resolve()
    output_pdf = Path(output_pdf).resolve()
    for attempt in range(retries):
        word = None
        doc = None
        try:
            # sensitive-start
            # DispatchEx создаёт изолированный экземпляр. Никогда не используем
            # Dispatch как fallback: он может подключить открытую пользователем сессию,
            # которую последующий Quit() закроет вместе с её документами.
            try:
                word = wc.client.DispatchEx(WORD_COM_APP_EX)
            except Exception as exc:
                raise RuntimeError(
                    "Не удалось создать отдельный экземпляр Microsoft Word (DispatchEx); "
                    "подключение к уже открытому Word запрещено для защиты документов пользователя."
                ) from exc
            if claim_word is not None:
                try:
                    claim_word(word)
                except BaseException:
                    # Never Quit an instance whose ownership was not established.
                    word = None
                    raise
            word.Visible = False
            word.DisplayAlerts = 0
            try:
                word.AutomationSecurity = WORD_AUTOMATION_SECURITY
            except Exception as exc:
                raise RuntimeError("Не удалось запретить макросы Word; открытие документа отменено") from exc
            # sensitive-end
            try:
                doc = word.Documents.Open(
                    str(input_file),
                    ConfirmConversions=False,
                    ReadOnly=True,
                    AddToRecentFiles=False,
                    Visible=False,
                )
            except TypeError:
                doc = word.Documents.Open(
                    str(input_file),
                    ReadOnly=True,
                    AddToRecentFiles=False,
                    Visible=False,
                )
            if doc is None:
                raise RuntimeError(
                    "Microsoft Word не смог открыть документ "
                    "(возможно, включён «Защищённый просмотр» для файла из интернета — "
                    "разблокируйте файл в Свойствах Windows)."
                )
            if use_export:
                try:
                    # sensitive-start
                    doc.ExportAsFixedFormat(
                        OutputFileName=str(output_pdf),
                        ExportFormat=WORD_PDF_FORMAT,
                        OpenAfterExport=False, OptimizeFor=1,
                        IncludeDocProps=False, CreateBookmarks=0,
                        DocStructureTags=False, BitmapMissingFonts=False,
                        UseISO19005_1=False,
                    )
                    # sensitive-end
                except Exception:
                    # sensitive-start
                    doc.SaveAs(str(output_pdf), FileFormat=WORD_PDF_FORMAT)
                    # sensitive-end
            else:
                try:
                    doc.ExportAsFixedFormat(
                        OutputFileName=str(output_pdf),
                        ExportFormat=WORD_PDF_FORMAT,
                        OpenAfterExport=False,
                    )
                except Exception:
                    try:
                        doc.SaveAs2(str(output_pdf), FileFormat=WORD_PDF_FORMAT)
                    except Exception:
                        # sensitive-start
                        doc.SaveAs(str(output_pdf), FileFormat=WORD_PDF_FORMAT)
                        # sensitive-end
            doc.Close(False)
            doc = None
            word.Quit()
            word = None
            if not output_pdf.is_file() or output_pdf.stat().st_size == 0:
                raise RuntimeError(
                    f"Microsoft Word завершил экспорт без создания PDF: {output_pdf.name}"
                )
            return True
        except Exception as e:
            if doc:
                try:
                    doc.Close(False)
                except Exception:
                    pass
            if word:
                try:
                    word.Quit()
                except Exception:
                    pass
            if attempt < retries - 1:
                time.sleep(2)
                continue
            raise e
        finally:
            doc = None
            word = None
    return False


# ============================================================
# PDF-операции (эффекты сканера, склейка, safe-режимы)
# ============================================================
def apply_scanner_artifacts(image_path, output_path, intensity, quality=50):
    if intensity <= 0:
        shutil.copy2(image_path, output_path)
        return
    _ensure_pil()
    with Image.open(image_path) as raw_img:
        img = raw_img.convert("L")
    w, h = img.size
    if intensity > 0.1:
        img = img.filter(ImageFilter.GaussianBlur(radius=intensity * 1.2))
    np_mod = _try_numpy()
    if intensity > 0.05:
        if np_mod is not None:
            img_np = np_mod.array(img, dtype=np_mod.float32)
            noise = np_mod.random.normal(0, intensity * 25, img_np.shape)
            img = Image.fromarray(np_mod.clip(img_np + noise, 0, 255).astype(np_mod.uint8))
        else:
            # Быстрая C-функция Pillow без NumPy/OpenBLAS (~73 МБ экономии)
            from PIL import ImageChops
            sigma = min(100.0, max(1.0, intensity * 25.0))
            noise_img = Image.effect_noise((w, h), sigma)
            pos = ImageChops.subtract(noise_img, Image.new("L", (w, h), 128))
            neg = ImageChops.subtract(Image.new("L", (w, h), 128), noise_img)
            img = ImageChops.subtract(ImageChops.add(img, pos), neg)
    draw = ImageDraw.Draw(img)
    num_spots = (
        int(np_mod.random.poisson(intensity * 6))
        if np_mod is not None
        else _poisson_sample(intensity * 6)
    )
    for _ in range(num_spots):
        radius = int(random.uniform(3, 15 * intensity + 5))
        if radius < 2:
            continue
        x = random.randint(radius, max(radius, w - radius - 1))
        y = random.randint(radius, max(radius, h - radius - 1))
        color = 255 if random.random() > 0.6 else 0
        draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill=color, outline=None)
    num_hairs = (
        int(np_mod.random.poisson(intensity * 8))
        if np_mod is not None
        else _poisson_sample(intensity * 8)
    )
    for _ in range(num_hairs):
        length = int(random.uniform(30, 80 + intensity * 150))
        thickness = max(1, int(random.uniform(1, intensity * 2.5 + 1)))
        color = random.randint(10, 70)
        x0 = random.randint(min(20, w - 1), max(min(20, w - 1), w - 21))
        y0 = random.randint(min(20, h - 1), max(min(20, h - 1), h - 21))
        angle = random.uniform(0, 2 * math.pi)
        points = [(x0, y0)]
        step_length = max(4, length // 12)
        num_steps = max(4, length // step_length)
        for _ in range(num_steps):
            angle += random.gauss(0, 0.4)
            dx = step_length * math.cos(angle)
            dy = step_length * math.sin(angle)
            new_x = points[-1][0] + dx
            new_y = points[-1][1] + dy
            if new_x < 5 or new_x >= w - 5 or new_y < 5 or new_y >= h - 5:
                break
            points.append((new_x, new_y))
        if len(points) >= 2:
            draw.line(points, fill=color, width=thickness)
    img.save(output_path, 'JPEG', quality=quality, optimize=True)


def render_pdf_to_images(pdf_doc, dpi, work_dir, quality=50, grayscale=True):
    _ensure_fitz()
    _ensure_pil()
    image_paths = []
    zoom = dpi / 72
    # sensitive-start
    mat = fitz.Matrix(zoom, zoom)
    # sensitive-end
    colorspace = "gray" if grayscale else "rgb"
    fallback = "rgb"
    for page_num in range(len(pdf_doc)):
        page = pdf_doc.load_page(page_num)
        # sensitive-start
        pix = page.get_pixmap(matrix=mat, alpha=False,
                              colorspace=colorspace)
        # sensitive-end
        if pix.n == 1:
            mode = "L"
        elif pix.n == 3:
            mode = "RGB"
        else:
            # sensitive-start
            pix = page.get_pixmap(matrix=mat, alpha=False,
                                  colorspace=fallback)
            # sensitive-end
            mode = "RGB"
        img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
        img_path = work_dir / f"page_{page_num+1:03d}.jpg"
        img.save(img_path, 'JPEG', quality=quality, optimize=True)
        image_paths.append(img_path)
    return image_paths


def apply_effects_and_rotate(image_paths, rotation, artifact_intensity,
                              work_dir, quality=50):
    processed = []
    for img_path in image_paths:
        if artifact_intensity > 0:
            artifact_path = work_dir / f"art_{img_path.stem}.jpg"
            apply_scanner_artifacts(img_path, artifact_path,
                                    artifact_intensity, quality)
            src_path = artifact_path
        else:
            src_path = img_path
        if rotation != 0:
            _ensure_pil()
            with Image.open(src_path) as img:
                rotated = img.rotate(rotation, expand=True, fillcolor='white')
            rotated_path = work_dir / f"rotated_{img_path.stem}.jpg"
            rotated.save(rotated_path, 'JPEG', quality=quality, optimize=True)
            processed.append(rotated_path)
        else:
            processed.append(src_path)
    return processed


_ACTIVE_STAMP_TEXT = None


def assemble_final_pdf(processed_images, output_path, dpi, quality=50,
                       work_dir=None, stamp_text=None, color_stamp=False):
    _ensure_fitz()
    _ensure_pil()
    producer = _rtp.format_pdf_producer(VERSION)
    effective_stamp = stamp_text if stamp_text is not None else _ACTIVE_STAMP_TEXT
    # sensitive-start
    doc = fitz.open()
    # sensitive-end
    try:
        for img_path in processed_images:
            with Image.open(img_path) as src_img:
                img = src_img.convert('RGB') if src_img.mode != 'RGB' else src_img.copy()
            if effective_stamp:
                img = _rtp.apply_office_stamp(img, effective_stamp, color_stamp=color_stamp)
            buf = BytesIO()
            img.save(buf, format='JPEG', quality=quality, optimize=True)
            w_px, h_px = img.size
            w_pt = w_px * 72 / dpi
            h_pt = h_px * 72 / dpi
            page = doc.new_page(width=w_pt, height=h_pt)
            page.insert_image(page.rect, stream=buf.getvalue())
        try:
            doc.set_metadata({"creator": producer, "producer": producer})
        except Exception:
            pass
        # sensitive-start
        doc.save(str(output_path), garbage=4, deflate=True, clean=True)
    finally:
        doc.close()
        # sensitive-end


def merge_pdfs_lossless(pdf_files, output_path, log_callback=print, cancel_event=None):
    """Объединяет список PDF в один файл без растрирования (через PyMuPDF)."""
    _rtp.require_valid()
    _ensure_fitz()
    files = [Path(p) for p in pdf_files]
    if not files:
        raise ValueError("Не переданы PDF-файлы для объединения.")
    requested_path = Path(output_path)
    requested_path.parent.mkdir(parents=True, exist_ok=True)
    # Reserve a unique destination atomically. This also prevents a user-provided
    # merge name from replacing one of the input PDFs or a previous merge result.
    out_path = reserve_output_path(
        requested_path.parent, requested_path.stem, requested_path.suffix or ".pdf")
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{out_path.name}.tmp_", suffix=".pdf", dir=str(out_path.parent))
        os.close(fd)
    except BaseException:
        out_path.unlink(missing_ok=True)
        raise
    tmp_path = Path(tmp_name)
    merged = fitz.open()
    total_pages = 0
    try:
        for idx, p in enumerate(files, 1):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError('Объединение отменено')
            with fitz.open(str(p)) as src:
                if src.needs_pass:
                    raise RuntimeError(f"PDF защищён паролем: {p.name}")
                merged.insert_pdf(src)
                total_pages += len(src)
            log_callback(f"  [{idx}/{len(files)}] + {p.name} (всего стр.: {total_pages})")
        if total_pages == 0:
            raise RuntimeError("В объединяемых PDF нет страниц.")
        producer = _rtp.format_pdf_producer(VERSION)
        try:
            merged.set_metadata({"creator": producer, "producer": producer})
        except Exception:
            pass
        merged.save(str(tmp_path), garbage=3, deflate=True)
        validate_output(tmp_path, expected_pages=total_pages)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError('Объединение отменено')
        os.replace(str(tmp_path), str(out_path))
        return out_path, total_pages
    except BaseException:
        out_path.unlink(missing_ok=True)
        raise
    finally:
        merged.close()
        tmp_path.unlink(missing_ok=True)


def split_pdf_lossless(input_pdf, output_dir=None, split_every=1,
                       page_range=None, log_callback=print, cancel_event=None):
    """Split into unique, validated parts; roll back this invocation on failure."""
    _rtp.require_valid()
    _ensure_fitz()
    src_path = Path(input_pdf)
    chunk = max(1, int(split_every))
    dest_dir = Path(output_dir) if output_dir else (src_path.parent / f"{src_path.stem}_части")
    dest_dir.mkdir(parents=True, exist_ok=True)
    created = []
    producer = _rtp.format_pdf_producer(VERSION)
    try:
        with fitz.open(str(src_path)) as src:
            if src.needs_pass:
                raise RuntimeError(f"PDF защищён паролем: {src_path.name}")
            total = len(src)
            if total == 0:
                raise RuntimeError(f"PDF пуст: {src_path.name}")
            selected = _rtp.parse_page_range(page_range, total)
            indices = list(range(total)) if selected is None else selected
            if not indices:
                raise ValueError(f"Диапазон страниц '{page_range}' пуст для документа ({total} стр.).")
            digits = max(2, len(str(total)))
            for pos in range(0, len(indices), chunk):
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError('Разделение отменено')
                group = indices[pos:pos + chunk]
                p_first, p_last = group[0] + 1, group[-1] + 1
                suffix = (f"_стр_{p_first:0{digits}d}" if p_first == p_last
                          else f"_стр_{p_first:0{digits}d}-{p_last:0{digits}d}")
                part_path = reserve_output_path(dest_dir, src_path.stem + suffix, '.pdf')
                tmp_part = None
                try:
                    fd, name = tempfile.mkstemp(prefix='.cu_split_', suffix='.pdf', dir=dest_dir)
                    os.close(fd)
                    tmp_part = Path(name)
                    with fitz.open() as part_doc:
                        for pi in group:
                            if cancel_event is not None and cancel_event.is_set():
                                raise InterruptedError('Разделение отменено')
                            part_doc.insert_pdf(src, from_page=pi, to_page=pi)
                        part_doc.set_metadata({'creator': producer, 'producer': producer})
                        part_doc.save(str(tmp_part), garbage=3, deflate=True)
                    validate_output(tmp_part, expected_pages=len(group))
                    if cancel_event is not None and cancel_event.is_set():
                        raise InterruptedError('Разделение отменено')
                    os.replace(tmp_part, part_path)
                    created.append(part_path)
                except BaseException:
                    part_path.unlink(missing_ok=True)
                    raise
                finally:
                    if tmp_part is not None:
                        tmp_part.unlink(missing_ok=True)
    except BaseException:
        for part in created:
            part.unlink(missing_ok=True)
        raise
    log_callback(f"  ✅ {src_path.name} → {len(created)} частей в {dest_dir}")
    return created


def flatten_pdf(input_pdf, output_pdf, dpi=200, quality=75,
                grayscale=False, log=print):
    _ensure_fitz()
    _ensure_pil()
    input_pdf = Path(input_pdf)
    output_pdf = Path(output_pdf)
    # sensitive-start
    src_doc = fitz.open(str(input_pdf))
    dst_doc = fitz.open()
    # sensitive-end
    try:
        zoom = dpi / 72.0
        # sensitive-start
        mat = fitz.Matrix(zoom, zoom)
        # sensitive-end
        for page_num in range(len(src_doc)):
            page = src_doc[page_num]
            # sensitive-start
            pix = page.get_pixmap(matrix=mat, alpha=False)
            # sensitive-end
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            if grayscale:
                img = img.convert("L")
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            buf.seek(0)
            rect = page.rect
            new_page = dst_doc.new_page(width=rect.width, height=rect.height)
            new_page.insert_image(rect, stream=buf.read())
        # sensitive-start
        dst_doc.save(str(output_pdf), garbage=4, deflate=True, clean=True)
        # sensitive-end
        mode_text = "ч/б" if grayscale else "цветной"
        log(f"   [ИНФО] PDF сплющен: DPI={dpi}, качество={quality}, "
            f"режим={mode_text}")
    finally:
        src_doc.close()
        dst_doc.close()


def replace_images_with_transparent(input_pdf, output_pdf, log=print):
    _ensure_fitz()
    _ensure_pil()
    input_pdf = Path(input_pdf)
    output_pdf = Path(output_pdf)
    # sensitive-start
    doc = fitz.open(str(input_pdf))
    # sensitive-end
    replaced = 0
    failed = 0
    try:
        if len(doc) == 0:
            doc.save(str(output_pdf))
            return 0, 0
        if not hasattr(doc[0], "replace_image"):
            raise RuntimeError("PyMuPDF ≥ 1.23 обязателен")
        for page_index in range(len(doc)):
            page = doc[page_index]
            try:
                images = page.get_images(full=True)
            except Exception as e:
                log(f"   [ПРЕДУПРЕЖДЕНИЕ] Стр. {page_index+1}: {e}")
                continue
            for item in images:
                xref = item[0]
                if not xref:
                    continue
                try:
                    info = doc.extract_image(xref)
                    w = info.get("width", 100)
                    h = info.get("height", 100)
                    transparent = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                    # The temporary image is removed even if writing or PDF replacement fails.
                    with tempfile.TemporaryDirectory(prefix=TRANSPARENT_IMG_PREFIX) as tmp_dir:
                        tmp_path = Path(tmp_dir) / f"transparent_{xref}.png"
                        transparent.save(tmp_path, "PNG", optimize=True)
                        page.replace_image(xref, filename=str(tmp_path))
                    replaced += 1
                except Exception as e:
                    failed += 1
                    log(f"   [ПРЕДУПРЕЖДЕНИЕ] xref={xref}: {e}")
        # sensitive-start
        doc.save(str(output_pdf), garbage=4, deflate=True, clean=True)
        # sensitive-end
        log(f"   [ИНФО] Заменено: {replaced}, ошибок: {failed}")
    finally:
        doc.close()
    return replaced, failed


# ============================================================
# Правила
# ============================================================
def parse_rules(rules_str):
    rules = []
    if not rules_str:
        return [('all', 0.0, 0.0)]
    for part in rules_str.split(';'):
        part = part.strip()
        if not part or ':' not in part:
            continue
        # rsplit(':', 1) сохраняет range:1-5:rot=2 и single:3:rot=1
        cond, params = part.rsplit(':', 1)
        cond = cond.strip().lower()
        rot, art = 0.0, 0.0
        for pair in params.split(','):
            pair = pair.strip()
            if '=' not in pair:
                continue
            key, val = pair.split('=', 1)
            key = key.strip().lower()
            val = val.strip().replace(',', '.')
            try:
                if key in ('rot', 'rotation'):
                    rot = float(val)
                elif key in ('art', 'artifact'):
                    art = max(0.0, min(1.0, float(val)))
            except ValueError:
                continue
        if cond:
            rules.append((cond, rot, art))
    return rules or [('all', 0.0, 0.0)]


def get_params_for_file(file_path, file_index, rules, total_files):
    if not rules:
        return 0.0, 0.0
    match = re.search(r'№(\d+)', Path(file_path).name)
    num = int(match.group(1)) if match else file_index + 1
    for cond, rot, art in rules:
        if cond == 'all':
            return rot, art
        elif cond == 'even' and num % 2 == 0:
            return rot, art
        elif cond == 'odd' and num % 2 != 0:
            return rot, art
        elif cond.startswith('range:'):
            rng = cond.split(':', 1)[1]
            if '-' in rng:
                try:
                    start, end = rng.split('-', 1)
                    if int(start.strip()) <= num <= int(end.strip()):
                        return rot, art
                except ValueError:
                    continue
        elif cond.startswith('single:'):
            try:
                if num == int(cond.split(':', 1)[1].strip()):
                    return rot, art
            except ValueError:
                continue
    return rules[0][1], rules[0][2]


def read_filelist(filelist_path):
    encodings = ['utf-8-sig', 'utf-8', 'cp1251', 'windows-1251', 'latin-1']
    for enc in encodings:
        try:
            with open(filelist_path, 'r', encoding=enc) as f:
                return f.read().splitlines()
        except (UnicodeDecodeError, OSError):
            continue
    return []


# ============================================================
# Обработка Word/PDF файлов (для scan-режимов)
# ============================================================
def process_word_file(input_file, word_mode, dpi, rotation,
                      artifact_intensity, quality, grayscale, log_callback,
                      cancel_event=None, word_timeout=180.0, raise_errors=False):
    input_file = Path(input_file)
    if not is_valid_word_file(input_file):
        log_callback(f"[ОШИБКА] Не Word/Excel: {input_file}")
        return False
    base_name = input_file.stem
    input_dir = input_file.parent
    if word_mode == 'normal':
        work_dir = make_temp_dir(input_dir, TEMP_PREFIX_SAFE)
        output_file = None
        try:
            temp_pdf = work_dir / "normal.pdf"
            convert_word_to_pdf(input_file, temp_pdf, use_export=False,
                                timeout=word_timeout, cancel_event=cancel_event)
            output_file = reserve_output_path(input_dir, base_name, ".pdf")
            os.replace(str(temp_pdf), str(output_file))
            log_callback(f"  ✅ Успешно: {output_file.name}")
            return output_file
        except Exception as e:
            if output_file is not None:
                output_file.unlink(missing_ok=True)
            log_callback(f"  ❌ Ошибка: {e}")
            if raise_errors:
                raise
            return False
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    if word_mode == 'scan':
        work_dir = make_temp_dir(input_dir, TEMP_PREFIX_SCAN)
        output_file = None
        try:
            _ensure_fitz()
            temp_pdf = work_dir / "source.pdf"
            convert_word_to_pdf(input_file, temp_pdf, use_export=False,
                                timeout=word_timeout, cancel_event=cancel_event)
            # sensitive-start
            with fitz.open(temp_pdf) as doc:
                image_paths = render_pdf_to_images(doc, dpi, work_dir, quality,
                                                   grayscale=True)
            # sensitive-end
            processed = apply_effects_and_rotate(image_paths, rotation,
                                                 artifact_intensity,
                                                 work_dir, quality)
            final_pdf = work_dir / "final.pdf"
            assemble_final_pdf(processed, final_pdf, dpi, quality,
                               work_dir=work_dir)
            output_file = reserve_output_path(input_dir, f"{base_name}_скан", ".pdf")
            os.replace(str(final_pdf), str(output_file))
            log_callback(f"  ✅ Успешно: {output_file.name}")
            return output_file
        except Exception as e:
            if output_file is not None:
                output_file.unlink(missing_ok=True)
            log_callback(f"  ❌ Ошибка: {e}")
            if raise_errors:
                raise
            return False
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    work_dir = make_temp_dir(input_dir, TEMP_PREFIX_SAFE)
    output_file = None
    try:
        native_pdf = work_dir / "native.pdf"
        final_pdf = work_dir / "final.pdf"
        log_callback("   [ИНФО] Word → PDF через COM...")
        convert_word_to_pdf(input_file, native_pdf, use_export=True,
                            timeout=word_timeout, cancel_event=cancel_event)
        if word_mode == 'safe-flatten':
            flatten_pdf(native_pdf, final_pdf, dpi=dpi, quality=quality,
                        grayscale=grayscale, log=log_callback)
            suffix = "_защищённый"
        elif word_mode == 'safe-transparent':
            replace_images_with_transparent(native_pdf, final_pdf,
                                            log=log_callback)
            suffix = "_бк"
        elif word_mode == 'safe-asis':
            shutil.copy2(native_pdf, final_pdf)
            suffix = "_оригинал"
        else:
            log_callback(f"  ❌ Неизвестный режим: {word_mode}")
            return False
        output_file = reserve_output_path(input_dir, f"{base_name}{suffix}", ".pdf")
        os.replace(str(final_pdf), str(output_file))
        log_callback(f"  ✅ Успешно: {output_file.name}")
        return output_file
    except Exception as e:
        if output_file is not None:
            output_file.unlink(missing_ok=True)
        log_callback(f"  ❌ Ошибка: {e}")
        if raise_errors:
            raise
        return False
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def process_pdf_file(input_pdf, dpi, rotation, artifact_intensity, quality,
                     log_callback):
    input_pdf = Path(input_pdf)
    if not is_valid_pdf_file(input_pdf):
        log_callback(f"[ОШИБКА] Не PDF: {input_pdf}")
        return False
    base_name = input_pdf.stem
    input_dir = input_pdf.parent
    work_dir = make_temp_dir(input_dir, TEMP_PREFIX_SCAN)
    output_file = None
    try:
        _ensure_fitz()
        # sensitive-start
        with fitz.open(input_pdf) as doc:
            if doc.needs_pass:
                log_callback(f"  ❌ PDF защищён паролем: {input_pdf.name}")
                return False
            image_paths = render_pdf_to_images(doc, dpi, work_dir, quality,
                                               grayscale=True)
        # sensitive-end
        processed = apply_effects_and_rotate(image_paths, rotation,
                                             artifact_intensity,
                                             work_dir, quality)
        final_pdf = work_dir / "final.pdf"
        assemble_final_pdf(processed, final_pdf, dpi, quality,
                           work_dir=work_dir)
        orig_kb = input_pdf.stat().st_size // 1024
        new_kb = final_pdf.stat().st_size // 1024
        diff_kb = max(0, orig_kb - new_kb)
        output_file = reserve_output_path(
            input_dir, f"{base_name}_скан_{diff_kb}KB", ".pdf"
        )
        os.replace(str(final_pdf), str(output_file))
        log_callback(f"  ✅ {output_file.name} "
                     f"({orig_kb}KB → {new_kb}KB, экономия {diff_kb}KB)")
        return output_file
    except Exception as e:
        if output_file is not None:
            output_file.unlink(missing_ok=True)
        log_callback(f"  ❌ Ошибка: {e}")
        return False
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


# ============================================================
# Меню
# ============================================================
def choose_word_mode_interactive():
    print("\n📝 Режим Word/RTF:")
    print("   1 - normal            — обычный PDF")
    print("   2 - scan              — эффекты сканера [по умолчанию]")
    print("   3 - safe-flatten      — сплющить")
    print("   4 - safe-asis         — как есть")
    print("   5 - safe-transparent  — прозрачные заглушки")
    choice = ask_choice("   Ваш выбор (1-5, Enter=2): ",
                        {'1', '2', '3', '4', '5'}, '2')
    return {'1': 'normal', '2': 'scan', '3': 'safe-flatten',
            '4': 'safe-asis', '5': 'safe-transparent'}[choice]


def choose_pdf_action_interactive(pdf_count):
    print(f"\n📕 PDF-файлов: {pdf_count}. Что делать?")
    print("   1 - scan            — растрировать + эффекты сканера")
    print("   2 - compress        — сжать без потери качества (*_сжатый.pdf)")
    print("   3 - md              — Markdown (авто: текст + OCR для сканов)")
    print("   4 - md_ocr          — Markdown через принудительный OCR")
    print("   5 - skip            — пропустить")
    if not HAS_MARKITDOWN and not HAS_PYMUPDF4LLM:
        print("   ⚠️  Нет markitdown/pymupdf4llm")
    if not (HAS_PYTESSERACT or HAS_EASYOCR or HAS_RAPIDOCR):
        print("   ⚠️  Нет OCR-движков")
    choice = ask_choice("   Ваш выбор (1-5, Enter=1): ",
                        {'1', '2', '3', '4', '5'}, '1')
    return {'1': 'scan', '2': 'compress', '3': 'md',
            '4': 'md_ocr', '5': 'skip'}[choice]


def choose_ocr_engine_interactive():
    while True:
        print("\n🔍 OCR-движок:")
        print("   1 - Tesseract  — быстрый, для чистых сканов [рекомендуется]")
        print("   2 - EasyOCR    — нейросетевой, для сложных/шумных")
        print("   3 - RapidOCR   — модели PaddleOCR через ONNX Runtime")
        if not HAS_PYTESSERACT:
            print("   ⚠️  Tesseract не установлен")
        if not HAS_EASYOCR:
            print("   ⚠️  EasyOCR не установлен")
        if not HAS_RAPIDOCR:
            print("   ⚠️  RapidOCR не установлен")

        default = ('1' if HAS_PYTESSERACT else
                   '2' if HAS_EASYOCR else
                   '3' if HAS_RAPIDOCR else '1')
        choice = ask_choice(f"   Ваш выбор (1-3, Enter={default}): ",
                            {'1', '2', '3'}, default)
        selected = {'1': 'tesseract', '2': 'easyocr',
                    '3': 'rapidocr'}[choice]
        actual = resolve_actual_engine(selected)
        if actual is None:
            print(f"   ❌ '{selected}' недоступен.")
            continue
        if actual != selected:
            print(f"   ⚠️  '{selected}' не установлен → '{actual}'")
            if not ask_yes_no("   Продолжить? (д/н, Enter=д): "):
                continue
        return selected


def choose_md_postprocessing_interactive():
    print("\n✨ Постобработка Markdown:")
    print("   1 - Regex-очистка + база исправлений [по умолчанию]")
    print("   2 - Без постобработки")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


def ask_use_cache_interactive():
    print("\n💾 Кэш:")
    print("   1 - Да, использовать кэш [по умолчанию]")
    print("   2 - Нет, обработать заново")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


def ask_smart_ocr_interactive():
    print("\n🧠 Умный OCR с fallback:")
    print("   1 - Да, если движок плохо — пробовать другие [рекомендуется]")
    print("   2 - Нет, только выбранный")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


def ask_learn_interactive():
    print("\n📚 Режим обучения:")
    print("   1 - Да, после OCR открыть файл и сохранить правки [рекомендуется]")
    print("   2 - Нет, только применить существующие исправления")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


def ask_source_mode_interactive():
    print("\n📖 Источник для автообучения:")
    print("   1 - Да, если рядом с PDF есть оригинал (.docx/.doc/.rtf)")
    print("       — сравнить и извлечь ВСЕ ошибки автоматически [рекомендуется]")
    print("   2 - Нет, только интерактивное обучение")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


# ============================================================
# PDF text layer -> lightweight OOXML (no Office or extra libraries).
# ============================================================
def _office_xml(text):
    text = ''.join(c for c in str(text)
                   if ord(c) in (9, 10, 13) or 32 <= ord(c) <= 0xD7FF
                   or 0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF)
    return html_lib.escape(text, quote=True)


def _office_column(index):
    value = ''
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        value = chr(65 + remainder) + value
    return value


def _office_rows(words):
    # Merge neighbouring words; wide gaps are treated as tentative table columns.
    lines = []
    for word in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        center = (word[1] + word[3]) / 2
        if not lines or abs(lines[-1][0][1] - center) > max(2, (word[3] - word[1]) * .5):
            lines.append([(word, center)])
        else:
            lines[-1].append((word, center))
    rows = []
    for line in lines:
        cells = []
        for word, _ in sorted(line, key=lambda v: v[0][0]):
            x0, y0, x1, y1, text = word[:5]
            if not text.strip():
                continue
            if cells and x0 - cells[-1][2] <= max(9, (y1 - y0) * .9):
                cells[-1][1] += ' ' + text
                cells[-1][2] = x1
            else:
                cells.append([x0, text, x1])
        if cells:
            rows.append([(x, text) for x, text, _ in cells])
    return rows


def _write_office_zip(archive, pages, excel, cancelled):
    ns = 'http://schemas.openxmlformats.org/'
    package = 'http://schemas.openxmlformats.org/package/2006/'
    defaults = ('<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>')
    if not excel:
        types = '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        target = 'word/document.xml'
    else:
        types = '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' + ''.join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(pages) + 1))
        target = 'xl/workbook.xml'
    archive.writestr('[Content_Types].xml', f'<Types xmlns="{package}content-types">{defaults}{types}</Types>')
    archive.writestr('_rels/.rels', f'<Relationships xmlns="{package}relationships"><Relationship Id="rId1" Type="{ns}officeDocument/2006/relationships/officeDocument" Target="{target}"/></Relationships>')
    if not excel:
        with archive.open('word/document.xml', 'w') as out:
            def emit(s): out.write(s.encode('utf-8'))
            emit(f'<w:document xmlns:w="{ns}wordprocessingml/2006/main"><w:body>')
            for i, rows in enumerate(pages):
                if cancelled(): raise InterruptedError('Обработка отменена')
                if i: emit('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
                for row in rows:
                    if cancelled(): raise InterruptedError('Обработка отменена')
                    emit('<w:p><w:r><w:t xml:space="preserve">' + _office_xml('  '.join(cell[1] for cell in row)) + '</w:t></w:r></w:p>')
            emit('<w:sectPr/></w:body></w:document>')
        return
    sheets = ''.join(f'<sheet name="Страница {i}" sheetId="{i}" r:id="rId{i}"/>' for i in range(1, len(pages) + 1))
    relationships = ''.join(f'<Relationship Id="rId{i}" Type="{ns}officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(pages) + 1))
    archive.writestr('xl/workbook.xml', f'<workbook xmlns="{ns}spreadsheetml/2006/main" xmlns:r="{ns}officeDocument/2006/relationships"><sheets>{sheets}</sheets></workbook>')
    archive.writestr('xl/_rels/workbook.xml.rels', f'<Relationships xmlns="{package}relationships">{relationships}</Relationships>')
    for i, rows in enumerate(pages, 1):
        if cancelled(): raise InterruptedError('Обработка отменена')
        columns = []
        for x in sorted(cell[0] for row in rows for cell in row):
            if not columns or x - columns[-1] >= 8: columns.append(x)
        if len(columns) > 16384 or len(rows) > 1048576:
            raise ValueError('Таблица превышает ограничения Excel')
        with archive.open(f'xl/worksheets/sheet{i}.xml', 'w') as out:
            def emit(s): out.write(s.encode('utf-8'))
            emit(f'<worksheet xmlns="{ns}spreadsheetml/2006/main"><sheetData>')
            for r, row in enumerate(rows, 1):
                if cancelled(): raise InterruptedError('Обработка отменена')
                values = {}
                for x, text in row:
                    pos = bisect.bisect_left(columns, x)
                    col = min((c for c in (pos - 1, pos) if 0 <= c < len(columns)), key=lambda c: abs(columns[c] - x))
                    values[col] = (values[col] + ' ' if col in values else '') + text
                    if len(values[col]) > 32767: raise ValueError('Ячейка превышает ограничение Excel')
                emit(f'<row r="{r}">')
                for col, text in sorted(values.items()):
                    emit(f'<c r="{_office_column(col)}{r}" t="inlineStr"><is><t xml:space="preserve">{_office_xml(text)}</t></is></c>')
                emit('</row>')
            emit('</sheetData></worksheet>')


def _office_image_metrics(page):
    """Resolution of the largest visible image, not the rendered page DPI."""
    width, height = abs(page.rect.width), abs(page.rect.height)
    if width <= 0 or height <= 0:
        return None
    candidates = []
    for info in page.get_image_info():
        x0, y0, x1, y1 = info['bbox']
        w, h = abs(x1 - x0), abs(y1 - y0)
        if w <= 0 or h <= 0:
            continue
        coverage = min(1.0, w * h / (width * height))
        dpi = min(info['width'] * 72.0 / w, info['height'] * 72.0 / h)
        candidates.append((coverage, dpi))
    return max(candidates, default=None)


def inspect_pdf_for_office(source, max_pages=3):
    """Cheap first/last-page sampling; flags are diagnostic, not probabilities."""
    pdf = _ensure_fitz()
    with pdf.open(str(source)) as doc:
        if doc.needs_pass or doc.is_encrypted or (doc.metadata and doc.metadata.get('encryption')):
            return 'Защищённый PDF: анализ недоступен'
        total = doc.page_count
        if not total:
            return 'Пустой PDF'
        sample_count = min(total, max(1, max_pages))
        indices = sorted({round(i * (total - 1) / max(sample_count - 1, 1)) for i in range(sample_count)})
        text, scans, unknown, dpis = 0, 0, 0, []
        for index in indices:
            page = doc[index]
            words = page.get_text('words', sort=True)
            metric = _office_image_metrics(page)
            if metric and metric[0] >= .5 and len(words) < 5:
                scans += 1
                dpis.append(round(metric[1]))
            elif words:
                text += 1
                if metric and metric[0] >= .5:
                    unknown += 1  # text and an image may coexist on one page
            elif metric:
                scans += 1
                dpis.append(round(metric[1]))
            else:
                unknown += 1
        if scans and text: kind = 'смешанный PDF'
        elif scans: kind = 'сканированный PDF — нужен OCR'
        elif text: kind = 'PDF с текстовым слоем'
        else: kind = 'тип определить не удалось'
        result = f'{kind}; проверено страниц: {len(indices)} из {total}'
        if dpis:
            low = min(dpis)
            result += f'; разрешение крупнейшего изображения ≈ {low} DPI'
            if low < 150: result += ' (низкое; возможны ошибки)'
            elif low < 250: result += ' (возможно мелкий текст распознается хуже)'
        if unknown: result += '; возможны пустые или смешанные страницы'
        return result + '. Это предварительные признаки, не вероятность правильного OCR.'


def _office_ocr_words(page, language, cancelled):
    if cancelled(): raise InterruptedError('Обработка отменена')
    pt = _ensure_tesseract_ready()
    pil = _ensure_pil()
    fz = _ensure_fitz()
    # 300 DPI where possible, but cap bitmap at 10 MP and process one page at a time.
    rect = page.rect
    if rect.width <= 0 or rect.height <= 0:
        raise ValueError('Некорректный размер страницы PDF')
    zoom = min(300 / 72.0, math.sqrt(10_000_000 / (rect.width * rect.height)))
    pix = page.get_pixmap(matrix=fz.Matrix(zoom, zoom), colorspace=fz.csRGB, alpha=False)
    image = pil.frombytes('RGB', (pix.width, pix.height), pix.samples)
    try:
        data = pt.image_to_data(image, lang=language, config='--psm 3', output_type=pt.Output.DICT, timeout=120)
    except Exception as exc:
        raise OcrEngineError(f'OCR не выполнен ({language}): {exc}') from exc
    finally:
        image.close()
    if cancelled(): raise InterruptedError('Обработка отменена')
    words = []
    for i, raw in enumerate(data['text']):
        text = raw.strip()
        if not text: continue
        x, y = data['left'][i] / zoom, data['top'][i] / zoom
        w, h = data['width'][i] / zoom, data['height'][i] / zoom
        words.append((x, y, x + w, y + h, text))
    return words


def pdf_to_office(source, excel=False, output_dir=None, cancel_event=None, ocr_lang=OCR_LANG_DEFAULT, log_callback=print):
    """Create DOCX/XLSX using text or local OCR, preserving existing outputs."""
    pdf = _ensure_fitz()
    source = Path(source)
    cancelled = lambda: cancel_event is not None and cancel_event.is_set()
    pages = []
    with pdf.open(str(source)) as doc:
        if doc.needs_pass or doc.is_encrypted or (doc.metadata and doc.metadata.get('encryption')):
            raise ValueError('Зашифрованный PDF не поддерживается')
        if not doc.permissions & pdf.PDF_PERM_COPY:
            raise ValueError('Извлечение текста из PDF запрещено')
        if not doc.page_count: raise ValueError('PDF не содержит страниц')
        for i, page in enumerate(doc):
            if cancelled(): raise InterruptedError('Обработка отменена')
            words = page.get_text('words', sort=True)
            metric = _office_image_metrics(page)
            if metric and words and metric[0] >= .5 and len(words) >= 5:
                log_callback(f'   ⚠️ Страница {i + 1}: вместе с текстовым слоем есть крупное изображение; содержащийся в нём текст может не попасть в результат.')
            if metric and (not words or (metric[0] >= .5 and len(words) < 5)):
                log_callback(f'   [OCR] Страница {i + 1}/{doc.page_count} — локальный Tesseract ({ocr_lang})')
                words = _office_ocr_words(page, ocr_lang, cancelled)
                if not words:
                    raise ValueError(f'На странице {i + 1} OCR не нашёл текста; результат не сохранён')
            rows = _office_rows(words)
            if not rows and not metric:
                raise ValueError(f'На странице {i + 1} нет текстового слоя или изображения для OCR')
            pages.append(rows)
    directory = Path(output_dir) if output_dir else source.parent
    directory.mkdir(parents=True, exist_ok=True)
    target = reserve_output_path(directory, source.stem, '.xlsx' if excel else '.docx')
    temp = None
    try:
        fd, name = tempfile.mkstemp(prefix='.cu_office_', suffix='.tmp', dir=str(directory))
        temp = Path(name)
        with os.fdopen(fd, 'w+b') as output:
            with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
                _write_office_zip(archive, pages, excel, cancelled)
        if cancelled(): raise InterruptedError('Обработка отменена')
        os.replace(str(temp), str(target))
        for warning in validate_output(target):
            log_callback(f"   ⚠️  Проверка: {warning}")
        return target
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        if temp is not None: temp.unlink(missing_ok=True)


# ============================================================
# Многопоточная обработка
# ============================================================
def process_single_task(task, dpi, quality, grayscale, ocr_engine,
                        clean_regex, cache_conn=None, use_cache=True,
                        no_preprocess=False, rules=None,
                        ocr_lang='rus+eng', smart_ocr=False,
                        corrections_conn=None, learn_mode=False,
                        preprocess_tesseract=False, auto_source=True,
                        log_callback=print, source_file=None,
                        cancel_event=None, result_callback=None):
    if cancel_event is not None and cancel_event.is_set():
        return (False, task[0], task[2].name, "отменено")

    return _process_single_task_impl(
        task, dpi, quality, grayscale, ocr_engine,
        clean_regex, cache_conn, use_cache, no_preprocess, rules,
        ocr_lang, smart_ocr, corrections_conn, learn_mode,
        preprocess_tesseract, auto_source, log_callback,
        source_file=source_file, cancel_event=cancel_event,
        result_callback=result_callback,
    )


def _process_single_task_impl(task, dpi, quality, grayscale, ocr_engine,
                              clean_regex, cache_conn=None, use_cache=True,
                              no_preprocess=False, rules=None,
                              ocr_lang='rus+eng', smart_ocr=False,
                              corrections_conn=None, learn_mode=False,
                              preprocess_tesseract=False, auto_source=True,
                              log_callback=print, source_file=None,
                              cancel_event=None, result_callback=None):
    ttype, wm, f, rot, art = task
    output_md = None
    ok = False
    try:
        if cancel_event is not None and cancel_event.is_set():
            return (False, ttype, f.name, "отменено")

        resolved = resolve_actual_engine(ocr_engine)
        # OCR нужен только если PDF действительно потребует распознавания.
        actual_engine = resolved or ocr_engine
        if resolved is not None and resolved != ocr_engine:
            log_callback(f"   ⚠️  {ocr_engine} → {actual_engine}")

        params_hash = get_params_hash(
            source=os.path.normcase(str(f.resolve())),
            converter_version=VERSION,
            cache_algorithm_revision=CACHE_ALGORITHM_REVISION,
            corrections_revision=(get_params_hash(rules=load_corrections(conn=corrections_conn))
                                  if corrections_conn is not None and ttype in ('pdf_md', 'file_md') else None),
            task=ttype,
            **({"pdf_md_revision": 2} if ttype == "pdf_md" else {}),
            smart_ocr=smart_ocr,
            preprocess_tesseract=preprocess_tesseract,
            dpi=dpi, quality=quality, grayscale=grayscale,
            rotation=rot, artifact_intensity=art, rules=rules,
            word_mode=wm, ocr_engine=actual_engine, ocr_lang=ocr_lang,
            preprocess=not no_preprocess, clean_regex=clean_regex,
        )

        if use_cache and cache_conn and ttype not in ('pdf_compress', 'image', 'pdf_split', 'pdf_merge'):
            try:
                file_hash = get_file_hash(f)
                cached_output, _ = check_cache(
                    cache_conn, file_hash, params_hash, ttype, wm,
                    actual_engine)
                if cached_output:
                    log_callback(f"   ⏩ [КЭШ] {f.name}")
                    if result_callback:
                        result_callback({"output_path": str(Path(cached_output).resolve()),
                                         "output_bytes": Path(cached_output).stat().st_size,
                                         "warnings": validate_output(cached_output)})
                    return (True, ttype, f.name, "из кэша")
            except Exception as e:
                log_callback(f"   ⚠️  Кэш: {e}")

        output_path = None
        extra_details = {}
        ocr_text_for_learning = None

        if ttype == 'word_pdf':
            with _WORD_LOCK:
                output_path = process_word_file(f, wm, dpi, rot, art, quality,
                                                grayscale, log_callback,
                                                cancel_event=cancel_event, raise_errors=True)
            ok = bool(output_path)

        elif ttype == 'pdf_merge':
            from pdf_job import validate_merge_spec
            spec = validate_merge_spec(wm)
            inputs = [Path(path) for path in spec['inputs']]
            output_path, _ = merge_pdfs_lossless(inputs, spec['output_path'],
                log_callback=log_callback, cancel_event=cancel_event)
            extra_details = {'input_paths': spec['inputs'],
                             'input_bytes': sum(path.stat().st_size for path in inputs)}
            ok = True

        elif ttype == 'pdf_split':
            from pdf_job import validate_split_spec
            parts = split_pdf_lossless(f, cancel_event=cancel_event, log_callback=log_callback,
                                      **validate_split_spec(wm))
            output_path = parts[0]
            extra_details = {'output_paths': [str(part.resolve()) for part in parts],
                             'output_bytes': sum(part.stat().st_size for part in parts)}
            ok = True

        elif ttype == 'image':
            from image_job import validate_spec
            spec = validate_spec(wm)
            result = process_image(f, cancel_event=cancel_event, **spec)
            output_path = result['output_path']
            if output_path is None:
                if result_callback:
                    result_callback({"completion_reason": "no_savings", "output_path": "", "output_bytes": 0})
                return (True, ttype, f.name, "пропущено (без экономии)")
            ok = True

        elif ttype == 'pdf_compress':
            compressed = []
            rc = compress_batch([f], log_callback=log_callback, cancel_event=cancel_event,
                result_callback=lambda index, record: compressed.append(record), unique_output=True)
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Обработка отменена")
            if rc or not compressed:
                raise ValueError(compressed[0]["message"] if compressed else "Сжатие не выполнено")
            output_path = compressed[0]["output_path"]
            if output_path is None:
                if result_callback:
                    result_callback({"completion_reason": "no_savings", "output_path": "",
                                     "output_bytes": 0})
                return (True, ttype, f.name, "пропущено (без экономии)")
            ok = True

        elif ttype in ('pdf_docx', 'pdf_xlsx'):
            output_path = pdf_to_office(f, excel=ttype == 'pdf_xlsx',
                cancel_event=cancel_event, ocr_lang=ocr_lang, log_callback=log_callback)
            ok = bool(output_path)

        elif ttype == 'pdf_scan':
            output_path = process_pdf_file(f, dpi, rot, art, quality,
                                           log_callback)
            ok = bool(output_path)

        elif ttype == 'pdf_md':
            output_md = reserve_markdown_path(f)
            ok = process_pdf_to_md(
                f, output_md, force_ocr=wm, dpi=300, lang=ocr_lang,
                preprocess=not no_preprocess, ocr_engine=actual_engine,
                smart_ocr=smart_ocr, corrections_conn=corrections_conn,
                preprocess_tesseract=preprocess_tesseract,
                log_callback=log_callback, cancel_event=cancel_event)
            if ok:
                try:
                    text = output_md.read_text(encoding='utf-8')
                    if clean_regex:
                        text = smart_clean_markdown(text, log_callback)
                    atomic_write_text(output_md, text, encoding='utf-8')
                    ocr_text_for_learning = text
                except Exception as e:
                    log_callback(f"   ⚠️  Постобработка: {e}")
                output_path = output_md

        elif ttype == 'file_md':
            output_md = reserve_markdown_path(f)
            ok = process_file_to_md(
                f, output_md, force_ocr=False, dpi=300, lang=ocr_lang,
                preprocess=not no_preprocess, ocr_engine=actual_engine,
                smart_ocr=smart_ocr, corrections_conn=corrections_conn,
                preprocess_tesseract=preprocess_tesseract,
                log_callback=log_callback, cancel_event=cancel_event)
            if ok:
                try:
                    text = output_md.read_text(encoding='utf-8')
                    if clean_regex:
                        text = smart_clean_markdown(text, log_callback)
                    atomic_write_text(output_md, text, encoding='utf-8')
                    ocr_text_for_learning = text
                except Exception as e:
                    log_callback(f"   ⚠️  Постобработка: {e}")
                output_path = output_md
        else:
            return (False, ttype, f.name, f"неизвестный тип: {ttype}")

        if ok and output_path:
            ok = False
            expected_pages = None
            if ttype == 'pdf_scan':
                with _ensure_fitz().open(f) as source_doc:
                    expected_pages = source_doc.page_count
            output_warnings = validate_output(output_path, expected_pages)
            for warning in output_warnings:
                log_callback(f"   ⚠️  Проверка: {warning}")
            ok = True

        if ok and output_path and result_callback:
            result_callback({"output_path": str(Path(output_path).resolve()),
                             "output_bytes": Path(output_path).stat().st_size,
                             "warnings": output_warnings, **extra_details})

        if ok and use_cache and cache_conn and output_path and ttype not in ('pdf_compress', 'image', 'pdf_split', 'pdf_merge'):
            try:
                file_hash = get_file_hash(f)
                save_to_cache(cache_conn, file_hash, params_hash, f,
                              f.stat().st_size, ttype, wm, actual_engine,
                              output_path)
            except Exception as e:
                log_callback(f"   ⚠️  Кэш save: {e}")

        # Автообучение из исходника (явный --source-file или поиск рядом с PDF)
        if (ok and ocr_text_for_learning is not None and ttype == 'pdf_md'
                and (source_file or auto_source)):
            try:
                explicit = Path(source_file) if source_file else None
                source = explicit if (explicit and explicit.is_file()) else (
                    find_source_file(f) if auto_source else None
                )
                if explicit and not explicit.is_file():
                    log_callback(f"   ⚠️  Исходник не найден: {explicit}")
                elif source:
                    auto_learn_from_source(
                        ocr_text_for_learning, source,
                        engine=actual_engine,
                        conn=corrections_conn,
                        log_callback=log_callback)
                else:
                    log_callback(f"   ℹ️  Рядом с {f.name} нет оригинала "
                                 f"(.docx/.doc/.rtf) — автообучение пропущено")
            except Exception as e:
                log_callback(f"   ⚠️  Автообучение: {e}")

        # Интерактивное обучение
        if (ok and learn_mode and ocr_text_for_learning is not None
                and output_path is not None):
            try:
                interactive_edit_and_learn(
                    output_path, engine=actual_engine,
                    conn=corrections_conn, log_callback=log_callback)
            except Exception as e:
                log_callback(f"   ⚠️  Интерактивное обучение: {e}")

        status_msg = "успешно" if ok else (
            "отменено" if (cancel_event is not None and cancel_event.is_set())
            else "ошибка"
        )
        return (ok, ttype, f.name, status_msg)

    except Exception as e:
        if isinstance(e, InterruptedError) or (cancel_event is not None and cancel_event.is_set()):
            return (False, ttype, f.name, "отменено")
        return (False, ttype, f.name, f"исключение: {e}")
    finally:
        if output_md is not None and not ok:
            output_md.unlink(missing_ok=True)


# ============================================================
# СЖАТИЕ PDF БЕЗ ПОТЕРИ КАЧЕСТВА
# ============================================================
def compress_batch(files, log_callback=print, progress_callback=None,
                   cancel_event=None, result_callback=None, unique_output=False):
    files = [Path(p) for p in files]
    if not files:
        log_callback('Нет PDF для сжатия.')
        return 1
    fz = _ensure_fitz()
    started = time.monotonic()
    saved = failed = written = skipped = 0
    total = len(files)
    for i, source in enumerate(files, 1):
        if cancel_event is not None and cancel_event.is_set():
            log_callback('⏹️  Сжатие остановлено пользователем.')
            failed += (total - i + 1)
            break
        log_callback(f'[{i}/{total}] {source}')
        target = source.with_stem(source.stem + '_сжатый')
        status_ok = True
        output_path = None
        task_started = time.monotonic()
        msg = 'сжато'
        try:
            before = source.stat().st_size
            if not source.is_file():
                raise ValueError('Исходник не является файлом')
            if target.exists() and not unique_output:
                skipped += 1
                msg = 'пропущено (уже существует)'
                log_callback(
                    f'  Пропуск: уже есть {target.name}. Для пересборки удалите копию.'
                )
            else:
                with tempfile.TemporaryDirectory(dir=source.parent) as folder:
                    tmp = Path(folder) / 'result.pdf'
                    with fz.open(source) as doc:
                        if doc.needs_pass or doc.get_sigflags() > 0 or doc.is_repaired:
                            raise ValueError(
                                'защищённый, подписанный или повреждённый PDF; '
                                'оставлен без изменений'
                            )
                        expected_pages = doc.page_count
                        doc.save(tmp, garbage=4, deflate=True, use_objstms=1,
                                 encryption=fz.PDF_ENCRYPT_KEEP)
                    from result_validation import validate_output
                    validate_output(tmp, expected_pages=expected_pages)
                    after = tmp.stat().st_size
                    if after >= before:
                        skipped += 1
                        msg = 'пропущено (без экономии)'
                        log_callback(
                            '  Оригинал не больше результата — копия не создана.'
                        )
                    else:
                        if cancel_event is not None and cancel_event.is_set():
                            raise InterruptedError('Обработка отменена')
                        if unique_output:
                            target = reserve_output_path(source.parent, source.stem + '_сжатый', source.suffix)
                            try:
                                os.replace(tmp, target)
                            except BaseException:
                                target.unlink(missing_ok=True)
                                raise
                        else:
                            # Exclusive creation preserves the established non-journal policy.
                            with tmp.open('rb') as src, target.open('xb') as dst:
                                try:
                                    shutil.copyfileobj(src, dst)
                                    dst.flush()
                                except BaseException:
                                    dst.close()
                                    target.unlink(missing_ok=True)
                                    raise
                        output_path = target
                        written += 1
                        saved += before - after
                        pct = 100 * (before - after) / before if before else 0.0
                        msg = f'−{pct:.1f}%'
                        log_callback(
                            f'  ✅ {target.name}: {before:,} → {after:,} байт '
                            f'(−{pct:.1f}%)'
                        )
        except Exception as exc:
            failed += 1
            status_ok = False
            msg = f'ошибка: {exc}'
            log_callback(f'  ❌ Ошибка: {exc}')
        if result_callback is not None:
            result_callback(i - 1, dict(
                status=("Готово" if output_path else "Пропущено") if status_ok else "Ошибка",
                message=msg, output_path=output_path, elapsed=time.monotonic() - task_started))
        if progress_callback is not None:
            progress_callback(i, total, status_ok, source.name, msg, False)
    log_callback(
        f'PDF: {total} | Сжато: {written} | Пропущено: {skipped} | '
        f'Ошибок: {failed} | Экономия в копиях: {saved:,} байт | '
        f'{time.monotonic() - started:.1f} с'
    )
    return int(bool(failed))


# ============================================================
# ПАКЕТНЫЙ ИСПОЛНИТЕЛЬ (CLI + GUI)
# ============================================================
def run_batch_tasks(tasks, dpi=200, quality=75, grayscale=False,
                    ocr_engine='tesseract', clean_regex=True,
                    use_cache=True, no_preprocess=False, rules=None,
                    ocr_lang=OCR_LANG_DEFAULT, smart_ocr=False,
                    learn_mode=False, preprocess_tesseract=False,
                    auto_source=False, threads=4, source_file=None,
                    log_callback=print, progress_callback=None,
                    cancel_event=None, report_path=None, journal_path=None,
                    resume=False):
    """Run a batch; optional .cujob journal can resume with source/output hashes.

    Journal write failure is fatal, never silently reported as durable success.
    Resume uses saved conversion settings, not a mixture of old and new flags.
    """
    params = dict(dpi=dpi, quality=quality, grayscale=grayscale,
                  ocr_engine=ocr_engine, clean_regex=clean_regex,
                  use_cache=use_cache, no_preprocess=no_preprocess, rules=rules,
                  ocr_lang=ocr_lang, smart_ocr=smart_ocr, learn_mode=learn_mode,
                  preprocess_tesseract=preprocess_tesseract, auto_source=auto_source,
                  threads=threads, source_file=str(Path(source_file).resolve()) if source_file else None)
    common = dict(log_callback=log_callback, progress_callback=progress_callback,
                  cancel_event=cancel_event, report_path=report_path)
    if journal_path is None:
        if resume:
            raise ValueError("Для продолжения нужен путь журнала")
        return _run_batch_tasks(tasks, **params, **common)
    if learn_mode:
        raise ValueError("Интерактивное обучение нельзя совмещать с журналом задания")
    from batch_journal import BatchJournal
    if report_path and Path(report_path).resolve() in (
            Path(journal_path).resolve(), Path(str(Path(journal_path).resolve()) + ".lock")):
        raise ValueError("CSV-отчёт не должен заменять журнал задания")
    with BatchJournal(journal_path) as journal:
        if resume:
            data = journal.load(VERSION)
            if set(data["params"]) != set(params) or data["params"].get("learn_mode"):
                raise ValueError("Некорректные параметры задания")
            params = data["params"]
            tasks = [(t[0], t[1], Path(t[2]), t[3], t[4])
                     for t in (item["task"] for item in data["items"])]
        else:
            tasks = list(tasks)
            journal.create(tasks, params, VERSION)
        reused = [i for i in range(len(tasks)) if journal.reusable(i)] if resume else []
        reused_set = set(reused)
        pending = [i for i in range(len(tasks)) if i not in reused_set]
        saved_records = [dict(journal.data["items"][i]["result"],
                              status="Пропущено (из журнала)" if journal.data["items"][i]["state"] == "no_output" else "Из журнала")
                         for i in reused]
        _validate_report_destination(report_path, tasks, saved_records)
        for n, i in enumerate(reused, 1):
            log_callback(f"⏩ [ЖУРНАЛ] {tasks[i][2]}")
            if progress_callback:
                progress_callback(n, len(tasks), True, tasks[i][2].name, "из журнала", True)
        def record(index, result, ok):
            journal.record(pending[index], result, ok)
        if progress_callback:
            common["progress_callback"] = lambda done, total, *rest: progress_callback(
                len(reused) + done, len(tasks), *rest)
        stats = _run_batch_tasks([tasks[i] for i in pending], **params, **common,
                                 record_callback=record)
        journal.finish()
        stats["total"] += len(reused)
        stats["success"] += len(reused)
        stats["cache_hits"] += len(reused)
        stats["records"] = saved_records + stats["records"]
        stats["journal_reused"] = len(reused)
        if report_path:
            _validate_report_destination(report_path, tasks, stats["records"])
            _rtp.write_csv_report(report_path, stats["records"])
        return stats


def _validate_report_destination(report_path, tasks, records=()):
    if not report_path:
        return
    destination = Path(report_path).resolve()
    protected = {Path(task[2]).resolve() for task in tasks}
    for task in tasks:
        if task[0] == 'pdf_merge':
            protected.update(Path(path).resolve() for path in task[1]['inputs'])
    protected.update(Path(record["output_path"]).resolve() for record in records
                     if record.get("output_path"))
    for record in records:
        for key in ('input_paths', 'output_paths'):
            protected.update(Path(path).resolve() for path in (record.get(key) or []))
    if destination in protected:
        raise ValueError("CSV-отчёт не должен заменять исходник или результат")


def _run_batch_tasks(tasks, dpi=200, quality=75, grayscale=False,
                    ocr_engine='tesseract', clean_regex=True,
                    use_cache=True, no_preprocess=False, rules=None,
                    ocr_lang=OCR_LANG_DEFAULT, smart_ocr=False,
                    learn_mode=False, preprocess_tesseract=False,
                    auto_source=False, threads=4, source_file=None,
                    log_callback=print, progress_callback=None,
                    cancel_event=None, report_path=None, record_callback=None):
    """Выполняет список задач и возвращает словарь со статистикой."""
    _rtp.require_valid()
    _validate_report_destination(report_path, tasks)
    started = time.monotonic()
    if tasks:
        is_low, free_b = _rtp.check_low_disk(Path(tasks[0][2]).parent)
        if is_low and free_b >= 0:
            log_callback(
                f"⚠️  Мало свободного места на диске: {free_b / (1024 * 1024):.0f} МБ"
            )
    cache_conn = None
    if use_cache:
        try:
            cache_conn = init_cache_db()
            log_callback(f"💾 Кэш: {_resolve_db_path(CACHE_DB_NAME)}")
        except Exception as e:
            log_callback(f"⚠️  Кэш недоступен: {e}")
            use_cache = False
    else:
        log_callback("💾 Кэш отключён")

    corrections_conn = None
    needs_corrections = any(t[0] in ('pdf_md', 'file_md') for t in tasks)
    if needs_corrections:
        try:
            corrections_conn = init_corrections_db()
            cnt = len(load_corrections(conn=corrections_conn))
            if cnt or learn_mode or auto_source or source_file:
                log_callback(
                    f"📚 База исправлений: {_resolve_db_path(CORRECTIONS_DB_NAME)} "
                    f"({cnt} записей)"
                )
        except Exception as e:
            log_callback(f"⚠️  База исправлений недоступна: {e}")

    effective_threads = max(1, int(threads))
    if learn_mode and len(tasks) > 1:
        effective_threads = 1
        log_callback("ℹ️  Режим обучения: потоки=1 (последовательно)")

    log_callback(
        f"\n🔄 Обработка {len(tasks)} документов "
        f"(потоков: {effective_threads})...\n"
    )
    success_count = 0
    cache_hits = 0
    cancelled = False
    records = []
    details = [{} for _ in tasks]

    try:
        with ThreadPoolExecutor(max_workers=effective_threads) as executor:
            futures = {
                executor.submit(
                    process_single_task,
                    task, dpi, quality, grayscale, ocr_engine, clean_regex,
                    cache_conn, use_cache, no_preprocess, rules,
                    ocr_lang, smart_ocr, corrections_conn, learn_mode,
                    preprocess_tesseract, auto_source, log_callback,
                    source_file, cancel_event,
                    result_callback=details[task_index].update,
                ): (task_index, task, time.monotonic())
                for task_index, task in enumerate(tasks)
            }
            for idx, future in enumerate(as_completed(futures), 1):
                task_index, task, t_sub = futures[future]
                _, _, f, _, _ = task
                try:
                    ok, _, fname, message = future.result()
                except Exception as e:
                    ok, fname, message = False, f.name, f"исключение: {e}"
                from_cache = ok and message == "из кэша"
                if message == "отменено":
                    cancelled = True
                status = "✅" if ok else ("⏹️" if message == "отменено" else "❌")
                log_callback(f"[{idx}/{len(tasks)}] {status} {fname} — {message}")
                in_bytes = 0
                try:
                    in_bytes = Path(f).stat().st_size
                except OSError:
                    pass
                records.append({
                    "file": str(Path(f).resolve()),
                    "status": "Из кэша" if from_cache else ("Готово" if ok else ("Отменено" if message == "отменено" else "Ошибка")),
                    "input_bytes": in_bytes,
                    "output_bytes": 0,
                    "elapsed": max(0.0, time.monotonic() - t_sub),
                    "message": message,
                    **details[task_index],
                })
                if ok and details[task_index].get("completion_reason") == "no_savings":
                    records[-1]["status"] = "Пропущено"
                if ok and details[task_index].get("warnings"):
                    records[-1]["status"] = "Готово с предупреждениями"
                    records[-1]["message"] = "; ".join(details[task_index]["warnings"])
                if record_callback is not None:
                    record_callback(task_index, records[-1], ok)
                if ok:
                    success_count += 1
                    if from_cache:
                        cache_hits += 1
                if progress_callback is not None:
                    progress_callback(idx, len(tasks), ok, fname, message, from_cache)
    finally:
        if cache_conn is not None:
            cache_conn.close()
        if corrections_conn is not None:
            corrections_conn.close()

    if report_path:
        _validate_report_destination(report_path, tasks, records)
        try:
            _rtp.write_csv_report(report_path, records)
            log_callback(f"📊 CSV-отчёт сохранён: {report_path}")
        except Exception as exc:
            log_callback(f"⚠️  Не удалось сохранить CSV-отчёт: {exc}")

    elapsed = time.monotonic() - started
    return {
        "total": len(tasks),
        "success": success_count,
        "failed": len(tasks) - success_count,
        "cache_hits": cache_hits,
        "cancelled": cancelled,
        "elapsed": elapsed,
        "records": records,
    }


# ============================================================
# ОСНОВНАЯ ЛОГИКА
# ============================================================
# ============================================================
# ПАКЕТНАЯ ОБРАБОТКА ИЗОБРАЖЕНИЙ (CLI)
# ============================================================
IMAGE_WATERMARK_POSITIONS = ('tl', 'tc', 'tr', 'ml', 'mc', 'mr', 'bl', 'bc', 'br')


def _image_resize_from_args(args):
    """Собирает словарь resize из аргументов CLI (или None, если масштаб не задан)."""
    spec = {}
    if getattr(args, 'image_max_side', None):
        spec['max_side'] = int(args.image_max_side)
    if getattr(args, 'image_percent', None):
        spec['percent'] = int(args.image_percent)
    if getattr(args, 'image_width', None):
        spec['width'] = int(args.image_width)
    if getattr(args, 'image_height', None):
        spec['height'] = int(args.image_height)
    if not spec:
        return None
    spec['no_upscale'] = True
    return spec


def _image_watermark_from_args(args):
    """Собирает словарь watermark из аргументов CLI (или None, если не задан)."""
    text = (getattr(args, 'image_watermark_text', None) or '').strip()
    logo = (getattr(args, 'image_watermark_file', None) or '').strip()
    if not text and not logo:
        return None
    return {
        'text': text or None,
        'image': logo or None,
        'position': (getattr(args, 'image_watermark_position', None) or 'br'),
        'opacity': int(getattr(args, 'image_watermark_opacity', 60)),
        'scale_pct': int(getattr(args, 'image_watermark_scale', 0) or 0),
    }


def _validate_image_cli_args(parser, args):
    """Ранняя проверка параметров изображений до запуска пакета."""
    if getattr(args, 'image_max_side', None) is not None and args.image_max_side < 1:
        raise ValueError("--image-max-side должен быть больше нуля")
    if getattr(args, 'image_percent', None) is not None and not 1 <= args.image_percent <= 100:
        raise ValueError("--image-percent должен быть от 1 до 100")
    if getattr(args, 'image_width', None) is not None and args.image_width < 1:
        raise ValueError("--image-width должен быть больше нуля")
    if getattr(args, 'image_height', None) is not None and args.image_height < 1:
        raise ValueError("--image-height должен быть больше нуля")
    active = [name for name in ('image_max_side', 'image_percent', 'image_width', 'image_height')
              if getattr(args, name, None)]
    if len(active) > 1 and not set(active) <= {'image_width', 'image_height'}:
        raise ValueError("Укажите что-то одно: --image-max-side, --image-percent "
                         "или --image-width/--image-height")
    if getattr(args, 'image_start_number', 1) < 0:
        raise ValueError("--image-start-number не может быть отрицательным")
    if getattr(args, 'image_dpi', None) is not None and not 24 <= args.image_dpi <= 1200:
        raise ValueError("--image-dpi должен быть от 24 до 1200")
    if not 0 <= getattr(args, 'image_watermark_opacity', 60) <= 100:
        raise ValueError("--image-watermark-opacity должен быть от 0 до 100")
    if not 0 <= getattr(args, 'image_watermark_scale', 0) <= 100:
        raise ValueError("--image-watermark-scale должен быть от 0 до 100")
    wm_file = (getattr(args, 'image_watermark_file', None) or '').strip()
    if wm_file and not Path(wm_file).is_file():
        raise ValueError(f"--image-watermark-file не найден: {wm_file}")
    template = getattr(args, 'image_name_template', None)
    if template is not None and not template.strip():
        raise ValueError("--image-name-template не может быть пустым")


def _common_root_for_tree(images, raw_paths):
    """Общая корневая папка для --keep-tree: общий предок входных папок или файлов."""
    roots = []
    for raw in raw_paths:
        rp = Path(raw)
        if rp.is_dir():
            roots.append(rp.resolve())
    if not roots:
        parents = []
        for source in images:
            try:
                parents.append(source.resolve().parent)
            except OSError:
                parents.append(source.parent)
        if not parents:
            return None
        try:
            common = os.path.commonpath([str(p) for p in parents])
            return Path(common)
        except ValueError:
            return None
    if len(roots) == 1:
        return roots[0]
    try:
        common = os.path.commonpath([str(r) for r in roots])
        return Path(common)
    except ValueError:
        return None


def _image_output_dir(source, output_root, root_for_tree, keep_tree):
    """Папка результата для одного изображения с учётом -o и --keep-tree."""
    if not output_root:
        return None
    out_root = Path(output_root)
    if not keep_tree or root_for_tree is None:
        return out_root
    try:
        rel_parent = source.resolve().parent.relative_to(root_for_tree)
    except (ValueError, OSError):
        return out_root
    return out_root / rel_parent if str(rel_parent) not in ('', '.') else out_root


def run_image_cli_batch(images, args, raw_paths):
    """Обрабатывает изображения из CLI: потоки, отчёт, шаблон имени, водяной знак."""
    image_mode = 'compress' if args.mode == 'image-compress' else 'convert'
    resize_spec = _image_resize_from_args(args)
    watermark_spec = _image_watermark_from_args(args)
    name_template = args.image_name_template
    if name_template is not None:
        name_template = name_template.strip()
    root_for_tree = None
    if args.keep_tree and args.output:
        root_for_tree = _common_root_for_tree(images, raw_paths)
    out_dirs = [
        _image_output_dir(source, args.output, root_for_tree, args.keep_tree)
        for source in images
    ]
    order_by_path = sorted(range(len(images)), key=lambda idx: str(images[idx]).lower())
    sequence_of = {idx: pos for pos, idx in enumerate(order_by_path)}

    if getattr(args, 'journal', None):
        from image_job import make_spec
        tasks = [('image', make_spec(mode=image_mode, output_format=args.image_format,
                  quality=args.image_quality, output_dir=out_dirs[index], resize=resize_spec,
                  watermark=watermark_spec, name_template=name_template,
                  start_number=args.image_start_number, sequence_index=sequence_of[index],
                  dpi=args.image_dpi), source, 0., 0.) for index, source in enumerate(images)]
        stats = run_batch_tasks(tasks, journal_path=args.journal, use_cache=False,
                                report_path=args.report, threads=args.threads)
        return 1 if stats['failed'] else 0

    def _process_one(task_idx):
        source = images[task_idx]
        started = time.monotonic()
        record = {
            "file": str(source),
            "status": "Готово",
            "input_bytes": source.stat().st_size if source.exists() else 0,
            "output_bytes": 0,
            "elapsed": 0.0,
            "message": "",
        }
        try:
            result = process_image(
                source,
                mode=image_mode,
                output_format=args.image_format,
                quality=args.image_quality,
                output_dir=out_dirs[task_idx],
                resize=resize_spec,
                watermark=watermark_spec,
                name_template=name_template,
                start_number=args.image_start_number,
                sequence_index=sequence_of[task_idx],
                dpi=args.image_dpi,
            )
            if result['output_path'] is None:
                record["output_bytes"] = record["input_bytes"]
                record["message"] = "экономии нет, копия не создана"
                line = f"ℹ️  {source.name}: экономии нет, копия не создана."
                saved = 0
            else:
                record["output_bytes"] = result['output_bytes']
                record["message"] = result['output_path'].name
                saved = result['saved_bytes']
                size_note = (
                    f"экономия {_rtp.format_compact_size(result['saved_bytes'])}"
                    if image_mode == 'compress'
                    else f"исходный размер {_rtp.format_compact_size(result['input_bytes'])}"
                )
                line = (f"✅ {source.name} → {result['output_path'].name} "
                        f"({_rtp.format_compact_size(result['output_bytes'])}; {size_note})")
            record["elapsed"] = time.monotonic() - started
            return task_idx, True, saved, record, line
        except Exception as exc:
            record["status"] = "Ошибка"
            record["message"] = str(exc)
            record["elapsed"] = time.monotonic() - started
            return task_idx, False, 0, record, f"❌ {source.name}: {exc}"

    workers = max(1, min(int(args.threads), len(images)))
    if workers > 1 and len(images) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(_process_one, range(len(images))))
    else:
        outcomes = [_process_one(i) for i in range(len(images))]
    outcomes.sort(key=lambda item: item[0])

    failed = 0
    saved_total = 0
    records = []
    for _idx, ok, saved, record, line in outcomes:
        saved_total += saved
        records.append(record)
        print(line)
        if not ok:
            failed += 1
    if args.report:
        _rtp.write_csv_report(args.report, records)
    if image_mode == 'compress':
        print(f"Экономия суммарно: {_rtp.format_compact_size(saved_total)}")
    return 1 if failed else 0


def main(argv=None):
    if not _rtp.ensure_verified():
        print(
            "Ошибка целостности сборки (код E-SIG). "
            "Метаданные разработчика повреждены или изменены. Работа программы остановлена.",
            file=sys.stderr,
        )
        return _rtp.INTEGRITY_EXIT_CODE

    parser = argparse.ArgumentParser(
        description=(
            f"Единый конвертер документов (v{VERSION}) — "
            f"{_rtp.owner_name()} ({_rtp.site_url()}, {_rtp.release_year()})"
        )
    )
    parser.add_argument('--version', action='store_true',
                        help='Показать версию и выйти')
    parser.add_argument('--check', action='store_true',
                        help='Проверить зависимости и OCR-окружение и выйти')
    parser.add_argument('--gui', action='store_true',
                        help='Открыть графический интерфейс (tkinter)')
    parser.add_argument('--journal', help='Сохранить задание общего исполнителя в новый файл .cujob')
    parser.add_argument('--resume-job', help='Продолжить .cujob с сохранёнными параметрами')
    parser.add_argument('--filelist',
                        help='Текстовый файл со списком путей (по одному на строку)')
    parser.add_argument('files', nargs='*',
                        help='Файлы и/или папки для обработки')
    parser.add_argument('--mode',
                        choices=['word', 'pdf', 'md', 'compress', 'merge', 'split', 'pdfdocx', 'pdfxlsx', 'image-compress', 'image-convert'],
                        default=None,
                        help='word | pdf | md | compress | merge | split | pdfdocx | pdfxlsx | image-compress | image-convert')
    parser.add_argument('--image-format', choices=['jpeg', 'png'], default='jpeg',
                        help='Выходной формат для image-convert')
    parser.add_argument('--image-quality', type=int, default=85,
                        help='Качество JPEG для режима изображений (1–100, по умолчанию 85)')
    parser.add_argument('--image-max-side', type=int, default=None,
                        help='Уменьшить изображение до указанной длинной стороны (в пикселях)')
    parser.add_argument('--image-percent', type=int, default=None,
                        help='Масштабировать изображение в процентах (1–100)')
    parser.add_argument('--image-width', type=int, default=None,
                        help='Ширина результата в пикселях (пропорции сохраняются)')
    parser.add_argument('--image-height', type=int, default=None,
                        help='Высота результата в пикселях (пропорции сохраняются)')
    parser.add_argument('--image-no-upscale', action='store_true',
                        help='Не увеличивать маленькие изображения (действует по умолчанию)')
    parser.add_argument('--image-name-template', type=str, default=None,
                        help='Шаблон имени результата: * — имя, $P — папка, '
                             '$Y $M $D $H $N $S — дата/время, # — номер. '
                             'В PowerShell заключайте шаблон в одинарные кавычки')
    parser.add_argument('--image-start-number', type=int, default=1,
                        help='Начальный номер для токена # в шаблоне имени (по умолчанию 1)')
    parser.add_argument('--image-dpi', type=int, default=None,
                        help='DPI результата для JPEG/PNG (24–1200)')
    parser.add_argument('--image-watermark-text', type=str, default=None,
                        help='Текст водяного знака для изображений')
    parser.add_argument('--image-watermark-file', type=str, default=None,
                        help='PNG-файл водяного знака для изображений')
    parser.add_argument('--image-watermark-position',
                        choices=['tl', 'tc', 'tr', 'ml', 'mc', 'mr', 'bl', 'bc', 'br'],
                        default='br',
                        help='Позиция водяного знака (по умолчанию br — правый нижний угол)')
    parser.add_argument('--image-watermark-opacity', type=int, default=60,
                        help='Прозрачность водяного знака 0–100%% (по умолчанию 60)')
    parser.add_argument('--image-watermark-scale', type=int, default=0,
                        help='Размер водяного знака в %% от меньшей стороны (0 — авто)')
    parser.add_argument('--word-mode',
                        choices=['normal', 'scan', 'safe-flatten',
                                 'safe-asis', 'safe-transparent'],
                        default=None)
    parser.add_argument('--preset', choices=sorted(SCAN_PRESETS.keys()),
                        default=None,
                        help='Готовый пресет качества скана (economy|standard|high|color|ocr)')
    parser.add_argument('--rules',
                        help='Правила групп, напр.: "even:rot=1;odd:rot=-1,art=0.2"')
    parser.add_argument('--dpi', type=int, default=None)
    parser.add_argument('--quality', type=int, default=None)
    parser.add_argument('--grayscale', action='store_true')
    parser.add_argument('--pages', type=str, default=None,
                        help='Диапазон страниц для split/pdf, напр. "1-5,8,12-"')
    parser.add_argument('--split-every', type=int, default=1,
                        help='Число страниц на один файл в режиме split (по умолч.: 1)')
    parser.add_argument('--merge-name', type=str, default='PDF_объединённый',
                        help='Имя объединённого PDF в режиме merge')
    parser.add_argument('--stamp', type=str, default=None,
                        help='Офисный штамп ("КОПИЯ ВЕРНА" или "/ЧЕРНОВИК" по диагонали)')
    parser.add_argument('-o', '--output', type=str, default=None,
                        help='Папка сохранения для merge/split и режимов изображений')
    parser.add_argument('--keep-tree', action='store_true',
                        help='Сохранять структуру подпапок при -o (режимы изображений)')
    parser.add_argument('--report', type=str, default=None,
                        help='Сохранить Excel CSV-отчёт (UTF-8 BOM, разделитель ";")')
    parser.add_argument('--estimate', action='store_true',
                        help='Рассчитать прогноз итогового размера без конвертации и выйти')
    parser.add_argument('--install-sendto', action='store_true',
                        help='Добавить ярлык в меню Windows «Отправить» (SendTo) и выйти')
    parser.add_argument('--remove-sendto', action='store_true',
                        help='Удалить ярлык из меню Windows «Отправить» (SendTo) и выйти')
    parser.add_argument('--force-ocr', action='store_true',
                        help='Принудительный OCR всех страниц PDF в режиме md')
    parser.add_argument('--ocr-lang', default=OCR_LANG_DEFAULT)
    parser.add_argument('--ocr-engine',
                        choices=['tesseract', 'easyocr', 'rapidocr'],
                        default='tesseract')
    parser.add_argument('--no-preprocess', action='store_true')
    parser.add_argument('--preprocess-tesseract', action='store_true',
                        help='Включить препроцессинг и для Tesseract '
                             '(по умолчанию отключён)')
    parser.add_argument('--clean-md', action='store_true')
    parser.add_argument('--no-clean-md', action='store_true')
    parser.add_argument('--auto', action='store_true',
                        help='Неинтерактивный режим без запросов ввода')
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--no-cache', action='store_true')
    parser.add_argument('--clear-cache', action='store_true')
    parser.add_argument('--smart-ocr', action='store_true')
    parser.add_argument('--no-smart-ocr', action='store_true')
    parser.add_argument('--learn', action='store_true',
                        help='Интерактивное обучение после OCR')
    parser.add_argument('--no-learn', action='store_true')
    parser.add_argument('--source-file', type=str, default=None,
                        help='Путь к исходнику (.docx/.doc/.rtf) для '
                             'автообучения')
    parser.add_argument('--auto-source', action='store_true',
                        help='Автопоиск исходников рядом с PDF')
    parser.add_argument('--no-auto-source', action='store_true')
    parser.add_argument('--show-corrections', action='store_true')
    parser.add_argument('--clear-corrections', action='store_true')
    parser.add_argument('--export-corrections', type=str, default=None)
    args = parser.parse_args(argv)
    if args.resume_job:
        supplied = sys.argv[1:] if argv is None else argv
        if any(a.startswith('-') and a.split('=', 1)[0] not in
               ('--resume-job', '--report', '--auto') for a in supplied):
            parser.error("--resume-job использует сохранённые параметры; допустимы только --report и --auto")
        if args.journal or args.files or args.filelist or args.mode:
            parser.error("--resume-job используется без входов, --mode и --journal")
        try:
            stats = run_batch_tasks([], journal_path=args.resume_job, resume=True,
                                    report_path=args.report)
            return 0 if stats['failed'] == 0 and not stats['cancelled'] else 1
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"❌ Продолжение задания: {exc}", file=sys.stderr)
            return 1
    if args.journal and (args.mode not in ('word', 'pdf', 'md', 'pdfdocx', 'pdfxlsx', 'compress', 'image-compress', 'image-convert', 'split', 'merge') or args.learn or args.stamp):
        parser.error("--journal поддерживает --mode word/pdf/md/pdfdocx/pdfxlsx/compress/image-compress/image-convert/split/merge без --learn и --stamp")


    if args.preset:
        pr = SCAN_PRESETS[args.preset]
        if args.dpi is None:
            args.dpi = pr["dpi"]
        if args.quality is None:
            args.quality = pr["quality"]
        if pr["grayscale"] and not args.grayscale:
            args.grayscale = True

    if args.version:
        print(
            f"Converter Unified {VERSION} (Python {sys.version.split()[0]}) — "
            f"{_rtp.owner_name()} ({_rtp.site_url()}, {_rtp.release_year()})"
        )
        return 0

    if args.check:
        ok = print_environment_report()
        return 0 if ok else 1

    if getattr(args, 'install_sendto', False) or getattr(args, 'remove_sendto', False):
        from converter_gui import _manage_sendto_shortcut, _sendto_shortcut_path
        rem = bool(getattr(args, 'remove_sendto', False))
        ok, msg = _manage_sendto_shortcut(remove=rem)
        link = _sendto_shortcut_path()
        if ok:
            tag = "SENDTO_REMOVED" if rem else "SENDTO_INSTALLED"
            print(f"{tag} {link or ''}".strip())
            return 0
        print(f"SENDTO_ERROR {msg}", file=sys.stderr)
        return 1

    if args.gui:
        from converter_gui import launch_gui
        return launch_gui(initial_paths=args.files)

    if args.estimate:
        est_paths = []
        if args.filelist:
            for line in read_filelist(args.filelist):
                line = line.strip().strip('"').strip("'")
                if line:
                    est_paths.append(line)
        est_paths.extend(args.files)
        est_items = []
        if est_paths:
            sr = scan_paths(est_paths, compress=(args.mode in ('compress', 'merge', 'split')))
            for cat, plist in sr.items():
                for fp in plist:
                    try:
                        sz = fp.stat().st_size
                    except OSError:
                        sz = 0
                    est_items.append({"path": fp, "category": cat, "size": sz})
        est_mode = args.mode or "word"
        est_wm = args.word_mode or "scan"
        est_dpi = args.dpi if args.dpi is not None else (150 if est_mode == "pdf" else 200)
        est_q = args.quality if args.quality is not None else (55 if est_mode == "pdf" else 75)
        est_inten = SCAN_PRESETS[args.preset]["intensity"] if args.preset else 0.25
        est_gray = True if est_mode == "pdf" else bool(args.grayscale)
        est = _rtp.estimate_batch_size(
            est_items, mode=est_mode, word_mode=est_wm,
            dpi=est_dpi, quality=est_q, intensity=est_inten,
            grayscale=est_gray, stamp_text=args.stamp,
            page_range=args.pages, split_every=args.split_every,
            engine="python",
            image_format=args.image_format,
            image_quality=args.image_quality,
            image_resize=_image_resize_from_args(args),
        )
        print(
            f"ESTIMATE expected_bytes={est['expected_bytes']} "
            f"min_bytes={est['min_bytes']} max_bytes={est['max_bytes']} "
            f"pages={est['pages']} files={est['files']} "
            f"exact={1 if est['exact_pages'] else 0} | "
            f"{est['headline']} ({est['detail']})"
        )
        return 0

    if args.threads < 1:
        parser.error("--threads должен быть больше нуля")
    if not 1 <= args.image_quality <= 100:
        parser.error("--image-quality должен быть от 1 до 100")
    try:
        _validate_image_cli_args(parser, args)
    except ValueError as _img_err:
        parser.error(str(_img_err))

    if args.clear_cache:
        print(f"✅ Кэш очищен: {CACHE_DB_NAME}"
              if clear_cache() else f"⚠️  Не удалось удалить {CACHE_DB_NAME}")
        return 0

    if args.show_corrections:
        list_corrections(log_callback=print)
        return 0

    if args.clear_corrections:
        clear_corrections(log_callback=print)
        return 0

    if args.export_corrections:
        try:
            corrections = load_corrections()
            lines = ["# error_text\tcorrect_text\tengine\tfrequency"]
            for err, corr, eng, freq in corrections:
                lines.append(f"{err}\t{corr}\t{eng or ''}\t{freq}")
            atomic_write_text(args.export_corrections, "\n".join(lines) + "\n")
            print(f"✅ Экспортировано {len(corrections)} записей")
            return 0
        except Exception as e:
            print(f"❌ Ошибка: {e}")
            return 1

    print("\n" + "=" * 60)
    print(f"🖨️  КОНВЕРТЕР ДОКУМЕНТОВ  (v{VERSION})")
    print(f"    {_rtp.format_credit_line()}")
    print("=" * 60)

    paths = []
    if args.filelist:
        for line in read_filelist(args.filelist):
            line = line.strip().strip('"').strip("'")
            if line:
                paths.append(line)
    for arg in args.files:
        paths.append(arg)

    if not paths and args.auto:
        parser.error("Укажите файл или папку для --auto")
    if not paths:
        folder_input = input("\n📂 Введите путь (Enter — текущая папка): ").strip()
        folder_input = folder_input.strip('"').strip("'")
        paths = [folder_input if folder_input else "."]

    scan_result = scan_paths(paths, compress=(args.mode in ('compress', 'merge', 'split')))
    if args.mode in ('image-compress', 'image-convert'):
        images = scan_result['image']
        if not images:
            print("❌ JPEG/PNG-файлы не найдены.")
            return 1
        try:
            return run_image_cli_batch(images, args, paths)
        except (ValueError, OSError) as exc:
            print(f"❌ Задание изображений: {exc}")
            return 1

    if args.mode in ('pdfdocx', 'pdfxlsx'):
        pdfs = scan_result['pdf']
        if not pdfs:
            print("❌ PDF-файлы не найдены.")
            return 1
        if args.journal:
            if args.output:
                parser.error("PDF → Office с журналом сохраняется рядом с исходниками; не указывайте --output")
            stats = run_batch_tasks(
                [("pdf_xlsx" if args.mode == 'pdfxlsx' else "pdf_docx", None, source, 0., 0.) for source in pdfs],
                journal_path=args.journal, ocr_lang=args.ocr_lang, use_cache=False,
                report_path=args.report)
            return 1 if stats["failed"] else 0
        failed = 0
        for source in pdfs:
            try:
                output = pdf_to_office(source, excel=args.mode == 'pdfxlsx', output_dir=args.output, ocr_lang=args.ocr_lang)
                print(f"✅ {source.name} → {output}")
            except Exception as exc:
                failed += 1
                print(f"❌ {source.name}: {exc}")
        return 1 if failed else 0

    if args.mode == 'compress':
        if args.journal:
            if args.output:
                parser.error("Сжатие с журналом сохраняется рядом с исходниками; не указывайте --output")
            if not scan_result['pdf']:
                print("Нет PDF для сжатия.")
                return 1
            stats = run_batch_tasks([('pdf_compress', None, source, 0., 0.) for source in scan_result['pdf']],
                                    journal_path=args.journal, use_cache=False, report_path=args.report)
            return 1 if stats['failed'] else 0
        try:
            return compress_batch(scan_result['pdf'])
        except RuntimeError as exc:
            print(f"❌ {exc}")
            return 1

    if args.mode == 'merge':
        pdfs = scan_result['pdf']
        if not pdfs:
            print("❌ PDF-файлы для объединения не найдены.")
            return 1
        out_dir = Path(args.output) if args.output else pdfs[0].parent
        stem = Path(args.merge_name or "PDF_объединённый").stem
        out_pdf = out_dir / f"{stem}.pdf"
        if args.journal:
            from pdf_job import validate_merge_spec
            spec = validate_merge_spec({'inputs': [str(source.resolve()) for source in pdfs],
                                        'output_path': str(out_pdf.resolve())})
            stats = run_batch_tasks([('pdf_merge', spec, pdfs[0], 0., 0.)],
                journal_path=args.journal, use_cache=False, report_path=args.report)
            return 1 if stats['failed'] else 0
        t0 = time.monotonic()
        try:
            res_path, pages_n = merge_pdfs_lossless(pdfs, out_pdf, log_callback=print)
            print(f"\n✅ Объединено {len(pdfs)} PDF → {res_path.name} ({pages_n} стр.)")
            if args.report:
                _rtp.write_csv_report(args.report, [{
                    "file": f"({len(pdfs)} файлов)",
                    "status": "Готово",
                    "input_bytes": sum(p.stat().st_size for p in pdfs),
                    "output_bytes": res_path.stat().st_size,
                    "elapsed": time.monotonic() - t0,
                    "message": f"{res_path} ({pages_n} стр.)",
                }])
            return 0
        except Exception as exc:
            print(f"❌ Ошибка объединения PDF: {exc}")
            return 1

    if args.mode == 'split':
        pdfs = scan_result['pdf']
        if not pdfs:
            print("❌ PDF-файлы для разделения не найдены.")
            return 1
        if args.journal:
            from pdf_job import validate_split_spec
            tasks = [('pdf_split', validate_split_spec({
                'output_dir': str((Path(args.output) / f'{source.stem}_части').resolve()) if args.output else None,
                'split_every': args.split_every, 'page_range': args.pages}), source, 0., 0.) for source in pdfs]
            stats = run_batch_tasks(tasks, journal_path=args.journal, use_cache=False, report_path=args.report)
            return 1 if stats['failed'] else 0
        split_records = []
        failed_n = 0
        for p in pdfs:
            t0 = time.monotonic()
            out_dir = (Path(args.output) / f"{p.stem}_части") if args.output else None
            try:
                parts = split_pdf_lossless(
                    p, output_dir=out_dir, split_every=args.split_every,
                    page_range=args.pages, log_callback=print,
                )
                split_records.append({
                    "file": str(p),
                    "status": "Готово",
                    "input_bytes": p.stat().st_size,
                    "output_bytes": sum(pt.stat().st_size for pt in parts),
                    "elapsed": time.monotonic() - t0,
                    "message": f"{len(parts)} частей",
                })
            except Exception as exc:
                failed_n += 1
                print(f"  ❌ {p.name}: {exc}")
                split_records.append({
                    "file": str(p),
                    "status": "Ошибка",
                    "input_bytes": p.stat().st_size if p.exists() else 0,
                    "output_bytes": 0,
                    "elapsed": time.monotonic() - t0,
                    "message": str(exc),
                })
        if args.report:
            _rtp.write_csv_report(args.report, split_records)
        return 1 if failed_n else 0

    total_files = sum(len(scan_result[k]) for k in scan_result)
    if total_files == 0:
        print("\n❌ Нет поддерживаемых файлов.")
        if not args.auto:
            input("\nEnter для выхода...")
        return 1

    print_scan_report(scan_result)

    word_files = scan_result['word'] + (scan_result['excel'] if args.mode == 'word' else [])
    pdf_files = scan_result['pdf']
    other_md_files = (scan_result['html'] + scan_result['text'] +
                      scan_result['data'] + scan_result['epub'])

    do_word_pdf = False
    word_mode = args.word_mode
    do_pdf_scan = False
    do_pdf_compress = False
    do_md = False
    pdf_md_ocr = args.force_ocr

    if args.mode == 'word':
        if not word_files:
            print("\n❌ Word/Excel не найдено.")
            if not args.auto:
                input("\nEnter...")
            return 1
        do_word_pdf = True
    elif args.mode == 'pdf':
        if not pdf_files:
            print("\n❌ PDF не найдено.")
            if not args.auto:
                input("\nEnter...")
            return 1
        do_pdf_scan = True
    elif args.mode == 'md':
        if not (word_files + pdf_files + other_md_files):
            print("\n❌ Нет конвертируемых файлов.")
            if not args.auto:
                input("\nEnter...")
            return 1
        do_md = True
    else:
        if args.auto:
            if word_files:
                do_word_pdf = True
                word_mode = word_mode or 'scan'
            if pdf_files:
                do_pdf_scan = True
            if other_md_files:
                do_md = True
        else:
            options = []
            if word_files:
                options.append(('word',
                                f"Word/RTF → PDF ({len(word_files)} файлов)"))
            if pdf_files:
                options.append(('pdf',
                                f"PDF ({len(pdf_files)} файлов: скан / сжатие / MD)"))
            all_md_count = len(word_files) + len(pdf_files) + len(other_md_files)
            if all_md_count > 0:
                options.append(('md',
                                f"Конвертировать в Markdown ({all_md_count} файлов)"))
            if not options:
                print("   (нет действий)")
                input("\nEnter...")
                return 1
            print("\n📌 Что вы хотите сделать?")
            for i, (_, desc) in enumerate(options, 1):
                print(f"   {i} - {desc}")
            if len(options) == 1:
                chosen = options[0][0]
                print(f"   → {chosen}")
            else:
                valid = set(str(i) for i in range(1, len(options) + 1))
                choice = ask_choice(
                    f"   Ваш выбор (1-{len(options)}, Enter=1): ",
                    valid, '1')
                chosen = options[int(choice) - 1][0]
            if chosen == 'word':
                do_word_pdf = True
            elif chosen == 'pdf':
                pdf_action = choose_pdf_action_interactive(len(pdf_files))
                if pdf_action == 'scan':
                    do_pdf_scan = True
                elif pdf_action == 'compress':
                    do_pdf_compress = True
                elif pdf_action == 'md':
                    do_md = True
                    pdf_md_ocr = False
                elif pdf_action == 'md_ocr':
                    do_md = True
                    pdf_md_ocr = True
            elif chosen == 'md':
                do_md = True

    if do_pdf_compress:
        selected = ask_file_selection(pdf_files, "Сжатие PDF")
        if not selected:
            print("\n⚠️  Нет задач.")
            input("\nEnter...")
            return 0
        rc = compress_batch(selected)
        input("\nНажмите Enter для выхода...")
        return rc

    word_pdf_selected = []
    pdf_scan_selected = []
    md_selected = []

    if do_word_pdf:
        word_pdf_selected = (list(word_files) if args.auto
                             else ask_file_selection(word_files, "Word/RTF → PDF"))
    if do_pdf_scan:
        pdf_scan_selected = (list(pdf_files) if args.auto
                             else ask_file_selection(pdf_files, "PDF → PDF"))
    if do_md:
        if args.auto:
            md_selected = word_files + pdf_files + other_md_files
        else:
            all_md_list = pdf_files + word_files + other_md_files
            if all_md_list:
                md_selected = ask_file_selection(all_md_list, "Markdown")

    if do_word_pdf and word_pdf_selected and word_mode is None:
        word_mode = 'scan' if args.auto else choose_word_mode_interactive()

    # Режимная диагностика: проверяем Word COM только для Word → PDF
    if do_word_pdf and word_pdf_selected:
        _, pcom = _ensure_win32com()
        if pcom is None:
            print("\n❌ Для экспорта Word → PDF требуются Windows, pywin32 "
                  "и настольный Microsoft Word.")
            if not args.auto:
                input("\nEnter...")
            return 1

    if do_word_pdf and word_mode == 'safe-flatten':
        default_dpi, default_quality = 200, 75
    elif do_pdf_scan or (do_word_pdf and word_mode == 'scan'):
        default_dpi, default_quality = 100, 50
    else:
        default_dpi, default_quality = 200, 75

    needs_dpi = (do_pdf_scan or
                 (do_word_pdf and word_mode in ('scan', 'safe-flatten')))
    needs_rules = (do_word_pdf and word_mode == 'scan') or do_pdf_scan
    needs_grayscale = do_word_pdf and word_mode == 'safe-flatten'

    dpi = args.dpi if args.dpi is not None else default_dpi
    quality = args.quality if args.quality is not None else default_quality
    quality = max(0, min(100, quality))
    grayscale = args.grayscale
    rotation = 0.0
    default_artifact = 0.0
    rules = parse_rules(args.rules) if args.rules else [('all', 0.0, 0.0)]

    if not args.auto:
        if needs_dpi:
            dpi = (dpi if args.dpi is not None
                   else ask_int(f"DPI (10-1200, Enter={default_dpi}): ",
                                default_dpi, 10, 1200))
            quality = (quality if args.quality is not None
                       else ask_int(f"Качество JPEG (0-100, "
                                    f"Enter={default_quality}): ",
                                    default_quality, 0, 100))
        if needs_rules and not args.rules:
            rotation = ask_float("Угол поворота (Enter=0): ",
                                 0.0, -360.0, 360.0)
            art_input = ask_int("Артефакты 0-100 (Enter=0): ",
                                0, 0, 100)
            default_artifact = art_input / 100.0
            print("\nПравила групп (Enter — единые):")
            rules_str = input("Ваш выбор: ").strip()
            rules = ([('all', rotation, default_artifact)] if not rules_str
                     else parse_rules(rules_str))
        if needs_grayscale and not args.grayscale:
            gc = ask_choice("Цветной или Ч/Б? (1-цв, 2-ч/б, Enter=1): ",
                            {'1', '2'}, '1')
            grayscale = (gc == '2')

    clean_regex = True
    ocr_engine = args.ocr_engine
    smart_ocr = args.smart_ocr
    learn_mode = args.learn
    auto_source = args.auto_source
    if args.no_auto_source:
        auto_source = False

    if do_md:
        if args.no_clean_md:
            clean_regex = False
        elif args.clean_md:
            clean_regex = True
        elif not args.auto:
            clean_regex = choose_md_postprocessing_interactive()

        has_pdf_in_md = any(f.suffix.lower() == '.pdf' for f in md_selected)
        if has_pdf_in_md and not args.auto:
            ocr_engine = choose_ocr_engine_interactive()
            if not args.no_smart_ocr and not args.smart_ocr:
                smart_ocr = ask_smart_ocr_interactive()
            if not args.no_cache:
                if not ask_use_cache_interactive():
                    args.no_cache = True
                    print("   ℹ️  Кэш отключён")
            if not args.no_learn and not args.learn:
                learn_mode = ask_learn_interactive()
            if not args.no_auto_source and not args.auto_source:
                auto_source = ask_source_mode_interactive()

    tasks = []
    global_idx = 0
    if do_word_pdf and word_pdf_selected:
        for f in word_pdf_selected:
            if word_mode == 'scan':
                rot, art = get_params_for_file(
                    f, global_idx, rules, len(word_pdf_selected))
            else:
                rot, art = 0.0, 0.0
            tasks.append(('word_pdf', word_mode, f, rot, art))
            global_idx += 1
    if do_pdf_scan and pdf_scan_selected:
        for f in pdf_scan_selected:
            rot, art = get_params_for_file(
                f, global_idx, rules, len(pdf_scan_selected))
            tasks.append(('pdf_scan', None, f, rot, art))
            global_idx += 1
    if do_md and md_selected:
        for f in md_selected:
            if f.suffix.lower() == '.pdf':
                tasks.append(('pdf_md', pdf_md_ocr, f, 0.0, 0.0))
            else:
                tasks.append(('file_md', False, f, 0.0, 0.0))
            global_idx += 1

    if not tasks:
        print("\n⚠️  Нет задач.")
        if not args.auto:
            input("\nEnter...")
        return 0

    print(f"\n📋 Всего задач: {len(tasks)}")
    if do_md:
        print(f"   Постобработка: {'вкл' if clean_regex else 'выкл'}")
        print(f"   OCR: {resolve_actual_engine(ocr_engine) or ocr_engine}")
        print(f"   Smart OCR: {'вкл' if smart_ocr else 'выкл'}")
        print(f"   Интерактивное обучение: {'вкл' if learn_mode else 'выкл'}")
        print(f"   Автообучение из исходников: {'вкл' if auto_source else 'выкл'}")
        if args.source_file:
            print(f"   Исходник для обучения: {args.source_file}")
        print(f"   Препроцессинг для Tesseract: "
              f"{'вкл' if args.preprocess_tesseract else 'выкл (по умолчанию)'}")
    print(f"   Потоков: {args.threads}")
    print(f"   Кэш: {'выкл' if args.no_cache else 'вкл'}")

    if not args.auto:
        if not ask_yes_no("\n▶️  Начать? (д/н, Enter=д): ", True):
            print("❌ Отменено.")
            return 0

    global _ACTIVE_STAMP_TEXT
    prev_stamp = _ACTIVE_STAMP_TEXT
    _ACTIVE_STAMP_TEXT = args.stamp
    try:
        stats = run_batch_tasks(
            tasks, journal_path=args.journal,
            dpi=dpi,
            quality=quality,
            grayscale=grayscale,
            ocr_engine=ocr_engine,
            clean_regex=clean_regex,
            use_cache=not args.no_cache,
            no_preprocess=args.no_preprocess,
            rules=rules,
            ocr_lang=args.ocr_lang,
            smart_ocr=smart_ocr,
            learn_mode=learn_mode,
            preprocess_tesseract=args.preprocess_tesseract,
            auto_source=auto_source,
            threads=args.threads,
            source_file=args.source_file,
            log_callback=print,
            report_path=args.report,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"❌ Задание: {exc}", file=sys.stderr)
        return 1
    finally:
        _ACTIVE_STAMP_TEXT = prev_stamp

    print(f"\n✅ Готово! Успешно: {stats['success']} из {stats['total']} "
          f"({stats['elapsed']:.1f} с)")
    if stats['cache_hits'] > 0:
        print(f"   ⏩ Из кэша: {stats['cache_hits']}")
    if not args.auto:
        input("\nНажмите Enter для выхода...")
    return 0 if stats['success'] == stats['total'] else 1


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
