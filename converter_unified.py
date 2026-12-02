#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pywin32; sys_platform == 'win32'", "PyMuPDF>=1.24", "Pillow", "numpy",
#   "opencv-python-headless", "python-docx", "markitdown[docx,pdf]", "pytesseract",
# ]
# ///
"""
converter_unified.py  —  v3.4.0

Единый конвертер документов в PDF и Markdown.

Новое в 3.4.0:
  * Автообучение из исходников: если рядом с PDF лежит оригинал
    (.docx/.doc/.rtf) с тем же именем — diff между оригиналом
    и OCR автоматически извлекает все исправления в базу
  * Аргументы --source-file PATH и --auto-source
  * ИСПРАВЛЕНО: препроцессинг для Tesseract отключён по умолчанию
    (Tesseract работает лучше на чистых сканах без обработки)
  * Аргумент --preprocess-tesseract для возврата старого поведения

Новое в 3.3.0:
  * База исправлений OCR (.converter_corrections.db)
  * Интерактивный режим обучения
  * Команды --learn, --show-corrections, --clear-corrections

Новое в 3.2.0:
  * Умный препроцессинг, оценка OCR, автоматический fallback
"""

import builtins
import sys
import io
import warnings

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

import os
import random
import shutil
import time
import argparse
import re
import tempfile
import hashlib
import sqlite3
import threading
import logging
import subprocess
import difflib
import unicodedata
from pathlib import Path
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

# TextIOWrapper is not thread-safe; keep worker and progress lines intact.
_print_lock = threading.Lock()


def print(*values, **kwargs):
    with _print_lock:
        builtins.print(*values, **kwargs)


# sensitive-start
if sys.platform == "win32":
    import win32com.client
    import pythoncom
else:
    pythoncom = None
import pymupdf as fitz
from PIL import Image, ImageFilter, ImageDraw, ImageEnhance, ImageOps
import numpy as np
import cv2
# sensitive-end

# --- Опциональные зависимости ---
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message=".*ffmpeg.*")
    warnings.filterwarnings("ignore", message=".*avconv.*")
    try:
        from markitdown import MarkItDown
        HAS_MARKITDOWN = True
    except ImportError:
        HAS_MARKITDOWN = False

try:
    import pymupdf4llm
    HAS_PYMUPDF4LLM = True
except ImportError:
    HAS_PYMUPDF4LLM = False

try:
    import pytesseract
    HAS_PYTESSERACT = True
    if sys.platform == 'win32':
        standard = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Tesseract-OCR/tesseract.exe'
        if not shutil.which('tesseract') and standard.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(standard)
        if os.environ.get('LOCALAPPDATA'):
            data = Path(os.environ['LOCALAPPDATA']) / 'ConverterUnified/tessdata'
            if all((data / f'{lang}.traineddata').is_file() for lang in ('rus', 'eng')):
                os.environ.setdefault('TESSDATA_PREFIX', str(data))
except ImportError:
    HAS_PYTESSERACT = False

try:
    import easyocr
    HAS_EASYOCR = True
except ImportError:
    HAS_EASYOCR = False

try:
    from rapidocr import RapidOCR
    HAS_RAPIDOCR = True
    try:
        from rapidocr import (LangRec, LangDet, OCRVersion,
                              EngineType, ModelType)
        HAS_RAPIDOCR_ENUMS = True
    except ImportError:
        HAS_RAPIDOCR_ENUMS = False
except ImportError:
    HAS_RAPIDOCR = False
    HAS_RAPIDOCR_ENUMS = False


# ------------------------------------------------------------
# Версия
# ------------------------------------------------------------
VERSION = "3.4.0"
CACHE_DB_NAME = ".converter_cache.db"
CORRECTIONS_DB_NAME = ".converter_corrections.db"
CACHE_SCHEMA_VERSION = 2
CORRECTIONS_SCHEMA_VERSION = 1


# ------------------------------------------------------------
# Константы
# ------------------------------------------------------------
# sensitive-start
WORD_EXTS = {".doc", ".docx", ".rtf"}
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
_WORD_LOCK = threading.Lock()
_RAPID_LOCK = threading.Lock()
_CORRECTIONS_LOCK = threading.Lock()


# ============================================================
# БАЗА ДАННЫХ ИСПРАВЛЕНИЙ
# ============================================================
def init_corrections_db():
    db_path = Path(CORRECTIONS_DB_NAME)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    cursor = conn.cursor()
    cursor.execute("PRAGMA user_version")
    user_version = cursor.fetchone()[0]
    if user_version != CORRECTIONS_SCHEMA_VERSION:
        cursor.execute("DROP TABLE IF EXISTS corrections")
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


def load_corrections(engine=None, min_frequency=1, conn=None):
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
            return cursor.fetchall()
    finally:
        if close_conn:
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
        new_text, count = pattern.subn(correct_text, text)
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


def extract_text_from_source(source_path, log_callback=print):
    """
    Извлекает plain text из исходника (.docx/.doc/.rtf/.txt/.html).
    Использует markitdown, если доступен, иначе — примитивные методы.
    """
    source_path = Path(source_path)
    if not source_path.exists():
        return None

    ext = source_path.suffix.lower()

    if ext in ('.docx', '.doc', '.rtf', '.html', '.txt') and HAS_MARKITDOWN:
        try:
            md = MarkItDown()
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

    # Для .docx — нативный python-docx (если есть)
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

    # Fallback: Word COM (если доступен)
    if pythoncom is not None and ext in ('.doc', '.docx', '.rtf'):
        try:
            pythoncom.CoInitialize()
            try:
                word = win32com.client.Dispatch("Word.Application")
                word.Visible = False
                word.DisplayAlerts = False
                doc = word.Documents.Open(str(source_path.resolve()),
                                          ReadOnly=True)
                text = doc.Content.Text
                doc.Close(False)
                word.Quit()
                log_callback(f"   [ИНФО] Прочитан {source_path.name} "
                             f"(Word COM, {len(text)} символов)")
                return text
            finally:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass
        except Exception as e:
            log_callback(f"   ⚠️  Word COM не смог: {e}")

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
def analyze_scan_quality(img, log_callback=print):
    """
    Анализирует качество скана.
    ПОРОГИ ПОВЫШЕНЫ в v3.4.0, чтобы реже срабатывала предобработка.
    """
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
    text = repr(sorted(kwargs.items()))
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def resolve_actual_engine(requested_engine):
    if requested_engine == 'rapidocr' and not HAS_RAPIDOCR:
        return 'tesseract' if HAS_PYTESSERACT else None
    if requested_engine == 'easyocr' and not HAS_EASYOCR:
        return 'tesseract' if HAS_PYTESSERACT else None
    if requested_engine == 'tesseract' and not HAS_PYTESSERACT:
        if HAS_RAPIDOCR:
            return 'rapidocr'
        if HAS_EASYOCR:
            return 'easyocr'
        return None
    return requested_engine


def init_cache_db():
    db_path = Path(CACHE_DB_NAME)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    cursor = conn.cursor()
    cursor.execute("PRAGMA user_version")
    user_version = cursor.fetchone()[0]
    if user_version != CACHE_SCHEMA_VERSION:
        cursor.execute("DROP TABLE IF EXISTS processed_files")
        cursor.execute(f"PRAGMA user_version = {CACHE_SCHEMA_VERSION}")
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS processed_files (
            file_hash TEXT NOT NULL,
            params_hash TEXT NOT NULL,
            file_path TEXT,
            file_size INTEGER,
            mode TEXT,
            word_mode TEXT,
            ocr_engine TEXT,
            output_path TEXT,
            processed_at TEXT,
            PRIMARY KEY (file_hash, params_hash)
        )
    ''')
    conn.commit()
    return conn


def clear_cache():
    db_path = Path(CACHE_DB_NAME)
    if db_path.exists():
        try:
            db_path.unlink()
            return True
        except Exception:
            return False
    return True


def get_file_hash(file_path):
    hasher = hashlib.sha256()
    with open(file_path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def check_cache(conn, file_hash, params_hash, mode, word_mode, ocr_engine):
    with _CACHE_LOCK:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT output_path, processed_at FROM processed_files
            WHERE file_hash = ? AND params_hash = ?
              AND mode = ? AND word_mode = ? AND ocr_engine = ?
        ''', (file_hash, params_hash, mode, word_mode or '', ocr_engine or ''))
        result = cursor.fetchone()
        if result:
            output_path, processed_at = result
            if Path(output_path).exists():
                return output_path, processed_at
    return None, None


def save_to_cache(conn, file_hash, params_hash, file_path, file_size, mode,
                  word_mode, ocr_engine, output_path):
    with _CACHE_LOCK:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT OR REPLACE INTO processed_files
            (file_hash, params_hash, file_path, file_size, mode, word_mode,
             ocr_engine, output_path, processed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (file_hash, params_hash, str(file_path), file_size, mode,
              word_mode or '', ocr_engine or '', str(output_path),
              datetime.now().isoformat()))
        conn.commit()


# ============================================================
# ПОСТОБРАБОТКА MARKDOWN
# ============================================================
OCR_CLEANUP_PATTERNS = [
    (r'\b000\b', 'ООО'),
    (r'\bOOO\b', 'ООО'),
    (r'\bОО0\b', 'ООО'),
    (r'\b0ОО\b', 'ООО'),
    (r'^(\s*)[eе]\s+', r'\1• '),
    (r'^(\s*)[»›>]\s+', r'\1• '),
    (r'info@ymaster\.\s*ru', 'info@ymaster.ru'),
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
    (r'\bПрн[оа]зерск', 'Приозерск'),
    (r'\bПр[ио]озерск', 'Приозерск'),
]


def smart_clean_markdown(text, log_callback=print):
    problems = 0
    if re.search(r'\b000\b|\bOOO\b', text):
        problems += 1
    if re.search(r'^[eе»›>]\s+', text, re.MULTILINE):
        problems += 1
    if re.search(r'info@\w+\.\s+\w+', text):
        problems += 1
    if re.search(r'т[еe]л\.', text):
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
def ocr_with_tesseract(img, lang=OCR_LANG_DEFAULT, log_callback=print):
    if not HAS_PYTESSERACT:
        log_callback("   ❌ pytesseract не установлен.")
        return ""
    try:
        try:
            pytesseract.get_tesseract_version()
        except Exception:
            log_callback("   ❌ Tesseract OCR не найден.")
            return ""
        return pytesseract.image_to_string(img, lang=lang)
    except Exception as e:
        log_callback(f"   ❌ Ошибка Tesseract: {e}")
        return ""


def ocr_with_easyocr(img, lang=None, log_callback=print):
    if not HAS_EASYOCR:
        log_callback("   ❌ easyocr не установлен.")
        return ""
    try:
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
        if not hasattr(ocr_with_easyocr, '_reader'):
            log_callback(f"   [ИНФО] Загрузка EasyOCR...")
            ocr_with_easyocr._reader = easyocr.Reader(langs, gpu=False,
                                                      verbose=False)
            log_callback("   ✅ EasyOCR загружен")
        img_np = np.array(img)
        result = ocr_with_easyocr._reader.readtext(img_np, detail=0)
        return '\n'.join(result)
    except Exception as e:
        log_callback(f"   ❌ Ошибка EasyOCR: {e}")
        return ""


def _init_rapidocr(lang='ru', log_callback=print):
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
    if not HAS_RAPIDOCR:
        log_callback("   ❌ rapidocr не установлен.")
        return ""
    try:
        rapid_lang = ('en' if lang in ('en', 'eng') else
                      'uk' if lang in ('uk', 'ukr') else 'ru')
        with _RAPID_LOCK:
            if not hasattr(ocr_with_rapidocr, '_engine'):
                log_callback(f"   [ИНФО] Загрузка RapidOCR (язык: {rapid_lang})...")
                ocr_with_rapidocr._engine = _init_rapidocr(rapid_lang,
                                                            log_callback)
                if ocr_with_rapidocr._engine is None:
                    return ""
                log_callback("   ✅ RapidOCR загружен")
        img_np = np.array(img)
        result = ocr_with_rapidocr._engine(img_np)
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
        if not HAS_RAPIDOCR:
            log_callback("   ❌ RapidOCR не установлен → Tesseract.")
            engine = 'tesseract'
        else:
            return ocr_with_rapidocr(img, lang=lang, log_callback=log_callback)
    if engine == 'easyocr':
        if not HAS_EASYOCR:
            log_callback("   ❌ EasyOCR не установлен → Tesseract.")
            engine = 'tesseract'
        else:
            return ocr_with_easyocr(img, lang=lang, log_callback=log_callback)
    if engine == 'tesseract':
        if not HAS_PYTESSERACT:
            log_callback("   ❌ Tesseract не установлен.")
            return ""
        return ocr_with_tesseract(img, lang=lang, log_callback=log_callback)
    return ""


def smart_ocr_with_fallback(img, primary_engine, lang=OCR_LANG_DEFAULT,
                            quality_threshold=0.5, log_callback=print):
    log_callback(f"   [ИНФО] Попытка 1: {primary_engine}")
    text = perform_ocr(img, engine=primary_engine, lang=lang,
                       log_callback=log_callback)
    score = score_ocr_result(text, log_callback)
    if score >= quality_threshold:
        return text, primary_engine, score

    log_callback(f"   ⚠️  score={score:.2f} < {quality_threshold}, "
                 f"пробуем альтернативы...")
    alternatives = [e for e in ['tesseract', 'rapidocr', 'easyocr']
                    if e != primary_engine and resolve_actual_engine(e)]
    best_text, best_engine, best_score = text, primary_engine, score
    for i, alt_engine in enumerate(alternatives, start=2):
        log_callback(f"   [ИНФО] Попытка {i}: {alt_engine}")
        try:
            alt_text = perform_ocr(img, engine=alt_engine, lang=lang,
                                   log_callback=log_callback)
            alt_score = score_ocr_result(alt_text, log_callback)
            if alt_score > best_score:
                best_text, best_engine, best_score = alt_text, alt_engine, alt_score
                log_callback(f"   ✅ {alt_engine} лучше ({alt_score:.2f})")
        except Exception as e:
            log_callback(f"   ⚠️  {alt_engine}: {e}")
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
    return p.suffix.lower() in WORD_EXTS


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
def scan_paths(paths, compress=False):
    result = {'word': [], 'pdf': [], 'html': [], 'text': [],
              'data': [], 'epub': []}
    seen = set()
    for p_str in paths:
        p = Path(p_str)
        if not p.exists():
            print(f"⚠️  Путь не существует: {p}")
            continue
        if p.is_file():
            files = [p]
        elif p.is_dir():
            try:
                files = [f for f in p.rglob('*') if f.is_file()]
            except PermissionError:
                print(f"⚠️  Нет доступа: {p}")
                continue
        else:
            continue
        for f in files:
            if compress and p.is_dir() and f.stem.lower().endswith('_сжатый'):
                continue
            rp = f.resolve()
            if p.is_dir() and re.search(r'_скан_\d+KB(?:_\d+)?\.pdf$', f.name, re.I):
                continue  # Не сканировать результат PDF → PDF повторно при обходе папки.
            if rp in seen:
                continue
            seen.add(rp)
            ext = f.suffix.lower()
            if f.name.startswith('~$'):
                continue
            if ext in WORD_EXTS:
                result['word'].append(f)
            elif ext == '.pdf':
                result['pdf'].append(f)
            elif ext in HTML_EXTS:
                result['html'].append(f)
            elif ext in TEXT_EXTS:
                result['text'].append(f)
            elif ext in DATA_EXTS:
                result['data'].append(f)
            elif ext in EPUB_EXTS:
                result['epub'].append(f)
    for k in result:
        result[k].sort(key=lambda x: str(x).lower())
    return result


def print_scan_report(scan_result):
    print("\n" + "─" * 60)
    print("📊 РЕЗУЛЬТАТЫ СКАНИРОВАНИЯ")
    print("─" * 60)
    labels = {
        'word': '📄 Word/RTF', 'pdf': '📕 PDF', 'html': '🌐 HTML',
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
def convert_to_markdown_markitdown(input_file, output_md, log_callback=print):
    if not HAS_MARKITDOWN:
        log_callback("   ❌ markitdown не установлен.")
        return False
    try:
        log_callback(f"   [ИНФО] MarkItDown: {Path(input_file).name}")
        md = MarkItDown()
        result = md.convert(str(input_file))
        Path(output_md).write_text(result.text_content, encoding='utf-8')
        log_callback(f"   ✅ Markdown сохранён: {Path(output_md).name}")
        return True
    except Exception as e:
        log_callback(f"   ❌ Ошибка MarkItDown: {e}")
        return False


def detect_pdf_type(pdf_path, sample_pages=3, min_chars=50):
    try:
        with fitz.open(str(pdf_path)) as doc:
            count = min(sample_pages, len(doc))
            total_chars = sum(len(doc[i].get_text().strip()) for i in range(count))
        return 'text' if count and total_chars >= min_chars * count else 'scanned'
    except Exception:
        return 'scanned'


def pdf_to_markdown_pymupdf(input_pdf, output_md, log_callback=print):
    if not HAS_PYMUPDF4LLM:
        log_callback("   ❌ pymupdf4llm не установлен.")
        return False
    try:
        log_callback("   [ИНФО] pymupdf4llm...")
        md_text = pymupdf4llm.to_markdown(str(input_pdf))
        Path(output_md).write_text(md_text, encoding='utf-8')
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
                        log_callback=print, native_pages=None):
    input_pdf = Path(input_pdf)
    if ocr_engine == 'rapidocr' and not HAS_RAPIDOCR:
        log_callback("   ❌ RapidOCR → Tesseract.")
        ocr_engine = 'tesseract'
    if ocr_engine == 'easyocr' and not HAS_EASYOCR:
        log_callback("   ❌ EasyOCR → Tesseract.")
        ocr_engine = 'tesseract'
    if ocr_engine == 'tesseract' and not HAS_PYTESSERACT:
        log_callback("   ❌ Tesseract не установлен.")
        return False
    try:
        log_callback(f"   [ИНФО] OCR через {ocr_engine.upper()} "
                     f"(языки: {lang})...")
        with fitz.open(str(input_pdf)) as doc:
            md_parts = []
            recognized = False
            for page_num in range(len(doc)):
                if native_pages is not None and native_pages[page_num] is not None:
                    md_parts.append(f"## Страница {page_num + 1}\n\n{native_pages[page_num]}\n")
                    continue
                page = doc.load_page(page_num)
                zoom = dpi / 72.0
                mat = fitz.Matrix(zoom, zoom)
                pix = page.get_pixmap(matrix=mat, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

                # ВАЖНОЕ ИЗМЕНЕНИЕ: для Tesseract пропускаем препроцессинг
                # по умолчанию (он работает лучше на чистых сканах)
                should_preprocess = preprocess
                if ocr_engine == 'tesseract' and not preprocess_tesseract:
                    should_preprocess = False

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

                if corrections_conn is not None:
                    text, _ = apply_corrections(text, engine=engine_used,
                                                conn=corrections_conn,
                                                log_callback=log_callback)

                if native_pages is not None and not text.strip() and page.get_image_info():
                    log_callback(f"   ❌ Страница {page_num + 1}: OCR не извлёк текст из изображения.")
                    return False
                recognized |= bool(text.strip())
                md_parts.append(f"## Страница {page_num + 1}\n\n{text.strip()}\n")
                if (page_num + 1) % 5 == 0:
                    log_callback(f"   [ИНФО] Страниц: {page_num + 1}/{len(doc)}")
        if not recognized:
            log_callback("   ❌ OCR не распознал текст. Проверьте скан, движок и языки.")
            return False
        Path(output_md).write_text("\n".join(md_parts), encoding='utf-8')
        log_callback(f"   ✅ Markdown (OCR) сохранён: {Path(output_md).name}")
        return True
    except Exception as e:
        log_callback(f"   ❌ Ошибка OCR: {e}")
        return False


def process_pdf_to_md(input_pdf, output_md, force_ocr=False,
                      dpi=300, lang=OCR_LANG_DEFAULT,
                      preprocess=True, ocr_engine='tesseract',
                      smart_ocr=False, corrections_conn=None,
                      preprocess_tesseract=False,
                      log_callback=print):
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
            log_callback=log_callback)
    try:
        with fitz.open(input_pdf) as doc:
            native_pages = []
            for page in doc:
                text = page.get_text(sort=True).strip()
                # A short caption over a scan is not a usable text layer.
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
        log_callback(f"   Смешанный PDF: текст — {direct} стр., OCR — {len(native_pages)-direct} стр.")
        return pdf_to_markdown_ocr(
            input_pdf, output_md, dpi=dpi, lang=lang, preprocess=preprocess,
            ocr_engine=ocr_engine, smart_ocr=smart_ocr, corrections_conn=corrections_conn,
            preprocess_tesseract=preprocess_tesseract, log_callback=log_callback,
            native_pages=native_pages)
    if direct:
        log_callback("   [ИНФО] PDF текстовый")
        if HAS_MARKITDOWN:
            if convert_to_markdown_markitdown(input_pdf, output_md,
                                              log_callback):
                return True
        if HAS_PYMUPDF4LLM:
            if pdf_to_markdown_pymupdf(input_pdf, output_md, log_callback):
                return True
        log_callback("   [ИНФО] Прямое извлечение не удалось → OCR")
    else:
        log_callback("   [ИНФО] PDF сканированный → OCR")
    return pdf_to_markdown_ocr(
        input_pdf, output_md, dpi=dpi, lang=lang,
        preprocess=preprocess, ocr_engine=ocr_engine,
        smart_ocr=smart_ocr, corrections_conn=corrections_conn,
        preprocess_tesseract=preprocess_tesseract,
        log_callback=log_callback)


def process_file_to_md(input_file, output_md, force_ocr=False,
                       dpi=300, lang=OCR_LANG_DEFAULT,
                       preprocess=True, ocr_engine='tesseract',
                       smart_ocr=False, corrections_conn=None,
                       preprocess_tesseract=False,
                       log_callback=print):
    input_file = Path(input_file)
    if input_file.suffix.lower() == '.pdf':
        return process_pdf_to_md(
            input_file, output_md, force_ocr=force_ocr,
            dpi=dpi, lang=lang, preprocess=preprocess,
            ocr_engine=ocr_engine, smart_ocr=smart_ocr,
            corrections_conn=corrections_conn,
            preprocess_tesseract=preprocess_tesseract,
            log_callback=log_callback)
    if HAS_MARKITDOWN:
        ok = convert_to_markdown_markitdown(input_file, output_md,
                                            log_callback)
        if ok and corrections_conn is not None:
            try:
                text = Path(output_md).read_text(encoding='utf-8')
                text, _ = apply_corrections(text, engine='markitdown',
                                            conn=corrections_conn,
                                            log_callback=log_callback)
                Path(output_md).write_text(text, encoding='utf-8')
            except Exception:
                pass
        return ok
    log_callback(f"   ❌ markitdown не установлен: {input_file.name}")
    return False


# ============================================================
# Word → PDF
# ============================================================
def convert_word_to_pdf(input_file, output_pdf, retries=3, use_export=False):
    input_file = Path(input_file).resolve()
    output_pdf = Path(output_pdf).resolve()
    for attempt in range(retries):
        word = None
        doc = None
        try:
            # sensitive-start
            if use_export:
                word = win32com.client.DispatchEx(WORD_COM_APP_EX)
            else:
                word = win32com.client.Dispatch(WORD_COM_APP)
            word.Visible = False
            word.DisplayAlerts = 0 if use_export else False
            try:
                word.AutomationSecurity = WORD_AUTOMATION_SECURITY
            except Exception:
                pass
            # sensitive-end
            if use_export:
                doc = word.Documents.Open(str(input_file), ReadOnly=True,
                                          AddToRecentFiles=False,
                                          Visible=False)
            else:
                doc = word.Documents.Open(str(input_file))
            if use_export:
                try:
                    # sensitive-start
                    doc.ExportAsFixedFormat(
                        OutputFileName=str(output_pdf),
                        FileFormat=WORD_PDF_FORMAT,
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
                # sensitive-start
                doc.SaveAs(str(output_pdf), FileFormat=WORD_PDF_FORMAT)
                # sensitive-end
            doc.Close(False if use_export else True)
            doc = None
            word.Quit()
            word = None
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
    img = Image.open(image_path).convert("L")
    img_np = np.array(img, dtype=np.uint8)
    h, w = img_np.shape
    if intensity > 0.1:
        img = img.filter(ImageFilter.GaussianBlur(radius=intensity * 1.2))
        img_np = np.array(img, dtype=np.float32)
    else:
        img_np = img_np.astype(np.float32)
    if intensity > 0.05:
        noise = np.random.normal(0, intensity * 25, img_np.shape)
        img_np = np.clip(img_np + noise, 0, 255).astype(np.uint8)
    else:
        img_np = np.clip(img_np, 0, 255).astype(np.uint8)
    img = Image.fromarray(img_np)
    draw = ImageDraw.Draw(img)
    num_spots = int(np.random.poisson(intensity * 6))
    for _ in range(num_spots):
        radius = int(np.random.uniform(3, 15 * intensity + 5))
        if radius < 2:
            continue
        x = np.random.randint(radius, max(radius + 1, w - radius))
        y = np.random.randint(radius, max(radius + 1, h - radius))
        color = 255 if np.random.rand() > 0.6 else 0
        draw.ellipse((x - radius, y - radius, x + radius, y + radius),
                     fill=color, outline=None)
    num_hairs = int(np.random.poisson(intensity * 8))
    for _ in range(num_hairs):
        length = int(np.random.uniform(30, 80 + intensity * 150))
        thickness = max(1, int(np.random.uniform(1, intensity * 2.5 + 1)))
        color = random.randint(10, 70)
        x0 = np.random.randint(20, max(21, w - 20))
        y0 = np.random.randint(20, max(21, h - 20))
        angle = np.random.uniform(0, 2 * np.pi)
        points = [(x0, y0)]
        step_length = max(4, length // 12)
        num_steps = max(4, length // step_length)
        for _ in range(num_steps):
            angle += np.random.normal(0, 0.4)
            dx = step_length * np.cos(angle)
            dy = step_length * np.sin(angle)
            new_x = points[-1][0] + dx
            new_y = points[-1][1] + dy
            if new_x < 5 or new_x >= w - 5 or new_y < 5 or new_y >= h - 5:
                break
            points.append((new_x, new_y))
        if len(points) >= 2:
            draw.line(points, fill=color, width=thickness)
    img.save(output_path, 'JPEG', quality=quality, optimize=True)


def render_pdf_to_images(pdf_doc, dpi, work_dir, quality=50, grayscale=True):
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
            img = Image.open(src_path)
            rotated = img.rotate(rotation, expand=True, fillcolor='white')
            rotated_path = work_dir / f"rotated_{img_path.stem}.jpg"
            rotated.save(rotated_path, 'JPEG', quality=quality, optimize=True)
            processed.append(rotated_path)
        else:
            processed.append(src_path)
    return processed


def assemble_final_pdf(processed_images, output_path, dpi, quality=50,
                       work_dir=None):
    if work_dir is None:
        work_dir = Path(tempfile.mkdtemp(prefix="pdf_assembly_"))
    else:
        work_dir = Path(work_dir)
    # sensitive-start
    doc = fitz.open()
    # sensitive-end
    for img_path in processed_images:
        img = Image.open(img_path)
        if img.mode != 'RGB':
            img = img.convert('RGB')
        jpeg_path = work_dir / f"{img_path.stem}.jpg"
        img.save(jpeg_path, 'JPEG', quality=quality, optimize=True)
        w_px, h_px = img.size
        w_pt = w_px * 72 / dpi
        h_pt = h_px * 72 / dpi
        page = doc.new_page(width=w_pt, height=h_pt)
        page.insert_image(page.rect, filename=str(jpeg_path))
    # sensitive-start
    doc.save(str(output_path), garbage=4, deflate=True, clean=True)
    doc.close()
    # sensitive-end


def flatten_pdf(input_pdf, output_pdf, dpi=200, quality=75,
                grayscale=False, log=print):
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
                    # sensitive-start
                    tmp_dir = Path(tempfile.mkdtemp(
                        prefix=TRANSPARENT_IMG_PREFIX))
                    tmp_path = tmp_dir / f"transparent_{xref}.png"
                    # sensitive-end
                    transparent.save(tmp_path, "PNG", optimize=True)
                    page.replace_image(xref, filename=str(tmp_path))
                    replaced += 1
                    shutil.rmtree(tmp_dir, ignore_errors=True)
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
        cond, params = part.split(':', 1)
        cond = cond.strip().lower()
        rot, art = 0.0, 0.0
        for pair in params.split(','):
            pair = pair.strip()
            if '=' not in pair:
                continue
            key, val = pair.split('=', 1)
            key = key.strip().lower()
            val = val.strip()
            if key in ('rot', 'rotation'):
                rot = float(val.replace(',', '.'))
            elif key in ('art', 'artifact'):
                art = float(val)
        rules.append((cond, rot, art))
    return rules


def get_params_for_file(file_path, file_index, rules, total_files):
    match = re.search(r'№(\d+)', file_path.name)
    num = int(match.group(1)) if match else file_index + 1
    for cond, rot, art in rules:
        if cond == 'all':
            return rot, art
        elif cond == 'even' and num % 2 == 0:
            return rot, art
        elif cond == 'odd' and num % 2 != 0:
            return rot, art
        elif cond.startswith('range:'):
            rng = cond.split(':')[1]
            if '-' in rng:
                start, end = rng.split('-')
                if int(start.strip()) <= num <= int(end.strip()):
                    return rot, art
        elif cond.startswith('single:'):
            if num == int(cond.split(':')[1]):
                return rot, art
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
                      artifact_intensity, quality, grayscale, log_callback):
    input_file = Path(input_file)
    if not is_valid_word_file(input_file):
        log_callback(f"[ОШИБКА] Не Word/RTF: {input_file}")
        return False
    base_name = input_file.stem
    input_dir = input_file.parent
    if word_mode == 'normal':
        try:
            output_file = input_dir / f"{base_name}.pdf"
            counter = 1
            while output_file.exists():
                output_file = input_dir / f"{base_name}_{counter}.pdf"
                counter += 1
            convert_word_to_pdf(input_file, output_file, use_export=False)
            log_callback(f"  ✅ Успешно: {output_file.name}")
            return output_file
        except Exception as e:
            log_callback(f"  ❌ Ошибка: {e}")
            return False
    if word_mode == 'scan':
        work_dir = make_temp_dir(input_dir, TEMP_PREFIX_SCAN)
        try:
            temp_pdf = work_dir / "source.pdf"
            convert_word_to_pdf(input_file, temp_pdf, use_export=False)
            # sensitive-start
            doc = fitz.open(temp_pdf)
            # sensitive-end
            image_paths = render_pdf_to_images(doc, dpi, work_dir, quality,
                                                grayscale=True)
            doc.close()
            processed = apply_effects_and_rotate(image_paths, rotation,
                                                  artifact_intensity,
                                                  work_dir, quality)
            final_pdf = work_dir / "final.pdf"
            assemble_final_pdf(processed, final_pdf, dpi, quality,
                               work_dir=work_dir)
            output_file = input_dir / f"{base_name}_скан.pdf"
            counter = 1
            while output_file.exists():
                output_file = input_dir / f"{base_name}_скан_{counter}.pdf"
                counter += 1
            final_pdf.rename(output_file)
            log_callback(f"  ✅ Успешно: {output_file.name}")
            return output_file
        except Exception as e:
            log_callback(f"  ❌ Ошибка: {e}")
            return False
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    work_dir = make_temp_dir(input_dir, TEMP_PREFIX_SAFE)
    try:
        native_pdf = work_dir / "native.pdf"
        final_pdf = work_dir / "final.pdf"
        log_callback("   [ИНФО] Word → PDF через COM...")
        convert_word_to_pdf(input_file, native_pdf, use_export=True)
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
        output_file = input_dir / f"{base_name}{suffix}.pdf"
        counter = 1
        while output_file.exists():
            output_file = input_dir / f"{base_name}{suffix}_{counter}.pdf"
            counter += 1
        shutil.move(str(final_pdf), str(output_file))
        log_callback(f"  ✅ Успешно: {output_file.name}")
        return output_file
    except Exception as e:
        log_callback(f"  ❌ Ошибка: {e}")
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
    try:
        # sensitive-start
        doc = fitz.open(input_pdf)
        # sensitive-end
        image_paths = render_pdf_to_images(doc, dpi, work_dir, quality,
                                            grayscale=True)
        doc.close()
        processed = apply_effects_and_rotate(image_paths, rotation,
                                              artifact_intensity,
                                              work_dir, quality)
        final_pdf = work_dir / "final.pdf"
        assemble_final_pdf(processed, final_pdf, dpi, quality,
                           work_dir=work_dir)
        orig_kb = input_pdf.stat().st_size // 1024
        new_kb = final_pdf.stat().st_size // 1024
        diff_kb = max(0, orig_kb - new_kb)
        output_file = input_dir / f"{base_name}_скан_{diff_kb}KB.pdf"
        counter = 1
        while output_file.exists():
            output_file = input_dir / f"{base_name}_скан_{diff_kb}KB_{counter}.pdf"
            counter += 1
        final_pdf.rename(output_file)
        log_callback(f"  ✅ {output_file.name} "
                     f"({orig_kb}KB → {new_kb}KB, экономия {diff_kb}KB)")
        return output_file
    except Exception as e:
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
    print("   1 - scan            — сжать + эффекты сканера")
    print("   2 - md              — Markdown (авто)")
    print("   3 - md_ocr          — Markdown через OCR")
    print("   4 - skip            — пропустить")
    if not HAS_MARKITDOWN and not HAS_PYMUPDF4LLM:
        print("   ⚠️  Нет markitdown/pymupdf4llm")
    if not (HAS_PYTESSERACT or HAS_EASYOCR or HAS_RAPIDOCR):
        print("   ⚠️  Нет OCR-движков")
    choice = ask_choice("   Ваш выбор (1-4, Enter=1): ",
                        {'1', '2', '3', '4'}, '1')
    return {'1': 'scan', '2': 'md', '3': 'md_ocr', '4': 'skip'}[choice]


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
# Многопоточная обработка
# ============================================================
def process_single_task(task, dpi, quality, grayscale, ocr_engine,
                        clean_regex, cache_conn=None, use_cache=True,
                        no_preprocess=False, rules=None,
                        ocr_lang='rus+eng', smart_ocr=False,
                        corrections_conn=None, learn_mode=False,
                        preprocess_tesseract=False, auto_source=True,
                        log_callback=print):
    if task[0] == "word_pdf" and pythoncom is None:
        return False, task[0], task[2].name, "нужны Windows и Microsoft Word"
    if pythoncom is not None:
        pythoncom.CoInitialize()
    try:
        return _process_single_task_impl(
            task, dpi, quality, grayscale, ocr_engine,
            clean_regex, cache_conn, use_cache, no_preprocess, rules,
            ocr_lang, smart_ocr, corrections_conn, learn_mode,
            preprocess_tesseract, auto_source, log_callback
        )
    finally:
        if pythoncom is not None:
            pythoncom.CoUninitialize()


def reserve_markdown_path(source):
    for index in range(sys.maxsize):
        suffix = f"_{index}" if index else ""
        candidate = source.with_name(f"{source.stem}{suffix}.md")
        try:
            candidate.touch(exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise FileExistsError(source)


def _process_single_task_impl(task, dpi, quality, grayscale, ocr_engine,
                               clean_regex, cache_conn=None, use_cache=True,
                               no_preprocess=False, rules=None,
                               ocr_lang='rus+eng', smart_ocr=False,
                               corrections_conn=None, learn_mode=False,
                               preprocess_tesseract=False, auto_source=True,
                               log_callback=print):
    ttype, wm, f, rot, art = task
    output_md = None
    ok = False
    try:
        actual_engine = resolve_actual_engine(ocr_engine)
        # OCR is only needed if PDF extraction falls back to recognition.
        actual_engine = actual_engine or ocr_engine
        if actual_engine != ocr_engine:
            log_callback(f"   ⚠️  {ocr_engine} → {actual_engine}")

        params_hash = get_params_hash(
            source=os.path.normcase(str(f.resolve())), task=ttype,
            **({"pdf_md_revision": 2} if ttype == "pdf_md" else {}),
            smart_ocr=smart_ocr, preprocess_tesseract=preprocess_tesseract,
            dpi=dpi, quality=quality, grayscale=grayscale,
            rotation=rot, artifact_intensity=art, rules=rules,
            word_mode=wm, ocr_engine=actual_engine, ocr_lang=ocr_lang,
            preprocess=not no_preprocess, clean_regex=clean_regex,
        )

        if use_cache and cache_conn:
            try:
                file_hash = get_file_hash(f)
                cached_output, _ = check_cache(
                    cache_conn, file_hash, params_hash, ttype, wm,
                    actual_engine)
                if cached_output:
                    log_callback(f"   ⏩ [КЭШ] {f.name} (движок={actual_engine})")
                    return (True, ttype, f.name, "из кэша")
            except Exception as e:
                log_callback(f"   ⚠️  Кэш: {e}")

        output_path = None
        ocr_text_for_learning = None

        if ttype == 'word_pdf':
            with _WORD_LOCK:
                output_path = process_word_file(f, wm, dpi, rot, art, quality,
                                                grayscale, log_callback)
            ok = bool(output_path)

        elif ttype == 'pdf_scan':
            output_path = process_pdf_file(f, dpi, rot, art, quality, log_callback)
            ok = bool(output_path)

        elif ttype == 'pdf_md':
            output_md = reserve_markdown_path(f)
            ok = process_pdf_to_md(
                f, output_md, force_ocr=wm, dpi=300, lang=ocr_lang,
                preprocess=not no_preprocess, ocr_engine=actual_engine,
                smart_ocr=smart_ocr, corrections_conn=corrections_conn,
                preprocess_tesseract=preprocess_tesseract,
                log_callback=log_callback)
            if ok:
                try:
                    text = output_md.read_text(encoding='utf-8')
                    if clean_regex:
                        text = smart_clean_markdown(text, log_callback)
                    output_md.write_text(text, encoding='utf-8')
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
                log_callback=log_callback)
            if ok:
                try:
                    text = output_md.read_text(encoding='utf-8')
                    if clean_regex:
                        text = smart_clean_markdown(text, log_callback)
                    output_md.write_text(text, encoding='utf-8')
                    ocr_text_for_learning = text
                except Exception as e:
                    log_callback(f"   ⚠️  Постобработка: {e}")
            output_path = output_md
        else:
            return (False, ttype, f.name, f"неизвестный тип: {ttype}")

        if ok and use_cache and cache_conn and output_path:
            try:
                file_hash = get_file_hash(f)
                save_to_cache(cache_conn, file_hash, params_hash, f,
                              f.stat().st_size, ttype, wm, actual_engine,
                              output_path)
            except Exception as e:
                log_callback(f"   ⚠️  Кэш save: {e}")

        # Автообучение из исходника (только для OCR-задач)
        if (ok and auto_source and ocr_text_for_learning is not None
                and ttype == 'pdf_md'):
            try:
                source = find_source_file(f)
                if source:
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

        return (ok, ttype, f.name, "успешно" if ok else "ошибка")

    except Exception as e:
        return (False, ttype, f.name, f"исключение: {e}")
    finally:
        if output_md is not None and not ok:
            output_md.unlink(missing_ok=True)


# ============================================================
# ОСНОВНАЯ ЛОГИКА
# ============================================================
def compress_batch(files):
    if not files:
        print('Нет PDF для сжатия.')
        return 1
    started = time.monotonic()
    saved = failed = written = 0
    for i, source in enumerate(files, 1):
        print(f'[{i}/{len(files)}] {source}', flush=True)
        target = source.with_stem(source.stem + '_сжатый')
        try:
            if target.exists():
                print(f'  Пропуск: уже есть {target.name}. Для пересборки удалите копию.')
                continue
            before = source.stat().st_size
            with tempfile.TemporaryDirectory(dir=source.parent) as folder:
                tmp = Path(folder) / 'result.pdf'
                with fitz.open(source) as doc:
                    if doc.needs_pass or doc.get_sigflags() > 0 or doc.is_repaired:
                        raise ValueError('защищённый, подписанный или повреждённый PDF; оставлен без изменений')
                    doc.save(tmp, garbage=4, deflate=True, use_objstms=1,
                             encryption=fitz.PDF_ENCRYPT_KEEP)
                after = tmp.stat().st_size
                if after >= before:
                    print('  Оригинал не больше результата — копия не создана.')
                    continue
                # Exclusive creation also protects an output created by another process.
                with tmp.open('rb') as src, target.open('xb') as dst:
                    try:
                        shutil.copyfileobj(src, dst)
                        dst.flush()
                    except BaseException:
                        dst.close()
                        target.unlink()
                        raise
                written += 1
                saved += before - after
                print(f'  {target.name}: {before:,} → {after:,} байт '
                      f'(−{100 * (before-after)/before:.1f}%)')
        except Exception as exc:
            failed += 1
            print(f'  Ошибка: {exc}')
    print(f'PDF: {len(files)} | Сжато: {written} | Пропущено: {len(files)-written-failed} | '
          f'Ошибок: {failed} | Экономия в копиях: {saved:,} байт | {time.monotonic()-started:.1f} с')
    return int(bool(failed))


def main():
    parser = argparse.ArgumentParser(
        description=f'Единый конвертер документов (v{VERSION})')
    parser.add_argument('--filelist')
    parser.add_argument('files', nargs='*')
    parser.add_argument('--mode', choices=['word', 'pdf', 'md', 'compress'], default=None,
                        help='compress: сжать PDF без растрирования и OCR')
    parser.add_argument('--word-mode',
                        choices=['normal', 'scan', 'safe-flatten',
                                 'safe-asis', 'safe-transparent'],
                        default=None)
    parser.add_argument('--rules')
    parser.add_argument('--dpi', type=int, default=None)
    parser.add_argument('--quality', type=int, default=None)
    parser.add_argument('--grayscale', action='store_true')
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
    parser.add_argument('--auto', action='store_true')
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
    args = parser.parse_args()
    if args.threads < 1:
        parser.error("--threads должен быть больше нуля")

    if args.clear_cache:
        print(f"✅ Кэш очищен: {CACHE_DB_NAME}"
              if clear_cache() else f"⚠️  Не удалось удалить {CACHE_DB_NAME}")
        sys.exit(0)

    if args.show_corrections:
        list_corrections(log_callback=print)
        sys.exit(0)

    if args.clear_corrections:
        clear_corrections(log_callback=print)
        sys.exit(0)

    if args.export_corrections:
        try:
            corrections = load_corrections()
            with open(args.export_corrections, 'w', encoding='utf-8') as f:
                f.write("# error_text\tcorrect_text\tengine\tfrequency\n")
                for err, corr, eng, freq in corrections:
                    f.write(f"{err}\t{corr}\t{eng or ''}\t{freq}\n")
            print(f"✅ Экспортировано {len(corrections)} записей")
        except Exception as e:
            print(f"❌ Ошибка: {e}")
        sys.exit(0)

    print("\n" + "=" * 60)
    print(f"🖨️  КОНВЕРТЕР ДОКУМЕНТОВ  (v{VERSION})")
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

    scan_result = scan_paths(paths, compress=args.mode == 'compress')
    if args.mode == 'compress':
        return compress_batch(scan_result['pdf'])
    total_files = sum(len(scan_result[k]) for k in scan_result)
    if total_files == 0:
        print("\n❌ Нет поддерживаемых файлов.")
        if not args.auto:
            input("\nEnter для выхода...")
        sys.exit(1)

    print_scan_report(scan_result)

    word_files = scan_result['word']
    pdf_files = scan_result['pdf']
    other_md_files = (scan_result['html'] + scan_result['text'] +
                      scan_result['data'] + scan_result['epub'])

    do_word_pdf = False
    word_mode = args.word_mode
    do_pdf_scan = False
    do_md = False
    pdf_md_ocr = False

    if args.mode == 'word':
        if not word_files:
            print("\n❌ Word/RTF не найдено.")
            if not args.auto:
                input("\nEnter...")
            sys.exit(1)
        do_word_pdf = True
    elif args.mode == 'pdf':
        if not pdf_files:
            print("\n❌ PDF не найдено.")
            if not args.auto:
                input("\nEnter...")
            sys.exit(1)
        do_pdf_scan = True
    elif args.mode == 'md':
        if not (word_files + pdf_files + other_md_files):
            print("\n❌ Нет конвертируемых файлов.")
            if not args.auto:
                input("\nEnter...")
            sys.exit(1)
        do_md = True
    else:
        if args.auto:
            if word_files:
                do_word_pdf = True
                word_mode = 'scan'
            if pdf_files:
                do_pdf_scan = True
            if other_md_files and not (word_files or pdf_files):
                do_md = True
            elif other_md_files:
                do_md = True
        else:
            options = []
            if word_files:
                options.append(('word',
                                f"Word/RTF → PDF ({len(word_files)} файлов)"))
            if pdf_files:
                options.append(('pdf',
                                f"PDF → PDF с эффектами ({len(pdf_files)} файлов)"))
            all_md_count = len(word_files) + len(pdf_files) + len(other_md_files)
            if all_md_count > 0:
                options.append(('md',
                                f"Конвертировать в Markdown ({all_md_count} файлов)"))
            if not options:
                print("   (нет действий)")
                if not args.auto:
                    input("\nEnter...")
                sys.exit(1)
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
                elif pdf_action == 'md':
                    do_md = True
                    pdf_md_ocr = False
                elif pdf_action == 'md_ocr':
                    do_md = True
                    pdf_md_ocr = True
            elif chosen == 'md':
                do_md = True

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
    rules = [('all', 0.0, 0.0)]

    if not args.auto:
        if needs_dpi:
            dpi = (dpi if args.dpi is not None
                   else ask_int(f"DPI (10-1200, Enter={default_dpi}): ",
                                default_dpi, 10, 1200))
            quality = (quality if args.quality is not None
                       else ask_int(f"Качество JPEG (0-100, "
                                    f"Enter={default_quality}): ",
                                    default_quality, 0, 100))
        if needs_rules:
            rotation = ask_float("Угол поворота (Enter=0): ",
                                 0.0, -360.0, 360.0)
            art_input = ask_int("Артефакты 0-100 (Enter=0): ",
                                0, 0, 100)
            default_artifact = art_input / 100.0
            print("\nПравила групп (Enter — единые):")
            rules_str = input("Ваш выбор: ").strip()
            rules = ([('all', rotation, default_artifact)] if not rules_str
                     else parse_rules(rules_str) or
                          [('all', rotation, default_artifact)])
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
        sys.exit(0)

    print(f"\n📋 Всего задач: {len(tasks)}")
    if do_md:
        print(f"   Постобработка: {'вкл' if clean_regex else 'выкл'}")
        print(f"   OCR: {resolve_actual_engine(ocr_engine) or ocr_engine}")
        print(f"   Smart OCR: {'вкл' if smart_ocr else 'выкл'}")
        print(f"   Интерактивное обучение: {'вкл' if learn_mode else 'выкл'}")
        print(f"   Автообучение из исходников: {'вкл' if auto_source else 'выкл'}")
        print(f"   Препроцессинг для Tesseract: "
              f"{'вкл' if args.preprocess_tesseract else 'выкл (по умолчанию)'}")
    print(f"   Потоков: {args.threads}")
    print(f"   Кэш: {'выкл' if args.no_cache else 'вкл'}")

    if not args.auto:
        if not ask_yes_no("\n▶️  Начать? (д/н, Enter=д): ", True):
            print("❌ Отменено.")
            sys.exit(0)

    cache_conn = None
    use_cache = not args.no_cache
    if use_cache:
        try:
            cache_conn = init_cache_db()
            print(f"💾 Кэш: {CACHE_DB_NAME}")
        except Exception as e:
            print(f"⚠️  Кэш: {e}")
            use_cache = False
    else:
        print("💾 Кэш отключён")

    corrections_conn = None
    try:
        corrections_conn = init_corrections_db()
        cnt = len(load_corrections(conn=corrections_conn))
        print(f"📚 База исправлений: {CORRECTIONS_DB_NAME} ({cnt} записей)")
    except Exception as e:
        print(f"⚠️  База исправлений: {e}")

    # В режиме обучения — последовательно
    effective_threads = 1 if (learn_mode and len(tasks) > 1) else args.threads
    if learn_mode and len(tasks) > 1:
        print("ℹ️  Режим обучения: потоки=1 (последовательно)")

    print(f"\n🔄 Обработка {len(tasks)} документов в "
          f"{effective_threads} потоков...\n")
    success_count = 0
    cache_hits = 0

    task_args = [
        (task, dpi, quality, grayscale, ocr_engine, clean_regex,
         cache_conn, use_cache, args.no_preprocess, rules,
         args.ocr_lang, smart_ocr, corrections_conn, learn_mode,
         args.preprocess_tesseract, auto_source, print)
        for task in tasks
    ]

    with ThreadPoolExecutor(max_workers=effective_threads) as executor:
        futures = {executor.submit(process_single_task, *targs): targs[0]
                   for targs in task_args}
        for idx, future in enumerate(as_completed(futures), 1):
            task = futures[future]
            ttype, wm, f, _, _ = task
            try:
                ok, _, fname, message = future.result()
                status = "✅" if ok else "❌"
                print(f"[{idx}/{len(tasks)}] {status} {fname} — {message}")
                if ok:
                    success_count += 1
                    if message == "из кэша":
                        cache_hits += 1
            except Exception as e:
                print(f"[{idx}/{len(tasks)}] ❌ {f.name}: {e}")

    if cache_conn:
        cache_conn.close()
    if corrections_conn:
        corrections_conn.close()

    print(f"\nГотово! Успешно: {success_count} из {len(tasks)}")
    if cache_hits > 0:
        print(f"   ⏩ Из кэша: {cache_hits}")
    if not args.auto:
        input("\nНажмите Enter для выхода...")
    return 0 if success_count == len(tasks) else 1


if __name__ == "__main__":
    sys.exit(main())
