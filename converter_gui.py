#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
converter_gui.py — лёгкий графический интерфейс Converter Unified (tkinter/ttk).

Использует общую логику converter_unified.py без дублирования обработки.
По умолчанию выбран режим Word / Excel → PDF с эффектами сканера (scan).
"""

from dataclasses import dataclass
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import converter_unified as cu
import _rt_profile as _rtp
from operation_results import OperationResults


def _rt_slot_beta():
    return (0xD4, 0x3E, 0x62, 0x89, 0x51, 0xC0, 0xA7, 0x24)


DEFAULT_MODE = "word"
DEFAULT_WORD_MODE = "scan"

MODE_ITEMS = [
    (
        "word",
        "Word / Excel → PDF (скан)",
        "DOC/DOCX/RTF и XLS/XLSX/XLSM/XLSB через Microsoft Office (Windows)",
    ),
    (
        "pdf",
        "PDF → PDF с эффектами скана",
        "Растеризация PDF: DPI, JPEG, поворот, артефакты",
    ),
    (
        "compress",
        "Сжать PDF без потерь",
        "Оптимизация структуры (*_сжатый.pdf), текст сохранён",
    ),
    (
        "md",
        "Конвертировать в Markdown",
        "Word, PDF (текст + OCR сканов), HTML, TXT, EPUB",
    ),
    ("pdfdocx", "PDF → Word", "Текстовые PDF и сканы через локальный OCR"),
    ("pdfxlsx", "PDF → Excel", "Текстовые PDF и сканы; таблицы приблизительные"),
    ("image-convert", "Изменить формат изображения", "Преобразовать JPEG ↔ PNG пакетно"),
]

MODE_TITLES = {key: title for key, title, _ in MODE_ITEMS}

WORD_MODE_ITEMS = [
    ("scan", "scan — PDF с эффектами сканера (по умолчанию)"),
    ("normal", "normal — обычный PDF"),
    ("safe-flatten", "safe-flatten — сплющить страницы в растр"),
    ("safe-asis", "safe-asis — экспорт как есть (без метаданных)"),
    ("safe-transparent", "safe-transparent — прозрачные заглушки вместо фото"),
]

CATEGORY_LABELS = {
    "word": "Word/RTF",
    "excel": "Excel",
    "pdf": "PDF",
    "text": "TXT",
    "html": "HTML",
    "data": "Данные",
    "epub": "EPUB",
    "image": "JPEG/PNG",
}

CATEGORY_ORDER = ("word", "excel", "pdf", "image", "text", "html", "data", "epub")

SUPPORTED_EXTS_DISPLAY = (
    ".docx, .doc, .rtf, .xls, .xlsx, .xlsm, .xlsb, .pdf, .jpg, .jpeg, .png, .txt, .html, .htm, .csv, .json, .xml, .epub"
)

SUPPORTED_DIALOG_TYPES = [
    (
        "Поддерживаемые документы",
        "*.docx *.doc *.rtf *.xls *.xlsx *.xlsm *.xlsb *.pdf *.txt *.html *.htm *.csv *.json *.xml *.epub",
    ),
    ("Word / RTF", "*.docx *.doc *.rtf *.xls *.xlsx *.xlsm *.xlsb"),
    ("PDF", "*.pdf"),
    ("Текст и веб", "*.txt *.html *.htm *.csv *.json *.xml *.epub"),
    ("Все файлы", "*.*"),
]

CHECK_ON = "\u2611"   # ☑ (BMP — безопасен для Tcl/Tk 8.6)
CHECK_OFF = "\u2610"  # ☐ (BMP — безопасен для Tcl/Tk 8.6)

_ASTRAL_REPLACEMENTS = {
    "\U0001f4c1": "[Папка]",
    "\U0001f4c2": "[Папка]",
    "\U0001f4c4": "[Файл]",
    "\U0001f4be": "[Кэш]",
    "\U0001f504": "[>>]",
    "\U0001f4da": "[База]",
    "\U0001f4dd": "[*]",
    "\U0001f4ca": "[*]",
    "\U0001f680": "[>>]",
    "\U0001f4d5": "[PDF]",
    "\U0001f310": "[HTML]",
    "\U0001f4d6": "[EPUB]",
    "\U0001f5a8": "[*]",
    "\U0001f9e0": "[*]",
    "\U0001f4cc": "[*]",
    "\U0001f4cb": "[*]",
    "\U0001f4ed": "[*]",
    "\U0001f50d": "[*]",
}


def tk_safe(text):
    """Заменяет символы выше BMP (U+FFFF) для совместимости со всеми сборками Tcl/Tk."""
    s = str(text)
    if all(ord(ch) <= 0xFFFF for ch in s):
        return s
    out = []
    for ch in s:
        if ord(ch) <= 0xFFFF:
            out.append(ch)
        else:
            out.append(_ASTRAL_REPLACEMENTS.get(ch, ""))
    return "".join(out)


def clean_raw_path(raw):
    """Нормализует путь, не ломая имена файлов с апострофами и пробелами."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    candidate = Path(text)
    if not candidate.exists() and len(text) >= 2:
        if (text[0] == '"' and text[-1] == '"') or (text[0] == "'" and text[-1] == "'"):
            unquoted = text[1:-1].strip()
            if unquoted:
                text = unquoted
    return Path(os.path.normpath(text))


def _split_tcl_list(text):
    """Разбирает строку Tcl-списка вида '{C:/dir a/1.docx} C:/2.docx' без экземпляра Tk."""
    items = []
    buf = []
    in_brace = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and not in_brace and i + 1 < n and text[i + 1] in (" ", "\t", "{", "}"):
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "{":
            if in_brace > 0:
                buf.append(ch)
            in_brace += 1
            i += 1
            continue
        if ch == "}" and in_brace > 0:
            in_brace -= 1
            if in_brace > 0:
                buf.append(ch)
            elif buf or not items:
                items.append("".join(buf))
                buf = []
            i += 1
            continue
        if ch.isspace() and in_brace == 0:
            if buf:
                items.append("".join(buf))
                buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    if buf:
        items.append("".join(buf))
    return [item for item in items if item]


def split_dialog_paths(chosen, splitlist=None):
    """Безопасно преобразует результат filedialog.askopenfilenames в list[str]."""
    if not chosen:
        return []
    if isinstance(chosen, os.PathLike):
        text = str(chosen)
        return [text] if text else []
    if isinstance(chosen, str):
        stripped = chosen.strip()
        if not stripped:
            return []
        if Path(stripped).exists():
            return [stripped]
        if splitlist is not None:
            try:
                return [str(x) for x in splitlist(chosen) if str(x)]
            except Exception:
                pass
        return _split_tcl_list(stripped)
    return [str(x) for x in chosen if str(x)]


def format_file_size(num_bytes):
    """Форматирует размер файла в компактный русский вид."""
    size = max(0, int(num_bytes))
    if size < 1024:
        return f"{size} Б"
    for unit in ("КБ", "МБ", "ГБ"):
        size /= 1024.0
        if size < 1024.0 or unit == "ГБ":
            return f"{size:.0f} {unit}" if size >= 100 else f"{size:.1f} {unit}"
    return f"{num_bytes} Б"


def _path_key(path):
    try:
        return os.path.normcase(str(path.resolve()))
    except OSError:
        return os.path.normcase(os.path.abspath(str(path)))


def _common_dir(paths):
    """Общий родительский каталог для группы путей (или None)."""
    cleaned = [str(Path(item)) for item in paths if item]
    if not cleaned:
        return None
    try:
        return os.path.commonpath(cleaned)
    except ValueError:
        return None


def _image_output_dir_for(source, output_root, root_for_tree, keep_tree):
    """Каталог результата для одного изображения (с учётом -o и --keep-tree)."""
    if not output_root:
        return None
    out = Path(output_root)
    if not keep_tree or not root_for_tree:
        return out
    try:
        rel = Path(source).resolve().parent.relative_to(Path(root_for_tree).resolve())
    except (ValueError, OSError):
        return out
    return out / rel if str(rel) not in ("", ".") else out


@dataclass
class FileEntry:
    path: Path
    key: str
    category: str
    size_bytes: int
    explicit: bool
    location_label: str
    is_compressed_artifact: bool = False
    is_scan_artifact: bool = False
    checked: bool = True
    pdf_assessment: str = ""
    source_root: str = ""

    @property
    def name(self):
        return self.path.name


def is_entry_compatible(entry, mode):
    """Проверяет, подходит ли файл под выбранный режим обработки."""
    if mode == "word":
        return entry.category in ("word", "excel")
    if mode in ("image-compress", "image-convert"):
        return entry.category == "image"
    if mode in ("pdfdocx", "pdfxlsx"):
        return entry.category == "pdf"
    if mode == "pdf":
        return entry.category == "pdf" and (entry.explicit or not entry.is_scan_artifact)
    if mode == "compress":
        return entry.category == "pdf" and (
            entry.explicit or not entry.is_compressed_artifact
        )
    if mode == "md":
        return entry.category in CATEGORY_LABELS and entry.category != "excel" and (
            entry.explicit or not entry.is_scan_artifact
        )
    return False


def entry_status_label(entry, mode):
    """Короткая подпись статуса файла в таблице для активного режима."""
    if is_entry_compatible(entry, mode):
        status = "К обработке" if entry.checked else "Не отмечен"
        if mode in ("pdfdocx", "pdfxlsx") and entry.pdf_assessment:
            status += " · " + entry.pdf_assessment.split(';', 1)[0]
        return status
    if mode == "compress" and entry.is_compressed_artifact and not entry.explicit:
        return "Уже сжатый"
    if entry.category == "word" and mode in ("pdf", "compress"):
        return "Нужен Word → PDF"
    if entry.category == "pdf" and mode == "word":
        return "Нужен режим PDF"
    if entry.category == "image":
        return "Нужен режим изображений"
    return "Нужен Markdown"


def format_category_breakdown(entries):
    counts = {}
    for entry in entries:
        counts[entry.category] = counts.get(entry.category, 0) + 1
    parts = []
    for key in CATEGORY_ORDER:
        cnt = counts.get(key, 0)
        if cnt:
            parts.append(f"{CATEGORY_LABELS[key]}: {cnt}")
    return ", ".join(parts)


def suggest_mode_for_entries(entries, current_mode):
    """Подбирает подходящий режим, если отмеченные файлы несовместимы с текущим."""
    if not entries:
        return None
    cats = {e.category for e in entries}
    if cats <= {"word", "excel"} and current_mode != "word":
        return "word", MODE_TITLES["word"]
    if cats == {"image"} and current_mode not in ("image-compress", "image-convert"):
        return "image-convert", MODE_TITLES["image-convert"]
    if cats == {"pdf"}:
        if current_mode == "compress" and any(
            not e.is_compressed_artifact or e.explicit for e in entries
        ):
            return None
        if current_mode != "pdf":
            return "pdf", MODE_TITLES["pdf"]
    if current_mode != "md":
        return "md", MODE_TITLES["md"]
    return None


def scan_input_paths(raw_paths):
    """
    Сканирует список файлов/папок в потокобезопасном режиме.

    Возвращает (entries: list[FileEntry], warnings: list[str]).
    Явно выбранные файлы помечаются explicit=True и не отбрасываются по маске
    *_сжатый.pdf / *_скан_123KB.pdf.
    """
    entries = []
    warnings = []
    local_seen = {}

    def _add(entry):
        prev = local_seen.get(entry.key)
        if prev is not None:
            if entry.explicit and not prev.explicit:
                prev.explicit = True
                prev.checked = True
            return
        local_seen[entry.key] = entry
        entries.append(entry)

    for raw in raw_paths:
        p = clean_raw_path(raw)
        if p is None:
            continue
        if not p.exists():
            warnings.append(f"⚠️  Путь не найден: {p}")
            continue

        if p.is_file():
            if p.name.startswith("~$"):
                warnings.append(f"⚠️  Временный файл Word пропущен: {p.name}")
                continue
            category = cu.classify_file_category(p)
            if category is None:
                ext = p.suffix or "(без расширения)"
                warnings.append(
                    f"⚠️  Неподдерживаемый формат {ext}: {p.name} "
                    f"(поддерживаются: {SUPPORTED_EXTS_DISPLAY})"
                )
                continue
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            _add(
                FileEntry(
                    path=p,
                    key=_path_key(p),
                    category=category,
                    size_bytes=size,
                    explicit=True,
                    location_label=str(p.parent),
                    is_compressed_artifact=cu.is_compressed_pdf(p),
                    is_scan_artifact=cu.is_generated_scan_pdf(p),
                    checked=True,
                )
            )
            continue

        if p.is_dir():
            folder_entries = []
            access_errors = []
            root_name = p.name or str(p)
            for f in cu._iter_dir_files_safe(
                p,
                on_error=lambda err: access_errors.append(
                    str(getattr(err, "filename", p))
                ),
            ):
                if cu.is_generated_scan_pdf(f) or cu.is_generated_image(f):
                    continue
                category = cu.classify_file_category(f)
                if category is None:
                    continue
                try:
                    size = f.stat().st_size
                except OSError:
                    size = 0
                try:
                    rel_parent = f.parent.relative_to(p)
                    loc = (
                        root_name
                        if str(rel_parent) in ("", ".")
                        else os.path.join(root_name, str(rel_parent))
                    )
                except ValueError:
                    loc = str(f.parent)
                folder_entries.append(
                    FileEntry(
                        path=f,
                        key=_path_key(f),
                        category=category,
                        size_bytes=size,
                        explicit=False,
                        location_label=loc,
                        is_compressed_artifact=cu.is_compressed_pdf(f),
                        is_scan_artifact=False,
                        checked=True,
                        source_root=str(p),
                    )
                )
            for bad_dir in access_errors[:5]:
                warnings.append(f"⚠️  Нет доступа к папке: {bad_dir}")
            if len(access_errors) > 5:
                warnings.append(
                    f"⚠️  И ещё папок без доступа: {len(access_errors) - 5}"
                )
            if not folder_entries:
                warnings.append(
                    f"⚠️  В папке не найдено поддерживаемых документов: {p}"
                )
            folder_entries.sort(
                key=lambda e: (e.location_label.lower(), e.name.lower())
            )
            for entry in folder_entries:
                _add(entry)
            continue

        warnings.append(f"⚠️  Пропущен неподдерживаемый объект: {p}")

    return entries, warnings


class FileSelectionModel:
    """Модель списка файлов с индивидуальными галочками (не зависит от tkinter)."""

    def __init__(self):
        self._entries = []
        self._by_key = {}

    def __len__(self):
        return len(self._entries)

    @property
    def entries(self):
        return list(self._entries)

    def get(self, key):
        return self._by_key.get(key)

    def merge_entries(self, new_entries):
        """Добавляет новые файлы без сброса уже выставленных галочек."""
        added = 0
        upgraded = 0
        for entry in new_entries:
            existing = self._by_key.get(entry.key)
            if existing is not None:
                if entry.explicit and not existing.explicit:
                    existing.explicit = True
                    existing.checked = True
                    upgraded += 1
                continue
            self._by_key[entry.key] = entry
            self._entries.append(entry)
            added += 1
        return added, upgraded

    def ingest_paths(self, raw_paths):
        """Синхронно сканирует и добавляет пути (удобно для тестов и smoke-проверки)."""
        scanned, warnings = scan_input_paths(raw_paths)
        added, upgraded = self.merge_entries(scanned)
        return added, upgraded, warnings

    def toggle(self, key):
        entry = self._by_key.get(key)
        if entry is None:
            return None
        entry.checked = not entry.checked
        return entry.checked

    def set_checked(self, keys, value):
        flag = bool(value)
        changed = 0
        for key in keys:
            entry = self._by_key.get(key)
            if entry is not None and entry.checked != flag:
                entry.checked = flag
                changed += 1
        return changed

    def toggle_group(self, keys):
        """Если среди keys есть хотя бы один снятый — отмечает все; иначе снимает все."""
        valid = [self._by_key[k] for k in keys if k in self._by_key]
        if not valid:
            return False
        target = any(not e.checked for e in valid)
        for entry in valid:
            entry.checked = target
        return target

    def remove(self, keys):
        to_remove = set(keys)
        if not to_remove:
            return 0
        before = len(self._entries)
        self._entries = [e for e in self._entries if e.key not in to_remove]
        for key in to_remove:
            self._by_key.pop(key, None)
        return before - len(self._entries)

    def clear(self):
        self._entries.clear()
        self._by_key.clear()

    def get_visible_entries(self, mode, only_compatible=False, query=""):
        q = (query or "").strip().lower()
        out = []
        for entry in self._entries:
            if only_compatible and not is_entry_compatible(entry, mode):
                continue
            if q:
                haystack = (
                    f"{entry.name} {entry.location_label} "
                    f"{CATEGORY_LABELS.get(entry.category, '')}"
                ).lower()
                if q not in haystack:
                    continue
            out.append(entry)
        return out

    def get_runnable_files(self, mode):
        return [
            e.path
            for e in self._entries
            if e.checked and is_entry_compatible(e, mode)
        ]

    def get_checked_incompatible(self, mode):
        return [
            e
            for e in self._entries
            if e.checked and not is_entry_compatible(e, mode)
        ]

    def count_stats(self, mode):
        total = len(self._entries)
        compatible_total = 0
        runnable = 0
        checked_total = 0
        checked_incompatible = 0
        for entry in self._entries:
            compat = is_entry_compatible(entry, mode)
            if compat:
                compatible_total += 1
            if entry.checked:
                checked_total += 1
                if compat:
                    runnable += 1
                else:
                    checked_incompatible += 1
        return {
            "total": total,
            "compatible_total": compatible_total,
            "incompatible_total": total - compatible_total,
            "checked_total": checked_total,
            "runnable": runnable,
            "checked_incompatible": checked_incompatible,
        }

    def format_summary(self, mode):
        stats = self.count_stats(mode)
        if stats["total"] == 0:
            return "Файлы не выбраны", "muted"
        parts = [f"Отмечено к запуску: {stats['runnable']} из {stats['compatible_total']}"]
        if stats["incompatible_total"] > 0:
            parts.append(f"другой формат: {stats['incompatible_total']}")
        parts.append(f"всего: {stats['total']}")
        breakdown = format_category_breakdown(self._entries)
        if breakdown:
            parts.append(breakdown)
        tone = "ok" if stats["runnable"] > 0 else "warn"
        return "  •  ".join(parts), tone


def _enable_windows_hidpi():
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _find_icon_path():
    base = cu._app_base_dir()
    candidates = [base / "ConverterUnified.ico"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "ConverterUnified.ico")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _open_in_file_manager(path):
    target = Path(path)
    folder = target if target.is_dir() else target.parent
    if not folder.exists():
        return
    try:
        if sys.platform == "win32":
            if target.is_file():
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                os.startfile(str(folder))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        pass


def _sendto_shortcut_path():
    if sys.platform != "win32":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "SendTo"
        / "Converter Unified.lnk"
    )


def _read_sendto_target(link_path=None):
    """Возвращает TargetPath существующего ярлыка SendTo в Windows (или '')."""
    if sys.platform != "win32":
        return ""
    link = Path(link_path) if link_path else _sendto_shortcut_path()
    if link is None or not link.exists():
        return ""
    ps_script = (
        "$ErrorActionPreference='Stop';"
        "$sc=(New-Object -ComObject WScript.Shell).CreateShortcut($env:CU_ST_LINK);"
        "Write-Output $sc.TargetPath;"
    )
    env = os.environ.copy()
    env["CU_ST_LINK"] = str(link)
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_script],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return (proc.stdout or "").strip()
    except Exception:
        pass
    return ""


def _manage_sendto_shortcut(remove=False):
    if sys.platform != "win32":
        return False, "Меню «Отправить» доступно только в Windows."
    link = _sendto_shortcut_path()
    if link is None:
        return False, "Не удалось определить папку SendTo текущего пользователя."
    if remove:
        try:
            if link.exists():
                link.unlink()
            return True, "Пункт «Converter Unified» удалён из меню «Отправить»."
        except OSError as exc:
            return False, f"Не удалось удалить ярлык: {exc}"

    if getattr(sys, "frozen", False):
        target = str(Path(sys.executable).resolve())
        arguments = ""
        workdir = str(Path(sys.executable).resolve().parent)
        icon_loc = f"{target},0"
    else:
        target = str(Path(sys.executable).resolve())
        script = str((Path(__file__).resolve().parent / "run.py").resolve())
        arguments = f'"{script}"'
        workdir = str(Path(__file__).resolve().parent)
        ico = Path(__file__).resolve().parent / "assets" / "ConverterUnified.ico"
        icon_loc = str(ico) if ico.is_file() else f"{target},0"

    ps_script = (
        "$ErrorActionPreference='Stop';"
        "$sendTo=[Environment]::GetFolderPath('SendTo','DoNotVerify');"
        "[IO.Directory]::CreateDirectory($sendTo)|Out-Null;"
        "$link=Join-Path $sendTo 'Converter Unified.lnk';"
        "$sc=(New-Object -ComObject WScript.Shell).CreateShortcut($link);"
        "$sc.TargetPath=$env:CU_ST_TARGET;"
        "$sc.Arguments=$env:CU_ST_ARGS;"
        "$sc.WorkingDirectory=$env:CU_ST_DIR;"
        "$sc.IconLocation=$env:CU_ST_ICON;"
        "$sc.Description='Converter Unified — обработка выбранных файлов и папок';"
        "$sc.Save();"
    )
    env = os.environ.copy()
    env["CU_ST_TARGET"] = target
    env["CU_ST_ARGS"] = arguments
    env["CU_ST_DIR"] = workdir
    env["CU_ST_ICON"] = icon_loc
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_script],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            return False, f"Не удалось создать ярлык: {err or proc.returncode}"
        return True, (
            "Ярлык добавлен.\n\n"
            "Выделите файлы или папки в Проводнике → ПКМ → "
            "Отправить → Converter Unified."
        )
    except Exception as exc:
        return False, f"Ошибка PowerShell: {exc}"


def _format_scan_summary(scan_result):
    total = sum(len(v) for v in scan_result.values())
    if total == 0:
        return "Поддерживаемых файлов не найдено"
    parts = [f"Всего: {total}"]
    for key in CATEGORY_ORDER:
        cnt = len(scan_result.get(key, ()))
        if cnt:
            parts.append(f"{CATEGORY_LABELS[key]}: {cnt}")
    return "  •  ".join(parts)


class ConverterApp:
    # Тихая тёплая палитра: оранжевый — для главного действия и фокуса, не для декора.
    BG = "#f5f5f7"
    CARD = "#ffffff"
    CARD_ALT = "#fafafc"
    BORDER = "#e2e2e7"
    TEXT = "#1d1d1f"
    MUTED = "#6e6e73"
    ACCENT = "#b6530b"
    ACCENT_HOVER = "#9e4208"
    ACCENT_TINT = "#fff2e8"
    ACCENT_BORDER = "#e6b995"
    DANGER = "#b42318"
    OK = "#277547"
    WARN = "#92560f"
    DISABLED = "#a1a1a6"

    def __init__(self, root, initial_paths=None):
        import tkinter as tk
        from tkinter import ttk

        _rtp.require_valid()
        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.root.title(f"Converter Unified v{cu.VERSION} — {_rtp.owner_name()}")
        try:
            screen_w = max(800, int(self.root.winfo_screenwidth()))
            screen_h = max(600, int(self.root.winfo_screenheight()))
            min_w = min(940, max(760, screen_w - 28))
            min_h = min(620, max(520, screen_h - 32))
            width = min(1280, max(min_w, screen_w - 64))
            height = min(860, max(min_h, screen_h - 88))
            left = max(0, (screen_w - width) // 2)
            top = max(0, (screen_h - height) // 2)
            self.root.geometry(f"{width}x{height}+{left}+{top}")
            self.root.minsize(min_w, min_h)
        except Exception:
            self.root.geometry("1120x780")
            self.root.minsize(900, 620)
        self.root.configure(bg=self.BG)

        icon_path = _find_icon_path()
        if icon_path is not None and sys.platform == "win32":
            try:
                self.root.iconbitmap(default=str(icon_path))
            except Exception:
                pass

        self.model = FileSelectionModel()
        self._active_scans = 0
        self._clear_epoch = 0
        self._ui_queue = queue.Queue()
        self._assessment_lock = threading.Lock()
        self._running = False
        self._cancel_event = threading.Event()
        self._worker = None
        self._env_info = None
        self._run_started = 0.0
        self._run_errors = 0
        self._run_cache = 0
        self._mode_radios = []
        self._visible_keys = []
        self._iid_to_key = {}
        self._key_to_iid = {}
        self._next_iid = 0
        self.btn_guide = None

        self.font_family = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"
        self.mono_family = "Consolas" if sys.platform == "win32" else "TkFixedFont"

        # Переменные формы — по умолчанию Word / Excel → PDF с эффектом скана
        self.mode_var = tk.StringVar(value=DEFAULT_MODE)
        self.word_mode_var = tk.StringVar(value=WORD_MODE_ITEMS[0][1])
        self.ocr_engine_var = tk.StringVar(value="tesseract")
        self.ocr_lang_var = tk.StringVar(value=cu.OCR_LANG_DEFAULT)
        self.force_ocr_var = tk.BooleanVar(value=False)
        self.smart_ocr_var = tk.BooleanVar(value=False)
        self.clean_md_var = tk.BooleanVar(value=True)
        self.preprocess_tess_var = tk.BooleanVar(value=False)
        self.auto_source_var = tk.BooleanVar(value=False)
        self.use_cache_var = tk.BooleanVar(value=True)
        self.grayscale_var = tk.BooleanVar(value=False)

        self.only_compatible_var = tk.BooleanVar(value=False)
        self.keep_tree_var = tk.BooleanVar(value=False)
        self.save_report_var = tk.BooleanVar(value=False)
        self.simple_mode_var = tk.BooleanVar(value=False)
        self.filter_var = tk.StringVar(value="")

        self.dpi_var = tk.StringVar(value="100")
        self.quality_var = tk.StringVar(value="50")
        self.image_quality_var = tk.StringVar(value="85")
        self.image_format_var = tk.StringVar(value="jpeg")
        self.image_resize_mode_var = tk.StringVar(value="none")
        self.image_resize_value_var = tk.StringVar(value="")
        self.image_name_template_var = tk.StringVar(value="")
        self.image_start_number_var = tk.StringVar(value="1")
        self.image_watermark_text_var = tk.StringVar(value="")
        self.image_watermark_pos_var = tk.StringVar(value="br")
        self.image_watermark_opacity_var = tk.StringVar(value="60")
        self.rotation_var = tk.StringVar(value="0")
        self.artifact_var = tk.StringVar(value="0")
        self.rules_var = tk.StringVar(value="")
        cpu_default = str(max(1, min(8, os.cpu_count() or 4)))
        self.threads_var = tk.StringVar(value=cpu_default)

        self.summary_var = tk.StringVar(value="Файлы не выбраны")
        self.status_var = tk.StringVar(value="Готов к работе")
        self.env_badge_var = tk.StringVar(value="Проверка окружения…")
        self.estimate_headline_var = tk.StringVar(value="расчёт…")
        self.estimate_detail_var = tk.StringVar(value="")
        self.progress_var = tk.DoubleVar(value=0.0)
        self._meta_cache = {}
        self._logo_photo = None
        self._about_logo_photo = None
        self.logo_widget = None

        self._setup_styles()
        self._build_layout()
        self._render_mode_options()
        self._refresh_tree()

        self.filter_var.trace_add("write", lambda *_a: self._refresh_tree())
        for _v in (
            self.mode_var,
            self.word_mode_var,
            self.dpi_var,
            self.quality_var,
            self.rotation_var,
            self.artifact_var,
            self.grayscale_var,
            self.rules_var,
            self.image_format_var,
            self.image_quality_var,
            self.image_resize_mode_var,
            self.image_resize_value_var,
        ):
            if hasattr(_v, "trace_add"):
                _v.trace_add("write", lambda *_a: self._update_size_estimate())
        self._update_size_estimate()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if hasattr(self.root, "bind_all"):
            self.root.bind_all("<F1>", self._open_user_guide)
            shortcut_binder = self.root.bind_all
        else:
            self.root.bind("<F1>", self._open_user_guide)
            shortcut_binder = self.root.bind
        shortcut_binder("<Control-o>", self._hotkey_add_files)
        shortcut_binder("<Control-Shift-O>", self._hotkey_add_folder)
        shortcut_binder("<F5>", self._hotkey_start)
        shortcut_binder("<Escape>", self._hotkey_stop)
        self.root.after(60, self._poll_queue)

        if initial_paths:
            self.add_paths(initial_paths)

        threading.Thread(target=self._check_env_async, daemon=True).start()

    def _setup_styles(self):
        style = self.ttk.Style(self.root)
        # The clam theme lets us keep one calm, predictable visual language on Windows.
        for theme in ("clam", "vista", "winnative", "default"):
            if theme in style.theme_names():
                try:
                    style.theme_use(theme)
                    break
                except Exception:
                    continue
        style.configure("App.TFrame", background=self.BG)
        style.configure("Card.TFrame", background=self.CARD)
        style.configure("Header.TLabel", background=self.BG, foreground=self.TEXT,
                        font=(self.font_family, 17, "bold"))
        style.configure("Sub.TLabel", background=self.BG, foreground=self.MUTED,
                        font=(self.font_family, 9))
        style.configure("CardTitle.TLabel", background=self.CARD, foreground=self.TEXT,
                        font=(self.font_family, 11, "bold"))
        style.configure("Card.TLabel", background=self.CARD, foreground=self.TEXT,
                        font=(self.font_family, 9))
        style.configure("CardMuted.TLabel", background=self.CARD, foreground=self.MUTED,
                        font=(self.font_family, 8))
        style.configure("CardOk.TLabel", background=self.CARD, foreground=self.OK,
                        font=(self.font_family, 8, "bold"))
        style.configure("CardWarn.TLabel", background=self.CARD, foreground=self.WARN,
                        font=(self.font_family, 8, "bold"))
        style.configure("Status.TLabel", background=self.ACCENT_TINT,
                        foreground=self.ACCENT_HOVER, font=(self.font_family, 8, "bold"),
                        padding=(8, 5))
        style.configure("StatusOk.TLabel", background="#edf7f0", foreground=self.OK,
                        font=(self.font_family, 8, "bold"), padding=(8, 5))
        style.configure("StatusWarn.TLabel", background="#fff4e8", foreground=self.WARN,
                        font=(self.font_family, 8, "bold"), padding=(8, 5))
        style.configure("Card.TRadiobutton", background=self.CARD, foreground=self.TEXT,
                        font=(self.font_family, 9), padding=(2, 4))
        style.map("Card.TRadiobutton", foreground=[("selected", self.ACCENT_HOVER),
                                                     ("active", self.ACCENT_HOVER)])
        style.configure("Card.TCheckbutton", background=self.CARD, foreground=self.TEXT,
                        font=(self.font_family, 9), padding=(2, 3))
        style.map("Card.TCheckbutton", foreground=[("active", self.ACCENT_HOVER)])

        style.configure("TButton", font=(self.font_family, 9), padding=(11, 6),
                        background=self.CARD, foreground=self.TEXT, bordercolor=self.BORDER,
                        relief="flat", focusthickness=2, focuscolor=self.ACCENT)
        style.map("TButton", background=[("disabled", self.CARD_ALT),
                                          ("pressed", self.ACCENT_TINT),
                                          ("active", self.ACCENT_TINT)],
                  foreground=[("disabled", self.DISABLED), ("active", self.ACCENT_HOVER)])
        style.configure("Small.TButton", font=(self.font_family, 8), padding=(8, 4))
        style.configure("Primary.TButton", font=(self.font_family, 9, "bold"),
                        padding=(14, 7), background=self.ACCENT, foreground="#ffffff",
                        bordercolor=self.ACCENT, relief="flat", focusthickness=2,
                        focuscolor=self.ACCENT_HOVER)
        style.map("Primary.TButton", background=[("disabled", self.DISABLED),
                                                   ("pressed", self.ACCENT_HOVER),
                                                   ("active", self.ACCENT_HOVER)],
                  foreground=[("disabled", "#ffffff"), ("active", "#ffffff")])
        style.configure("Danger.TButton", foreground=self.DANGER)
        style.map("Danger.TButton", foreground=[("disabled", self.DISABLED),
                                                  ("active", self.DANGER)])

        style.configure("TEntry", fieldbackground=self.CARD_ALT, foreground=self.TEXT,
                        bordercolor=self.BORDER, padding=(8, 5))
        style.map("TEntry", bordercolor=[("focus", self.ACCENT)])
        style.configure("TCombobox", fieldbackground=self.CARD_ALT, foreground=self.TEXT,
                        bordercolor=self.BORDER, padding=(7, 4), arrowsize=13)
        style.map("TCombobox", fieldbackground=[("readonly", self.CARD_ALT),
                                                 ("focus", self.ACCENT_TINT)],
                  bordercolor=[("focus", self.ACCENT)])
        style.configure("TSpinbox", fieldbackground=self.CARD_ALT, foreground=self.TEXT,
                        bordercolor=self.BORDER, padding=(7, 4), arrowsize=12)

        style.configure("Files.Treeview", font=(self.font_family, 9), rowheight=30,
                        background=self.CARD, fieldbackground=self.CARD,
                        foreground=self.TEXT, borderwidth=0, relief="flat")
        style.map("Files.Treeview", background=[("selected", self.ACCENT_TINT)],
                  foreground=[("selected", self.TEXT)])
        style.configure("Files.Treeview.Heading", font=(self.font_family, 8, "bold"),
                        background=self.CARD_ALT, foreground=self.MUTED,
                        borderwidth=0, relief="flat", padding=(8, 7))
        style.map("Files.Treeview.Heading", background=[("active", self.ACCENT_TINT)],
                  foreground=[("active", self.ACCENT_HOVER)])
        style.configure("Accent.Horizontal.TProgressbar", thickness=9,
                        background=self.ACCENT, troughcolor="#e8e8ed",
                        bordercolor="#e8e8ed", lightcolor=self.ACCENT,
                        darkcolor=self.ACCENT)

    def _make_card(self, parent):
        return self.tk.Frame(
            parent,
            bg=self.CARD,
            highlightbackground=self.BORDER,
            highlightthickness=1,
            bd=0,
            padx=16,
            pady=12,
        )

    def _build_layout(self):
        tk, ttk = self.tk, self.ttk
        container = ttk.Frame(self.root, style="App.TFrame", padding=(18, 14))
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=5)
        container.rowconfigure(4, weight=2)

        # ---- 0. Шапка с кликабельным логотипом разработчика ----
        header = ttk.Frame(container, style="App.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.columnconfigure(0, weight=1)

        brand_row = ttk.Frame(header, style="App.TFrame")
        brand_row.grid(row=0, column=0, sticky="w")

        self._logo_photo = self._load_logo_photo(max_w=66, max_h=52)
        if self._logo_photo is not None:
            logo_card = tk.Frame(
                brand_row,
                bg=self.CARD,
                highlightbackground=self.BORDER,
                highlightthickness=1,
                padx=3,
                pady=2,
                cursor="hand2",
            )
            logo_card.pack(side="left", padx=(0, 10))
            self.logo_widget = ttk.Label(
                logo_card,
                image=self._logo_photo,
                style="Card.TLabel",
                cursor="hand2",
            )
            self.logo_widget.pack()
            logo_card.bind("<Button-1>", lambda _e: self._open_vendor_site())
            self.logo_widget.bind("<Button-1>", lambda _e: self._open_vendor_site())
            logo_card.bind("<Enter>", lambda _e: logo_card.configure(highlightbackground=self.ACCENT))
            logo_card.bind("<Leave>", lambda _e: logo_card.configure(highlightbackground=self.BORDER))
            self.logo_widget.bind("<Enter>", lambda _e: logo_card.configure(highlightbackground=self.ACCENT))
            self.logo_widget.bind("<Leave>", lambda _e: logo_card.configure(highlightbackground=self.BORDER))

        title_box = ttk.Frame(brand_row, style="App.TFrame")
        title_box.pack(side="left")
        title_line = ttk.Frame(title_box, style="App.TFrame")
        title_line.pack(anchor="w")
        ttk.Label(
            title_line,
            text=f"Converter Unified  v{cu.VERSION}",
            style="Header.TLabel",
        ).pack(side="left")
        self.brand_header_label = ttk.Label(
            title_line,
            text=f"  •  {_rtp.owner_name()}",
            style="Sub.TLabel",
            cursor="hand2",
        )
        self.brand_header_label.pack(side="left", pady=(4, 0))
        self.brand_header_label.bind("<Button-1>", lambda _e: self._open_vendor_site())
        ttk.Label(
            title_box,
            text="Пакетная обработка документов, PDF и JPEG/PNG  ·  OCR  ·  оригиналы сохраняются",
            style="Sub.TLabel",
        ).pack(anchor="w")

        env_box = ttk.Frame(header, style="App.TFrame")
        env_box.grid(row=0, column=1, sticky="e")
        self.env_label = ttk.Label(
            env_box, textvariable=self.env_badge_var, style="Status.TLabel"
        )
        self.env_label.pack(side="left", padx=(0, 10))
        self.btn_sendto = None
        if sys.platform == "win32":
            self.btn_sendto = ttk.Button(
                env_box, text="Добавить в SendTo", command=self._toggle_sendto,
                style="Small.TButton",
            )
            self.btn_sendto.pack(side="left", padx=(0, 6))
            self._refresh_sendto_button()
        ttk.Button(
            env_box, text="Диагностика", command=self._show_diagnostics,
            style="Small.TButton",
        ).pack(side="left", padx=(0, 6))
        self.btn_guide = ttk.Button(
            env_box, text="Инструкция", command=self._open_user_guide,
            style="Small.TButton",
        )
        self.btn_guide.pack(side="left", padx=(0, 6))
        ttk.Button(
            env_box, text="О программе", command=self._show_about,
            style="Small.TButton",
        ).pack(side="left")

        # ---- 1. Файлы и папки (таблица с галочками) ----
        files_card = self._make_card(container)
        files_card.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        files_card.columnconfigure(0, weight=1)
        files_card.rowconfigure(2, weight=1)

        top_bar = ttk.Frame(files_card, style="Card.TFrame")
        top_bar.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        ttk.Label(
            top_bar, text="Файлы для обработки", style="CardTitle.TLabel"
        ).pack(side="left")
        self.summary_label = ttk.Label(
            top_bar, textvariable=self.summary_var, style="CardMuted.TLabel"
        )
        self.summary_label.pack(side="left", padx=(12, 0))

        btn_bar = ttk.Frame(top_bar, style="Card.TFrame")
        btn_bar.pack(side="right")
        self.btn_add_files = ttk.Button(
            btn_bar, text="+ Файлы", command=self._pick_files,
            style="Small.TButton",
        )
        self.btn_add_files.pack(side="left", padx=(0, 6))
        self.btn_add_dir = ttk.Button(
            btn_bar, text="+ Папка", command=self._pick_folder,
            style="Small.TButton",
        )
        self.btn_add_dir.pack(side="left", padx=(0, 6))
        self.btn_remove = ttk.Button(
            btn_bar, text="Убрать", command=self._remove_selected,
            style="Small.TButton",
        )
        self.btn_remove.pack(side="left", padx=(0, 6))
        self.btn_clear = ttk.Button(
            btn_bar, text="Очистить", command=self._clear_paths,
            style="Small.TButton",
        )
        self.btn_clear.pack(side="left")

        # Панель галочек и фильтрации
        check_bar = ttk.Frame(files_card, style="Card.TFrame")
        check_bar.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        self.btn_check_all = ttk.Button(
            check_bar,
            text=f"{CHECK_ON} Выбрать все",
            style="Small.TButton",
            command=self._check_all_visible,
        )
        self.btn_check_all.pack(side="left", padx=(0, 6))
        self.btn_uncheck_all = ttk.Button(
            check_bar,
            text=f"{CHECK_OFF} Снять все",
            style="Small.TButton",
            command=self._uncheck_all_visible,
        )
        self.btn_uncheck_all.pack(side="left", padx=(0, 12))
        self.chk_only_compat = ttk.Checkbutton(
            check_bar,
            text="Только подходящие для режима",
            variable=self.only_compatible_var,
            style="Card.TCheckbutton",
            command=self._refresh_tree,
        )
        self.chk_only_compat.pack(side="left")

        search_box = ttk.Frame(check_bar, style="Card.TFrame")
        search_box.pack(side="right")
        ttk.Label(search_box, text="Поиск:", style="CardMuted.TLabel").pack(
            side="left", padx=(0, 4)
        )
        self.filter_entry = ttk.Entry(
            search_box, textvariable=self.filter_var, width=22
        )
        self.filter_entry.pack(side="left")

        tree_wrap = tk.Frame(
            files_card,
            bg=self.CARD,
            highlightbackground=self.BORDER,
            highlightthickness=1,
        )
        tree_wrap.grid(row=2, column=0, sticky="nsew")
        tree_wrap.columnconfigure(0, weight=1)
        tree_wrap.rowconfigure(0, weight=1)

        cols = ("check", "name", "kind", "status", "size", "location")
        self.file_tree = ttk.Treeview(
            tree_wrap,
            columns=cols,
            show="headings",
            selectmode="extended",
            style="Files.Treeview",
            height=8,
        )
        self.file_tree.heading("check", text=CHECK_ON, anchor="center")
        self.file_tree.heading("name", text="Файл", anchor="w")
        self.file_tree.heading("kind", text="Тип", anchor="center")
        self.file_tree.heading("status", text="Для режима", anchor="center")
        self.file_tree.heading("size", text="Размер", anchor="e")
        self.file_tree.heading("location", text="Папка", anchor="w")

        self.file_tree.column("check", width=42, minwidth=36, stretch=False, anchor="center")
        self.file_tree.column("name", width=260, minwidth=140, stretch=True, anchor="w")
        self.file_tree.column("kind", width=82, minwidth=64, stretch=False, anchor="center")
        self.file_tree.column("status", width=136, minwidth=105, stretch=False, anchor="center")
        self.file_tree.column("size", width=78, minwidth=60, stretch=False, anchor="e")
        self.file_tree.column("location", width=220, minwidth=120, stretch=True, anchor="w")

        self.file_tree.tag_configure("compat_checked", foreground=self.TEXT, background=self.CARD)
        self.file_tree.tag_configure("compat_unchecked", foreground=self.MUTED, background=self.CARD_ALT)
        self.file_tree.tag_configure("incompat", foreground=self.WARN, background="#fff7ed")

        self.file_tree.grid(row=0, column=0, sticky="nsew")
        self.file_tree.bind("<Button-1>", self._on_tree_click)
        self.file_tree.bind("<Double-Button-1>", self._on_tree_double_click)
        self.file_tree.bind("<space>", self._on_tree_space)
        self.file_tree.bind("<Delete>", lambda _e: self._remove_selected())
        self.file_tree.bind("<Button-3>", self._on_tree_context_menu)

        sb_files = ttk.Scrollbar(
            tree_wrap, orient="vertical", command=self.file_tree.yview
        )
        sb_files.grid(row=0, column=1, sticky="ns")
        self.file_tree.configure(yscrollcommand=sb_files.set)

        self._tree_menu = tk.Menu(self.root, tearoff=0)
        self._tree_menu.add_command(
            label=f"{CHECK_ON} Отметить выделенные",
            command=lambda: self._set_selected_checked(True),
        )
        self._tree_menu.add_command(
            label=f"{CHECK_OFF} Снять отметку",
            command=lambda: self._set_selected_checked(False),
        )
        self._tree_menu.add_separator()
        self._tree_menu.add_command(
            label="Открыть папку с файлом",
            command=self._open_selected_folder,
        )
        self._tree_menu.add_command(
            label="Убрать из списка",
            command=self._remove_selected,
        )

        ttk.Label(
            files_card,
            text=(
                f"Нажмите {CHECK_ON} или Пробел, чтобы отметить файл  ·  Shift/Ctrl — выбрать несколько  ·  "
                "Обрабатываются только отмеченные файлы; оригиналы остаются без изменений."
            ),
            style="CardMuted.TLabel",
        ).grid(row=3, column=0, sticky="w", pady=(5, 0))

        # ---- 2. Режим и параметры ----
        opts_card = self._make_card(container)
        opts_card.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        opts_card.columnconfigure(0, weight=0, minsize=305)
        opts_card.columnconfigure(1, weight=1)

        modes_col = ttk.Frame(opts_card, style="Card.TFrame")
        modes_col.grid(row=0, column=0, sticky="nw", padx=(0, 18))
        ttk.Label(
            modes_col, text="Режим обработки", style="CardTitle.TLabel"
        ).pack(anchor="w", pady=(0, 5))

        self._mode_radios = []
        for value, title, desc in MODE_ITEMS:
            rb = ttk.Radiobutton(
                modes_col,
                text=title,
                value=value,
                variable=self.mode_var,
                style="Card.TRadiobutton",
                command=self._on_mode_change,
            )
            rb.pack(anchor="w", pady=(2, 0))
            self._mode_radios.append(rb)
            ttk.Label(
                modes_col, text=desc, style="CardMuted.TLabel"
            ).pack(anchor="w", padx=(22, 0), pady=(0, 3))

        sep = tk.Frame(opts_card, bg=self.BORDER, width=1)
        sep.grid(row=0, column=0, sticky="nse", padx=(0, 8))

        self.params_col = ttk.Frame(opts_card, style="Card.TFrame")
        self.params_col.grid(row=0, column=1, sticky="nsew")
        self.params_col.columnconfigure(1, weight=1)
        self.params_col.columnconfigure(3, weight=1)

        # ---- 2a. Папка сохранения результата ----
        out_row = ttk.Frame(opts_card, style="Card.TFrame")
        out_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        out_row.columnconfigure(1, weight=1)
        ttk.Label(
            out_row, text="Папка сохранения (пусто = рядом с исходником):", style="Card.TLabel"
        ).grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.output_dir_var = tk.StringVar(value="")
        ttk.Entry(out_row, textvariable=self.output_dir_var).grid(
            row=0, column=1, sticky="ew"
        )
        self.btn_browse_output = ttk.Button(
            out_row, text="Обзор…", command=self._pick_output_dir
        )
        self.btn_browse_output.grid(row=0, column=2, padx=(8, 0))
        ttk.Button(
            out_row, text="Сбросить", command=lambda: self.output_dir_var.set("")
        ).grid(row=0, column=3, padx=(6, 0))
        ttk.Checkbutton(
            out_row, text="Сохранять структуру подпапок", variable=self.keep_tree_var,
            style="Card.TCheckbutton",
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Checkbutton(
            out_row, text="Сохранить CSV-отчёт после обработки изображений",
            variable=self.save_report_var, style="Card.TCheckbutton",
        ).grid(row=1, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=(6, 0))
        ttk.Label(
            out_row,
            text="В Python GUI папка вывода применяется только к JPEG/PNG.",
            style="CardMuted.TLabel",
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(2, 0))

        # ---- 2b. Живой прогноз итогового размера ----
        est_bar = tk.Frame(
            opts_card,
            bg=self.ACCENT_TINT,
            highlightbackground=self.ACCENT_BORDER,
            highlightthickness=1,
            padx=12,
            pady=7,
        )
        est_bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Label(
            est_bar,
            text="Прогноз размера",
            background=self.ACCENT_TINT,
            foreground=self.ACCENT_HOVER,
            font=(self.font_family, 9, "bold"),
        ).pack(side="left", padx=(0, 8))
        self.estimate_headline_label = ttk.Label(
            est_bar,
            textvariable=self.estimate_headline_var,
            background=self.ACCENT_TINT,
            foreground=self.TEXT,
            font=(self.font_family, 9, "bold"),
        )
        self.estimate_headline_label.pack(side="left", padx=(0, 12))
        self.estimate_detail_label = ttk.Label(
            est_bar,
            textvariable=self.estimate_detail_var,
            background=self.ACCENT_TINT,
            foreground=self.MUTED,
            font=(self.font_family, 8),
        )
        self.estimate_detail_label.pack(side="left")

        # ---- 3. Панель действий ----
        actions = ttk.Frame(container, style="App.TFrame")
        actions.grid(row=3, column=0, sticky="ew", pady=(0, 8))

        self.btn_start = tk.Button(
            actions,
            text="▶  Запустить обработку",
            command=self._start,
            bg=self.ACCENT,
            fg="#ffffff",
            activebackground=self.ACCENT_HOVER,
            activeforeground="#ffffff",
            disabledforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=20,
            pady=9,
            cursor="hand2",
            highlightthickness=2,
            highlightbackground=self.ACCENT,
            highlightcolor=self.ACCENT_HOVER,
            takefocus=True,
            font=(self.font_family, 10, "bold"),
        )
        self.btn_start.pack(side="left", padx=(0, 8))

        self.btn_stop = ttk.Button(
            actions, text="⏹ Остановить", command=self._stop,
            style="Danger.TButton", state="disabled",
        )
        self.btn_stop.pack(side="left", padx=(0, 12))
        self.btn_jobs = ttk.Button(actions, text="Задания…", command=self._show_job_dialog)
        self.btn_jobs.pack(side="left", padx=(0, 8))
        self.btn_trial = ttk.Button(actions, text="Проба…", command=self._start_trial)
        self.btn_trial.pack(side="left", padx=(0, 8))

        self.btn_clear_cache = ttk.Button(
            actions, text="Очистить кэш", command=self._clear_cache_action,
            style="Small.TButton",
        )
        self.btn_clear_cache.pack(side="right", padx=(6, 0))
        self.btn_corrections = ttk.Button(
            actions, text="База OCR", command=self._show_corrections,
            style="Small.TButton",
        )
        self.btn_corrections.pack(side="right")

        # ---- 4. Прогресс и журнал ----
        log_card = self._make_card(container)
        log_card.grid(row=4, column=0, sticky="nsew")
        log_card.columnconfigure(0, weight=1)
        log_card.rowconfigure(2, weight=1)

        prog_top = ttk.Frame(log_card, style="Card.TFrame")
        prog_top.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(
            prog_top, textvariable=self.status_var, style="CardTitle.TLabel"
        ).pack(side="left")
        ttk.Button(
            prog_top, text="Очистить лог", command=self._clear_log,
            style="Small.TButton",
        ).pack(side="right", padx=(6, 0))
        ttk.Button(
            prog_top, text="Копировать", command=self._copy_log,
            style="Small.TButton",
        ).pack(side="right")

        self.progress = ttk.Progressbar(
            log_card,
            orient="horizontal",
            mode="determinate",
            maximum=100.0,
            variable=self.progress_var,
            style="Accent.Horizontal.TProgressbar",
        )
        self.progress.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        log_wrap = tk.Frame(
            log_card,
            bg=self.CARD_ALT,
            highlightbackground=self.BORDER,
            highlightthickness=1,
        )
        log_wrap.grid(row=2, column=0, sticky="nsew")
        log_wrap.columnconfigure(0, weight=1)
        log_wrap.rowconfigure(0, weight=1)

        self.log_text = tk.Text(
            log_wrap,
            state="disabled",
            wrap="word",
            borderwidth=0,
            highlightthickness=0,
            bg=self.CARD_ALT,
            fg=self.TEXT,
            font=(self.mono_family, 9),
            height=6,
            padx=12,
            pady=9,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        self.log_text.tag_configure("ok", foreground=self.OK)
        self.log_text.tag_configure("err", foreground=self.DANGER)
        self.log_text.tag_configure("warn", foreground=self.WARN)
        self.log_text.tag_configure("cache", foreground=self.MUTED)
        self.log_text.tag_configure("info", foreground="#456b9a")

        sb_log = ttk.Scrollbar(
            log_wrap, orient="vertical", command=self.log_text.yview
        )
        sb_log.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=sb_log.set)

        # ---- 5. Строка авторства (footer) ----
        footer = ttk.Frame(container, style="App.TFrame")
        footer.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        self.footer_copy_label = ttk.Label(
            footer,
            text=f"© {_rtp.release_year()} {_rtp.owner_name()}  |  Сайт: ",
            style="Sub.TLabel",
        )
        self.footer_copy_label.pack(side="left")
        self.footer_link_label = ttk.Label(
            footer,
            text=_rtp.site_url(),
            style="Sub.TLabel",
            foreground=self.ACCENT_HOVER,
            cursor="hand2",
            font=(self.font_family, 9, "underline"),
        )
        self.footer_link_label.pack(side="left")
        self.footer_link_label.bind("<Button-1>", lambda _e: self._open_vendor_site())

    def _open_vendor_site(self):
        try:
            _rtp.require_valid()
            webbrowser.open(_rtp.site_url())
        except Exception:
            pass

    def _load_logo_photo(self, max_w=66, max_h=52):
        logo_path = _rtp.find_brand_logo_path()
        if logo_path is None:
            return None
        try:
            from PIL import Image, ImageTk
            with Image.open(logo_path) as raw:
                im = raw.convert("RGBA")
                scale = min(max_w / max(1, im.width), max_h / max(1, im.height))
                nw = max(1, round(im.width * scale))
                nh = max(1, round(im.height * scale))
                res = im.resize((nw, nh), Image.Resampling.LANCZOS)
                return ImageTk.PhotoImage(res, master=self.root)
        except Exception:
            try:
                if hasattr(self.tk, "PhotoImage"):
                    return self.tk.PhotoImage(file=str(logo_path), master=self.root)
            except Exception:
                return None
        return None

    def _safe_float(self, text, default, lo, hi):
        try:
            val = float(str(text).strip().replace(",", "."))
            return max(lo, min(hi, val))
        except Exception:
            return default

    def _safe_int(self, text, default, lo, hi):
        try:
            val = int(round(float(str(text).strip().replace(",", "."))))
            return max(lo, min(hi, val))
        except Exception:
            return default

    def _update_size_estimate(self):
        try:
            mode = self.mode_var.get()
            wm = self._selected_word_mode_key()
            dpi = self._safe_int(self.dpi_var.get(), 150, 48, 600)
            quality = self._safe_int(self.quality_var.get(), 55, 15, 95)
            intensity = self._safe_float(self.artifact_var.get(), 0.25, 0.0, 1.0)
            rot = abs(self._safe_float(self.rotation_var.get(), 0.0, -15.0, 15.0))
            gray = bool(self.grayscale_var.get())
            checked_items = [e for e in self.model.entries if e.checked]
            image_resize = None
            resize_mode = self.image_resize_mode_var.get().strip() or "none"
            resize_raw = self.image_resize_value_var.get().strip()
            if resize_mode != "none" and resize_raw:
                try:
                    resize_value = int(resize_raw)
                    if resize_value > 0:
                        image_resize = {resize_mode: resize_value, "no_upscale": True}
                except ValueError:
                    image_resize = None
            try:
                image_quality = int(self.image_quality_var.get().strip() or "85")
            except ValueError:
                image_quality = 85
            est = _rtp.estimate_batch_size(
                checked_items,
                mode=mode,
                word_mode=wm,
                dpi=dpi,
                quality=quality,
                intensity=intensity,
                grayscale=gray,
                rotate_deg=rot,
                meta_cache=self._meta_cache,
                engine="python",
                image_format=self.image_format_var.get(),
                image_quality=image_quality,
                image_resize=image_resize,
            )
            self.estimate_headline_var.set(tk_safe(est["headline"]))
            self.estimate_detail_var.set(tk_safe(est["detail"]))
        except Exception:
            pass

    def _hotkey_add_files(self, _event=None):
        if not self._running:
            self._pick_files()
        return "break"

    def _hotkey_add_folder(self, _event=None):
        if not self._running:
            self._pick_folder()
        return "break"

    def _hotkey_start(self, _event=None):
        if not self._running:
            self._start()
        return "break"

    def _hotkey_stop(self, _event=None):
        if self._running:
            self._stop()
        return "break"

    def _open_user_guide(self, event=None):
        from user_guide import show_tk_guide

        show_tk_guide(self.root, self.font_family, self.mono_family)
        if event is not None:
            return "break"
        return None

    def _show_about(self):
        from tkinter import messagebox
        from user_guide import load_guide_data

        _rtp.require_valid()
        try:
            guide = load_guide_data()
        except Exception:
            guide = {
                "guide_version": "—",
                "release_notes": "Сведения об обновлении временно недоступны.",
                "next_steps": "Проверьте целостность файлов программы.",
            }

        release_notes = str(guide.get("release_notes", ""))[:360]
        next_steps = str(guide.get("next_steps", ""))[:220]
        guide_version = str(guide.get("guide_version", "—"))
        if not hasattr(self.tk, "Toplevel"):
            msg = (
                f"Converter Unified v{cu.VERSION}  •  Инструкция v{guide_version}\n\n"
                f"Разработчик: {_rtp.owner_name()}\n"
                f"Официальный сайт: {_rtp.site_url()}\n"
                f"Ключ целостности: OK [{_rtp.key_fingerprint()}]\n\n"
                f"Обновление: {release_notes}\n\n"
                f"Дальше: {next_steps}\n\n"
                "Открыть официальный сайт?"
            )
            if messagebox.askyesno("О программе — Converter Unified", msg, parent=self.root):
                self._open_vendor_site()
            return

        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.root)
        win.title("О программе — Converter Unified")
        win.configure(bg=self.BG)
        win.geometry("620x560")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        body = tk.Frame(win, bg=self.CARD, padx=24, pady=18,
                        highlightthickness=1, highlightbackground=self.BORDER)
        body.pack(fill="both", expand=True, padx=16, pady=16)

        self._about_logo_photo = self._load_logo_photo(max_w=150, max_h=112)
        if self._about_logo_photo is not None:
            pic = tk.Label(body, image=self._about_logo_photo, bg=self.CARD, cursor="hand2")
            pic.pack(pady=(0, 8))
            pic.bind("<Button-1>", lambda _e: self._open_vendor_site())

        tk.Label(
            body,
            text=f"Converter Unified  v{cu.VERSION}",
            bg=self.CARD,
            fg=self.TEXT,
            font=(self.font_family, 16, "bold"),
        ).pack()
        tk.Label(
            body,
            text=f"Инструкция v{guide_version}  ·  Разработчик: {_rtp.owner_name()}  ·  {_rtp.release_year()}",
            bg=self.CARD,
            fg=self.MUTED,
            font=(self.font_family, 9),
            wraplength=550,
            justify="center",
        ).pack(pady=(5, 2))
        lnk = tk.Label(
            body,
            text=_rtp.site_url(),
            bg=self.CARD,
            fg=self.ACCENT_HOVER,
            cursor="hand2",
            font=(self.font_family, 9, "underline"),
        )
        lnk.pack(pady=(2, 8))
        lnk.bind("<Button-1>", lambda _e: self._open_vendor_site())

        tk.Label(
            body, text="Обновление", bg=self.CARD, fg=self.TEXT,
            font=(self.font_family, 10, "bold"), anchor="w",
        ).pack(fill="x", pady=(4, 2))
        tk.Label(
            body, text=release_notes, bg=self.CARD, fg=self.TEXT,
            font=(self.font_family, 9), justify="left", anchor="w",
            wraplength=550,
        ).pack(fill="x", pady=(0, 8))
        tk.Label(
            body, text="Дальше", bg=self.CARD, fg=self.TEXT,
            font=(self.font_family, 10, "bold"), anchor="w",
        ).pack(fill="x", pady=(2, 2))
        tk.Label(
            body, text=next_steps, bg=self.CARD, fg=self.TEXT,
            font=(self.font_family, 9), justify="left", anchor="w",
            wraplength=550,
        ).pack(fill="x", pady=(0, 10))
        tk.Label(
            body,
            text=f"Ключ целостности: OK [{_rtp.key_fingerprint()}]",
            bg=self.CARD,
            fg=self.MUTED,
            font=(self.font_family, 8),
        ).pack(pady=(0, 9))

        btns = tk.Frame(body, bg=self.CARD)
        btns.pack(side="bottom", pady=(6, 0))
        ttk.Button(btns, text="Инструкция", command=self._open_user_guide).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Открыть сайт", command=self._open_vendor_site).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Закрыть", command=win.destroy).pack(side="left")
        win.bind("<Escape>", lambda _e: win.destroy())

    def verify_brand_presence(self) -> bool:
        if not _rtp.ensure_verified():
            return False
        head = str(self.brand_header_label.cget("text"))
        copy_t = str(self.footer_copy_label.cget("text"))
        link_t = str(self.footer_link_label.cget("text"))
        est_t = str(self.estimate_headline_var.get())
        logo_ok = (_rtp.find_brand_logo_path() is None) or (self.logo_widget is not None)
        return (
            _rtp.owner_name() in head
            and _rtp.owner_name() in copy_t
            and _rtp.release_year() in copy_t
            and _rtp.site_url() in link_t
            and bool(est_t.strip())
            and self.btn_guide is not None
            and bool(str(self.btn_guide.cget("text")).strip())
            and logo_ok
        )

    def _selected_word_mode_key(self):
        label = self.word_mode_var.get()
        for key, text in WORD_MODE_ITEMS:
            if label == text or label == key:
                return key
        return DEFAULT_WORD_MODE

    def _on_mode_change(self, reset_defaults=True):
        mode = self.mode_var.get()
        if reset_defaults:
            if mode == "pdf":
                self.dpi_var.set("100")
                self.quality_var.set("50")
            elif mode == "word":
                wm = self._selected_word_mode_key()
                if wm == "safe-flatten":
                    self.dpi_var.set("200")
                    self.quality_var.set("75")
                elif wm == "scan":
                    self.dpi_var.set("100")
                    self.quality_var.set("50")
        self._render_mode_options()
        self._refresh_tree()

    def _render_mode_options(self):
        ttk = self.ttk
        for child in self.params_col.winfo_children():
            child.destroy()

        mode = self.mode_var.get()
        ttk.Label(
            self.params_col, text="Параметры режима", style="CardTitle.TLabel"
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Checkbutton(self.params_col, text="Простой режим", variable=self.simple_mode_var,
                        command=self._render_mode_options).grid(row=0, column=2, columnspan=2, sticky="e")
        if self.simple_mode_var.get():
            self._render_simple_options(mode)
            return

        if mode in ("image-compress", "image-convert"):
            row = 1
            if mode == "image-convert":
                ttk.Label(self.params_col, text="Выходной формат:", style="Card.TLabel").grid(
                    row=row, column=0, sticky="w", padx=(0, 8), pady=4
                )
                ttk.Combobox(
                    self.params_col, textvariable=self.image_format_var,
                    values=("jpeg", "png"), state="readonly", width=12,
                ).grid(row=row, column=1, sticky="w", pady=4)
                row += 1
            ttk.Label(self.params_col, text="Качество JPEG (1–100; PNG без потерь):", style="Card.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=1, to=100, textvariable=self.image_quality_var,
                width=8,
            ).grid(row=row, column=1, sticky="w", pady=4)
            row += 1

            ttk.Label(self.params_col, text="Уменьшить размер:", style="Card.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=4
            )
            resize_box = ttk.Frame(self.params_col, style="Card.TFrame")
            resize_box.grid(row=row, column=1, columnspan=3, sticky="w", pady=4)
            ttk.Combobox(
                resize_box, textvariable=self.image_resize_mode_var, state="readonly", width=18,
                values=("none", "max_side", "percent", "width", "height"),
            ).pack(side="left")
            ttk.Spinbox(
                resize_box, from_=1, to=100000, textvariable=self.image_resize_value_var,
                width=8,
            ).pack(side="left", padx=(8, 0))
            ttk.Label(
                self.params_col,
                text=("Режимы: none — без изменения; max_side — длинная сторона в px; "
                      "percent — проценты (1–100); width / height — сторона в px с сохранением пропорций. "
                      "Маленькие изображения не увеличиваются."),
                style="CardMuted.TLabel", wraplength=500, justify="left",
            ).grid(row=row + 1, column=0, columnspan=4, sticky="w", pady=(0, 2))
            row += 2

            ttk.Label(self.params_col, text="Шаблон имени (без расширения):", style="Card.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Entry(
                self.params_col, textvariable=self.image_name_template_var, width=28,
            ).grid(row=row, column=1, sticky="we", pady=4)
            ttk.Label(self.params_col, text="Начальный №:", style="Card.TLabel").grid(
                row=row, column=2, sticky="e", padx=(8, 6), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=0, to=999999, textvariable=self.image_start_number_var,
                width=7,
            ).grid(row=row, column=3, sticky="w", pady=4)
            row += 1
            ttk.Label(
                self.params_col,
                text=("Токены шаблона: * — исходное имя, $P — папка, $Y $M $D $H $N $S — дата/время "
                      "(EXIF съёмки, иначе изменение файла), # — номер (## = 01). "
                      "Пустой шаблон — стандартные имена (_сжатый / _jpg / _png). Оригиналы не переименовываются."),
                style="CardMuted.TLabel", wraplength=500, justify="left",
            ).grid(row=row, column=0, columnspan=4, sticky="w", pady=(0, 2))
            row += 1

            ttk.Label(self.params_col, text="Водяной знак (текст):", style="Card.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Entry(
                self.params_col, textvariable=self.image_watermark_text_var, width=24,
            ).grid(row=row, column=1, sticky="we", pady=4)
            ttk.Label(self.params_col, text="Позиция:", style="Card.TLabel").grid(
                row=row, column=2, sticky="e", padx=(8, 6), pady=4
            )
            ttk.Combobox(
                self.params_col, textvariable=self.image_watermark_pos_var, state="readonly",
                width=6, values=cu.IMAGE_WATERMARK_POSITIONS,
            ).grid(row=row, column=3, sticky="w", pady=4)
            row += 1
            ttk.Label(self.params_col, text="Прозрачность водяного знака (%):", style="Card.TLabel").grid(
                row=row, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=0, to=100, textvariable=self.image_watermark_opacity_var,
                width=8,
            ).grid(row=row, column=1, sticky="w", pady=4)
            row += 1

            ttk.Label(
                self.params_col,
                text=("Для PNG применяется оптимизация без потерь; уменьшение размера не гарантируется. "
                      "Оригиналы сохраняются. Прозрачность при JPEG заменяется белым фоном."),
                style="CardMuted.TLabel", wraplength=500, justify="left",
            ).grid(row=row, column=0, columnspan=4, sticky="w", pady=(6, 0))

        elif mode == "md":
            ttk.Label(self.params_col, text="OCR-движок:", style="Card.TLabel").grid(
                row=1, column=0, sticky="w", padx=(0, 8), pady=3
            )
            ttk.Combobox(
                self.params_col,
                textvariable=self.ocr_engine_var,
                values=("tesseract", "rapidocr", "easyocr"),
                state="readonly",
                width=14,
            ).grid(row=1, column=1, sticky="w", pady=3)

            ttk.Label(self.params_col, text="Языки OCR:", style="Card.TLabel").grid(
                row=1, column=2, sticky="w", padx=(16, 8), pady=3
            )
            ttk.Entry(
                self.params_col, textvariable=self.ocr_lang_var, width=14
            ).grid(row=1, column=3, sticky="w", pady=3)

            ttk.Label(self.params_col, text="Потоков:", style="Card.TLabel").grid(
                row=2, column=0, sticky="w", padx=(0, 8), pady=3
            )
            ttk.Spinbox(
                self.params_col, from_=1, to=32, textvariable=self.threads_var, width=7
            ).grid(row=2, column=1, sticky="w", pady=3)

            ttk.Checkbutton(
                self.params_col,
                text="Использовать кэш",
                variable=self.use_cache_var,
                style="Card.TCheckbutton",
            ).grid(row=2, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=3)

            ttk.Checkbutton(
                self.params_col,
                text="Принудительный OCR для всех страниц PDF",
                variable=self.force_ocr_var,
                style="Card.TCheckbutton",
            ).grid(row=3, column=0, columnspan=4, sticky="w", pady=(5, 2))
            ttk.Checkbutton(
                self.params_col,
                text="Smart OCR (резервный движок при низком качестве)",
                variable=self.smart_ocr_var,
                style="Card.TCheckbutton",
            ).grid(row=4, column=0, columnspan=4, sticky="w", pady=2)
            ttk.Checkbutton(
                self.params_col,
                text="Автоочистка Markdown (regex-исправления OCR)",
                variable=self.clean_md_var,
                style="Card.TCheckbutton",
            ).grid(row=5, column=0, columnspan=2, sticky="w", pady=2)
            ttk.Checkbutton(
                self.params_col,
                text="Препроцессинг для Tesseract",
                variable=self.preprocess_tess_var,
                style="Card.TCheckbutton",
            ).grid(row=5, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=2)
            ttk.Checkbutton(
                self.params_col,
                text="Автообучение OCR по парному исходнику (.docx/.doc/.rtf)",
                variable=self.auto_source_var,
                style="Card.TCheckbutton",
            ).grid(row=6, column=0, columnspan=4, sticky="w", pady=2)

        elif mode in ("pdfdocx", "pdfxlsx"):
            ttk.Label(self.params_col,
                      text="Текстовые страницы читаются напрямую; сканы распознаются локально через Tesseract. Таблицы приблизительные, изображения и сложная вёрстка не сохраняются. Зашифрованные PDF не поддерживаются.",
                      style="Card.TLabel", justify="left", wraplength=520).grid(row=1, column=0, columnspan=4, sticky="nw", pady=4)
            ttk.Label(self.params_col, text="Языки OCR:", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=4)
            ttk.Entry(self.params_col, textvariable=self.ocr_lang_var, width=16).grid(row=2, column=1, sticky="w", pady=4)

        elif mode == "compress":
            info_text = (
                "Режим структурной оптимизации PDF без пересжатия страниц:\n\n"
                "• Сохраняет исходные цвета, векторный текст, поиск и закладки.\n"
                "• Создаёт копию «*_сжатый.pdf» рядом с оригиналом только если она меньше.\n"
                "• Уже существующую копию не перезаписывает.\n"
                "• Защищённые паролем, подписанные и повреждённые PDF пропускает без изменений.\n"
                "• OCR, DPI и качество JPEG в этом режиме не используются."
            )
            ttk.Label(
                self.params_col,
                text=info_text,
                style="Card.TLabel",
                justify="left",
                wraplength=520,
            ).grid(row=1, column=0, columnspan=4, sticky="nw", pady=(4, 0))

        elif mode == "pdf":
            ttk.Label(self.params_col, text="DPI (10–1200):", style="Card.TLabel").grid(
                row=1, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col,
                from_=10,
                to=1200,
                increment=10,
                textvariable=self.dpi_var,
                width=9,
            ).grid(row=1, column=1, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Качество JPEG (0–100):", style="Card.TLabel").grid(
                row=1, column=2, sticky="w", padx=(16, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col,
                from_=0,
                to=100,
                increment=5,
                textvariable=self.quality_var,
                width=9,
            ).grid(row=1, column=3, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Поворот (°):", style="Card.TLabel").grid(
                row=2, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Entry(
                self.params_col, textvariable=self.rotation_var, width=10
            ).grid(row=2, column=1, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Артефакты (0–100):", style="Card.TLabel").grid(
                row=2, column=2, sticky="w", padx=(16, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col,
                from_=0,
                to=100,
                increment=5,
                textvariable=self.artifact_var,
                width=9,
            ).grid(row=2, column=3, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Потоков:", style="Card.TLabel").grid(
                row=3, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=1, to=32, textvariable=self.threads_var, width=9
            ).grid(row=3, column=1, sticky="w", pady=4)

            ttk.Checkbutton(
                self.params_col,
                text="Использовать кэш",
                variable=self.use_cache_var,
                style="Card.TCheckbutton",
            ).grid(row=3, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=4)

            ttk.Label(self.params_col, text="Правила (опц.):", style="Card.TLabel").grid(
                row=4, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Entry(
                self.params_col, textvariable=self.rules_var
            ).grid(row=4, column=1, columnspan=3, sticky="ew", pady=4)
            ttk.Label(
                self.params_col,
                text="Пример: even:rot=0.8;odd:rot=-0.6,art=0.15;range:1-5:rot=1",
                style="CardMuted.TLabel",
            ).grid(row=5, column=1, columnspan=3, sticky="w")

        elif mode == "word":
            ttk.Label(self.params_col, text="Подрежим:", style="Card.TLabel").grid(
                row=1, column=0, sticky="w", padx=(0, 8), pady=4
            )
            cb = ttk.Combobox(
                self.params_col,
                textvariable=self.word_mode_var,
                values=[text for _, text in WORD_MODE_ITEMS],
                state="readonly",
                width=46,
            )
            cb.grid(row=1, column=1, columnspan=3, sticky="ew", pady=4)
            cb.bind("<<ComboboxSelected>>", lambda _e: self._on_mode_change())

            wm = self._selected_word_mode_key()
            row = 2
            if wm in ("scan", "safe-flatten"):
                ttk.Label(self.params_col, text="DPI (10–1200):", style="Card.TLabel").grid(
                    row=row, column=0, sticky="w", padx=(0, 8), pady=4
                )
                ttk.Spinbox(
                    self.params_col,
                    from_=10,
                    to=1200,
                    increment=10,
                    textvariable=self.dpi_var,
                    width=9,
                ).grid(row=row, column=1, sticky="w", pady=4)
                ttk.Label(self.params_col, text="JPEG (0–100):", style="Card.TLabel").grid(
                    row=row, column=2, sticky="w", padx=(16, 8), pady=4
                )
                ttk.Spinbox(
                    self.params_col,
                    from_=0,
                    to=100,
                    increment=5,
                    textvariable=self.quality_var,
                    width=9,
                ).grid(row=row, column=3, sticky="w", pady=4)
                row += 1
            if wm == "scan":
                ttk.Label(self.params_col, text="Поворот (°):", style="Card.TLabel").grid(
                    row=row, column=0, sticky="w", padx=(0, 8), pady=4
                )
                ttk.Entry(
                    self.params_col, textvariable=self.rotation_var, width=10
                ).grid(row=row, column=1, sticky="w", pady=4)
                ttk.Label(self.params_col, text="Артефакты (0–100):", style="Card.TLabel").grid(
                    row=row, column=2, sticky="w", padx=(16, 8), pady=4
                )
                ttk.Spinbox(
                    self.params_col,
                    from_=0,
                    to=100,
                    increment=5,
                    textvariable=self.artifact_var,
                    width=9,
                ).grid(row=row, column=3, sticky="w", pady=4)
                row += 1
            if wm == "safe-flatten":
                ttk.Checkbutton(
                    self.params_col,
                    text="Чёрно-белый (grayscale)",
                    variable=self.grayscale_var,
                    style="Card.TCheckbutton",
                ).grid(row=row, column=0, columnspan=2, sticky="w", pady=4)
                row += 1

            ttk.Checkbutton(
                self.params_col,
                text="Использовать кэш",
                variable=self.use_cache_var,
                style="Card.TCheckbutton",
            ).grid(row=row, column=0, columnspan=4, sticky="w", pady=4)
            ttk.Label(
                self.params_col,
                text=(
                    "По умолчанию создаётся *_скан.pdf. "
                    "Файлы открываются в изолированном Word строго ReadOnly (без макросов)."
                ),
                style="CardMuted.TLabel",
            ).grid(row=row + 1, column=0, columnspan=4, sticky="w", pady=(3, 0))

    # ---- Управление таблицей файлов и галочками ----
    def _render_simple_options(self, mode):
        ttk = self.ttk
        row = 1
        def field(title, variable, choices=None):
            nonlocal row
            ttk.Label(self.params_col, text=title, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=5)
            if choices is None:
                widget = ttk.Entry(self.params_col, textvariable=variable, width=16)
            else:
                widget = ttk.Combobox(self.params_col, textvariable=variable, values=choices, state="readonly", width=32)
            widget.grid(row=row, column=1, columnspan=3, sticky="w", pady=5)
            row += 1
            return widget
        if mode == "word":
            widget = field("Вид PDF", self.word_mode_var, [label for _, label in WORD_MODE_ITEMS])
            widget.bind("<<ComboboxSelected>>", lambda _event: self._on_mode_change())
        if mode == "pdf" or mode == "word" and self._selected_word_mode_key() in ("scan", "safe-flatten"):
            field("Разрешение, DPI", self.dpi_var)
            field("Качество JPEG, 0–100", self.quality_var)
        if mode in ("image-compress", "image-convert"):
            if mode == "image-convert":
                field("Формат результата", self.image_format_var, ("jpeg", "png"))
            field("Качество JPEG, 1–100", self.image_quality_var)
        if mode in ("md", "pdfdocx", "pdfxlsx"):
            field("Языки OCR", self.ocr_lang_var)
            if mode == "md":
                field("Движок OCR", self.ocr_engine_var, ("tesseract", "easyocr", "rapidocr"))
        ttk.Label(self.params_col, text="Дополнительные настройки сохранены и продолжают действовать.\n"
                  "Чтобы проверить их, снимите «Простой режим». Используйте «Проба…» перед большим пакетом.",
                  style="CardMuted.TLabel", wraplength=490).grid(row=row, column=0, columnspan=4, sticky="w", pady=12)

    def _row_values_and_tag(self, entry, mode):
        compat = is_entry_compatible(entry, mode)
        mark = CHECK_ON if entry.checked else CHECK_OFF
        values = (
            mark,
            tk_safe(entry.name),
            CATEGORY_LABELS.get(entry.category, entry.category),
            entry_status_label(entry, mode),
            format_file_size(entry.size_bytes),
            tk_safe(entry.location_label),
        )
        if not compat:
            tag = "incompat"
        elif entry.checked:
            tag = "compat_checked"
        else:
            tag = "compat_unchecked"
        return values, tag

    def _iid_for_key(self, key):
        iid = self._key_to_iid.get(key)
        if iid is None:
            self._next_iid += 1
            iid = f"f{self._next_iid}"
            self._key_to_iid[key] = iid
            self._iid_to_key[iid] = key
        return iid

    def _selected_keys(self):
        out = []
        for iid in self.file_tree.selection():
            key = self._iid_to_key.get(iid)
            if key is not None:
                out.append(key)
        return out

    def _update_single_row(self, key):
        entry = self.model.get(key)
        iid = self._key_to_iid.get(key)
        if entry is None or iid is None or not self.file_tree.exists(iid):
            return
        values, tag = self._row_values_and_tag(entry, self.mode_var.get())
        self.file_tree.item(iid, values=values, tags=(tag,))

    def _update_summary_and_button(self):
        mode = self.mode_var.get()
        if self._active_scans > 0:
            self.summary_var.set("Сканирование выбранных путей…")
            self.summary_label.configure(style="CardMuted.TLabel")
        else:
            text, tone = self.model.format_summary(mode)
            self.summary_var.set(tk_safe(text))
            style_name = {
                "ok": "CardOk.TLabel",
                "warn": "CardWarn.TLabel",
                "muted": "CardMuted.TLabel",
            }[tone]
            self.summary_label.configure(style=style_name)

        stats = self.model.count_stats(mode)
        if stats["runnable"] > 0:
            self.btn_start.configure(text=f"▶  Запустить ({stats['runnable']})")
        else:
            self.btn_start.configure(text="▶  Запустить обработку")

        # Заголовок колонки галочек показывает состояние видимых строк
        if self._visible_keys:
            vis = [self.model.get(k) for k in self._visible_keys]
            vis = [e for e in vis if e is not None]
            compat_vis = [e for e in vis if is_entry_compatible(e, mode)]
            target = compat_vis or vis
            all_on = bool(target) and all(e.checked for e in target)
            self.file_tree.heading("check", text=CHECK_ON if all_on else CHECK_OFF)
        else:
            self.file_tree.heading("check", text=CHECK_ON)

        self._update_size_estimate()

    def _refresh_tree(self):
        mode = self.mode_var.get()
        selected_keys = set(self._selected_keys())
        existing = self.file_tree.get_children()
        if existing:
            self.file_tree.delete(*existing)
        visible = self.model.get_visible_entries(
            mode,
            only_compatible=self.only_compatible_var.get(),
            query=self.filter_var.get(),
        )
        self._visible_keys = []
        restore_iids = []
        for entry in visible:
            iid = self._iid_for_key(entry.key)
            values, tag = self._row_values_and_tag(entry, mode)
            self.file_tree.insert("", "end", iid=iid, values=values, tags=(tag,))
            self._visible_keys.append(entry.key)
            if entry.key in selected_keys:
                restore_iids.append(iid)
        if restore_iids:
            self.file_tree.selection_set(restore_iids)
        self._update_summary_and_button()

    def _on_tree_click(self, event):
        region = self.file_tree.identify_region(event.x, event.y)
        col = self.file_tree.identify_column(event.x)
        if region == "heading" and col == "#1":
            if not self._running:
                self._toggle_all_visible()
            return "break"
        if region == "cell" and col == "#1":
            if self._running:
                return "break"
            iid = self.file_tree.identify_row(event.y)
            key = self._iid_to_key.get(iid) if iid else None
            if key is not None:
                self.model.toggle(key)
                self._update_single_row(key)
                self._update_summary_and_button()
            return "break"
        return None

    def _on_tree_double_click(self, event):
        if self._running:
            return "break"
        region = self.file_tree.identify_region(event.x, event.y)
        col = self.file_tree.identify_column(event.x)
        if region == "cell" and col != "#1":
            iid = self.file_tree.identify_row(event.y)
            key = self._iid_to_key.get(iid) if iid else None
            if key is not None:
                self.model.toggle(key)
                self._update_single_row(key)
                self._update_summary_and_button()
            return "break"
        return None

    def _on_tree_space(self, _event=None):
        if self._running:
            return "break"
        keys = self._selected_keys()
        if not keys:
            return "break"
        self.model.toggle_group(keys)
        for key in keys:
            self._update_single_row(key)
        self._update_summary_and_button()
        return "break"

    def _on_tree_context_menu(self, event):
        iid = self.file_tree.identify_row(event.y)
        if iid and iid not in self.file_tree.selection():
            self.file_tree.selection_set(iid)
        if not self.file_tree.selection():
            return
        state = "disabled" if self._running else "normal"
        self._tree_menu.entryconfig(0, state=state)
        self._tree_menu.entryconfig(1, state=state)
        self._tree_menu.entryconfig(4, state=state)
        try:
            self._tree_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._tree_menu.grab_release()

    def _set_selected_checked(self, value):
        if self._running:
            return
        keys = self._selected_keys()
        if not keys:
            return
        self.model.set_checked(keys, value)
        for key in keys:
            self._update_single_row(key)
        self._update_summary_and_button()

    def _check_all_visible(self):
        if self._running or not self._visible_keys:
            return
        mode = self.mode_var.get()
        compat_keys = [
            k for k in self._visible_keys
            if (e := self.model.get(k)) is not None and is_entry_compatible(e, mode)
        ]
        targets = compat_keys or list(self._visible_keys)
        self.model.set_checked(targets, True)
        for key in targets:
            self._update_single_row(key)
        self._update_summary_and_button()

    def _uncheck_all_visible(self):
        if self._running or not self._visible_keys:
            return
        self.model.set_checked(self._visible_keys, False)
        for key in self._visible_keys:
            self._update_single_row(key)
        self._update_summary_and_button()

    def _toggle_all_visible(self):
        if self._running or not self._visible_keys:
            return
        mode = self.mode_var.get()
        compat_keys = [
            k for k in self._visible_keys
            if (e := self.model.get(k)) is not None and is_entry_compatible(e, mode)
        ]
        targets = compat_keys or list(self._visible_keys)
        all_on = all(
            (e := self.model.get(k)) is not None and e.checked for k in targets
        )
        if all_on:
            self._uncheck_all_visible()
        else:
            self._check_all_visible()

    def add_paths(self, new_paths, sync=False):
        items = split_dialog_paths(
            new_paths, splitlist=getattr(self.root.tk, "splitlist", None)
        )
        if not items:
            return
        if sync:
            scanned, warnings = scan_input_paths(items)
            self._apply_scan_batch(scanned, warnings)
            return
        epoch = self._clear_epoch
        self._active_scans += 1
        self._update_summary_and_button()

        def worker():
            try:
                scanned, warnings = scan_input_paths(items)
            except Exception as exc:
                scanned, warnings = [], [f"❌ Ошибка сканирования: {exc}"]
            self._ui_queue.put(("ingest_done", (epoch, scanned, warnings)))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_scan_batch(self, scanned, warnings):
        for msg in warnings:
            self._append_log(msg)
        added, upgraded = self.model.merge_entries(scanned)
        if added or upgraded:
            mode = self.mode_var.get()
            incompat_added = sum(
                1 for e in scanned if not is_entry_compatible(e, mode)
            )
            if self.only_compatible_var.get() and incompat_added:
                self._append_log(
                    f"[ИНФО] Добавлено файлов другого формата: {incompat_added}. "
                    "Снимите «Только подходящие для режима» или переключите режим."
                )
        self._refresh_tree()
        # Limited, sequential background sampling avoids freezing the UI on large batches.
        pdfs = [e for e in scanned if e.category == "pdf"]
        epoch = self._clear_epoch
        def inspect_worker():
            with self._assessment_lock:
                for entry in pdfs[:20]:
                    if epoch != self._clear_epoch:
                        return
                    try:
                        if entry.size_bytes <= 0 or entry.size_bytes > 30 * 1024 * 1024:
                            summary = "Анализ пропущен: неизвестный размер или более 30 МБ"
                        else:
                            summary = cu.inspect_pdf_for_office(entry.path)
                    except Exception as exc:
                        summary = f"Предварительный анализ недоступен: {exc}"
                    self._ui_queue.put(("pdf_assessment", (epoch, entry.key, summary)))
                if len(pdfs) > 20:
                    self._ui_queue.put(("log", "[ИНФО] Автоматически проверены первые 20 PDF; остальные не оценены."))
        if pdfs:
            threading.Thread(target=inspect_worker, daemon=True).start()

    def _pick_files(self):
        from tkinter import filedialog
        chosen = filedialog.askopenfilenames(
            parent=self.root,
            title="Выберите документы",
            filetypes=SUPPORTED_DIALOG_TYPES,
        )
        if chosen:
            self.add_paths(chosen)

    def _pick_folder(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(
            parent=self.root,
            title="Выберите папку с документами",
        )
        if folder:
            self.add_paths([folder])

    def _pick_output_dir(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(
            parent=self.root,
            title="Выберите папку для сохранения результатов",
        )
        if folder:
            self.output_dir_var.set(folder)

    def _remove_selected(self):
        if self._running:
            return
        keys = self._selected_keys()
        if not keys:
            return
        self.model.remove(keys)
        for key in keys:
            iid = self._key_to_iid.pop(key, None)
            if iid is not None:
                self._iid_to_key.pop(iid, None)
        self._refresh_tree()

    def _clear_paths(self):
        if self._running:
            return
        self._clear_epoch += 1
        self._active_scans = 0
        self.model.clear()
        self._iid_to_key.clear()
        self._key_to_iid.clear()
        self._refresh_tree()

    def _open_selected_folder(self, _event=None):
        keys = self._selected_keys()
        if not keys:
            return
        entry = self.model.get(keys[0])
        if entry is not None:
            _open_in_file_manager(entry.path)

    # ---- Окружение и утилиты ----
    def _check_env_async(self):
        info = cu.check_environment()
        self._ui_queue.put(("env_done", info))

    def _show_diagnostics(self):
        from tkinter import messagebox
        lines = []
        info = cu.check_environment()
        self._env_info = info
        self._update_env_badge(info)
        cu.print_environment_report(info, log_callback=lines.append)
        messagebox.showinfo(
            "Диагностика окружения", tk_safe("\n".join(lines)), parent=self.root
        )

    def _update_env_badge(self, info):
        texe = info["tesseract_exe"]
        langs = info["tesseract_langs"]
        if texe:
            ocr_txt = f"OCR: OK ({','.join(langs[:4]) or 'нет языков'})"
        else:
            ocr_txt = "OCR: нет Tesseract"
        word_ready = True
        if sys.platform == "win32":
            word_ready = bool(info["modules"]["pywin32"])
            word_txt = "Word COM: OK" if word_ready else "Word COM: нет"
            self.env_badge_var.set(f"{word_txt}  |  {ocr_txt}")
        else:
            self.env_badge_var.set(ocr_txt)
        ocr_ready = bool(texe and langs)
        self.env_label.configure(
            style="StatusOk.TLabel" if word_ready and ocr_ready else "StatusWarn.TLabel"
        )

    def _clear_cache_action(self):
        from tkinter import messagebox
        if self._running:
            return
        if not messagebox.askyesno(
            "Очистка кэша",
            "Удалить кэш обработанных файлов (.converter_cache.db)?",
            parent=self.root,
        ):
            return
        ok = cu.clear_cache()
        self._append_log(
            "✅ Кэш очищен." if ok else "⚠️  Не удалось полностью очистить кэш."
        )

    def _refresh_sendto_button(self):
        if getattr(self, "btn_sendto", None) is None:
            return
        link = _sendto_shortcut_path()
        exists = link is not None and link.exists()
        label = "✓ Убрать из SendTo" if exists else "Добавить в SendTo"
        try:
            self.btn_sendto.configure(text=label)
        except Exception:
            pass

    def _toggle_sendto(self):
        from tkinter import messagebox
        link = _sendto_shortcut_path()
        exists = link is not None and link.exists()
        if exists:
            cur_exe = str(Path(sys.executable).resolve()).lower()
            old_target = _read_sendto_target(link)
            if old_target and str(Path(old_target)).lower() != cur_exe and getattr(sys, "frozen", False):
                choice = messagebox.askyesnocancel(
                    "Меню «Отправить» (SendTo)",
                    f"Ярлык «Converter Unified» указывает на другой файл:\n{old_target}\n\n"
                    "Да — обновить ярлык на текущий .exe\n"
                    "Нет — удалить ярлык из меню «Отправить»",
                    parent=self.root,
                )
                if choice is None:
                    return
                ok, msg = _manage_sendto_shortcut(remove=(not choice))
            else:
                if not messagebox.askyesno(
                    "Меню «Отправить» (SendTo)",
                    "Ярлык «Converter Unified» уже установлен в меню «Отправить».\n"
                    "Удалить его?",
                    parent=self.root,
                ):
                    return
                ok, msg = _manage_sendto_shortcut(remove=True)
        else:
            ok, msg = _manage_sendto_shortcut(remove=False)
        self._refresh_sendto_button()
        if ok:
            messagebox.showinfo("Меню «Отправить» (SendTo)", tk_safe(msg), parent=self.root)
            self._append_log(f"✅ {msg.splitlines()[0]}")
        else:
            messagebox.showerror("Меню «Отправить» (SendTo)", tk_safe(msg), parent=self.root)
            self._append_log(f"❌ {msg}")

    def _show_corrections(self):
        from tkinter import filedialog, messagebox
        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.root)
        win.title("База исправлений OCR")
        win.geometry("900x450")
        win.transient(self.root)

        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        cols = ("err", "corr", "eng", "freq", "enabled")
        tree = ttk.Treeview(frame, columns=cols, show="headings")
        tree.heading("err", text="Ошибка OCR")
        tree.heading("corr", text="Исправление")
        tree.heading("eng", text="Движок")
        tree.heading("freq", text="Частота")
        tree.heading("enabled", text="Применяется")
        tree.column("enabled", width=100, anchor="center")
        tree.column("err", width=210)
        tree.column("corr", width=210)
        tree.column("eng", width=100, anchor="center")
        tree.column("freq", width=70, anchor="center")
        tree.grid(row=0, column=0, sticky="nsew")

        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=sb.set)

        rule_keys = {}
        def reload_rows():
            rule_keys.clear()
            for item in tree.get_children():
                tree.delete(item)
            try:
                rows = cu.load_corrections(include_disabled=True)
                disabled = cu.disabled_correction_rules()
                for index, (err, corr, eng, freq) in enumerate(rows):
                    key = (err, corr, eng or "")
                    rule_keys[str(index)] = key
                    tree.insert(
                        "",
                        "end", iid=str(index),
                        values=(tk_safe(err), tk_safe(corr), tk_safe(eng or "любой"), freq,
                                "Нет" if key in disabled else "Да"),
                    )
            except Exception as exc:
                messagebox.showerror("Ошибка", tk_safe(str(exc)), parent=win)

        def export_rows():
            dest = filedialog.asksaveasfilename(
                parent=win,
                title="Экспорт базы исправлений",
                defaultextension=".tsv",
                filetypes=[("TSV", "*.tsv"), ("Все файлы", "*.*")],
            )
            if not dest:
                return
            rows = cu.load_corrections()
            lines = ["# error_text\tcorrect_text\tengine\tfrequency"]
            for err, corr, eng, freq in rows:
                lines.append(f"{err}\t{corr}\t{eng or ''}\t{freq}")
            cu.atomic_write_text(dest, "\n".join(lines) + "\n")
            messagebox.showinfo(
                "Готово", f"Экспортировано записей: {len(rows)}", parent=win
            )

        def clear_rows():
            if self._running:
                messagebox.showwarning("Правила OCR", "Дождитесь завершения пакета.", parent=win)
                return
            if not messagebox.askyesno(
                "Очистить базу", "Удалить все сохранённые исправления OCR?", parent=win
            ):
                return
            cu.clear_corrections(log_callback=lambda m: self._ui_queue.put(("log", m)))
            reload_rows()

        def switch_rule(enabled=None, undo=False):
            if self._running:
                messagebox.showwarning("Правила OCR", "Дождитесь завершения пакета, чтобы не менять правила во время работы.", parent=win)
                return
            selected = tree.selection()
            if not selected:
                return
            try:
                for iid in selected:
                    cu.manage_correction_rule(*rule_keys[iid], enabled=enabled, undo=undo)
                reload_rows()
            except Exception as exc:
                messagebox.showerror("Правило OCR", tk_safe(str(exc)), parent=win)

        bar = ttk.Frame(frame)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(bar, text="Включить", command=lambda: switch_rule(True)).pack(side="left")
        ttk.Button(bar, text="Отключить", command=lambda: switch_rule(False)).pack(side="left", padx=4)
        ttk.Button(bar, text="Откат переключения", command=lambda: switch_rule(undo=True)).pack(side="left", padx=4)
        ttk.Button(bar, text="Экспорт TSV", command=export_rows).pack(side="left")
        ttk.Button(bar, text="Очистить базу", command=clear_rows).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(bar, text="Закрыть", command=win.destroy).pack(side="right")
        reload_rows()

    # ---- Запуск / остановка ----
    def _parse_params(self):
        mode = self.mode_var.get()
        try:
            threads = max(1, min(32, int(self.threads_var.get().strip() or "4")))
        except ValueError as exc:
            raise ValueError("Поле «Потоков» должно быть целым числом (1–32).") from exc
        try:
            dpi = int(self.dpi_var.get().strip() or "100")
            if not (10 <= dpi <= 1200):
                raise ValueError
        except ValueError as exc:
            raise ValueError("DPI должен быть целым числом от 10 до 1200.") from exc
        try:
            quality = int(self.quality_var.get().strip() or "50")
            if not (0 <= quality <= 100):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Качество JPEG должно быть от 0 до 100.") from exc
        try:
            rotation = float(
                (self.rotation_var.get().strip() or "0").replace(",", ".")
            )
            if not (-360.0 <= rotation <= 360.0):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Угол поворота должен быть от -360 до 360.") from exc
        try:
            art_pct = int(self.artifact_var.get().strip() or "0")
            if not (0 <= art_pct <= 100):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Артефакты должны быть целым числом от 0 до 100.") from exc

        try:
            image_quality = int(self.image_quality_var.get().strip() or "85")
            if not (1 <= image_quality <= 100):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Качество JPEG для изображений должно быть от 1 до 100.") from exc

        image_resize = None
        resize_mode = self.image_resize_mode_var.get().strip() or "none"
        resize_raw = self.image_resize_value_var.get().strip()
        if resize_mode != "none" and resize_raw:
            try:
                resize_value = int(resize_raw)
            except ValueError as exc:
                raise ValueError(
                    "Размер изображения должен быть целым числом (длинная сторона в px или %)."
                ) from exc
            if resize_value < 1:
                raise ValueError("Размер изображения должен быть больше нуля.")
            if resize_mode == "percent":
                if resize_value > 100:
                    raise ValueError("Процент масштаба должен быть от 1 до 100.")
                image_resize = {"percent": resize_value, "no_upscale": True}
            elif resize_mode == "max_side":
                image_resize = {"max_side": resize_value, "no_upscale": True}
            elif resize_mode == "width":
                image_resize = {"width": resize_value, "no_upscale": True}
            elif resize_mode == "height":
                image_resize = {"height": resize_value, "no_upscale": True}

        name_template = self.image_name_template_var.get().strip() or None
        try:
            image_start_number = int(self.image_start_number_var.get().strip() or "1")
            if image_start_number < 0:
                raise ValueError
        except ValueError as exc:
            raise ValueError("Начальный номер для шаблона имени должен быть целым числом ≥ 0.") from exc

        wm_text = self.image_watermark_text_var.get().strip()
        wm_pos = self.image_watermark_pos_var.get().strip() or "br"
        if wm_pos not in cu.IMAGE_WATERMARK_POSITIONS:
            wm_pos = "br"
        try:
            wm_opacity = int(self.image_watermark_opacity_var.get().strip() or "60")
            if not (0 <= wm_opacity <= 100):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Прозрачность водяного знака должна быть от 0 до 100.") from exc
        watermark = None
        if wm_text:
            watermark = {
                "text": wm_text,
                "position": wm_pos,
                "opacity": wm_opacity,
            }
        rules_raw = self.rules_var.get().strip()
        rules = (
            cu.parse_rules(rules_raw)
            if (mode == "pdf" and rules_raw)
            else [("all", rotation, art_pct / 100.0)]
        )
        return {
            "mode": mode,
            "word_mode": self._selected_word_mode_key(),
            "dpi": dpi,
            "quality": quality,
            "image_quality": image_quality,
            "image_format": self.image_format_var.get(),
            "image_resize": image_resize,
            "image_name_template": name_template,
            "image_start_number": image_start_number,
            "image_watermark": watermark,
            "output_dir": self.output_dir_var.get().strip() or None,
            "keep_tree": bool(self.keep_tree_var.get()),
            "save_report": bool(self.save_report_var.get()),
            "grayscale": self.grayscale_var.get(),
            "ocr_engine": self.ocr_engine_var.get(),
            "ocr_lang": self.ocr_lang_var.get().strip() or cu.OCR_LANG_DEFAULT,
            "force_ocr": self.force_ocr_var.get(),
            "smart_ocr": self.smart_ocr_var.get(),
            "clean_regex": self.clean_md_var.get(),
            "preprocess_tesseract": self.preprocess_tess_var.get(),
            "auto_source": self.auto_source_var.get(),
            "use_cache": self.use_cache_var.get(),
            "threads": threads,
            "rules": rules,
        }

    def _set_running(self, active):
        self._running = active
        state = "disabled" if active else "normal"
        self.btn_start.configure(
            state=state, bg=self.DISABLED if active else self.ACCENT
        )
        self.btn_stop.configure(state="normal" if active else "disabled")
        for widget in (
            self.btn_add_files,
            self.btn_add_dir,
            self.btn_remove,
            self.btn_clear,
            self.btn_check_all,
            self.btn_uncheck_all,
            self.btn_clear_cache,
            self.btn_corrections,
            self.btn_jobs,
            self.btn_trial,
            *self._mode_radios,
        ):
            widget.configure(state=state)

    def _start(self, journal_requested=False):
        from tkinter import messagebox
        if self._running:
            return
        if self._active_scans > 0:
            messagebox.showinfo(
                "Сканирование",
                "Идёт сканирование выбранных путей. Дождитесь завершения и нажмите снова.",
                parent=self.root,
            )
            return
        if len(self.model) == 0:
            messagebox.showwarning(
                "Нет файлов",
                "Добавьте хотя бы один файл или папку для обработки.",
                parent=self.root,
            )
            return

        mode = self.mode_var.get()
        stats = self.model.count_stats(mode)
        runnable = self.model.get_runnable_files(mode)

        if not runnable:
            if stats["compatible_total"] > 0:
                messagebox.showwarning(
                    "Файлы не отмечены",
                    f"В списке есть подходящие файлы ({stats['compatible_total']}), "
                    "но ни один не отмечен галочкой.\n\n"
                    f"Поставьте галочки ({CHECK_ON}) напротив нужных файлов "
                    "или нажмите «Выбрать все».",
                    parent=self.root,
                )
                return

            checked_incompat = self.model.get_checked_incompatible(mode)
            candidates = checked_incompat or self.model.entries
            suggestion = suggest_mode_for_entries(candidates, mode)
            breakdown = format_category_breakdown(candidates) or "нет"
            cur_title = MODE_TITLES.get(mode, mode)
            if suggestion is not None:
                sug_key, sug_title = suggestion
                if sug_key == "word" and self._selected_word_mode_key() != "scan":
                    sug_title = f"Word / Excel → PDF ({self._selected_word_mode_key()})"
                if messagebox.askyesno(
                    "Другой формат файлов",
                    f"Для режима «{cur_title}» нет подходящих файлов.\n"
                    f"Выбрано: {breakdown}.\n\n"
                    f"Переключиться на «{sug_title}» и запустить обработку?",
                    parent=self.root,
                ):
                    if not checked_incompat:
                        self.model.set_checked([e.key for e in candidates], True)
                    self.mode_var.set(sug_key)
                    self._on_mode_change()
                    mode = sug_key
                    stats = self.model.count_stats(mode)
                    runnable = self.model.get_runnable_files(mode)
                else:
                    self._append_log(
                        f"⚠️  Режим «{cur_title}» не подходит для выбранных файлов ({breakdown})."
                    )
                    return
            if not runnable:
                messagebox.showwarning(
                    "Нет подходящих файлов",
                    f"В режиме «{cur_title}» нет подходящих файлов ({breakdown}).\n"
                    "Выберите другой режим обработки.",
                    parent=self.root,
                )
                return

        try:
            params = self._parse_params()
        except ValueError as exc:
            messagebox.showerror("Неверные параметры", str(exc), parent=self.root)
            return

        if journal_requested and params["mode"] not in ("word", "pdf", "md", "pdfdocx", "pdfxlsx", "compress", "image-compress", "image-convert"):
            messagebox.showerror("Журнал задания", "Поддерживаются Word/PDF/Markdown, PDF → Office, compress и JPEG/PNG.", parent=self.root)
            return
        params["_journal_requested"] = journal_requested

        if params["mode"] == "word" and sys.platform != "win32":
            messagebox.showerror(
                "Недоступно",
                "Экспорт Word/Excel → PDF требует Windows и соответствующий Microsoft Word или Excel.",
                parent=self.root,
            )
            return

        self._cancel_event.clear()
        self._set_running(True)
        self.status_var.set("Проверка файлов и папок перед запуском…")

        def check_worker():
            from preflight import build_preflight
            try:
                plan = build_preflight(runnable, params["mode"], params.get("output_dir"),
                                       params.get("word_mode"), self._cancel_event)
            except Exception as exc:
                plan = {"errors": [str(exc)]}
            self._ui_queue.put(("preflight_done", (list(runnable), params, stats, plan)))

        self._worker = threading.Thread(target=check_worker, daemon=True)
        self._worker.start()

    def _finish_preflight(self, runnable, params, stats, plan):
        from tkinter import messagebox
        from preflight import format_preflight
        self._set_running(False)
        if self._cancel_event.is_set():
            self.status_var.set("Проверка отменена; обработка не запускалась")
            return
        if plan["errors"]:
            messagebox.showerror("Проверка перед запуском",
                                 "\n\n".join(plan["errors"][:12]), parent=self.root)
            return
        summary = format_preflight(plan)
        summary += f"\n\nРежим: {MODE_TITLES.get(params['mode'], params['mode'])}; DPI: {params['dpi']}; JPEG: {params['quality']}; OCR: {params['ocr_lang']}."
        if stats["checked_incompatible"]:
            summary += f"\n\nНесовместимых файлов будет пропущено: {stats['checked_incompatible']}"
        if not messagebox.askyesno("Проверить перед запуском", summary + "\n\nНачать обработку?",
                                  parent=self.root):
            return

        if stats["checked_incompatible"] > 0:
            self._append_log(
                f"[ИНФО] Пропущено отмеченных файлов другого формата: "
                f"{stats['checked_incompatible']}"
            )

        if params.get("save_report") and params["mode"] in ("image-compress", "image-convert"):
            from tkinter import filedialog
            default_name = f"converter_report_{time.strftime('%Y%m%d_%H%M%S')}.csv"
            initial_dir = params.get("output_dir") or ""
            chosen = filedialog.asksaveasfilename(
                parent=self.root,
                title="Куда сохранить CSV-отчёт",
                defaultextension=".csv",
                initialfile=default_name,
                initialdir=initial_dir or None,
                filetypes=[("CSV", "*.csv")],
            )
            if not chosen:
                self._append_log("⚠️  Сохранение CSV-отчёта отменено — обработка запускается без отчёта.")
                params["report_path"] = None
            else:
                params["report_path"] = chosen

        if params.get("_journal_requested"):
            from tkinter import filedialog
            chosen = filedialog.asksaveasfilename(parent=self.root, title="Новый журнал задания",
                defaultextension=".cujob", filetypes=[("Задание Converter Unified", "*.cujob")])
            if not chosen:
                return
            if Path(chosen).exists():
                messagebox.showerror("Журнал уже существует", "Выберите новое имя или продолжите существующее задание.", parent=self.root)
                return
            params["journal_path"] = chosen

        self._cancel_event.clear()
        self._run_started = time.monotonic()
        self._run_errors = 0
        self._run_cache = 0
        self.progress_var.set(0.0)
        self.status_var.set(f"Запуск: {len(runnable)} файлов…")
        self._set_running(True)

        self._worker = threading.Thread(
            target=self._run_worker, args=(list(runnable), params), daemon=True
        )
        self._worker.start()

    def _start_trial(self):
        from tkinter import messagebox
        from setting_profiles import PROFILE_FIELDS
        if self._running or self._active_scans:
            return
        try:
            params = self._parse_params()
            files = self.model.get_runnable_files(params["mode"])
            if not files:
                raise ValueError("Отметьте подходящий файл для пробы")
            highlighted = {self.model.get(key).path for key in self._selected_keys() if self.model.get(key)}
            source = next((path for path in files if path in highlighted), files[0])
            snapshot = {key: getattr(self, key + "_var").get() for key in PROFILE_FIELDS}
            snapshot["word_mode"] = self._selected_word_mode_key()
            if not messagebox.askyesno("Пробная обработка",
                    f"Файл: {source}\nДля PDF — первая страница, для других форматов — один файл целиком.\n"
                    "Исходник не изменяется, результат временный. Начать?", parent=self.root):
                return
        except ValueError as exc:
            messagebox.showerror("Пробная обработка", str(exc), parent=self.root)
            return
        self._cancel_event.clear()
        self._set_running(True)
        self.status_var.set("Пробная обработка; результат не попадёт в обычный пакет…")
        def worker():
            from trial_conversion import build_trial
            result = None
            error = None
            try:
                result = build_trial(source, params, self._cancel_event)
                if self._cancel_event.is_set():
                    result.cleanup()
                    result = None
                    raise InterruptedError("Проба отменена")
            except Exception as exc:
                error = str(exc)
            self._ui_queue.put(("trial_ready", (result, error, snapshot)))
        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _finish_trial(self, result, error, snapshot):
        from tkinter import messagebox
        self._set_running(False)
        self.status_var.set("Проба завершена" if result else (error or "Проба отменена"))
        if result is None:
            if not self._cancel_event.is_set():
                messagebox.showerror("Проба", error or "Нет результата", parent=self.root)
            return
        if self._cancel_event.is_set():
            result.cleanup()
            return
        from PIL import Image, ImageTk
        tk, ttk = self.tk, self.ttk
        window = tk.Toplevel(self.root)
        window.title("Проба — до / после (временный результат)")
        window.geometry("1100x780")
        window.columnconfigure(0, weight=1)
        window.columnconfigure(1, weight=1)
        window.rowconfigure(1, weight=1)
        ttk.Label(window, text=result.note + f"\nРазмер пробы: {result.input_bytes} → {result.output_bytes} байт.",
                  wraplength=1040).grid(row=0, column=0, columnspan=2, padx=12, pady=10, sticky="w")
        originals, canvases, photos = [], [], []
        try:
            for column, (title, path) in enumerate((("До", result.source_image), ("После", result.output_image))):
                frame = ttk.Frame(window)
                frame.grid(row=1, column=column, sticky="nsew", padx=6)
                frame.columnconfigure(0, weight=1)
                frame.rowconfigure(1, weight=1)
                ttk.Label(frame, text=title if path else title + " — см. текст/оригинал отдельно").grid(row=0, column=0)
                canvas = tk.Canvas(frame, width=460, height=420, background="white")
                canvas.grid(row=1, column=0, sticky="nsew")
                vs = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
                vs.grid(row=1, column=1, sticky="ns")
                hs = ttk.Scrollbar(frame, orient="horizontal", command=canvas.xview)
                hs.grid(row=2, column=0, sticky="ew")
                canvas.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
                canvases.append(canvas)
                if path:
                    with Image.open(path) as image:
                        originals.append(image.copy())
                else:
                    originals.append(None)
            zoom = [0.35]
            def repaint(factor):
                zoom[0] = max(0.1, min(1., zoom[0] * factor))
                photos.clear()
                for canvas, image in zip(canvases, originals):
                    if image is None:
                        continue
                    view = image.resize((max(1, int(image.width * zoom[0])), max(1, int(image.height * zoom[0]))), Image.Resampling.LANCZOS)
                    photo = ImageTk.PhotoImage(view, master=window)
                    photos.append(photo)
                    canvas.delete("all")
                    canvas.create_image(0, 0, anchor="nw", image=photo)
                    canvas.configure(scrollregion=(0, 0, view.width, view.height))
            repaint(1)
            if result.text:
                text = tk.Text(window, height=9, wrap="word")
                text.grid(row=2, column=0, columnspan=2, sticky="nsew", padx=10, pady=6)
                text.insert("1.0", tk_safe(result.text))
                text.configure(state="disabled")
            actions = ttk.Frame(window)
            actions.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=8)
            ttk.Button(actions, text="− Уменьшить", command=lambda: repaint(0.75)).pack(side="left", padx=4)
            ttk.Button(actions, text="+ Увеличить", command=lambda: repaint(1.5)).pack(side="left", padx=4)
            def apply():
                if self._running:
                    return
                try:
                    self._apply_settings_profile(snapshot)
                    window.destroy()
                except ValueError as exc:
                    messagebox.showerror("Настройки пробы", str(exc), parent=window)
            ttk.Button(actions, text="Использовать эти настройки (без запуска)", command=apply).pack(side="left", padx=8)
            ttk.Button(actions, text="Закрыть", command=window.destroy).pack(side="right")
            def cleanup(event):
                if event.widget == window:
                    for image in originals:
                        if image is not None:
                            image.close()
                    result.cleanup()
            window.bind("<Destroy>", cleanup, add="+")
        except Exception:
            result.cleanup()
            window.destroy()
            raise

    def _show_job_dialog(self):
        if self._running:
            return
        window = self.tk.Toplevel(self.root)
        window.title("Задания и профили Python")
        window.geometry("540x410")
        self.ttk.Label(window, text="Журнал: Word/PDF/Markdown, PDF → Office, compress, JPEG/PNG.\n"
            "Параметры и пути сохраняются локально в .cujob.", wraplength=460).pack(padx=16, pady=16)
        def create():
            window.destroy()
            self._start(journal_requested=True)
        def resume():
            window.destroy()
            self._resume_job()
        self.ttk.Button(window, text="Запустить выбранные файлы с новым журналом", command=create).pack(padx=16, pady=6, fill="x")
        self.ttk.Button(window, text="Продолжить существующий .cujob…", command=resume).pack(padx=16, pady=6, fill="x")
        def pdf_job(mode):
            window.destroy()
            self._start_pdf_structure_job(mode)
        self.ttk.Button(window, text="Объединить отмеченные PDF с журналом…",
                        command=lambda: pdf_job('merge')).pack(padx=16, pady=6, fill="x")
        self.ttk.Button(window, text="Разделить отмеченные PDF с журналом…",
                        command=lambda: pdf_job('split')).pack(padx=16, pady=6, fill="x")
        self.ttk.Button(window, text="Сохранить настройки как профиль JSON…",
                        command=self._export_settings_profile).pack(padx=16, pady=6, fill="x")
        self.ttk.Button(window, text="Загрузить профиль настроек JSON…",
                        command=self._import_settings_profile).pack(padx=16, pady=6, fill="x")

    def _start_pdf_structure_job(self, mode):
        from tkinter import filedialog, messagebox, simpledialog
        from pdf_job import validate_merge_spec, validate_split_spec
        if self._running or self._active_scans:
            return
        files = sorted((entry.path.resolve() for entry in self.model.entries
                        if entry.checked and entry.category == 'pdf'), key=lambda path: str(path).lower())
        try:
            if not files:
                raise ValueError('Отметьте PDF в основном списке. Текущий режим формы не важен.')
            if mode == 'merge':
                preview = '\n'.join(f'{i + 1}. {path}' for i, path in enumerate(files))
                order = simpledialog.askstring('Порядок PDF',
                    'Укажите номера через запятую, каждый ровно один раз:\n' + preview,
                    initialvalue=','.join(str(i + 1) for i in range(len(files))), parent=self.root)
                if order is None:
                    return
                indices = [int(part.strip()) - 1 for part in order.split(',')]
                if len(indices) != len(files) or set(indices) != set(range(len(files))):
                    raise ValueError('Порядок должен содержать каждый номер PDF ровно один раз')
                files = [files[index] for index in indices]
                target = filedialog.asksaveasfilename(parent=self.root, title='Имя объединённого PDF',
                    initialfile='PDF_объединённый.pdf', defaultextension='.pdf', filetypes=[('PDF', '*.pdf')])
                if not target:
                    return
                spec = validate_merge_spec({'inputs': [str(path) for path in files],
                                            'output_path': str(Path(target).resolve())})
                tasks = [('pdf_merge', spec, files[0], 0., 0.)]
                summary = 'Порядок объединения:\n' + '\n'.join(str(path) for path in files)
            elif mode == 'split':
                chunk = simpledialog.askinteger('Разделение PDF', 'Страниц в каждой части:',
                    initialvalue=1, minvalue=1, maxvalue=100000, parent=self.root)
                if chunk is None:
                    return
                pages = simpledialog.askstring('Диапазон страниц',
                    'Например 1-5,8,12-. Пусто — все страницы:', initialvalue='', parent=self.root)
                if pages is None:
                    return
                directory = filedialog.askdirectory(parent=self.root, title='Папка для частей PDF')
                if not directory:
                    return
                tasks = [('pdf_split', validate_split_spec({
                    'output_dir': str((Path(directory) / (path.stem + '_части')).resolve()),
                    'split_every': chunk, 'page_range': pages.strip() or None}), path, 0., 0.) for path in files]
                summary = f'Разделение {len(files)} PDF: частей по {chunk} стр.; диапазон {pages or "все"}.'
            else:
                raise ValueError('Неизвестная операция PDF')
            journal = filedialog.asksaveasfilename(parent=self.root, title='Новый журнал PDF-задания',
                defaultextension='.cujob', filetypes=[('Задание', '*.cujob')])
            if not journal:
                return
            if Path(journal).exists():
                raise ValueError('Выберите новое имя журнала. Для старого используйте «Продолжить».')
        except (ValueError, OSError) as exc:
            messagebox.showerror('PDF-задание', str(exc), parent=self.root)
            return
        self._cancel_event.clear()
        self._set_running(True)
        self.status_var.set('Проверка PDF-задания…')
        def inspect():
            try:
                from preflight import build_resume_preflight
                data = {'items': [{'task': task} for task in tasks],
                        'params': {'dpi': 200, 'quality': 75, 'ocr_engine': 'tesseract', 'ocr_lang': 'rus+eng'}}
                plan = build_resume_preflight(data, self._cancel_event)
            except Exception as exc:
                plan = {'errors': [str(exc)]}
            self._ui_queue.put(('pdf_job_ready', (tasks, journal, summary, plan)))
        self._worker = threading.Thread(target=inspect, daemon=True)
        self._worker.start()

    def _finish_pdf_structure_job(self, tasks, journal, summary, plan):
        from tkinter import messagebox
        from preflight import format_preflight
        self._set_running(False)
        if self._cancel_event.is_set():
            self.status_var.set('PDF-задание отменено до запуска')
            return
        if plan['errors']:
            messagebox.showerror('PDF-задание', '\n'.join(plan['errors'][:12]), parent=self.root)
            return
        if not messagebox.askyesno('Запустить PDF-задание?', summary + '\n\n' + format_preflight(plan)
                + '\n\nБудут созданы уникальные имена без замены старых файлов. Журнал: ' + str(journal), parent=self.root):
            return
        self._run_started = time.monotonic()
        self._run_errors = self._run_cache = 0
        self.progress_var.set(0.)
        self._set_running(True)
        def worker():
            try:
                stats = cu.run_batch_tasks(tasks, journal_path=journal, use_cache=False, threads=1,
                    cancel_event=self._cancel_event,
                    log_callback=lambda message: self._ui_queue.put(('log', str(message))),
                    progress_callback=lambda *values: self._ui_queue.put(('progress', values)))
                self._ui_queue.put(('batch_results', stats['records']))
                self._ui_queue.put(('done', (stats['total'], stats['success'], stats['cache_hits'],
                    stats['cancelled'], stats['elapsed'])))
            except Exception as exc:
                self._ui_queue.put(('log', f'Ошибка PDF-задания: {exc}'))
                self._ui_queue.put(('done', (len(tasks), 0, 0, self._cancel_event.is_set(),
                                            time.monotonic() - self._run_started)))
        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _export_settings_profile(self):
        from tkinter import filedialog, messagebox
        from setting_profiles import PROFILE_FIELDS, save_profile
        if self._running:
            return
        values = {key: getattr(self, key + "_var").get() for key in PROFILE_FIELDS}
        values["word_mode"] = self._selected_word_mode_key()
        path = filedialog.asksaveasfilename(parent=self.root, title="Сохранить профиль настроек",
                                          defaultextension=".json", filetypes=[("JSON", "*.json")])
        if path:
            try:
                save_profile(path, Path(path).stem, values)
            except (OSError, ValueError) as exc:
                messagebox.showerror("Профиль настроек", str(exc), parent=self.root)

    def _import_settings_profile(self):
        from tkinter import filedialog, messagebox
        from setting_profiles import load_profile
        if self._running:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Загрузить профиль настроек",
                                         filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            name, values = load_profile(path)
            if not messagebox.askyesno("Загрузить профиль?",
                    f"Профиль: {tk_safe(name)}\nБудут заменены настройки, но не список документов. Обработка не запускается.",
                    parent=self.root):
                return
            self._apply_settings_profile(values)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Профиль настроек", str(exc), parent=self.root)

    def _apply_settings_profile(self, values):
        from setting_profiles import validate_settings
        values = validate_settings(values)
        snapshot = {key: getattr(self, key + "_var").get() for key in values}
        try:
            for key, value in values.items():
                if key == "word_mode":
                    value = dict(WORD_MODE_ITEMS)[value]
                getattr(self, key + "_var").set(value)
            self._parse_params()
        except Exception:
            for key, value in snapshot.items():
                getattr(self, key + "_var").set(value)
            self._on_mode_change(reset_defaults=False)
            raise
        self._on_mode_change(reset_defaults=False)
        self.status_var.set("Профиль загружен; проверьте список и параметры перед запуском")

    def _resume_job(self):
        from tkinter import filedialog
        if self._running or self._active_scans:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Продолжить задание",
            filetypes=[("Задание Converter Unified", "*.cujob")])
        if not path:
            return
        self._cancel_event.clear()
        self._set_running(True)
        self.status_var.set("Проверка журнала и исходников…")
        def inspect():
            try:
                from batch_journal import BatchJournal
                from preflight import build_resume_preflight
                with BatchJournal(path) as journal:
                    data = journal.load(cu.VERSION)
                plan = build_resume_preflight(data, cancel_event=self._cancel_event)
                self._ui_queue.put(("resume_ready", (path, data, plan)))
            except Exception as exc:
                self._ui_queue.put(("resume_ready", (path, None, {"errors": [str(exc)]})))
        self._worker = threading.Thread(target=inspect, daemon=True)
        self._worker.start()

    def _finish_resume_preflight(self, path, data, plan):
        from tkinter import messagebox
        from preflight import format_preflight
        self._set_running(False)
        if self._cancel_event.is_set():
            self.status_var.set("Продолжение отменено")
            return
        if plan["errors"]:
            messagebox.showerror("Невозможно продолжить", "\n".join(plan["errors"][:12]), parent=self.root)
            return
        summary = format_preflight(plan) + "\n\nБудут использованы сохранённые параметры, не текущие поля формы."
        if not messagebox.askyesno("Продолжить задание?", summary, parent=self.root):
            return
        self.add_paths([item["task"][2] for item in data["items"]], sync=True)
        self._cancel_event.clear()
        self._run_started = time.monotonic()
        self._run_errors = self._run_cache = 0
        self.progress_var.set(0.0)
        self._set_running(True)
        def worker():
            def progress(*values):
                self._ui_queue.put(("progress", values))
            try:
                stats = cu.run_batch_tasks([], journal_path=path, resume=True,
                    log_callback=lambda msg: self._ui_queue.put(("log", str(msg))),
                    progress_callback=progress, cancel_event=self._cancel_event)
                self._ui_queue.put(("batch_results", stats["records"]))
                self._ui_queue.put(("done", (stats["total"], stats["success"], stats["cache_hits"],
                    stats["cancelled"], stats["elapsed"])))
            except Exception as exc:
                self._ui_queue.put(("log", f"❌ Продолжение задания: {exc}"))
                self._ui_queue.put(("done", (1, 0, 0, self._cancel_event.is_set(), time.monotonic() - self._run_started)))
        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _stop(self):
        if not self._running:
            return
        self._cancel_event.set()
        self.btn_stop.configure(state="disabled")
        self.status_var.set("Остановка… завершаем текущие файлы")
        self._append_log("⏹️  Запрошена остановка обработки…")

    def _run_worker(self, selected_files, params):
        def log(msg):
            self._ui_queue.put(("log", str(msg)))

        def on_progress(done, total, ok, fname, message, from_cache):
            self._ui_queue.put(
                ("progress", (done, total, ok, fname, message, from_cache))
            )

        mode = params["mode"]
        mode_label = (
            f"WORD ({params['word_mode']})" if mode == "word" else mode.upper()
        )
        log("=" * 58)
        log(f"▶ Запуск режима: {mode_label}  •  файлов: {len(selected_files)}")
        try:
            # Работаем строго по отмеченным пользователем файлам (папки не пересканируем)
            existing_files = []
            for f in selected_files:
                if f.is_file():
                    existing_files.append(f)
                else:
                    log(f"⚠️  Файл недоступен: {f}")
                    if mode in ("pdfdocx", "pdfxlsx", "image-compress", "image-convert", "compress"):
                        existing_files.append(f)  # Keep the per-file failure in the result table.

            if not existing_files:
                log("⚠️  Нет доступных файлов для выбранного режима.")
                self._ui_queue.put(("done", (0, 0, 0, False, 0.0)))
                return

            if mode in ("pdfdocx", "pdfxlsx") and not params.get("journal_path"):
                started = time.monotonic()
                results = OperationResults(existing_files)
                for index, source in enumerate(existing_files):
                    if self._cancel_event.is_set():
                        break
                    task_started = time.monotonic()
                    try:
                        output = cu.pdf_to_office(source, excel=mode == "pdfxlsx", cancel_event=self._cancel_event, ocr_lang=params["ocr_lang"], log_callback=log)
                        results.update(index, status="Проверить", message="Извлечение приблизительное; сверьте текст, числа и вёрстку",
                                       output_path=output, elapsed=time.monotonic() - task_started)
                        log(f"✅ {source.name} → {output.name}")
                        ok, message = True, "успешно"
                    except InterruptedError:
                        break
                    except Exception as exc:
                        log(f"❌ {source.name}: {exc}")
                        ok, message = False, str(exc)
                        results.update(index, status="Ошибка", message=str(exc), elapsed=time.monotonic() - task_started)
                    on_progress(index + 1, len(existing_files), ok, source.name, message, False)
                self._publish_operation_results(results, params)
                self._ui_queue.put(("done", (len(existing_files), results.success, 0,
                                           self._cancel_event.is_set(), time.monotonic() - started)))
                return

            if mode in ("image-compress", "image-convert"):
                started = time.monotonic()
                results = OperationResults(existing_files)
                output_root = params.get("output_dir") or None
                keep_tree = bool(params.get("keep_tree"))
                resize = params.get("image_resize")
                watermark = params.get("image_watermark")
                name_template = params.get("image_name_template")
                start_number = int(params.get("image_start_number", 1))
                image_mode = "compress" if mode == "image-compress" else "convert"
                order = sorted(range(len(existing_files)), key=lambda i: str(existing_files[i]).lower())
                sequence_of = {idx: pos for pos, idx in enumerate(order)}
                root_for_tree = None
                if output_root and keep_tree:
                    entry_roots = [
                        e.source_root for e in self.model.entries
                        if e.source_root and e.path in set(existing_files)
                    ]
                    root_for_tree = _common_dir(entry_roots or [
                        str(p.parent) for p in existing_files
                    ])
                if params.get("journal_path"):
                    from image_job import make_spec
                    tasks = [('image', make_spec(mode=image_mode, output_format=params['image_format'],
                        quality=params['image_quality'],
                        output_dir=_image_output_dir_for(source, output_root, root_for_tree, keep_tree),
                        resize=resize, watermark=watermark, name_template=name_template,
                        start_number=start_number, sequence_index=sequence_of[index], dpi=None), source, 0., 0.)
                        for index, source in enumerate(existing_files)]
                    stats = cu.run_batch_tasks(tasks, journal_path=params['journal_path'], use_cache=False,
                        report_path=params.get('report_path'), threads=params.get('threads', 1),
                        cancel_event=self._cancel_event, log_callback=log, progress_callback=on_progress)
                    self._ui_queue.put(("batch_results", stats['records']))
                    self._ui_queue.put(("done", (stats['total'], stats['success'], stats['cache_hits'],
                        stats['cancelled'], stats['elapsed'])))
                    return
                for index, source in enumerate(existing_files):
                    if self._cancel_event.is_set():
                        break
                    task_started = time.monotonic()
                    try:
                        source_dir = _image_output_dir_for(
                            source, output_root, root_for_tree, keep_tree
                        )
                        result = cu.process_image(
                            source,
                            mode=image_mode,
                            output_format=params["image_format"],
                            quality=params["image_quality"],
                            output_dir=source_dir,
                            cancel_event=self._cancel_event,
                            resize=resize,
                            watermark=watermark,
                            name_template=name_template,
                            start_number=start_number,
                            sequence_index=sequence_of[index],
                        )
                        if result["output_path"] is None:
                            log(f"ℹ️  {source.name}: экономии нет, копия не создана.")
                            message = "экономии нет"
                            record_msg = "экономии нет, копия не создана"
                        else:
                            detail = (
                                f"экономия {_rtp.format_compact_size(result['saved_bytes'])}"
                                if mode == "image-compress"
                                else f"исходный размер {_rtp.format_compact_size(result['input_bytes'])}"
                            )
                            log(f"✅ {source.name} → {result['output_path'].name} "
                                f"({_rtp.format_compact_size(result['output_bytes'])}; {detail})")
                            message = "готово"
                            record_msg = result["output_path"].name
                        results.update(index, status="Готово" if result["output_path"] else "Пропущено",
                                       message=record_msg, output_path=result["output_path"],
                                       elapsed=time.monotonic() - task_started)
                        ok = True
                    except InterruptedError:
                        break
                    except Exception as exc:
                        log(f"❌ {source.name}: {exc}")
                        ok, message = False, str(exc)
                        results.update(index, status="Ошибка", message=str(exc),
                                       elapsed=time.monotonic() - task_started)
                    on_progress(index + 1, len(existing_files), ok, source.name, message, False)
                self._publish_operation_results(results, params)
                elapsed = time.monotonic() - started
                self._ui_queue.put(("done", (len(existing_files), results.success, 0,
                                           self._cancel_event.is_set(), elapsed)))
                return

            if mode == "compress" and not params.get("journal_path"):
                started = time.monotonic()
                results = OperationResults(existing_files)
                cu.compress_batch(
                    existing_files, log_callback=log, progress_callback=on_progress,
                    cancel_event=self._cancel_event,
                    result_callback=lambda index, record: results.update(index, **record))
                self._publish_operation_results(results, params)
                self._ui_queue.put(("done", (len(existing_files), results.success, 0,
                    self._cancel_event.is_set(), time.monotonic() - started)))
                return

            tasks = []
            if mode == "word":
                wm = params["word_mode"]
                for idx, f in enumerate(existing_files):
                    rot, art = (
                        cu.get_params_for_file(
                            f, idx, params["rules"], len(existing_files)
                        )
                        if wm == "scan"
                        else (0.0, 0.0)
                    )
                    tasks.append(("word_pdf", wm, f, rot, art))
            elif mode == "pdf":
                for idx, f in enumerate(existing_files):
                    rot, art = cu.get_params_for_file(
                        f, idx, params["rules"], len(existing_files)
                    )
                    tasks.append(("pdf_scan", None, f, rot, art))
            elif mode == "md":
                for f in existing_files:
                    if f.suffix.lower() == ".pdf":
                        tasks.append(("pdf_md", params["force_ocr"], f, 0.0, 0.0))
                    else:
                        tasks.append(("file_md", False, f, 0.0, 0.0))

            elif mode in ("pdfdocx", "pdfxlsx"):
                tasks = [("pdf_xlsx" if mode == "pdfxlsx" else "pdf_docx", None, f, 0., 0.)
                         for f in existing_files]

            elif mode == "compress":
                tasks = [("pdf_compress", None, f, 0., 0.) for f in existing_files]

            if not tasks:
                log("⚠️  Нет подходящих файлов для выбранного режима.")
                self._ui_queue.put(("done", (0, 0, 0, False, 0.0)))
                return

            stats = cu.run_batch_tasks(
                tasks, journal_path=params.get("journal_path"),
                dpi=params["dpi"],
                quality=params["quality"],
                grayscale=params["grayscale"],
                ocr_engine=params["ocr_engine"],
                clean_regex=params["clean_regex"],
                use_cache=params["use_cache"],
                rules=params["rules"],
                ocr_lang=params["ocr_lang"],
                smart_ocr=params["smart_ocr"],
                preprocess_tesseract=params["preprocess_tesseract"],
                auto_source=params["auto_source"],
                threads=params["threads"],
                log_callback=log,
                progress_callback=on_progress,
                cancel_event=self._cancel_event,
            )
            self._ui_queue.put(("batch_results", stats["records"]))
            log(
                f"✅ Готово: {stats['success']} из {stats['total']} "
                f"(кэш: {stats['cache_hits']}, время: {stats['elapsed']:.1f} с)"
            )
            self._ui_queue.put(
                (
                    "done",
                    (
                        stats["total"],
                        stats["success"],
                        stats["cache_hits"],
                        stats["cancelled"],
                        stats["elapsed"],
                    ),
                )
            )
        except Exception as exc:
            log(f"❌ Критическая ошибка: {exc}")
            self._ui_queue.put(
                ("done", (1, 0, 0, False, time.monotonic() - self._run_started))
            )

    def _publish_operation_results(self, results, params):
        records = results.finish(self._cancel_event.is_set())
        self._ui_queue.put(("batch_results", records))
        report = params.get("report_path")
        if report:
            try:
                cu._validate_report_destination(report,
                    [(None, None, record["file"]) for record in records], records)
                _rtp.write_csv_report(report, records)
                self._ui_queue.put(("log", f"Отчёт CSV сохранён: {report}"))
            except (OSError, ValueError) as exc:
                self._ui_queue.put(("log", f"Не удалось сохранить CSV: {exc}"))

    def _show_batch_results(self, records):
        """Results for the common Python executor; paths, not names, identify inputs."""
        from tkinter import messagebox, filedialog
        if not records:
            return
        tk, ttk = self.tk, self.ttk
        window = tk.Toplevel(self.root)
        window.title("Результаты пакета")
        window.geometry("1100x520")
        window.rowconfigure(0, weight=1)
        window.columnconfigure(0, weight=1)
        columns = ("file", "status", "input", "output", "elapsed", "message", "destination")
        table = ttk.Treeview(window, columns=columns, show="headings", selectmode="browse")
        titles = ("Исходник", "Статус", "До, байт", "После, байт", "Время, с", "Подробности", "Результат")
        for column, title in zip(columns, titles):
            table.heading(column, text=title)
            table.column(column, width=240 if column in ("file", "message", "destination") else 110)
        table.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(window, orient="vertical", command=table.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(window, orient="horizontal", command=table.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        for index, record in enumerate(records):
            values = (record.get("file", ""), record.get("status", ""),
                      record.get("input_bytes", 0), record.get("output_bytes", 0),
                      f"{record.get('elapsed', 0):.2f}", record.get("message", ""), record.get("output_path", ""))
            table.insert("", "end", iid=str(index), values=tuple(tk_safe(str(v)) for v in values))
        actions = ttk.Frame(window)
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=8)

        def locate():
            selected = table.selection()
            if selected:
                record = records[int(selected[0])]
                _open_in_file_manager(record.get("output_path") or record["file"])

        def export():
            path = filedialog.asksaveasfilename(parent=window, defaultextension=".csv",
                                               filetypes=[("CSV", "*.csv")])
            if path:
                try:
                    cu._validate_report_destination(path,
                        [(None, None, record["file"]) for record in records], records)
                    _rtp.write_csv_report(path, records)
                except (OSError, ValueError) as exc:
                    messagebox.showerror("Ошибка отчёта", str(exc), parent=window)

        def mark_failed():
            if self._running:
                return
            failed = {os.path.normcase(str(Path(r["file"]).resolve())) for r in records
                      if r.get("status") in ("Ошибка", "Отменено")}
            entries = self.model.entries
            self.model.set_checked([e.key for e in entries], False)
            self.model.set_checked([e.key for e in entries
                                    if os.path.normcase(str(e.path.resolve())) in failed], True)
            self._refresh_tree()
            self.status_var.set("Отмечены ошибки предыдущего пакета; проверьте параметры и запустите снова")

        def details():
            selected = table.selection()
            if not selected:
                return
            record = records[int(selected[0])]
            detail_window = tk.Toplevel(window)
            detail_window.title('Все файлы задачи')
            detail_window.geometry('900x500')
            text = tk.Text(detail_window, wrap='none')
            text.pack(fill='both', expand=True)
            content = ('Входы:\n' + '\n'.join(record.get('input_paths') or [record.get('file', '')])
                       + '\n\nРезультаты:\n' + '\n'.join(record.get('output_paths') or [record.get('output_path', '')])
                       + '\n\n' + record.get('message', ''))
            text.insert('1.0', tk_safe(content))
            text.configure(state='disabled')
        ttk.Button(actions, text="Все файлы задачи", command=details).pack(side="left", padx=4)
        ttk.Button(actions, text="Показать в папке", command=locate).pack(side="left", padx=4)
        ttk.Button(actions, text="Сохранить CSV", command=export).pack(side="left", padx=4)
        ttk.Button(actions, text="Отметить ошибки в основном списке", command=mark_failed).pack(side="left", padx=4)
        ttk.Button(actions, text="Закрыть", command=window.destroy).pack(side="right", padx=4)

    # ---- Очередь UI и журнал ----
    def _append_log(self, msg):
        safe_msg = tk_safe(msg)
        tag = None
        if "❌" in safe_msg or "[ОШИБКА]" in safe_msg or "Ошибка" in safe_msg:
            tag = "err"
        elif "⚠" in safe_msg or "ПРЕДУПРЕЖДЕНИЕ" in safe_msg:
            tag = "warn"
        elif "⏩" in safe_msg or "[КЭШ]" in safe_msg:
            tag = "cache"
        elif "✅" in safe_msg:
            tag = "ok"
        elif "[ИНФО]" in safe_msg or safe_msg.startswith("▶"):
            tag = "info"
        self.log_text.configure(state="normal")
        if tag:
            self.log_text.insert("end", safe_msg + "\n", tag)
        else:
            self.log_text.insert("end", safe_msg + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _copy_log(self):
        text = self.log_text.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set("Журнал скопирован в буфер обмена")

    def _poll_queue(self):
        try:
            for _ in range(100):
                kind, payload = self._ui_queue.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "trial_ready":
                    self._finish_trial(*payload)
                elif kind == "pdf_job_ready":
                    self._finish_pdf_structure_job(*payload)
                elif kind == "resume_ready":
                    self._finish_resume_preflight(*payload)
                elif kind == "batch_results":
                    self._show_batch_results(payload)
                elif kind == "preflight_done":
                    self._finish_preflight(*payload)
                elif kind == "env_done":
                    self._env_info = payload
                    self._update_env_badge(payload)
                elif kind == "ingest_done":
                    epoch, scanned, warnings = payload
                    if epoch == self._clear_epoch:
                        self._active_scans = max(0, self._active_scans - 1)
                        self._apply_scan_batch(scanned, warnings)
                elif kind == "pdf_assessment":
                    epoch, key, summary = payload
                    entry = self.model.get(key) if epoch == self._clear_epoch else None
                    if entry is not None:
                        entry.pdf_assessment = summary
                        self._update_single_row(key)
                        self._append_log(f"[АНАЛИЗ] {entry.name}: {summary}")
                elif kind == "progress":
                    done, total, ok, _fname, _msg, from_cache = payload
                    if not ok:
                        self._run_errors += 1
                    if from_cache:
                        self._run_cache += 1
                    pct = (done / total * 100.0) if total else 0.0
                    self.progress_var.set(pct)
                    elapsed = time.monotonic() - self._run_started
                    self.status_var.set(
                        f"Обработано {done} / {total}  •  "
                        f"Кэш: {self._run_cache}  •  "
                        f"Ошибок: {self._run_errors}  •  {elapsed:.1f} с"
                    )
                elif kind == "done":
                    total, success, cache_hits, cancelled, elapsed = payload
                    self._set_running(False)
                    if total == 0:
                        self.progress_var.set(0.0)
                        self.status_var.set("Нет подходящих файлов для режима")
                    else:
                        if success < 0:
                            success = max(0, total - self._run_errors)
                        self.progress_var.set(
                            100.0 if not cancelled else self.progress_var.get()
                        )
                        prefix = "Остановлено" if cancelled else "Готово"
                        self.status_var.set(
                            f"{prefix}: {success} / {total}  •  "
                            f"Кэш: {max(cache_hits, self._run_cache)}  •  "
                            f"Ошибок: {total - success}  •  {elapsed:.1f} с"
                        )
        except queue.Empty:
            pass
        except Exception as exc:
            try:
                self._append_log(f"⚠️  Внутреннее предупреждение UI: {exc}")
            except Exception:
                pass
        finally:
            try:
                if self.root.winfo_exists():
                    self.root.after(60, self._poll_queue)
            except Exception:
                pass

    def _on_close(self):
        from tkinter import messagebox
        if self._running:
            if not messagebox.askyesno(
                "Выход",
                "Обработка ещё выполняется. Остановить и закрыть окно?",
                parent=self.root,
            ):
                return
            self._cancel_event.set()
        self.root.destroy()


def launch_gui(initial_paths=None, smoke_test=False):
    """Запускает окно tkinter. Возвращает 0 при успехе, 2 если GUI недоступен."""
    if not _rtp.ensure_verified():
        print(
            "Ошибка целостности сборки (код E-SIG). "
            "Метаданные разработчика повреждены или изменены. Работа программы остановлена.",
            file=sys.stderr,
        )
        return _rtp.INTEGRITY_EXIT_CODE
    try:
        import tkinter as tk
    except ImportError as exc:
        print(f"❌ tkinter недоступен: {exc}")
        return 2

    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        print("❌ GUI недоступен: не задан DISPLAY/WAYLAND_DISPLAY. Используйте --cli.")
        return 2

    _enable_windows_hidpi()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"❌ Не удалось инициализировать окно GUI: {exc}")
        return 2

    if smoke_test:
        root.withdraw()

    app = ConverterApp(root, initial_paths=initial_paths)
    if smoke_test:
        assert app.mode_var.get() == "word", f"Expected default mode 'word', got {app.mode_var.get()}"
        assert app._selected_word_mode_key() == "scan", (
            f"Expected default word_mode 'scan', got {app._selected_word_mode_key()}"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            (tdir / "договор [1].docx").write_bytes(b"PK")
            (tdir / "акт {2} & копия.docx").write_bytes(b"PK")
            (tdir / "скан.pdf").write_bytes(b"%PDF-1.4")
            (tdir / "заметка.txt").write_text("hi", encoding="utf-8")
            app.add_paths([str(tdir)], sync=True)
            assert len(app.file_tree.get_children()) == 4
            assert len(app.model.get_runnable_files("word")) == 2
            first_word = [e.key for e in app.model.entries if e.category == "word"][0]
            app.model.toggle(first_word)
            app._update_single_row(first_word)
            app._update_summary_and_button()
            assert len(app.model.get_runnable_files("word")) == 1
            app._append_log("💾 Проверка non-BMP 📄 📁 🔄")
        for mode in ("word", "pdf", "compress", "md", "pdfdocx", "pdfxlsx"):
            app.mode_var.set(mode)
            app._on_mode_change()
            if mode == "word":
                for _, label in WORD_MODE_ITEMS:
                    app.word_mode_var.set(label)
                    app._on_mode_change()
            app._parse_params()
        assert app.verify_brand_presence(), "Brand verification failed in GUI"
        # Проверяем, что прогноз размера пересчитывается при изменении параметров
        app.mode_var.set("pdf")
        app._on_mode_change()
        app.dpi_var.set("100")
        app.quality_var.set("40")
        est_low = app.estimate_headline_var.get()
        app.dpi_var.set("300")
        app.quality_var.set("85")
        est_high = app.estimate_headline_var.get()
        assert est_low != est_high, f"Expected estimate to change: {est_low!r} vs {est_high!r}"
        root.update_idletasks()
        root.destroy()
        print("GUI_SMOKE_OK")
        return 0

    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(launch_gui(initial_paths=sys.argv[1:]))
