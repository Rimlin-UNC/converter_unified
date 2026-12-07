# -*- coding: utf-8 -*-
"""Runtime configuration profile, integrity verifier, presets and report helpers."""

import csv
import hashlib
import hmac
import importlib
import os
import shutil
import threading
from pathlib import Path

INTEGRITY_EXIT_CODE = 77
APP_TITLE = "Converter Unified"
LOW_DISK_WARNING_BYTES = 250 * 1024 * 1024

# Sharded ROTL3 + SHA-256 CTR masked descriptor slots (no plaintext literals)
_SLOT_GAMMA = bytes((0x19, 0x8B, 0xF3, 0x42, 0x6D, 0x0A, 0xE1, 0x55))
_SEG_A1 = bytes((0xC4, 0xCF, 0x55, 0xD0, 0x29, 0x8C, 0x31, 0x0E, 0xDC, 0xCF, 0x1A))
_SEG_A2 = bytes((0xF9, 0x68, 0xAC, 0x1F, 0x49, 0x6F, 0xD5, 0xCD, 0xF6, 0x3D, 0x68, 0x56))
_SEG_B = bytes((
    0xF5, 0x99, 0xDF, 0x45, 0xF6, 0x74, 0x1A, 0xF8, 0x8F, 0x7A,
    0x40, 0x4E, 0xF0, 0xF5, 0x95, 0xA9, 0x1D, 0xAB, 0x14,
))
_SEG_C = bytes((0xC3, 0xF8, 0xE6, 0x03))
_REF_HI = bytes((
    0x69, 0x3F, 0xC5, 0x2C, 0x24, 0xB4, 0xF4, 0xA7,
    0x76, 0xFB, 0x27, 0x4B, 0xD1, 0x42, 0x77, 0xDE,
))
_REF_LO = bytes((
    0x26, 0x65, 0x2F, 0x24, 0xA5, 0xC5, 0x24, 0x2F,
    0xEA, 0xB0, 0x0E, 0xEA, 0x12, 0xE9, 0x6C, 0xEF,
))

SCAN_PRESETS = {
    "economy": {
        "label": "Эконом (почта / ЭДО, 120 DPI)",
        "dpi": 120,
        "quality": 45,
        "intensity": 0.15,
        "grayscale": True,
    },
    "standard": {
        "label": "Стандартный скан (150 DPI)",
        "dpi": 150,
        "quality": 55,
        "intensity": 0.25,
        "grayscale": True,
    },
    "high": {
        "label": "Высокое качество (архив, 200 DPI)",
        "dpi": 200,
        "quality": 75,
        "intensity": 0.15,
        "grayscale": True,
    },
    "color": {
        "label": "Цветной скан (печати и подписи)",
        "dpi": 150,
        "quality": 65,
        "intensity": 0.12,
        "grayscale": False,
    },
    "ocr": {
        "label": "Макс. чёткость (300 DPI)",
        "dpi": 300,
        "quality": 80,
        "intensity": 0.05,
        "grayscale": True,
    },
}


class ProfileIntegrityError(RuntimeError):
    """Raised when embedded attribution descriptor does not pass SHA-256 verification."""


_LOCK = threading.Lock()
_STATE = {"resolved": False, "valid": False, "owner": "", "site": "", "year": "", "fp": ""}


def _reset_cache_for_test():
    with _LOCK:
        _STATE.update(resolved=False, valid=False, owner="", site="", year="", fp="")


def _collect_vectors():
    m_core = importlib.import_module("converter_unified")
    m_gui = importlib.import_module("converter_gui")
    k_a = bytes(m_core._rt_slot_alpha())
    k_b = bytes(m_gui._rt_slot_beta())
    salt = bytes(_SLOT_GAMMA)
    return k_a, k_b, salt


def _derive_stream(tag: bytes, length: int, k_a: bytes, k_b: bytes, salt: bytes) -> bytes:
    out = bytearray()
    ctr = 0
    while len(out) < length:
        blk = hashlib.sha256(k_a + tag + k_b + salt + bytes((ctr & 0xFF,))).digest()
        out.extend(blk)
        ctr += 1
    return bytes(out[:length])


def _unmask(data: bytes, tag: bytes, k_a: bytes, k_b: bytes, salt: bytes) -> bytes:
    ks = _derive_stream(tag, len(data), k_a, k_b, salt)
    res = bytearray(len(data))
    for i, rot in enumerate(data):
        unrot = ((rot >> 3) | ((rot << 5) & 0xFF)) & 0xFF
        res[i] = unrot ^ ks[i] ^ ((i * 29 + 11) & 0xFF)
    return bytes(res)


def ensure_verified() -> bool:
    with _LOCK:
        if _STATE["resolved"]:
            return bool(_STATE["valid"])
        _STATE["resolved"] = True
        try:
            k_a, k_b, salt = _collect_vectors()
            owner = _unmask(_SEG_A1 + _SEG_A2, b"v0", k_a, k_b, salt).decode("utf-8")
            site = _unmask(_SEG_B, b"u1", k_a, k_b, salt).decode("utf-8")
            year = _unmask(_SEG_C, b"y2", k_a, k_b, salt).decode("utf-8")
            expected = _unmask(_REF_HI + _REF_LO, b"d3", k_a, k_b, salt)
            canonical = f"{owner}|{site}|{year}|{APP_TITLE}".encode("utf-8")
            actual = hashlib.sha256(canonical).digest()
            if not hmac.compare_digest(actual, expected):
                _STATE["valid"] = False
                return False
            if not owner or not site.startswith("https://") or len(year) != 4:
                _STATE["valid"] = False
                return False
            _STATE.update(
                valid=True,
                owner=owner,
                site=site,
                year=year,
                fp=actual[:8].hex().upper(),
            )
            return True
        except Exception:
            _STATE["valid"] = False
            return False


def require_valid():
    if not ensure_verified():
        raise ProfileIntegrityError(
            "Ошибка целостности сборки (код E-SIG). "
            "Метаданные разработчика повреждены или изменены. Работа программы остановлена."
        )


def owner_name() -> str:
    require_valid()
    return _STATE["owner"]


def site_url() -> str:
    require_valid()
    return _STATE["site"]


def release_year() -> str:
    require_valid()
    return _STATE["year"]


def key_fingerprint() -> str:
    require_valid()
    return _STATE["fp"]


def format_credit_line() -> str:
    require_valid()
    return f"© {_STATE['year']} {_STATE['owner']} — {_STATE['site']}"


def format_pdf_producer(version: str) -> str:
    require_valid()
    return f"{APP_TITLE} v{version} ({_STATE['owner']}, {_STATE['site']}, {_STATE['year']})"


def verify_rendered_brand(text: str) -> bool:
    if not ensure_verified() or not text:
        return False
    return _STATE["owner"] in text and _STATE["site"] in text


def parse_page_range(spec: str, total_pages: int):
    """Разбирает строку диапазона страниц (1-based) в отсортированный list 0-based индексов.

    Возвращает None, если spec пустой (значит все страницы).
    Примеры: '1-3,5,8-' -> [0, 1, 2, 4, 7, 8, ...].
    """
    if spec is None or not str(spec).strip():
        return None
    if total_pages <= 0:
        return []
    selected = set()
    cleaned = str(spec).strip().replace(";", ",").replace(" ", "")
    for token in cleaned.split(","):
        if not token:
            continue
        if "-" in token:
            parts = token.split("-", 1)
            lo = int(parts[0]) if parts[0] else 1
            hi = int(parts[1]) if parts[1] else total_pages
            if lo > hi:
                lo, hi = hi, lo
            lo = max(1, lo)
            hi = min(total_pages, hi)
            for p in range(lo, hi + 1):
                selected.add(p - 1)
        else:
            p = int(token)
            if 1 <= p <= total_pages:
                selected.add(p - 1)
    return sorted(selected)


def check_low_disk(folder_path, threshold_bytes: int = LOW_DISK_WARNING_BYTES):
    """Возвращает (is_low, free_bytes). При ошибке — (False, -1)."""
    try:
        target = Path(folder_path)
        while not target.exists() and target.parent != target:
            target = target.parent
        usage = shutil.disk_usage(str(target))
        return usage.free < threshold_bytes, int(usage.free)
    except OSError:
        return False, -1


def format_duration(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec} с"
    mins, rem = divmod(sec, 60)
    if mins < 60:
        return f"{mins} мин {rem:02d} с"
    hrs, mins = divmod(mins, 60)
    return f"{hrs} ч {mins:02d} мин"


def apply_office_stamp(pil_image, stamp_text: str, color_stamp: bool = False):
    """Наносит аккуратный офисный штамп ('КОПИЯ ВЕРНА') или диагональный водяной знак ('/ЧЕРНОВИК')."""
    if not stamp_text or not str(stamp_text).strip():
        return pil_image
    from PIL import Image, ImageDraw, ImageFont

    raw = str(stamp_text).strip()
    diagonal = raw.startswith("/")
    label = raw[1:].strip() if diagonal else raw
    if not label:
        return pil_image

    w, h = pil_image.size
    if w < 80 or h < 80:
        return pil_image

    orig_mode = pil_image.mode
    base = pil_image.convert("RGBA")
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    def _load_font(px_size: int):
        candidates = (
            "segoeui.ttf",
            "arial.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        )
        for path in candidates:
            try:
                return ImageFont.truetype(path, max(10, int(px_size)))
            except OSError:
                continue
        return ImageFont.load_default()

    if color_stamp:
        ink = (25, 65, 165, 56 if diagonal else 175)
    else:
        ink = (50, 50, 50, 52 if diagonal else 165)

    draw = ImageDraw.Draw(overlay)
    if diagonal:
        font = _load_font(min(w, h) // 14)
        bbox = draw.textbbox((0, 0), label, font=font)
        tw, th = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])
        stamp_img = Image.new("RGBA", (tw + 24, th + 24), (0, 0, 0, 0))
        ImageDraw.Draw(stamp_img).text((12 - bbox[0], 12 - bbox[1]), label, font=font, fill=ink)
        rotated = stamp_img.rotate(32, expand=True, resample=Image.BICUBIC)
        rx, ry = (w - rotated.width) // 2, (h - rotated.height) // 2
        overlay.alpha_composite(rotated, (max(0, rx), max(0, ry)))
    else:
        font = _load_font(max(12, min(28, w // 40)))
        bbox = draw.textbbox((0, 0), label, font=font)
        tw, th = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])
        pad_x = max(8, tw // 10)
        pad_y = max(5, th // 3)
        bw, bh = tw + pad_x * 2, th + pad_y * 2
        stamp_img = Image.new("RGBA", (bw + 4, bh + 4), (0, 0, 0, 0))
        sd = ImageDraw.Draw(stamp_img)
        sd.rectangle([1, 1, bw + 1, bh + 1], outline=ink, width=max(2, bw // 90))
        sd.text((pad_x + 2 - bbox[0], pad_y + 2 - bbox[1]), label, font=font, fill=ink)
        rotated = stamp_img.rotate(3.5, expand=True, resample=Image.BICUBIC)
        margin = max(16, w // 32)
        px = max(4, w - rotated.width - margin)
        py = max(4, h - rotated.height - margin)
        overlay.alpha_composite(rotated, (px, py))

    merged = Image.alpha_composite(base, overlay)
    if orig_mode == "L":
        return merged.convert("L")
    if orig_mode == "RGB":
        return merged.convert("RGB")
    return merged.convert(orig_mode)


def write_csv_report(report_path, records):
    """Пишет Excel-совместимый CSV-отчёт (UTF-8 BOM, разделитель ';') атомарно."""
    dest = Path(report_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp_{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh, delimiter=";")
            writer.writerow([
                "Файл", "Статус", "Вход (байт)", "Выход (байт)",
                "Экономия %", "Время (с)", "Сообщение",
            ])
            for rec in records:
                in_b = int(rec.get("input_bytes", 0) or 0)
                out_b = int(rec.get("output_bytes", 0) or 0)
                saved = (1.0 - out_b / in_b) * 100.0 if (in_b > 0 and out_b > 0) else 0.0
                writer.writerow([
                    rec.get("file", ""),
                    rec.get("status", ""),
                    in_b,
                    out_b,
                    f"{saved:.1f}",
                    f"{float(rec.get('elapsed', 0.0) or 0.0):.2f}",
                    rec.get("message", ""),
                ])
        os.replace(str(tmp), str(dest))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
