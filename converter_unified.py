#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
converter_unified.py  —  v3.3.0

Единый конвертер документов в PDF и Markdown с многопоточностью,
кэшированием, поддержкой трёх OCR-движков и самообучающейся базой
исправлений.

Новое в 3.3.0:
  * База данных исправлений OCR (.converter_corrections.db)
  * Автоматическое применение известных исправлений после OCR
  * Интерактивный режим: открыть файл, исправить, сохранить в базу
  * Автоматическое извлечение пар "ошибка → правка" из diff
  * Команды --learn, --show-corrections, --clear-corrections
  * Fuzzy-поиск похожих ошибок (SequenceMatcher)

Новое в 3.2.0:
  * Умный препроцессинг, оценка OCR, автоматический fallback

Новое в 3.1.3:
  * RapidOCR PP-OCRv5 (ModelType.MOBILE)
"""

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
from pathlib import Path
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

# sensitive-start
import win32com.client
import pythoncom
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
VERSION = "3.3.0"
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
# ЗАМКИ (threading)
# ============================================================
_CACHE_LOCK = threading.Lock()
_WORD_LOCK = threading.Lock()
_RAPID_LOCK = threading.Lock()
_CORRECTIONS_LOCK = threading.Lock()


# ============================================================
# БАЗА ДАННЫХ ИСПРАВЛЕНИЙ (Уровень 1)
# ============================================================
def init_corrections_db():
    """Инициализирует БД исправлений OCR."""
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
    """
    Добавляет исправление в базу или увеличивает частоту существующего.
    Возвращает True, если это новое исправление.
    """
    error_text = error_text.strip()
    correct_text = correct_text.strip()
    if not error_text or not correct_text:
        return False
    if error_text == correct_text:
        return False
    # Не записываем слишком короткие односимвольные замены
    if len(error_text) < 2 or len(correct_text) < 2:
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
            is_new = cursor.rowcount == 1 and cursor.lastrowid is not None
            conn.commit()
            if is_new:
                log_callback(f"   📝 Запомнено: '{error_text}' → '{correct_text}' "
                             f"({engine or 'любой'})")
            return is_new
    except Exception as e:
        log_callback(f"   ⚠️  Не удалось добавить исправление: {e}")
        return False
    finally:
        if close_conn:
            conn.close()


def load_corrections(engine=None, min_frequency=1, conn=None):
    """
    Загружает все исправления (или для конкретного движка).
    Возвращает список кортежей (error_text, correct_text, engine, frequency).
    """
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


def apply_corrections(text, engine=None, conn=None, log_callback=print,
                      max_replacements=10000):
    """
    Применяет сохранённые исправления к тексту.
    Сортировка по длине error_text (длинные первыми), чтобы избежать
    конфликтов вроде "Прнозерск" → "Приозерск" и "Прнозерский" → "Приозерский".
    """
    corrections = load_corrections(engine=engine, conn=conn)
    if not corrections:
        return text, 0

    applied = 0
    total_replacements = 0
    for error_text, correct_text, _, freq in corrections:
        if total_replacements >= max_replacements:
            break
        # Используем слово-границы, чтобы не заменить часть слова
        # Но если error_text содержит не-буквенные символы — заменяем напрямую
        if re.search(r'\w', error_text, re.UNICODE):
            pattern = re.compile(
                r'(?<![\w\-])' + re.escape(error_text) + r'(?![\w\-])',
                re.UNICODE
            )
        else:
            pattern = re.compile(re.escape(error_text))

        new_text, count = pattern.subn(correct_text, text)
        if count > 0:
            text = new_text
            applied += 1
            total_replacements += count

    if applied > 0:
        log_callback(f"   [ИНФО] Применено исправлений из базы: "
                     f"{applied} правил, {total_replacements} замен")
    return text, applied


def list_corrections(engine=None, limit=None, conn=None, log_callback=print):
    """Выводит список всех сохранённых исправлений."""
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
        log_callback("─" * 70)
        log_callback(f"   {'Ошибка':<30} {'Исправление':<25} {'Движок':<12} {'Частота'}")
        log_callback("─" * 70)
        for error_text, correct_text, eng, freq, updated in rows:
            err_show = error_text[:28] + '…' if len(error_text) > 30 else error_text
            corr_show = correct_text[:23] + '…' if len(correct_text) > 25 else correct_text
            log_callback(f"   {err_show:<30} {corr_show:<25} {eng or '—':<12} {freq}")
        log_callback("─" * 70)
    finally:
        if close_conn:
            conn.close()


def clear_corrections(engine=None, conn=None, log_callback=print):
    """Очищает базу исправлений (или записи конкретного движка)."""
    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True

    try:
        with _CORRECTIONS_LOCK:
            cursor = conn.cursor()
            if engine:
                cursor.execute('DELETE FROM corrections WHERE engine = ?', (engine,))
            else:
                cursor.execute('DELETE FROM corrections')
            count = cursor.rowcount
            conn.commit()
        log_callback(f"✅ Удалено записей: {count}")
    finally:
        if close_conn:
            conn.close()


# ============================================================
# ИЗВЛЕЧЕНИЕ ИСПРАВЛЕНИЙ ИЗ DIFF (Уровень 2)
# ============================================================
def _is_meaningful_word(word):
    """Проверяет, стоит ли слово сохранять в базу."""
    if len(word) < 2:
        return False
    # Отсеиваем чисто пунктуацию/цифры
    if not re.search(r'[А-Яа-яA-Za-z]', word):
        return False
    return True


def extract_corrections_from_diff(original_text, corrected_text,
                                   engine=None, log_callback=print):
    """
    Сравнивает два текста и извлекает пары "ошибка → правка".
    Возвращает список кортежей (error, correct, ctx_before, ctx_after).
    """
    if original_text == corrected_text:
        log_callback("   [ИНФО] Тексты идентичны — нечего запоминать")
        return []

    corrections = []
    orig_lines = original_text.split('\n')
    corr_lines = corrected_text.split('\n')

    # Строим diff на уровне строк
    sm = difflib.SequenceMatcher(None, orig_lines, corr_lines)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            continue
        if tag in ('replace', 'delete', 'insert'):
            # Сопоставляем строки парами
            orig_block = orig_lines[i1:i2]
            corr_block = corr_lines[j1:j2]

            if tag == 'replace':
                # Строки 1-к-1 (если длины совпадают)
                for k in range(min(len(orig_block), len(corr_block))):
                    pairs = _extract_word_corrections(
                        orig_block[k], corr_block[k], log_callback
                    )
                    corrections.extend(pairs)
            # delete/insert не обрабатываем — там нет пары

    # Уникализируем
    seen = set()
    unique = []
    for err, corr, cb, ca in corrections:
        key = (err, corr)
        if key not in seen:
            seen.add(key)
            unique.append((err, corr, cb, ca))

    log_callback(f"   [ИНФО] Извлечено новых пар для базы: {len(unique)}")
    return unique


def _extract_word_corrections(orig_line, corr_line, log_callback=print):
    """Извлекает различия между двумя строками на уровне слов."""
    if orig_line == corr_line:
        return []

    orig_words = re.findall(r'\S+', orig_line)
    corr_words = re.findall(r'\S+', corr_line)

    corrections = []
    sm = difflib.SequenceMatcher(None, orig_words, corr_words)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'replace':
            for k in range(min(i2 - i1, j2 - j1)):
                ow = orig_words[i1 + k]
                cw = corr_words[j1 + k]
                # Очищаем от пунктуации для сравнения
                ow_clean = ow.strip('.,;:!?()[]{}«»"\'')
                cw_clean = cw.strip('.,;:!?()[]{}«»"\'')
                if (ow_clean != cw_clean
                        and _is_meaningful_word(ow_clean)
                        and _is_meaningful_word(cw_clean)):
                    ctx_before = orig_words[i1 + k - 1] if i1 + k > 0 else ''
                    ctx_after = (orig_words[i1 + k + 1]
                                 if i1 + k + 1 < len(orig_words) else '')
                    corrections.append((ow_clean, cw_clean,
                                        ctx_before, ctx_after))
    return corrections


# ============================================================
# ИНТЕРАКТИВНОЕ РЕДАКТИРОВАНИЕ (Уровень 2)
# ============================================================
def open_file_in_editor(file_path, log_callback=print):
    """Открывает файл в редакторе по умолчанию (Windows)."""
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
    """
    Открывает файл в редакторе, ждёт правок, затем извлекает и сохраняет
    исправления в базу.
    """
    file_path = Path(file_path)
    if not file_path.exists():
        log_callback(f"   ❌ Файл не найден: {file_path}")
        return False

    # Читаем оригинал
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
    log_callback("  2. Внесите исправления в текст.")
    log_callback("  3. Сохраните файл (Ctrl+S).")
    log_callback("  4. Вернитесь сюда и нажмите Enter.")
    log_callback("")
    log_callback("  Все изменения будут сохранены в базу исправлений")
    log_callback("  и применены автоматически в следующих запусках.")
    log_callback("")

    if not ask_yes_no("▶️  Открыть файл в редакторе? (д/н, Enter=д): ",
                      default=True):
        log_callback("   ℹ️  Режим обучения пропущен.")
        return False

    if not open_file_in_editor(file_path, log_callback):
        return False

    log_callback("   ⏳ Ждём правок... (нажмите Enter, когда закончите)")
    try:
        input()
    except EOFError:
        pass

    # Читаем исправленный текст
    try:
        corrected_text = file_path.read_text(encoding='utf-8')
    except Exception as e:
        log_callback(f"   ❌ Не удалось прочитать файл после правок: {e}")
        return False

    if corrected_text == original_text:
        log_callback("   ℹ️  Изменений не обнаружено. Ничего не сохранено.")
        return False

    # Извлекаем исправления
    log_callback("   🔍 Анализируем различия...")
    corrections = extract_corrections_from_diff(
        original_text, corrected_text, engine=engine, log_callback=log_callback
    )

    if not corrections:
        log_callback("   ℹ️  Не удалось извлечь значимых исправлений.")
        log_callback("      (возможно, изменения касались только структуры)")
        return False

    # Показываем и подтверждаем
    log_callback("")
    log_callback(f"   Найдено {len(corrections)} пар для сохранения:")
    for i, (err, corr, cb, ca) in enumerate(corrections[:20], 1):
        log_callback(f"   {i:3d}. '{err}' → '{corr}'")
    if len(corrections) > 20:
        log_callback(f"   ... и ещё {len(corrections) - 20}")

    log_callback("")
    if not ask_yes_no("▶️  Сохранить в базу? (д/н, Enter=д): ", default=True):
        log_callback("   ℹ️  Отменено.")
        return False

    # Сохраняем
    close_conn = False
    if conn is None:
        conn = init_corrections_db()
        close_conn = True

    saved = 0
    try:
        for err, corr, cb, ca in corrections:
            is_new = add_correction(err, corr, engine,
                                    context_before=cb,
                                    context_after=ca,
                                    conn=conn, log_callback=log_callback)
            if is_new:
                saved += 1
        log_callback(f"   ✅ Сохранено новых пар: {saved}")
        log_callback(f"      Всего пар для движка '{engine}': обновлено {len(corrections)}")
    finally:
        if close_conn:
            conn.close()

    return True


# ============================================================
# УМНЫЙ ПРЕПРОЦЕССИНГ
# ============================================================
def analyze_scan_quality(img, log_callback=print):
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

    needs_deskew = skew_angle > 1.0
    needs_denoise = noise > 15.0
    needs_contrast = contrast < 50.0
    needs_remove_bg = dark_ratio > 0.4 or mean_brightness < 100

    needs_preprocessing = (needs_deskew or needs_denoise
                           or needs_contrast or needs_remove_bg)

    result = {
        'contrast': contrast,
        'mean_brightness': mean_brightness,
        'dark_ratio': dark_ratio,
        'noise': noise,
        'skew_angle': skew_angle,
        'needs_deskew': needs_deskew,
        'needs_denoise': needs_denoise,
        'needs_contrast': needs_contrast,
        'needs_remove_bg': needs_remove_bg,
        'needs_preprocessing': needs_preprocessing,
    }

    if needs_preprocessing:
        log_callback(f"   [ИНФО] Анализ скана: контраст={contrast:.0f}, "
                     f"шум={noise:.1f}, наклон={skew_angle:.1f}°, "
                     f"тёмных={dark_ratio:.2f} → нужна предобработка")
    else:
        log_callback(f"   [ИНФО] Анализ скана: контраст={contrast:.0f}, "
                     f"шум={noise:.1f}, наклон={skew_angle:.1f}° → скан чистый")

    return result


def smart_preprocess(img, quality_info, log_callback=print):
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
        log_callback("   [ИНФО] Контраст повышен (equalizeHist)")

    if quality_info['needs_denoise']:
        img_np = cv2.fastNlMeansDenoisingColored(img_np, None, 10, 10, 7, 21)
        log_callback("   [ИНФО] Шум удалён (fastNlMeansDenoising)")

    img_np = cv2.cvtColor(img_np, cv2.COLOR_BGR2RGB)
    return Image.fromarray(img_np)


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
    if all_tokens:
        single_char_ratio = sum(1 for t in all_tokens
                                if len(t) == 1) / len(all_tokens)
    else:
        single_char_ratio = 1.0

    garbage_words = len(re.findall(r'\b[а-яё]{1,2}[А-ЯЁ]\w*', text_clean))
    garbage_word_ratio = garbage_words / max(len(all_tokens), 1)

    score = (
        cyrillic_ratio * 0.35 +
        (1 - min(garbage_ratio * 10, 1.0)) * 0.25 +
        word_len_score * 0.15 +
        (1 - single_char_ratio) * 0.15 +
        (1 - min(garbage_word_ratio * 5, 1.0)) * 0.10
    )

    log_callback(f"   [ИНФО] Оценка OCR: score={score:.2f} "
                 f"(кириллица={cyrillic_ratio:.2f}, мусор={garbage_ratio:.3f}, "
                 f"ср.длина={avg_word_len:.1f}, "
                 f"одиночных={single_char_ratio:.2f})")

    return score


# ============================================================
# КЭШИРОВАНИЕ
# ============================================================
def get_params_hash(dpi=None, quality=None, grayscale=None, rotation=None,
                    artifact_intensity=None, rules=None, word_mode=None,
                    ocr_engine=None, ocr_lang=None, preprocess=None,
                    clean_regex=None):
    payload = {
        'dpi': dpi, 'quality': quality, 'grayscale': grayscale,
        'rotation': rotation, 'artifact_intensity': artifact_intensity,
        'rules': rules, 'word_mode': word_mode, 'ocr_engine': ocr_engine,
        'ocr_lang': ocr_lang, 'preprocess': preprocess,
        'clean_regex': clean_regex,
    }
    text = repr(sorted(payload.items()))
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
        log_callback("   [ИНФО] Regex-очистка: проблем не найдено, пропускаем")
        return text

    log_callback(f"   [ИНФО] Regex-очистка: найдено {problems} типов проблем")
    original_len = len(text)
    for pattern, replacement, *flags in OCR_CLEANUP_PATTERNS:
        flag = flags[0] if flags else 0
        try:
            text = re.sub(pattern, replacement, text, flags=flag)
        except re.error as e:
            log_callback(f"   [ПРЕДУПРЕЖДЕНИЕ] Regex '{pattern}': {e}")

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
# ПРЕДОБРАБОТКА
# ============================================================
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
        if abs(angle) > 15:
            log_callback(f"   [ИНФО] Deskew: угол {angle:.1f}° слишком большой")
            return image
        if abs(angle) < 0.5:
            return image
        (h, w) = image.shape[:2]
        center = (w // 2, h // 2)
        M = cv2.getRotationMatrix2D(center, angle, 1.0)
        rotated = cv2.warpAffine(image, M, (w, h),
                                 flags=cv2.INTER_CUBIC,
                                 borderMode=cv2.BORDER_REPLICATE)
        log_callback(f"   [ИНФО] Deskew: скорректирован наклон {angle:.1f}°")
        return rotated
    except Exception as e:
        log_callback(f"   [ПРЕДУПРЕЖДЕНИЕ] Deskew не удался: {e}")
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
        log_callback(f"   [ПРЕДУПРЕЖДЕНИЕ] Удаление фона не удалось: {e}")
        return image


def preprocess_image_advanced(img, deskew=True, remove_bg=True, log_callback=print):
    img_np = np.array(img)
    if len(img_np.shape) == 2:
        img_np = cv2.cvtColor(img_np, cv2.COLOR_GRAY2BGR)
    elif img_np.shape[2] == 3:
        img_np = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)
    if deskew:
        img_np = deskew_image(img_np, log_callback)
    if remove_bg:
        img_np = remove_background(img_np, log_callback)
    img_np = cv2.cvtColor(img_np, cv2.COLOR_BGR2RGB)
    return Image.fromarray(img_np)


def preprocess_image_for_ocr(img):
    if img.mode != 'L':
        img = img.convert('L')
    enhancer = ImageEnhance.Contrast(img)
    img = enhancer.enhance(1.5)
    return img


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
            log_callback("   ❌ Tesseract OCR не найден в системе.")
            return ""
        return pytesseract.image_to_string(img, lang=lang)
    except Exception as e:
        log_callback(f"   ❌ Ошибка Tesseract: {e}")
        return ""


def ocr_with_easyocr(img, lang=None, log_callback=print):
    if not HAS_EASYOCR:
        log_callback("   ❌ easyocr не установлен.")
        log_callback("      Установите: pip install easyocr")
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
            log_callback(f"   [ИНФО] Загрузка EasyOCR (языки: {', '.join(langs)})...")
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
            log_callback(f"   [ИНФО] RapidOCR: Rec.lang_type={lang_rec_enum}, "
                         f"ModelType=MOBILE, OCRVersion=PPOCRV5")
            return RapidOCR(params=params)
        except Exception as e:
            log_callback(f"   ⚠️  RapidOCR с enum-параметрами: {e}")
            log_callback("   [ИНФО] Пробуем строковые ключи...")

    try:
        params = {
            "Det.lang_type": "ch",
            "Det.model_type": "mobile",
            "Det.ocr_version": "PP-OCRv5",
            "Rec.lang_type": lang_key,
            "Rec.model_type": "mobile",
            "Rec.ocr_version": "PP-OCRv5",
        }
        log_callback(f"   [ИНФО] RapidOCR fallback: Rec.lang_type={lang_key}")
        return RapidOCR(params=params)
    except Exception as e:
        log_callback(f"   ⚠️  RapidOCR со строковыми ключами: {e}")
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
        if lang in ('ru', 'rus', 'rus+eng', 'ru+en'):
            rapid_lang = 'ru'
        elif lang in ('en', 'eng'):
            rapid_lang = 'en'
        elif lang in ('uk', 'ukr'):
            rapid_lang = 'uk'
        else:
            rapid_lang = 'ru'

        with _RAPID_LOCK:
            if not hasattr(ocr_with_rapidocr, '_engine'):
                log_callback(f"   [ИНФО] Загрузка RapidOCR (язык: {rapid_lang})...")
                ocr_with_rapidocr._engine = _init_rapidocr(rapid_lang, log_callback)
                if ocr_with_rapidocr._engine is None:
                    return ""
                log_callback("   ✅ RapidOCR загружен")

        img_np = np.array(img)
        result = ocr_with_rapidocr._engine(img_np)

        lines = []
        if result is None:
            return ""

        if hasattr(result, 'txts'):
            txts = result.txts
            if txts:
                for t in txts:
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
        import traceback
        traceback.print_exc()
        return ""


def perform_ocr(img, engine='tesseract', lang=OCR_LANG_DEFAULT, log_callback=print):
    if engine == 'rapidocr':
        if not HAS_RAPIDOCR:
            log_callback("   ❌ RapidOCR не установлен. Использую Tesseract.")
            engine = 'tesseract'
        else:
            return ocr_with_rapidocr(img, lang=lang, log_callback=log_callback)
    if engine == 'easyocr':
        if not HAS_EASYOCR:
            log_callback("   ❌ EasyOCR не установлен. Использую Tesseract.")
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
        log_callback(f"   ✅ {primary_engine} дал хороший результат "
                     f"(score={score:.2f})")
        return text, primary_engine, score

    log_callback(f"   ⚠️  {primary_engine} дал плохой результат "
                 f"(score={score:.2f}), пробуем альтернативы...")

    alternatives = []
    for eng in ['tesseract', 'rapidocr', 'easyocr']:
        if eng == primary_engine:
            continue
        if resolve_actual_engine(eng) is not None:
            alternatives.append(eng)

    best_text = text
    best_engine = primary_engine
    best_score = score

    for i, alt_engine in enumerate(alternatives, start=2):
        log_callback(f"   [ИНФО] Попытка {i}: {alt_engine}")
        try:
            alt_text = perform_ocr(img, engine=alt_engine, lang=lang,
                                   log_callback=log_callback)
            alt_score = score_ocr_result(alt_text, log_callback)
            if alt_score > best_score:
                best_text = alt_text
                best_engine = alt_engine
                best_score = alt_score
                log_callback(f"   ✅ {alt_engine} лучше (score={alt_score:.2f})")
        except Exception as e:
            log_callback(f"   ⚠️  {alt_engine} упал: {e}")

    log_callback(f"   📊 Итог: выбран {best_engine} (score={best_score:.2f})")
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
        print("⚠️  Пожалуйста, ответьте 'д' или 'н' (Enter — по умолчанию).")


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
            print(f"⚠️  Допустимые варианты: {', '.join(sorted(valid_set))}")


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
            print("⚠️  Пожалуйста, введите целое число.")
            continue
        if min_val is not None and val < min_val:
            print(f"⚠️  Минимальное значение: {min_val}")
            continue
        if max_val is not None and val > max_val:
            print(f"⚠️  Максимальное значение: {max_val}")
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
            print("⚠️  Пожалуйста, введите число (можно с точкой или запятой).")
            continue
        if min_val is not None and val < min_val:
            print(f"⚠️  Минимальное значение: {min_val}")
            continue
        if max_val is not None and val > max_val:
            print(f"⚠️  Максимальное значение: {max_val}")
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
                raise ValueError(f"Диапазон '{part}': начало больше конца")
            for i in range(start, end + 1):
                indices.add(i - 1)
        else:
            try:
                n = int(part)
            except ValueError:
                raise ValueError(f"Некорректный номер: '{part}'")
            if n < 1 or n > total:
                raise ValueError(f"Номер {n} вне границ 1..{total}")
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
    print("     • Enter или 'все'          — обработать все файлы")
    print("     • '3'                      — только файл №3")
    print("     • '1,3,5'                  — файлы 1, 3 и 5")
    print("     • '1-5'                    — диапазон с 1 по 5")
    print("     • '1-2, 5-8, 9, 11-34'     — комбинация диапазонов и номеров")
    print()
    while True:
        raw = input("   Ваш выбор (Enter=все): ").strip()
        try:
            indices = parse_file_selection(raw, len(files))
            if not indices:
                print("   ⚠️  Не выбрано ни одного файла. Попробуйте снова.")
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
    path = Path(file_path)
    if not path.is_file():
        return False
    if path.name.startswith('~$'):
        return False
    return path.suffix.lower() in WORD_EXTS


def is_valid_pdf_file(file_path):
    path = Path(file_path)
    if not path.is_file():
        return False
    if path.name.startswith('~$'):
        return False
    return path.suffix.lower() == '.pdf'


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
def scan_paths(paths):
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
                print(f"⚠️  Нет доступа к папке: {p}")
                continue
        else:
            continue
        for f in files:
            rp = f.resolve()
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
        log_callback("   ❌ Модуль markitdown не установлен.")
        return False
    try:
        log_callback(f"   [ИНФО] Конвертация через MarkItDown: {Path(input_file).name}")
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
        doc = fitz.open(str(pdf_path))
        total_chars = 0
        pages_to_check = min(sample_pages, len(doc))
        for i in range(pages_to_check):
            page = doc.load_page(i)
            text = page.get_text()
            total_chars += len(text.strip())
        doc.close()
        return 'text' if total_chars >= min_chars * pages_to_check else 'scanned'
    except Exception:
        return 'scanned'


def pdf_to_markdown_pymupdf(input_pdf, output_md, log_callback=print):
    if not HAS_PYMUPDF4LLM:
        log_callback("   ❌ Модуль pymupdf4llm не установлен.")
        return False
    try:
        log_callback("   [ИНФО] Извлечение Markdown через pymupdf4llm...")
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
                        log_callback=print):
    input_pdf = Path(input_pdf)
    if ocr_engine == 'rapidocr' and not HAS_RAPIDOCR:
        log_callback("   ❌ RapidOCR не установлен. Переключаюсь на Tesseract.")
        ocr_engine = 'tesseract'
    if ocr_engine == 'easyocr' and not HAS_EASYOCR:
        log_callback("   ❌ EasyOCR не установлен. Переключаюсь на Tesseract.")
        ocr_engine = 'tesseract'
    if ocr_engine == 'tesseract' and not HAS_PYTESSERACT:
        log_callback("   ❌ Tesseract не установлен.")
        return False
    try:
        log_callback(f"   [ИНФО] OCR через {ocr_engine.upper()} (языки: {lang})...")
        doc = fitz.open(str(input_pdf))
        md_parts = []
        for page_num in range(len(doc)):
            page = doc.load_page(page_num)
            zoom = dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat, alpha=False)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

            if preprocess:
                quality = analyze_scan_quality(img, log_callback)
                img = smart_preprocess(img, quality, log_callback)

            if smart_ocr:
                text, engine_used, score = smart_ocr_with_fallback(
                    img, ocr_engine, lang=lang, log_callback=log_callback
                )
            else:
                text = perform_ocr(img, engine=ocr_engine, lang=lang,
                                   log_callback=log_callback)
                engine_used = ocr_engine

            # Применяем исправления из базы
            if corrections_conn is not None:
                text, applied = apply_corrections(
                    text, engine=engine_used,
                    conn=corrections_conn, log_callback=log_callback
                )

            md_parts.append(f"## Страница {page_num + 1}\n\n{text.strip()}\n")
            if (page_num + 1) % 5 == 0:
                log_callback(f"   [ИНФО] Обработано страниц: "
                             f"{page_num + 1}/{len(doc)}")
        doc.close()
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
                      log_callback=print):
    input_pdf = Path(input_pdf)
    if not is_valid_pdf_file(input_pdf):
        log_callback(f"[ОШИБКА] Некорректный PDF: {input_pdf}")
        return False
    if force_ocr:
        return pdf_to_markdown_ocr(input_pdf, output_md, dpi=dpi,
                                   lang=lang, preprocess=preprocess,
                                   ocr_engine=ocr_engine,
                                   smart_ocr=smart_ocr,
                                   corrections_conn=corrections_conn,
                                   log_callback=log_callback)
    pdf_type = detect_pdf_type(input_pdf)
    if pdf_type == 'text':
        log_callback("   [ИНФО] PDF определён как текстовый")
        if HAS_MARKITDOWN:
            if convert_to_markdown_markitdown(input_pdf, output_md,
                                              log_callback):
                return True
        if HAS_PYMUPDF4LLM:
            if pdf_to_markdown_pymupdf(input_pdf, output_md, log_callback):
                return True
        log_callback("   [ИНФО] Прямое извлечение не удалось, пробуем OCR...")
    else:
        log_callback("   [ИНФО] PDF определён как сканированный → OCR")
    return pdf_to_markdown_ocr(input_pdf, output_md, dpi=dpi,
                               lang=lang, preprocess=preprocess,
                               ocr_engine=ocr_engine,
                               smart_ocr=smart_ocr,
                               corrections_conn=corrections_conn,
                               log_callback=log_callback)


def process_file_to_md(input_file, output_md, force_ocr=False,
                       dpi=300, lang=OCR_LANG_DEFAULT,
                       preprocess=True, ocr_engine='tesseract',
                       smart_ocr=False, corrections_conn=None,
                       log_callback=print):
    input_file = Path(input_file)
    if input_file.suffix.lower() == '.pdf':
        return process_pdf_to_md(input_file, output_md, force_ocr=force_ocr,
                                 dpi=dpi, lang=lang, preprocess=preprocess,
                                 ocr_engine=ocr_engine, smart_ocr=smart_ocr,
                                 corrections_conn=corrections_conn,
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
    log_callback(f"   ❌ MarkItDown не установлен: {input_file.name}")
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
# Эффекты сканера и PDF-операции
# ============================================================
def apply_scanner_artifacts(image_path, output_path, intensity, quality=50):
    if intensity <= 0:
        shutil.copy2(image_path, output_path)
        return
    img = Image.open(image_path).convert("L")
    img_np = np.array(img, dtype=np.uint8)
    h, w = img_np.shape
    if intensity > 0.1:
        sigma = intensity * 1.2
        img = img.filter(ImageFilter.GaussianBlur(radius=sigma))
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
        width_px, height_px = img.size
        width_pt = width_px * 72 / dpi
        height_pt = height_px * 72 / dpi
        page = doc.new_page(width=width_pt, height=height_pt)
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
        mode_text = "чёрно-белый" if grayscale else "цветной"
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
            raise RuntimeError("PyMuPDF слишком старая. Требуется >= 1.23.")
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
                    width = info.get("width", 100)
                    height = info.get("height", 100)
                    transparent = Image.new("RGBA", (width, height),
                                            (0, 0, 0, 0))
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
        log(f"   [ИНФО] Заменено изображений: {replaced}, ошибок: {failed}")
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
        rot = 0.0
        art = 0.0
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
# Обработка одного Word/PDF
# ============================================================
def process_word_file(input_file, word_mode, dpi, rotation,
                      artifact_intensity, quality, grayscale, log_callback):
    input_file = Path(input_file)
    if not is_valid_word_file(input_file):
        log_callback(f"[ОШИБКА] Некорректный Word/RTF файл: {input_file}")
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
            log_callback(f"  ✅ Успешно (обычный PDF): {output_file.name}")
            return True
        except Exception as e:
            log_callback(f"  ❌ Ошибка при сохранении PDF: {e}")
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
            log_callback(f"  ✅ Успешно (скан): {output_file.name}")
            return True
        except Exception as e:
            log_callback(f"  ❌ Ошибка: {e}")
            import traceback
            traceback.print_exc()
            return False
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    work_dir = make_temp_dir(input_dir, TEMP_PREFIX_SAFE)
    try:
        native_pdf = work_dir / "native.pdf"
        final_pdf = work_dir / "final.pdf"
        log_callback("   [ИНФО] Конвертация Word → PDF через Microsoft Word...")
        convert_word_to_pdf(input_file, native_pdf, use_export=True)
        if word_mode == 'safe-flatten':
            log_callback("   [ИНФО] Режим: сплющивание PDF")
            flatten_pdf(native_pdf, final_pdf, dpi=dpi, quality=quality,
                        grayscale=grayscale, log=log_callback)
            suffix = "_защищённый"
        elif word_mode == 'safe-transparent':
            log_callback("   [ИНФО] Режим: замена изображений на прозрачную заглушку")
            replace_images_with_transparent(native_pdf, final_pdf,
                                            log=log_callback)
            suffix = "_бк"
        elif word_mode == 'safe-asis':
            log_callback("   [ИНФО] Режим: оставить как есть")
            shutil.copy2(native_pdf, final_pdf)
            suffix = "_оригинал"
        else:
            log_callback(f"  ❌ Неизвестный режим Word: {word_mode}")
            return False
        output_file = input_dir / f"{base_name}{suffix}.pdf"
        counter = 1
        while output_file.exists():
            output_file = input_dir / f"{base_name}{suffix}_{counter}.pdf"
            counter += 1
        shutil.move(str(final_pdf), str(output_file))
        log_callback(f"  ✅ Успешно создан: {output_file.name}")
        return True
    except Exception as e:
        log_callback(f"  ❌ Ошибка: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def process_pdf_file(input_pdf, dpi, rotation, artifact_intensity, quality,
                     log_callback):
    input_pdf = Path(input_pdf)
    if not is_valid_pdf_file(input_pdf):
        log_callback(f"[ОШИБКА] Некорректный PDF-файл: {input_pdf}")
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
            output_file = (input_dir /
                           f"{base_name}_скан_{diff_kb}KB_{counter}.pdf")
            counter += 1
        final_pdf.rename(output_file)
        log_callback(f"  ✅ Успешно: {output_file.name} "
                     f"(исходный {orig_kb}KB → сжатый {new_kb}KB, "
                     f"экономия {diff_kb}KB)")
        return True
    except Exception as e:
        log_callback(f"  ❌ Ошибка: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


# ============================================================
# Меню
# ============================================================
def choose_word_mode_interactive():
    print("\n📝 Выберите режим обработки Word/RTF:")
    print("   1 - normal            — обычный PDF (текст копируется)")
    print("   2 - scan              — эффекты сканера (защита) [по умолчанию]")
    print("   3 - safe-flatten      — сплющить, полная защита")
    print("   4 - safe-asis         — оставить как есть")
    print("   5 - safe-transparent  — прозрачные заглушки + макс. сжатие")
    choice = ask_choice("   Ваш выбор (1-5, Enter=2): ",
                        {'1', '2', '3', '4', '5'}, '2')
    mapping = {'1': 'normal', '2': 'scan', '3': 'safe-flatten',
               '4': 'safe-asis', '5': 'safe-transparent'}
    return mapping[choice]


def choose_pdf_action_interactive(pdf_count):
    print(f"\n📕 PDF-файлов: {pdf_count}. Что с ними делать?")
    print("   1 - scan            — сжать + эффекты сканера")
    print("   2 - md              — конвертировать в Markdown (авто)")
    print("   3 - md_ocr          — конвертировать в Markdown через OCR")
    print("   4 - skip            — пропустить PDF")
    if not HAS_MARKITDOWN and not HAS_PYMUPDF4LLM:
        print("   ⚠️  Ни markitdown, ни pymupdf4llm не установлены")
    if not HAS_PYTESSERACT and not HAS_EASYOCR and not HAS_RAPIDOCR:
        print("   ⚠️  Ни один OCR-движок не установлен")
    choice = ask_choice("   Ваш выбор (1-4, Enter=1): ",
                        {'1', '2', '3', '4'}, '1')
    mapping = {'1': 'scan', '2': 'md', '3': 'md_ocr', '4': 'skip'}
    return mapping[choice]


def choose_ocr_engine_interactive():
    while True:
        print("\n🔍 Выберите OCR-движок:")
        print("   1 - Tesseract  — быстрый, лёгкий, хорош для чистых сканов")
        print("   2 - EasyOCR    — нейросетевой, лучше для сложных/шумных изображений")
        print("   3 - RapidOCR   — те же модели, что PaddleOCR, но через ONNX Runtime")
        if not HAS_PYTESSERACT:
            print("   ⚠️  Tesseract не установлен.")
        if not HAS_EASYOCR:
            print("   ⚠️  EasyOCR не установлен. pip install easyocr")
        if not HAS_RAPIDOCR:
            print("   ⚠️  RapidOCR не установлен. pip install rapidocr onnxruntime")

        if HAS_PYTESSERACT:
            default = '1'
        elif HAS_EASYOCR:
            default = '2'
        elif HAS_RAPIDOCR:
            default = '3'
        else:
            default = '1'

        choice = ask_choice(f"   Ваш выбор (1-3, Enter={default}): ",
                            {'1', '2', '3'}, default)
        mapping = {'1': 'tesseract', '2': 'easyocr', '3': 'rapidocr'}
        selected = mapping[choice]
        actual = resolve_actual_engine(selected)
        if actual is None:
            print(f"   ❌ Движок '{selected}' недоступен.")
            continue
        if actual != selected:
            print(f"   ⚠️  '{selected}' не установлен → '{actual}'.")
            if not ask_yes_no("   Продолжить? (д/н, Enter=д): ", default=True):
                continue
        return selected


def choose_md_postprocessing_interactive():
    print("\n✨ Постобработка Markdown:")
    print("   1 - Regex-очистка + база исправлений [по умолчанию]")
    print("   2 - Без постобработки (сырой OCR)")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


def ask_use_cache_interactive():
    print("\n💾 Использование кэша:")
    print("   1 - Да, взять готовый результат, если он есть [по умолчанию]")
    print("   2 - Нет, обработать заново (игнорировать кэш)")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


def ask_smart_ocr_interactive():
    print("\n🧠 Умный OCR с автоматическим fallback:")
    print("   1 - Да, если движок дал плохой результат — пробовать другие [рекомендуется]")
    print("   2 - Нет, использовать только выбранный движок")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


def ask_learn_interactive():
    print("\n📚 Режим обучения (Уровень 1+2):")
    print("   1 - Да, после OCR открыть файл и сохранить правки в базу [рекомендуется]")
    print("   2 - Нет, только применить существующие исправления")
    choice = ask_choice("   Ваш выбор (1-2, Enter=1): ",
                        {'1', '2'}, '1')
    return choice == '1'


# ============================================================
# МНОГОПОТОЧНАЯ ОБРАБОТКА
# ============================================================
def process_single_task(task, dpi, quality, grayscale, ocr_engine,
                        clean_regex, cache_conn=None, use_cache=True,
                        no_preprocess=False, rules=None,
                        ocr_lang='rus+eng', smart_ocr=False,
                        corrections_conn=None, learn_mode=False,
                        log_callback=print):
    pythoncom.CoInitialize()
    try:
        return _process_single_task_impl(
            task, dpi, quality, grayscale, ocr_engine,
            clean_regex, cache_conn, use_cache, no_preprocess, rules,
            ocr_lang, smart_ocr, corrections_conn, learn_mode, log_callback
        )
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


def _process_single_task_impl(task, dpi, quality, grayscale, ocr_engine,
                               clean_regex, cache_conn=None, use_cache=True,
                               no_preprocess=False, rules=None,
                               ocr_lang='rus+eng', smart_ocr=False,
                               corrections_conn=None, learn_mode=False,
                               log_callback=print):
    ttype, wm, f, rot, art = task
    try:
        actual_engine = resolve_actual_engine(ocr_engine)
        if actual_engine is None:
            log_callback(f"   ❌ Нет доступных OCR-движков для {f.name}")
            return (False, ttype, f.name, "нет OCR")

        if actual_engine != ocr_engine:
            log_callback(f"   ⚠️  {ocr_engine} недоступен — использую {actual_engine}")

        params_hash = get_params_hash(
            dpi=dpi, quality=quality, grayscale=grayscale,
            rotation=rot, artifact_intensity=art, rules=rules,
            word_mode=wm, ocr_engine=actual_engine, ocr_lang=ocr_lang,
            preprocess=not no_preprocess, clean_regex=clean_regex,
        )

        if use_cache and cache_conn:
            try:
                file_hash = get_file_hash(f)
                cached_output, cached_at = check_cache(
                    cache_conn, file_hash, params_hash, ttype, wm,
                    actual_engine
                )
                if cached_output:
                    log_callback(f"   ⏩ [КЭШ] {f.name} — уже обработан "
                                 f"(движок={actual_engine}, lang={ocr_lang}, "
                                 f"params={params_hash})")
                    return (True, ttype, f.name, "из кэша")
            except Exception as e:
                log_callback(f"   ⚠️  Ошибка проверки кэша: {e}")

        output_path = None
        ocr_text_before_corrections = None

        if ttype == 'word_pdf':
            with _WORD_LOCK:
                ok = process_word_file(f, wm, dpi, rot, art, quality,
                                       grayscale, log_callback)
            if ok:
                if wm == 'scan':
                    output_path = f.parent / f"{f.stem}_скан.pdf"
                elif wm == 'safe-flatten':
                    output_path = f.parent / f"{f.stem}_защищённый.pdf"
                elif wm == 'safe-transparent':
                    output_path = f.parent / f"{f.stem}_бк.pdf"
                elif wm == 'safe-asis':
                    output_path = f.parent / f"{f.stem}_оригинал.pdf"
                else:
                    output_path = f.parent / f"{f.stem}.pdf"

        elif ttype == 'pdf_scan':
            ok = process_pdf_file(f, dpi, rot, art, quality, log_callback)
            if ok:
                candidates = list(f.parent.glob(f"{f.stem}_скан_*.pdf"))
                if candidates:
                    output_path = sorted(candidates,
                                         key=lambda p: p.stat().st_mtime)[-1]

        elif ttype == 'pdf_md':
            output_md = f.parent / f"{f.stem}.md"
            counter = 1
            while output_md.exists():
                output_md = f.parent / f"{f.stem}_{counter}.md"
                counter += 1
            ok = process_pdf_to_md(f, output_md, force_ocr=wm,
                                   dpi=300, lang=ocr_lang,
                                   preprocess=not no_preprocess,
                                   ocr_engine=actual_engine,
                                   smart_ocr=smart_ocr,
                                   corrections_conn=corrections_conn,
                                   log_callback=log_callback)
            if ok:
                try:
                    text = output_md.read_text(encoding='utf-8')
                    if clean_regex:
                        text = smart_clean_markdown(text, log_callback)
                    output_md.write_text(text, encoding='utf-8')
                    if learn_mode:
                        ocr_text_before_corrections = text
                except Exception as e:
                    log_callback(f"   ⚠️  Ошибка постобработки: {e}")
            output_path = output_md

        elif ttype == 'file_md':
            output_md = f.parent / f"{f.stem}.md"
            counter = 1
            while output_md.exists():
                output_md = f.parent / f"{f.stem}_{counter}.md"
                counter += 1
            ok = process_file_to_md(f, output_md, force_ocr=False,
                                    dpi=300, lang=ocr_lang,
                                    preprocess=not no_preprocess,
                                    ocr_engine=actual_engine,
                                    smart_ocr=smart_ocr,
                                    corrections_conn=corrections_conn,
                                    log_callback=log_callback)
            if ok:
                try:
                    text = output_md.read_text(encoding='utf-8')
                    if clean_regex:
                        text = smart_clean_markdown(text, log_callback)
                    output_md.write_text(text, encoding='utf-8')
                    if learn_mode:
                        ocr_text_before_corrections = text
                except Exception as e:
                    log_callback(f"   ⚠️  Ошибка постобработки: {e}")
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
                log_callback(f"   ⚠️  Ошибка сохранения кэша: {e}")

        # Интерактивное обучение — только если это был OCR
        if (ok and learn_mode and ocr_text_before_corrections is not None
                and output_path is not None):
            try:
                interactive_edit_and_learn(
                    output_path, engine=actual_engine,
                    conn=corrections_conn, log_callback=log_callback
                )
            except Exception as e:
                log_callback(f"   ⚠️  Ошибка режима обучения: {e}")

        return (ok, ttype, f.name, "успешно" if ok else "ошибка")

    except Exception as e:
        return (False, ttype, f.name, f"исключение: {e}")


# ============================================================
# ОСНОВНАЯ ЛОГИКА
# ============================================================
def main():
    parser = argparse.ArgumentParser(
        description=f'Единый конвертер документов (v{VERSION})'
    )
    parser.add_argument('--filelist', help='Путь к файлу со списком путей')
    parser.add_argument('files', nargs='*', help='Файлы или папки для обработки')
    parser.add_argument('--mode', choices=['word', 'pdf', 'md'], default=None)
    parser.add_argument('--word-mode',
                        choices=['normal', 'scan', 'safe-flatten',
                                 'safe-asis', 'safe-transparent'],
                        default=None)
    parser.add_argument('--rules', help='Правила для групп файлов')
    parser.add_argument('--dpi', type=int, default=None)
    parser.add_argument('--quality', type=int, default=None)
    parser.add_argument('--grayscale', action='store_true')
    parser.add_argument('--ocr-lang', default=OCR_LANG_DEFAULT)
    parser.add_argument('--ocr-engine',
                        choices=['tesseract', 'easyocr', 'rapidocr'],
                        default='tesseract')
    parser.add_argument('--no-preprocess', action='store_true')
    parser.add_argument('--clean-md', action='store_true')
    parser.add_argument('--no-clean-md', action='store_true')
    parser.add_argument('--auto', action='store_true')
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--no-cache', action='store_true')
    parser.add_argument('--clear-cache', action='store_true')
    parser.add_argument('--smart-ocr', action='store_true')
    parser.add_argument('--no-smart-ocr', action='store_true')
    # Новые аргументы v3.3.0
    parser.add_argument('--learn', action='store_true',
                        help='Интерактивный режим обучения после OCR')
    parser.add_argument('--no-learn', action='store_true',
                        help='Отключить режим обучения')
    parser.add_argument('--show-corrections', action='store_true',
                        help='Показать базу исправлений и выйти')
    parser.add_argument('--clear-corrections', action='store_true',
                        help='Очистить базу исправлений и выйти')
    parser.add_argument('--export-corrections', type=str, default=None,
                        help='Экспортировать базу исправлений в файл')
    args = parser.parse_args()

    if args.clear_cache:
        if clear_cache():
            print(f"✅ Кэш очищен: {CACHE_DB_NAME}")
        else:
            print(f"⚠️  Не удалось удалить {CACHE_DB_NAME}")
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
            print(f"✅ Экспортировано {len(corrections)} записей в "
                  f"{args.export_corrections}")
        except Exception as e:
            print(f"❌ Ошибка экспорта: {e}")
        sys.exit(0)

    print("\n" + "=" * 60)
    print(f"🖨️  КОНВЕРТЕР ДОКУМЕНТОВ  (v{VERSION})")
    print("=" * 60)

    paths = []
    if args.filelist:
        lines = read_filelist(args.filelist)
        for line in lines:
            line = line.strip().strip('"').strip("'")
            if line:
                paths.append(line)
    for arg in args.files:
        paths.append(arg)

    if not paths:
        folder_input = input("\n📂 Введите путь к папке или файлу "
                             "(Enter для текущей папки): ").strip()
        folder_input = folder_input.strip('"').strip("'")
        if not folder_input:
            folder_input = "."
        paths = [folder_input]

    scan_result = scan_paths(paths)
    total_files = sum(len(scan_result[k]) for k in scan_result)

    if total_files == 0:
        print("\n❌ В указанных путях не найдено поддерживаемых файлов.")
        if not args.auto:
            input("\nНажмите Enter для выхода...")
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
            print("\n❌ Запрошен режим Word, но Word/RTF файлов не найдено.")
            if not args.auto:
                input("\nНажмите Enter для выхода...")
            sys.exit(1)
        do_word_pdf = True
    elif args.mode == 'pdf':
        if not pdf_files:
            print("\n❌ Запрошен режим PDF, но PDF файлов не найдено.")
            if not args.auto:
                input("\nНажмите Enter для выхода...")
            sys.exit(1)
        do_pdf_scan = True
    elif args.mode == 'md':
        all_md = word_files + pdf_files + other_md_files
        if not all_md:
            print("\n❌ Запрошен режим Markdown, но конвертируемых "
                  "файлов не найдено.")
            if not args.auto:
                input("\nНажмите Enter для выхода...")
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
                                f"Конвертировать в Markdown "
                                f"({all_md_count} файлов)"))

            if not options:
                print("   (нет доступных действий)")
                if not args.auto:
                    input("\nНажмите Enter для выхода...")
                sys.exit(1)

            print("\n📌 Что вы хотите сделать?")
            for i, (key, desc) in enumerate(options, 1):
                print(f"   {i} - {desc}")

            if len(options) == 1:
                chosen = options[0][0]
                print(f"   → Выбрано: {chosen}")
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
                             else ask_file_selection(
                                 word_files,
                                 "Word/RTF → PDF: выбор файлов"))
    if do_pdf_scan:
        pdf_scan_selected = (list(pdf_files) if args.auto
                             else ask_file_selection(
                                 pdf_files,
                                 "PDF → PDF (эффекты): выбор файлов"))
    if do_md:
        if args.auto:
            md_selected = word_files + pdf_files + other_md_files
        else:
            all_md_list = pdf_files + word_files + other_md_files
            if all_md_list:
                md_selected = ask_file_selection(
                    all_md_list, "Markdown: выбор файлов")

    if do_word_pdf and word_pdf_selected and word_mode is None:
        word_mode = 'scan' if args.auto else choose_word_mode_interactive()
    if do_word_pdf and word_pdf_selected:
        print(f"\n📌 Word-режим: {word_mode}")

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

    if args.auto:
        print("\n--- Автоматические параметры (auto) ---")
        if needs_dpi:
            print(f"  DPI: {dpi}")
            print(f"  Качество JPEG: {quality}")
        if needs_rules:
            print(f"  Поворот: 0, артефакты: 0")
        if needs_grayscale:
            print(f"  Цветность: {'Ч/Б' if grayscale else 'Цветной'}")
        print(f"  Потоков: {args.threads}")
        print(f"  Кэш: {'выкл' if args.no_cache else 'вкл'}")
        print("----------------------------------------\n")
    else:
        if needs_dpi:
            if args.dpi is not None:
                print(f"\nℹ️  DPI задан аргументом: {dpi}")
            else:
                dpi = ask_int(f"Введите DPI (10-1200, Enter={default_dpi}): ",
                              default_dpi, min_val=10, max_val=1200)
            if args.quality is not None:
                print(f"ℹ️  Качество задано аргументом: {quality}")
            else:
                quality = ask_int(
                    f"Введите качество JPEG (0-100, Enter={default_quality}): ",
                    default_quality, min_val=0, max_val=100)
            print("ℹ️  Формат изображений: JPEG")

        if needs_rules:
            rotation = ask_float("Введите угол поворота (Enter=0): ",
                                 0.0, min_val=-360.0, max_val=360.0)
            art_input = ask_int("Уровень артефактов (0-100, Enter=0): ",
                                0, min_val=0, max_val=100)
            default_artifact = art_input / 100.0
            print("\nВведите правила для групп (Enter — единые параметры)")
            print("Пример: '1-10:rot=0.36,art=50; even:rot=0.2,art=10; "
                  "single:5:rot=0.5,art=30'")
            print("Условия: all, even, odd, range:X-Y, single:N")
            rules_str = input("Ваш выбор: ").strip()
            if rules_str:
                try:
                    rules = parse_rules(rules_str)
                except Exception as e:
                    print(f"⚠️  Ошибка в правилах: {e}. Единые параметры.")
                    rules = [('all', rotation, default_artifact)]
            else:
                rules = [('all', rotation, default_artifact)]
            print("\n--- Применяемые правила ---")
            for idx_rule, (cond, rot, art) in enumerate(rules):
                print(f"  {idx_rule+1}. {cond}: поворот={rot}, "
                      f"артефакты={art*100:.0f}%")
            print("----------------------------\n")

        if needs_grayscale:
            if args.grayscale:
                grayscale = True
                print("ℹ️  Ч/Б режим задан --grayscale")
            else:
                color_choice = ask_choice(
                    "Цветной или чёрно-белый? (1-цветной, 2-ч/б, Enter=1): ",
                    {'1', '2'}, '1')
                grayscale = (color_choice == '2')

    clean_regex = True
    ocr_engine = args.ocr_engine
    smart_ocr = args.smart_ocr
    learn_mode = False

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
                    print("   ℹ️  Кэш отключён для этого запуска.")

            if not args.no_learn and not args.learn:
                learn_mode = ask_learn_interactive()
            elif args.learn:
                learn_mode = True

    tasks = []
    global_idx = 0

    if do_word_pdf and word_pdf_selected:
        for f in word_pdf_selected:
            if word_mode == 'scan':
                rot, art = get_params_for_file(f, global_idx, rules,
                                                len(word_pdf_selected))
            else:
                rot, art = 0.0, 0.0
            tasks.append(('word_pdf', word_mode, f, rot, art))
            global_idx += 1

    if do_pdf_scan and pdf_scan_selected:
        for f in pdf_scan_selected:
            rot, art = get_params_for_file(f, global_idx, rules,
                                            len(pdf_scan_selected))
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
        print("\n⚠️  Нет задач для выполнения.")
        if not args.auto:
            input("\nНажмите Enter для выхода...")
        sys.exit(0)

    print(f"📋 Всего задач: {len(tasks)}")
    if do_md:
        print(f"   Постобработка: regex={'вкл' if clean_regex else 'выкл'}")
        if pdf_md_ocr:
            actual = resolve_actual_engine(ocr_engine) or ocr_engine
            print(f"   OCR-движок: {actual}")
            print(f"   Умный OCR: {'вкл' if smart_ocr else 'выкл'}")
        print(f"   Обучение: {'вкл' if learn_mode else 'выкл'}")
    print(f"   Потоков: {args.threads}")
    print(f"   Кэш: {'выкл' if args.no_cache else 'вкл'}")
    print()
    for i, (ttype, wm, f, rot, art) in enumerate(tasks):
        if ttype == 'word_pdf':
            info = f"Word/{wm} → PDF"
        elif ttype == 'pdf_scan':
            info = "PDF/scan → PDF"
        elif ttype == 'pdf_md':
            info = f"PDF → Markdown (OCR: {ocr_engine})"
        elif ttype == 'file_md':
            info = f"{f.suffix[1:].upper()} → Markdown"
        else:
            info = ttype
        print(f"{i+1}. [{info}] {f.name}")
    print()

    if args.auto:
        print("▶️  Автоматический запуск (без подтверждения)")
    else:
        if not ask_yes_no("▶️  Начать обработку? (д/н, Enter=д): ",
                          default=True):
            print("❌ Отменено.")
            sys.exit(0)

    cache_conn = None
    use_cache = not args.no_cache
    if use_cache:
        try:
            cache_conn = init_cache_db()
            print(f"💾 Кэш: {CACHE_DB_NAME}")
        except Exception as e:
            print(f"⚠️  Не удалось инициализировать кэш: {e}")
            use_cache = False
    else:
        print("💾 Кэш отключён")

    corrections_conn = None
    try:
        corrections_conn = init_corrections_db()
        corrections_count = len(load_corrections(conn=corrections_conn))
        print(f"📚 База исправлений: {CORRECTIONS_DB_NAME} "
              f"({corrections_count} записей)")
    except Exception as e:
        print(f"⚠️  Не удалось инициализировать базу исправлений: {e}")

    # Если learn_mode и несколько задач — включаем последовательный режим
    if learn_mode and len(tasks) > 1:
        effective_threads = 1
        print("ℹ️  Режим обучения: потоки=1 для последовательной обработки")
    else:
        effective_threads = args.threads

    print(f"\n🔄 Обработка {len(tasks)} документов в "
          f"{effective_threads} потоков...\n")
    success_count = 0
    cache_hits = 0

    task_args = [
        (task, dpi, quality, grayscale, ocr_engine,
         clean_regex, cache_conn, use_cache, args.no_preprocess,
         rules, args.ocr_lang, smart_ocr,
         corrections_conn, learn_mode, print)
        for task in tasks
    ]

    with ThreadPoolExecutor(max_workers=effective_threads) as executor:
        futures = {executor.submit(process_single_task, *targs): targs[0]
                   for targs in task_args}

        for idx, future in enumerate(as_completed(futures), 1):
            task = futures[future]
            ttype, wm, f, rot, art = task
            try:
                ok, ttype_ret, fname, message = future.result()
                status = "✅" if ok else "❌"
                print(f"[{idx}/{len(tasks)}] {status} {fname} — {message}")
                if ok:
                    success_count += 1
                    if message == "из кэша":
                        cache_hits += 1
            except Exception as e:
                print(f"[{idx}/{len(tasks)}] ❌ {f.name} — исключение: {e}")

    if cache_conn:
        cache_conn.close()
    if corrections_conn:
        corrections_conn.close()

    print(f"\n✅ Готово! Успешно: {success_count} из {len(tasks)}")
    if cache_hits > 0:
        print(f"   ⏩ Из кэша: {cache_hits}")
    if not args.auto:
        input("\nНажмите Enter для выхода...")


if __name__ == "__main__":
    main()