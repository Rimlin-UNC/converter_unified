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
    0x1B, 0x6B, 0x49, 0xC1, 0x22, 0xD4, 0x44, 0x07,
    0x59, 0x53, 0x20, 0x2F, 0x82, 0x2D, 0x56, 0xF9,
))
_REF_LO = bytes((
    0x8E, 0x57, 0xE2, 0x64, 0x8E, 0xC4, 0xF4, 0xBD,
    0x39, 0xB4, 0x42, 0x5A, 0x89, 0x96, 0x0F, 0x49,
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
            logo_path = find_brand_logo_path()
            if logo_path is None:
                _STATE["valid"] = False
                return False
            logo_digest = hashlib.sha256(logo_path.read_bytes()).hexdigest()
            canonical = f"{owner}|{site}|{year}|{APP_TITLE}|{logo_digest}".encode("utf-8")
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
                "Экономия %", "Время (с)", "Сообщение", "Путь результата",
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
                    rec.get("output_path", ""),
                ])
        os.replace(str(tmp), str(dest))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


# ============================================================
# Логотип разработчика и калиброванный оценщик итогового размера
# ============================================================
_MAX_DEEP_PROBE_FILES = 60

_Q_CONTENT_PTS = (
    (15.0, 0.50), (20.0, 0.57), (35.0, 0.75), (45.0, 0.87), (55.0, 1.00),
    (65.0, 1.14), (75.0, 1.32), (80.0, 1.46), (85.0, 1.66), (90.0, 2.08),
    (95.0, 2.95),
)
_Q_NOISE_PTS = (
    (15.0, 0.14), (20.0, 0.19), (35.0, 0.42), (45.0, 0.68), (55.0, 1.00),
    (65.0, 1.62), (75.0, 2.55), (80.0, 3.25), (85.0, 4.45), (90.0, 6.40),
    (95.0, 10.50),
)


def find_brand_logo_path():
    """Находит встроенный файл логотипа assets/brand_logo.png (в .exe и исходниках)."""
    import sys as _sys
    bases = []
    meipass = getattr(_sys, "_MEIPASS", None)
    if meipass:
        bases.append(Path(meipass))
    bases.append(Path(__file__).resolve().parent)
    try:
        bases.append(Path(_sys.executable).resolve().parent)
    except Exception:
        pass
    for base in bases:
        for rel in (Path("assets") / "brand_logo.png", Path("brand_logo.png")):
            cand = base / rel
            if cand.is_file():
                return cand
    return None


def _interp_q(q: float, pts) -> float:
    qf = max(pts[0][0], min(pts[-1][0], float(q)))
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        if qf <= x1:
            return y0 + (qf - x0) / (x1 - x0) * (y1 - y0)
    return pts[-1][1]


def compute_density_score(avg_chars: float, avg_imgs: float = 0.0,
                          is_likely_scan: bool = False) -> float:
    """Оценка визуальной насыщенности страницы A4 (0.32..1.90, 1.0 ≈ типовой счёт/договор)."""
    if avg_chars < 15.0 and (avg_imgs >= 0.5 or is_likely_scan):
        return 1.05
    c = max(0.0, float(avg_chars))
    c1 = min(c, 2000.0)
    c2 = max(0.0, min(c, 6500.0) - 2000.0)
    text_term = 0.16 + 0.00051 * c1 + 0.00023 * c2
    img_term = 0.13 * min(max(0.0, float(avg_imgs)), 4.0)
    return max(0.32, min(1.90, text_term + img_term))


def estimate_scan_page_kb(dpi: int, quality: int, intensity: float = 0.25,
                          grayscale: bool = True, rotate_deg: float = 0.0,
                          stamp_text=None, density: float = 1.0,
                          area_ratio: float = 1.0,
                          engine: str = "python") -> float:
    """Двухкомпонентная откалиброванная модель размера 1 страницы скан-PDF (в КБ).

    Откалибровано по реальным замерам (42 прогона Python + 54 прогона Native):
      - контент (текст/таблицы/графика): (DPI/150)^1.38 * Qc(Q)
      - гауссово зерно/шум сканера:      (DPI/150)^1.88 * Qn(Q)
      - субаддитивное перекрытие DCT-блоков (-0.38 * min), размытие, цвет, поворот, штамп.
    """
    safe_dpi = max(48.0, min(600.0, float(dpi)))
    safe_q = max(15.0, min(95.0, float(quality)))
    safe_i = max(0.0, min(1.0, float(intensity)))
    safe_area = max(0.15, min(8.0, float(area_ratio)))
    safe_dens = max(0.25, min(2.2, float(density)))

    dpi_c = (safe_dpi / 150.0) ** (1.33 if engine == "python" else 1.38)
    dpi_n = (safe_dpi / 150.0) ** 1.88
    qc = _interp_q(safe_q, _Q_CONTENT_PTS)
    qn = _interp_q(safe_q, _Q_NOISE_PTS)

    content_base = 195.0 * safe_dens
    if engine == "python":
        # Pillow optimize=True экономит ~8% на чистом высоком DPI/Q без сильного шума
        opt_factor = 0.92 if safe_i <= 0.12 else 0.98
        blur_damp = 1.0 - 0.30 * min(1.0, max(0.0, safe_i - 0.25) / 0.50)
        noise_base = (240.0 * (safe_i ** 1.25)) if safe_i > 0.01 else 0.0
    else:
        opt_factor = 1.0
        blur_damp = (0.68 if safe_i <= 0.45 else 0.56) if (grayscale and safe_i > 0.10) else 1.0
        if safe_i <= 0.05:
            noise_base = 0.0
        else:
            eff_i = safe_i - 0.05
            noise_base = (325.0 if grayscale else 225.0) * (eff_i ** 1.15)

    ck = content_base * blur_damp * dpi_c * qc
    nk = noise_base * dpi_n * qn
    page_kb = (ck + nk - 0.38 * min(ck, nk)) * safe_area * opt_factor

    if not grayscale:
        page_kb *= 1.09
    if rotate_deg and float(rotate_deg) > 0.05 and safe_i < 0.20:
        page_kb *= 1.0 + min(0.035, float(rotate_deg) * 0.01)
    if stamp_text and str(stamp_text).strip():
        st_add = 4.5 if str(stamp_text).strip().startswith("/") else 2.8
        page_kb += st_add * ((safe_dpi / 150.0) ** 1.20) * qc

    return max(5.0, page_kb)


def probe_document_info(file_path, size_bytes=None, allow_deep: bool = True) -> dict:
    """Быстро извлекает метаданные документа (страницы, плотность текста, формат, медиа) без рендера."""
    p = Path(file_path)
    if size_bytes is None:
        try:
            size_bytes = p.stat().st_size
        except OSError:
            size_bytes = 0
    info = {
        "pages": 1,
        "exact_pages": False,
        "avg_chars": 1600.0,
        "avg_imgs": 0.15,
        "area_ratio": 1.0,
        "media_bytes": 0,
        "size_bytes": int(size_bytes),
    }
    ext = p.suffix.lower()
    if ext == ".pdf":
        if allow_deep and 0 < size_bytes <= 120 * 1024 * 1024:
            try:
                import pymupdf as _fitz
                with _fitz.open(str(p)) as doc:
                    if not doc.needs_pass and len(doc) > 0:
                        n = len(doc)
                        idxs = sorted({0, n // 2, n - 1})
                        ch_l, im_l, ar_l = [], [], []
                        for ix in idxs:
                            pg = doc[ix]
                            txt = pg.get_text("text") or ""
                            ch_l.append(sum(1 for c in txt if not c.isspace()))
                            im_l.append(len(pg.get_images()))
                            r = pg.rect
                            ar = (r.width * r.height) / (595.0 * 842.0) if (r.width > 0 and r.height > 0) else 1.0
                            ar_l.append(max(0.15, min(8.0, ar)))
                        info.update(
                            pages=n,
                            exact_pages=True,
                            avg_chars=sum(ch_l) / len(ch_l),
                            avg_imgs=sum(im_l) / len(im_l),
                            area_ratio=sum(ar_l) / len(ar_l),
                        )
                        return info
            except Exception:
                pass
        info["pages"] = max(1, round(size_bytes / 110000.0))
        info["avg_chars"] = 1500.0
        return info

    if ext == ".docx":
        if allow_deep and 0 < size_bytes <= 60 * 1024 * 1024:
            try:
                import zipfile
                import xml.etree.ElementTree as ET
                with zipfile.ZipFile(str(p), "r") as zf:
                    pages = 0
                    chars = 0
                    doc_xml_sz = 0
                    media_b = 0
                    for zi in zf.infolist():
                        fn = zi.filename.replace("\\", "/")
                        fl = fn.lower()
                        if fl.startswith("word/media/"):
                            media_b += zi.compress_size
                        elif fl == "word/document.xml":
                            doc_xml_sz = zi.file_size
                        elif fl == "docprops/app.xml" and zi.file_size <= 262144:
                            raw = zf.read(zi.filename)
                            root = ET.fromstring(raw)
                            for el in root:
                                tag = el.tag.rsplit("}", 1)[-1]
                                if tag == "Pages" and el.text and el.text.strip().isdigit():
                                    pv = int(el.text.strip())
                                    if pv > 0:
                                        pages = pv
                                elif tag == "Characters" and el.text and el.text.strip().isdigit():
                                    cv = int(el.text.strip())
                                    if cv > 0:
                                        chars = cv
                    info["media_bytes"] = media_b
                    if pages > 0:
                        info["pages"] = pages
                        info["exact_pages"] = True
                    elif doc_xml_sz > 0:
                        info["pages"] = max(1, round(doc_xml_sz / 16000.0))
                    if chars > 0:
                        info["avg_chars"] = max(150.0, chars / info["pages"])
                    elif doc_xml_sz > 0:
                        info["avg_chars"] = max(300.0, min(4500.0, (doc_xml_sz * 0.11) / info["pages"]))
                    info["avg_imgs"] = 0.8 if media_b > 40000 else 0.1
                    return info
            except Exception:
                pass
        info["pages"] = max(1, round(size_bytes / 18000.0))
        return info

    if ext in (".doc", ".rtf"):
        info["pages"] = max(1, round(size_bytes / 28000.0))
        return info

    if ext in (".jpg", ".jpeg", ".png"):
        info["pages"] = 0
        if allow_deep and 0 < size_bytes <= 80 * 1024 * 1024:
            try:
                from PIL import Image
                with Image.open(str(p)) as im:
                    w, h = im.size
                    info["img_w"] = int(w)
                    info["img_h"] = int(h)
                    info["img_px"] = int(w) * int(h)
                    info["img_fmt"] = "PNG" if (im.format or "").upper() == "PNG" else "JPEG"
                    if info["img_fmt"] == "PNG":
                        info["img_top"] = _png_header_guess(im)
                    else:
                        info["img_q"] = _jpeg_quality_guess(im)
            except Exception:
                pass
        if "img_fmt" not in info:
            info["img_fmt"] = "PNG" if ext == ".png" else "JPEG"
        return info

    info["pages"] = max(1, round(size_bytes / 3500.0))
    return info


def _png_header_guess(im):
    """По первым строкам PNG оценивает, скриншот/схема это или фото (True = мало цветов)."""
    try:
        small = im.copy()
        small.draft("RGB", (64, 64))
        small = small.convert("RGB").resize((32, 32))
        colors = small.getcolors(maxcolors=1024)
        if colors is None:
            return False
        return len(colors) <= 420
    except Exception:
        return False


def _jpeg_quality_guess(im):
    """Оценка качества JPEG по таблицам квантования (стандартный IJG-масштаб)."""
    try:
        tables = getattr(im, "quantization", None) or {}
        luma = tables.get(0) or next(iter(tables.values()), None)
        if not luma:
            return None
        base = (16, 11, 10, 16, 24, 40, 51, 61,
                12, 12, 14, 19, 26, 58, 60, 55,
                14, 13, 16, 24, 40, 57, 69, 56,
                14, 17, 22, 29, 51, 87, 80, 62,
                18, 22, 37, 56, 68, 109, 103, 77,
                24, 35, 55, 64, 81, 104, 113, 92,
                49, 64, 78, 87, 103, 121, 120, 101,
                72, 92, 95, 98, 112, 100, 103, 99)
        ratios = []
        for idx, ref in enumerate(base):
            if idx >= len(luma):
                break
            val = luma[idx]
            if val <= 0:
                continue
            # scale = round(ref * S / 100), S = 200 - 2q (q >= 50)
            ratios.append((val * 100.0) / (ref * 2.0))
        if not ratios:
            return None
        ratios.sort()
        s_est = ratios[len(ratios) // 2]
        q = 100.0 - s_est
        if 1 <= q <= 100:
            return int(round(q))
        return None
    except Exception:
        return None


_IMG_Q_POINTS = ((20, 0.15), (35, 0.25), (50, 0.35), (60, 0.45), (70, 0.56),
                 (75, 0.63), (80, 0.72), (85, 0.84), (90, 0.96), (95, 1.14))


def _img_estimate_one(cat, sz, mi, mode, out_fmt, quality, resize):
    """Прогноз размера одного изображения: (expected, lo, hi)."""
    in_fmt = "PNG" if mi.get("img_fmt") == "PNG" else "JPEG"
    # PNG со сжатой палитрой/мало цветов — графика или скриншот, а не фото
    is_photo = (mi.get("img_top") is not True) if in_fmt == "PNG" else True
    area_scale = 1.0
    if resize:
        px = int(mi.get("img_px") or 0)
        w = int(mi.get("img_w") or 0)
        h = int(mi.get("img_h") or 0)
        if px and w and h:
            try:
                if resize.get("max_side"):
                    longest = max(w, h)
                    s = float(resize["max_side"]) / longest
                elif resize.get("percent"):
                    s = float(resize["percent"]) / 100.0
                elif resize.get("width") and resize.get("height"):
                    s = min(float(resize["width"]) / w, float(resize["height"]) / h)
                elif resize.get("width"):
                    s = float(resize["width"]) / w
                else:
                    s = float(resize["height"]) / h
                if resize.get("no_upscale", True) and s > 1.0:
                    s = 1.0
                if s < 1.0:
                    area_scale = (s * s) ** 0.92
            except Exception:
                area_scale = 1.0
    q = max(1, min(100, int(quality or 85)))
    qf = _interp_q(q, _IMG_Q_POINTS)

    def jpeg_from(ratio_photo):
        return sz * ratio_photo * qf / _interp_q(85, _IMG_Q_POINTS)

    if mode == "image-compress":
        # Сжимаем в исходном формате
        if in_fmt == "PNG":
            # PNG без потерь: optimize=True обычно даёт 2–8% (скриншоты чуть больше)
            base = sz * (0.90 if not is_photo else 0.97)
            exp = base * area_scale
            return exp, exp * 0.75, sz * area_scale
        # JPEG: пересохранение при q85 почти не даёт экономии и может даже вырасти
        base = sz * 0.90 * (qf / _interp_q(85, _IMG_Q_POINTS))
        exp = base * area_scale
        return exp, exp * 0.62, min(sz * 1.15, exp * 1.45)

    # image-convert: в явно выбранный формат
    if out_fmt == "PNG":
        if in_fmt == "PNG":
            exp = sz * (0.90 if not is_photo else 0.97) * area_scale
        else:
            # JPEG → PNG: фото резко растёт, графика/скриншот — сжимается
            exp = sz * (3.4 if is_photo else 0.45) * area_scale
        return exp, exp * 0.65, exp * 1.50
    # В JPEG
    if in_fmt == "PNG":
        exp = jpeg_from(0.11 if is_photo else 3.2) * area_scale
        return exp, exp * 0.45, exp * 2.1
    exp = sz * 0.92 * (qf / _interp_q(85, _IMG_Q_POINTS)) * area_scale
    return exp, exp * 0.55, min(sz * 1.30, exp * 1.55)


def _estimate_images(probed, mode, out_fmt, quality, resize):
    total_in = sum(sz for _, _, sz, _ in probed)
    exp_s = 0.0
    lo_s = 0.0
    hi_s = 0.0
    for path, cat, sz, mi in probed:
        try:
            exp, lo, hi = _img_estimate_one(cat, sz, mi, mode, out_fmt, quality, resize)
        except Exception:
            exp, lo, hi = sz, sz * 0.5, sz * 1.5
        exp_s += exp
        lo_s += lo
        hi_s += hi
    exp_b = max(64, round(exp_s))
    min_b = max(32, min(round(lo_s), exp_b))
    max_b = max(exp_b, round(hi_s))
    delta = _fmt_delta_pct(total_in, exp_b)
    if mode == "image-compress":
        all_png = all(mi.get("img_fmt") == "PNG" for *_, mi in probed)
        verb = ("Сжатие PNG без потерь" if all_png
                else "Пересохранение JPEG (часть файлов может не уменьшиться)")
    else:
        verb = f"Конвертация в {'PNG' if out_fmt == 'PNG' else 'JPEG'}"
    return {
        "min_bytes": min_b, "expected_bytes": exp_b, "max_bytes": max_b,
        "per_page_bytes": exp_b // max(1, len(probed)),
        "input_bytes": total_in, "files": len(probed), "pages": 0,
        "exact_pages": False, "output_files": len(probed),
        "headline": f"~{format_compact_size(exp_b)}  ({format_compact_size(min_b)}–{format_compact_size(max_b)})",
        "detail": f"{verb} • оценка, зависит от содержимого"
                  + (f" • {delta}" if delta else ""),
    }


def format_compact_size(num_bytes: int) -> str:
    b = max(0, int(round(num_bytes)))
    if b < 1024:
        return f"{b} Б"
    kb = b / 1024.0
    if kb < 1024.0:
        return f"{kb:.0f} КБ"
    mb = kb / 1024.0
    if mb < 100.0:
        return f"{mb:.1f} МБ"
    if mb < 1024.0:
        return f"{mb:.0f} МБ"
    return f"{mb / 1024.0:.2f} ГБ"


def _fmt_delta_pct(in_bytes: int, out_bytes: int) -> str:
    if in_bytes <= 0:
        return ""
    pct = (out_bytes - in_bytes) / in_bytes * 100.0
    if abs(pct) < 1.0:
        return "≈ исходному"
    if pct < 0:
        return f"−{abs(pct):.0f}%"
    return f"+{pct:.0f}%"


def _count_sel_pages(page_range, total_pages: int) -> int:
    if not page_range or not str(page_range).strip():
        return max(1, int(total_pages))
    try:
        sel = parse_page_range(str(page_range), int(total_pages))
        return max(1, int(total_pages)) if sel is None else len(sel)
    except Exception:
        return max(1, int(total_pages))


def estimate_batch_size(items, mode: str = "word", word_mode: str = "scan",
                        dpi: int = 150, quality: int = 55,
                        intensity: float = 0.25, grayscale: bool = True,
                        rotate_deg: float = 0.0, stamp_text=None,
                        page_range=None, split_every: int = 1,
                        meta_cache: dict = None,
                        engine: str = "python",
                        image_format=None, image_quality=None,
                        image_resize=None) -> dict:
    """Возвращает словарь с прогнозом итогового размера для GUI и CLI (--estimate).

    items: список dict/объектов с полями path (Path|str), category (str), size (int).
    """
    is_scan = (
        mode == "pdf"
        or (mode == "word" and word_mode in ("scan", "safe-flatten", "merge_scan"))
    )
    eff_intensity = 0.0 if (mode == "word" and word_mode == "safe-flatten") else float(intensity)
    eff_gray = True if mode == "pdf" else bool(grayscale)
    if mode == "word" and word_mode == "scan":
        eff_gray = bool(grayscale)

    compat = []
    for it in (items or ()):
        if isinstance(it, dict):
            path = Path(it["path"])
            cat = it.get("category", "")
            sz = int(it.get("size", 0) or 0)
        else:
            path = Path(it.path)
            cat = getattr(it, "category", "")
            sz = int(getattr(it, "size", 0) or 0)
        if mode == "word" and cat == "word":
            compat.append((path, cat, sz))
        elif mode in ("pdf", "compress", "merge", "split") and cat == "pdf":
            compat.append((path, cat, sz))
        elif mode == "md" and cat in ("word", "pdf", "html", "text", "data", "epub"):
            compat.append((path, cat, sz))
        elif mode in ("image-compress", "image-convert") and cat == "image":
            compat.append((path, cat, sz))

    if not compat:
        if is_scan:
            pk = estimate_scan_page_kb(
                dpi, quality, eff_intensity, eff_gray, rotate_deg,
                stamp_text, density=1.0, area_ratio=1.0, engine=engine,
            ) + 0.55
            per_page = round(pk * 1024)
            exp_b = per_page + 2250
            return {
                "min_bytes": round(exp_b * 0.55),
                "expected_bytes": exp_b,
                "max_bytes": round(exp_b * 1.55),
                "per_page_bytes": per_page,
                "input_bytes": 0,
                "files": 0,
                "pages": 1,
                "exact_pages": False,
                "output_files": 0,
                "headline": f"~{format_compact_size(per_page)} / стр. A4",
                "detail": (
                    f"10 стр. ≈ {format_compact_size(per_page * 10 + 2250)}  •  "
                    f"100 стр. ≈ {format_compact_size(per_page * 100 + 2250)}"
                ),
            }
        labels = {
            "word": ("~45–120 КБ + ~25 КБ / стр.", "Векторный PDF через Microsoft Word (+ размер картинок)"),
            "compress": ("~70–98% от исходного PDF", "Сжатие без потерь и растрирования"),
            "merge": ("~98–100% суммы PDF", "Добавьте 2+ PDF для расчёта размера"),
            "split": (f"По {max(1, int(split_every))} стр. на файл", "Добавьте PDF для расчёта числа частей"),
            "md": ("~2–5 КБ / стр. (UTF-8 .md)", "Чистый текст Markdown, в 20–100× легче PDF"),
            "image-compress": ("JPEG/PNG: ~70–95% от исходного", "Добавьте JPEG/PNG для расчёта размера"),
            "image-convert": ("JPEG/PNG: зависит от формата", "Добавьте JPEG/PNG для расчёта размера"),
        }
        hl, dt = labels.get(mode, ("—", ""))
        return {
            "min_bytes": 0, "expected_bytes": 0, "max_bytes": 0,
            "per_page_bytes": 0, "input_bytes": 0, "files": 0,
            "pages": 0, "exact_pages": False, "output_files": 0,
            "headline": hl, "detail": dt,
        }

    cache = meta_cache if meta_cache is not None else {}
    probed = []
    all_exact = True
    total_in = 0
    for idx, (path, cat, sz) in enumerate(compat):
        key = (str(path), sz)
        mi = cache.get(key)
        if mi is None:
            mi = probe_document_info(path, size_bytes=sz, allow_deep=(idx < _MAX_DEEP_PROBE_FILES))
            cache[key] = mi
        if not mi["exact_pages"]:
            all_exact = False
        total_in += max(0, sz)
        probed.append((path, cat, sz, mi))

    if mode in ("image-compress", "image-convert"):
        out_fmt = "JPEG"
        if mode == "image-convert":
            out_fmt = "PNG" if str(image_format or "jpeg").lower() == "png" else "JPEG"
        eff_q = int(image_quality) if image_quality is not None else 85
        return _estimate_images(probed, mode, out_fmt, eff_q, image_resize)

    if is_scan:
        total_kb = 0.0
        total_pages = 0
        active_docs = 0
        is_merged = (mode == "word" and word_mode == "merge_scan")
        for path, cat, sz, mi in probed:
            sel = _count_sel_pages(page_range, mi["pages"]) if mode == "pdf" else mi["pages"]
            if sel <= 0:
                continue
            active_docs += 1
            total_pages += sel
            likely_scan = (cat == "pdf" and mi["avg_chars"] < 15.0 and (sz / max(1, mi["pages"])) > 25000)
            dens = compute_density_score(mi["avg_chars"], mi["avg_imgs"], likely_scan)
            pk = estimate_scan_page_kb(
                dpi, quality, eff_intensity, eff_gray, rotate_deg,
                stamp_text, density=dens, area_ratio=mi["area_ratio"], engine=engine,
            )
            total_kb += sel * (pk + 0.55) + (0.0 if is_merged else 2.2)
        if is_merged and active_docs > 0:
            total_kb += 2.2
        if total_pages == 0:
            return {
                "min_bytes": 0, "expected_bytes": 0, "max_bytes": 0,
                "per_page_bytes": 0, "input_bytes": total_in, "files": len(probed),
                "pages": 0, "exact_pages": all_exact, "output_files": 0,
                "headline": "0 стр. в диапазоне",
                "detail": f"Диапазон «{page_range}» пуст",
            }
        exp_b = max(2048, round(total_kb * 1024))
        spread = 0.22 if all_exact else 0.34
        min_b = round(exp_b * (1.0 - spread))
        max_b = round(exp_b * (1.0 + spread))
        per_p = exp_b // max(1, total_pages)
        delta = _fmt_delta_pct(total_in, exp_b)
        pref = "" if all_exact else "≈"
        return {
            "min_bytes": min_b, "expected_bytes": exp_b, "max_bytes": max_b,
            "per_page_bytes": per_p, "input_bytes": total_in, "files": len(probed),
            "pages": total_pages, "exact_pages": all_exact,
            "output_files": 1 if is_merged else active_docs,
            "headline": f"~{format_compact_size(exp_b)}  ({format_compact_size(min_b)}–{format_compact_size(max_b)})",
            "detail": f"{pref}{total_pages} стр. • ~{format_compact_size(per_p)}/стр." + (f" • {delta}" if delta else ""),
        }

    if mode == "word":
        total_kb = 0.0
        total_pages = 0
        for path, cat, sz, mi in probed:
            total_pages += mi["pages"]
            media_kb = (mi["media_bytes"] / 1024.0) * (0.15 if word_mode == "safe-transparent" else 1.05)
            doc_kb = 52.0 + mi["pages"] * 24.0 + media_kb
            if path.suffix.lower() in (".doc", ".rtf"):
                doc_kb = max(doc_kb, (sz / 1024.0) * (0.65 if word_mode == "safe-transparent" else 0.95))
            total_kb += doc_kb
        exp_b = max(12288, round(total_kb * 1024))
        min_b, max_b = round(exp_b * 0.65), round(exp_b * 1.45)
        pref = "" if all_exact else "≈"
        return {
            "min_bytes": min_b, "expected_bytes": exp_b, "max_bytes": max_b,
            "per_page_bytes": exp_b // max(1, total_pages),
            "input_bytes": total_in, "files": len(probed), "pages": total_pages,
            "exact_pages": all_exact, "output_files": len(probed),
            "headline": f"~{format_compact_size(exp_b)}  ({format_compact_size(min_b)}–{format_compact_size(max_b)})",
            "detail": f"{pref}{total_pages} стр. • векторный PDF ({len(probed)} файл.)",
        }

    if mode == "compress":
        min_s = exp_s = max_s = 0.0
        total_pages = 0
        for _, _, sz, mi in probed:
            total_pages += mi["pages"]
            kb_p = (sz / 1024.0) / max(1, mi["pages"])
            ratio = 0.80 if kb_p > 450 else (0.89 if kb_p > 120 else 0.96)
            min_s += sz * max(0.55, ratio - 0.16)
            exp_s += sz * ratio
            max_s += sz
        exp_b, min_b, max_b = round(exp_s), round(min_s), round(max_s)
        return {
            "min_bytes": min_b, "expected_bytes": exp_b, "max_bytes": max_b,
            "per_page_bytes": exp_b // max(1, total_pages),
            "input_bytes": total_in, "files": len(probed), "pages": total_pages,
            "exact_pages": all_exact, "output_files": len(probed),
            "headline": f"~{format_compact_size(exp_b)}  ({format_compact_size(min_b)}–{format_compact_size(max_b)})",
            "detail": f"Исходно: {format_compact_size(total_in)} • {_fmt_delta_pct(total_in, exp_b)} (без потерь)",
        }

    if mode == "merge":
        total_pages = sum(mi["pages"] for *_, mi in probed)
        exp_b = max(2048, round(total_in * 0.99))
        return {
            "min_bytes": round(total_in * 0.94), "expected_bytes": exp_b,
            "max_bytes": round(total_in * 1.02),
            "per_page_bytes": exp_b // max(1, total_pages),
            "input_bytes": total_in, "files": len(probed), "pages": total_pages,
            "exact_pages": all_exact, "output_files": 1,
            "headline": f"~{format_compact_size(exp_b)}  (1 файл)",
            "detail": f"{len(probed)} PDF • {'' if all_exact else '≈'}{total_pages} стр. • без потерь",
        }

    if mode == "split":
        chunk = max(1, int(split_every))
        chunks_n = 0
        total_pages = 0
        exp_s = 0.0
        for _, _, sz, mi in probed:
            sel = _count_sel_pages(page_range, mi["pages"])
            if sel <= 0:
                continue
            total_pages += sel
            parts = (sel + chunk - 1) // chunk
            chunks_n += parts
            exp_s += sz * (sel / max(1, mi["pages"])) + parts * 4096.0
        if chunks_n == 0:
            return {
                "min_bytes": 0, "expected_bytes": 0, "max_bytes": 0,
                "per_page_bytes": 0, "input_bytes": total_in, "files": len(probed),
                "pages": 0, "exact_pages": all_exact, "output_files": 0,
                "headline": "0 стр. в диапазоне", "detail": f"Диапазон «{page_range}» пуст",
            }
        exp_b = max(2048, round(exp_s))
        per_chunk = exp_b // chunks_n
        return {
            "min_bytes": round(exp_b * 0.85), "expected_bytes": exp_b,
            "max_bytes": round(exp_b * 1.20),
            "per_page_bytes": exp_b // max(1, total_pages),
            "input_bytes": total_in, "files": len(probed), "pages": total_pages,
            "exact_pages": all_exact, "output_files": chunks_n,
            "headline": f"~{format_compact_size(exp_b)}  ({chunks_n} файлов)",
            "detail": f"~{format_compact_size(per_chunk)} / файл • {total_pages} стр. (по {chunk} стр.)",
        }

    # md
    md_b = 0.0
    total_pages = 0
    for _, cat, sz, mi in probed:
        if cat in ("pdf", "word"):
            sel = _count_sel_pages(page_range, mi["pages"]) if cat == "pdf" else mi["pages"]
            total_pages += sel
            ch = mi["avg_chars"] if mi["avg_chars"] > 20 else 1500.0
            md_b += sel * (ch * 1.85 + 64.0)
        elif cat == "html":
            md_b += max(256.0, sz * 0.22)
        elif cat == "epub":
            md_b += max(512.0, sz * 0.35)
        else:
            md_b += max(128.0, sz * 0.98)
    exp_b = max(256, round(md_b))
    min_b, max_b = max(128, round(exp_b * 0.60)), round(exp_b * 1.55)
    delta = _fmt_delta_pct(total_in, exp_b)
    return {
        "min_bytes": min_b, "expected_bytes": exp_b, "max_bytes": max_b,
        "per_page_bytes": exp_b // max(1, total_pages or len(probed)),
        "input_bytes": total_in, "files": len(probed), "pages": total_pages,
        "exact_pages": all_exact, "output_files": len(probed),
        "headline": f"~{format_compact_size(exp_b)}  ({format_compact_size(min_b)}–{format_compact_size(max_b)})",
        "detail": f"UTF-8 Markdown • {len(probed)} файл." + (f" • {delta}" if delta else ""),
    }
