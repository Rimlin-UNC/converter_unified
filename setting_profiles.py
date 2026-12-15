"""Portable JSON settings for the Python Tk client. Never includes input paths."""
import json
import math
from pathlib import Path

from file_safety import atomic_write_text

BOOL_FIELDS = {"force_ocr", "smart_ocr", "clean_md", "preprocess_tess", "auto_source", "use_cache", "grayscale"}
STRING_FIELDS = {"mode", "word_mode", "ocr_engine", "ocr_lang", "dpi", "quality", "rotation", "artifact", "rules", "threads",
                 "image_quality", "image_format", "image_resize_mode", "image_resize_value", "image_name_template",
                 "image_start_number", "image_watermark_text", "image_watermark_pos", "image_watermark_opacity"}
PROFILE_FIELDS = BOOL_FIELDS | STRING_FIELDS
ENUMS = {
    "mode": {"word", "pdf", "md", "compress", "pdfdocx", "pdfxlsx", "image-compress", "image-convert"},
    "word_mode": {"scan", "normal", "safe-flatten", "safe-asis", "safe-transparent"},
    "ocr_engine": {"tesseract", "easyocr", "rapidocr"},
    "image_format": {"jpeg", "png"},
    "image_resize_mode": {"none", "max_side", "percent", "width", "height"},
    "image_watermark_pos": {"tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br"},
}
RANGES = {"dpi": (10, 1200), "quality": (0, 100), "rotation": (-360, 360), "artifact": (0, 100),
          "threads": (1, 32), "image_quality": (1, 100), "image_start_number": (0, 1000000000),
          "image_watermark_opacity": (0, 100)}


def validate_settings(settings):
    if not isinstance(settings, dict) or set(settings) != PROFILE_FIELDS:
        raise ValueError("Неполный профиль или неизвестные параметры")
    for key, value in settings.items():
        if key in BOOL_FIELDS:
            if type(value) is not bool:
                raise ValueError("Ожидался логический параметр: " + key)
        elif not isinstance(value, str) or len(value) > 4096:
            raise ValueError("Некорректная строка: " + key)
        if key in ENUMS and value not in ENUMS[key]:
            raise ValueError("Неизвестное значение: " + key)
        if key in RANGES:
            try:
                number = float(value.replace(",", ".")) if key == "rotation" else int(value)
            except ValueError as exc:
                raise ValueError("Некорректное число: " + key) from exc
            low, high = RANGES[key]
            if not math.isfinite(number) or not low <= number <= high:
                raise ValueError("Параметр вне допустимого диапазона: " + key)
    if settings["image_resize_mode"] != "none":
        try:
            size = int(settings["image_resize_value"])
        except ValueError as exc:
            raise ValueError("Не указан размер изображения") from exc
        maximum = 100 if settings["image_resize_mode"] == "percent" else 50000
        if not 1 <= size <= maximum:
            raise ValueError("Некорректный размер изображения")
    if not settings["ocr_lang"].strip():
        raise ValueError("Не указан язык OCR")
    return dict(settings)


def save_profile(path, name, settings):
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("Некорректное имя профиля")
    settings = validate_settings(settings)
    document = {"schema": 1, "client": "python-tk", "name": name, "settings": settings}
    atomic_write_text(path, json.dumps(document, ensure_ascii=False, indent=2) + "\n")


def load_profile(path):
    path = Path(path)
    if path.stat().st_size > 256 * 1024:
        raise ValueError("Профиль слишком велик")
    with path.open(encoding="utf-8") as stream:
        document = json.load(stream)
    if (not isinstance(document, dict) or set(document) != {"schema", "client", "name", "settings"}
            or document["schema"] != 1 or document["client"] != "python-tk"
            or not isinstance(document["name"], str) or not 1 <= len(document["name"]) <= 120):
        raise ValueError("Неизвестный формат профиля")
    return document["name"], validate_settings(document["settings"])
