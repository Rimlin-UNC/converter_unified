"""Small, safe Pillow-backed image operations used by the Python client."""
from __future__ import annotations

import os
import re
import stat
import tempfile
from datetime import datetime
from pathlib import Path

from file_safety import reserve_output_path

SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
_FORMATS = {"JPEG": ".jpg", "PNG": ".png"}
_MAX_IMAGE_PIXELS = 50_000_000
_NAME_MAX_LENGTH = 120
WATERMARK_POSITIONS = ("tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br")

_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_NAME_TOKEN_RE = re.compile(r"#+|\*|\$[PYMDHNS]")
_RESERVED_DEVICE_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{index}" for index in range(1, 10)),
    *(f"lpt{index}" for index in range(1, 10)),
}


def _lanczos(Image):
    return getattr(getattr(Image, "Resampling", Image), "LANCZOS")


def _sanitize_stem(name):
    """Make a Windows-safe file stem from user input or a rendered template."""
    cleaned = _INVALID_NAME_CHARS.sub("_", str(name or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if len(cleaned) > _NAME_MAX_LENGTH:
        cleaned = cleaned[:_NAME_MAX_LENGTH].strip(" .")
    if not cleaned:
        return "image"
    base = cleaned.split(".")[0].lower()
    if base in _RESERVED_DEVICE_NAMES:
        cleaned = "_" + cleaned
    return cleaned


def render_name_template(template, source, index=0, start_number=1, taken_at=None):
    """Render a FastStone-style file name template without an extension.

    Tokens: ``*`` — source stem, ``$P`` — parent folder name, ``$Y $M $D $H $N $S`` —
    date/time (EXIF date taken when ``taken_at`` was supplied), ``#`` — one digit of
    the zero-padded sequence number ``start_number + index``.

    Substituted values are inserted verbatim (so ``$P`` may contain ``_`` or ``$``);
    the finished string is then sanitized for the target file system.
    """
    src = Path(source)
    when = taken_at if isinstance(taken_at, datetime) else None
    if when is None:
        try:
            when = datetime.fromtimestamp(src.stat().st_mtime)
        except OSError:
            when = datetime.now()
    number = int(start_number) + max(0, int(index))

    def _replace(match):
        token = match.group(0)
        if token.startswith("#"):
            return str(number).zfill(len(token))
        if token == "*":
            return src.stem
        code = token[1]
        if code == "P":
            return src.parent.name
        if code == "Y":
            return f"{when.year:04d}"
        if code == "M":
            return f"{when.month:02d}"
        if code == "D":
            return f"{when.day:02d}"
        if code == "H":
            return f"{when.hour:02d}"
        if code == "N":
            return f"{when.minute:02d}"
        if code == "S":
            return f"{when.second:02d}"
        return token

    # Один проход слева направо: подставленные значения не сканируются повторно.
    rendered = []
    pos = 0
    text = str(template or "")
    for match in _NAME_TOKEN_RE.finditer(text):
        rendered.append(text[pos:match.start()])
        rendered.append(_replace(match))
        pos = match.end()
    rendered.append(text[pos:])
    return _sanitize_stem("".join(rendered))


def compute_resize_size(width, height, resize):
    """Return ``(width, height)`` after applying a resize spec without upscaling by default."""
    if not resize:
        return width, height
    width = int(width)
    height = int(height)
    no_upscale = bool(resize.get("no_upscale", True))
    active = [key for key in ("max_side", "percent", "width", "height") if resize.get(key)]
    if not active:
        return width, height
    if len(active) > 1 and not set(active) <= {"width", "height"}:
        raise ValueError("Укажите только один параметр размера: max_side, percent или width/height")
    scale = 1.0
    if resize.get("max_side"):
        longest = max(width, height)
        if longest > 0:
            scale = float(resize["max_side"]) / longest
    elif resize.get("percent"):
        scale = float(resize["percent"]) / 100.0
    elif resize.get("width") or resize.get("height"):
        if resize.get("width") and resize.get("height"):
            scale = min(float(resize["width"]) / width, float(resize["height"]) / height)
        elif resize.get("width"):
            scale = float(resize["width"]) / width
        else:
            scale = float(resize["height"]) / height
    if no_upscale and scale > 1.0:
        scale = 1.0
    if abs(scale - 1.0) < 1e-9:
        return width, height
    new_width = max(1, int(round(width * scale)))
    new_height = max(1, int(round(height * scale)))
    return new_width, new_height


def _positive_int(value, label):
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Параметр «{label}» должен быть целым числом") from exc
    if number < 1:
        raise ValueError(f"Параметр «{label}» должен быть больше нуля")
    return number


def _validate_resize(resize):
    if not resize:
        return None
    spec = dict(resize)
    active = [key for key in ("max_side", "percent", "width", "height") if spec.get(key)]
    if not active:
        return None
    if len(active) > 1 and not set(active) <= {"width", "height"}:
        raise ValueError("Укажите только один параметр размера: max_side, percent или width/height")
    clean = {}
    if "percent" in active:
        try:
            percent = float(spec["percent"])
        except (TypeError, ValueError) as exc:
            raise ValueError("Процент масштаба должен быть числом") from exc
        if not 1 <= percent <= 100:
            raise ValueError("Процент масштаба должен быть от 1 до 100")
        clean["percent"] = int(percent) if float(percent).is_integer() else percent
    elif "max_side" in active:
        clean["max_side"] = _positive_int(spec["max_side"], "max_side")
    else:
        if "width" in active:
            clean["width"] = _positive_int(spec["width"], "width")
        if "height" in active:
            clean["height"] = _positive_int(spec["height"], "height")
    clean["no_upscale"] = bool(spec.get("no_upscale", True))
    return clean


def _parse_color(value):
    text = str(value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)
    if re.fullmatch(r"#[0-9a-fA-F]{3}", text):
        return int(text[1] * 2, 16), int(text[2] * 2, 16), int(text[3] * 2, 16)
    raise ValueError("Цвет водяного знака укажите в формате #RRGGBB")


def _validate_watermark(watermark):
    if not watermark:
        return None
    spec = dict(watermark)
    text = str(spec.get("text") or "").strip()
    logo = str(spec.get("image") or "").strip()
    if not text and not logo:
        return None
    position = str(spec.get("position") or "br").strip().lower()
    if position == "center":
        position = "mc"
    if position not in WATERMARK_POSITIONS:
        raise ValueError(
            "Позиция водяного знака должна быть одной из: " + ", ".join(WATERMARK_POSITIONS)
        )
    try:
        opacity = int(spec.get("opacity", 60))
    except (TypeError, ValueError) as exc:
        raise ValueError("Прозрачность водяного знака должна быть целым числом от 0 до 100") from exc
    if not 0 <= opacity <= 100:
        raise ValueError("Прозрачность водяного знака должна быть от 0 до 100")
    try:
        scale = float(spec.get("scale_pct", 0) or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError("Масштаб водяного знака должен быть числом от 0 до 100") from exc
    if not 0 <= scale <= 100:
        raise ValueError("Масштаб водяного знака должен быть от 0 до 100% (0 — авто)")
    try:
        margin = float(spec.get("margin_pct", 2.0))
    except (TypeError, ValueError):
        margin = 2.0
    margin = max(0.0, min(20.0, margin))
    color = str(spec.get("color") or "#FFFFFF")
    _parse_color(color)
    if logo and not Path(logo).is_file():
        raise ValueError(f"Файл водяного знака не найден: {logo}")
    return {
        "text": text or None,
        "image": logo or None,
        "position": position,
        "opacity": opacity,
        "scale_pct": scale,
        "margin_pct": margin,
        "color": color,
        "shadow": bool(spec.get("shadow", True)),
    }


def _load_font(px_size):
    from PIL import ImageFont

    px = max(8, int(round(px_size)))
    windir = os.environ.get("WINDIR") or r"C:\Windows"
    candidates = (
        os.path.join(windir, "Fonts", "segoeuib.ttf"),
        os.path.join(windir, "Fonts", "arialbd.ttf"),
        "segoeuib.ttf",
        "arialbd.ttf",
        "DejaVuSans-Bold.ttf",
        "LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, px)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=px)
    except TypeError:
        return ImageFont.load_default()


def _anchor_offset(anchor, base_w, base_h, wm_w, wm_h, margin):
    row, col = anchor[0], anchor[1]
    if col == "l":
        x = margin
    elif col == "r":
        x = base_w - wm_w - margin
    else:
        x = (base_w - wm_w) // 2
    if row == "t":
        y = margin
    elif row == "b":
        y = base_h - wm_h - margin
    else:
        y = (base_h - wm_h) // 2
    x = max(0, min(x, max(0, base_w - wm_w)))
    y = max(0, min(y, max(0, base_h - wm_h)))
    return x, y


def _render_text_overlay(text, font_px, alpha, color_hex, shadow):
    from PIL import Image, ImageDraw

    font = _load_font(font_px)
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    bbox = probe.textbbox((0, 0), text, font=font)
    width = max(1, bbox[2] - bbox[0])
    height = max(1, bbox[3] - bbox[1])
    pad = max(2, int(round(min(width, height) * 0.25)))
    overlay = Image.new("RGBA", (width + pad * 2, height + pad * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    origin = (pad - bbox[0], pad - bbox[1])
    if shadow:
        offset = max(1, height // 14)
        draw.text((origin[0] + offset, origin[1] + offset), text, font=font,
                  fill=(0, 0, 0, int(alpha * 0.6)))
    red, green, blue = _parse_color(color_hex)
    draw.text(origin, text, font=font, fill=(red, green, blue, alpha))
    return overlay


def _load_logo(path):
    from PIL import Image

    logo_path = Path(path)
    if not logo_path.is_file():
        raise ValueError(f"Файл водяного знака не найден: {path}")
    with Image.open(logo_path) as raw:
        if raw.width <= 0 or raw.height <= 0:
            raise ValueError("Файл водяного знака пустой")
        if raw.width * raw.height > _MAX_IMAGE_PIXELS:
            raise ValueError("Логотип водяного знака превышает безопасный лимит 50 мегапикселей")
        return raw.convert("RGBA")


def _paste_overlay(image, overlay, x, y):
    if overlay.width > image.width or overlay.height > image.height:
        return image
    if image.mode == "RGBA":
        image.alpha_composite(overlay, dest=(x, y))
        return image
    image.paste(overlay, (x, y), overlay)
    return image


def apply_watermark(image, watermark):
    """Overlay a text or PNG watermark without resampling the whole image.

    The overlay is built only around the watermark itself, so memory use does not
    grow with the size of the base image.
    """
    from PIL import Image

    if not watermark:
        return image
    text = watermark.get("text")
    logo_path = watermark.get("image")
    if not text and not logo_path:
        return image
    opacity = int(watermark.get("opacity", 60))
    if opacity <= 0:
        return image
    base_w, base_h = image.size
    if min(base_w, base_h) < 16:
        return image
    if image.mode not in ("RGB", "RGBA"):
        has_alpha = "A" in image.getbands() or "transparency" in image.info
        image = image.convert("RGBA" if has_alpha else "RGB")
    position = watermark.get("position", "br")
    margin = int(round(min(base_w, base_h) * float(watermark.get("margin_pct", 2.0)) / 100.0))
    alpha = int(round(255 * opacity / 100.0))
    scale = float(watermark.get("scale_pct", 0) or 0)
    if text:
        text_scale = scale if scale > 0 else 4.0
        font_px = max(8, int(round(min(base_w, base_h) * text_scale / 100.0)))
        overlay = None
        for _attempt in range(3):
            overlay = _render_text_overlay(
                text, font_px, alpha, watermark.get("color") or "#FFFFFF",
                bool(watermark.get("shadow", True)),
            )
            if overlay.width <= base_w and overlay.height <= base_h:
                break
            if font_px <= 8:
                break
            font_px = max(8, int(font_px * 0.7))
        if overlay is not None and overlay.width <= base_w and overlay.height <= base_h:
            x, y = _anchor_offset(position, base_w, base_h, overlay.width, overlay.height, margin)
            image = _paste_overlay(image, overlay, x, y)
    if logo_path:
        logo = _load_logo(logo_path)
        image_scale = scale if scale > 0 else 25.0
        max_width = max(1, base_w - 2 * margin) if base_w > 2 * margin else base_w
        target_width = max(1, int(round(base_w * image_scale / 100.0)))
        if target_width > max_width:
            target_width = max_width
        if logo.width != target_width:
            ratio = target_width / float(logo.width)
            logo = logo.resize((target_width, max(1, int(round(logo.height * ratio)))),
                               _lanczos(Image))
        if logo.height > base_h:
            ratio = base_h / float(logo.height)
            logo = logo.resize((max(1, int(round(logo.width * ratio))), max(1, base_h)),
                               _lanczos(Image))
        if opacity < 100:
            logo.putalpha(logo.getchannel("A").point(lambda value: value * opacity // 100))
        x, y = _anchor_offset(position, base_w, base_h, logo.width, logo.height, margin)
        image = _paste_overlay(image, logo, x, y)
    return image


def _image_taken_at(pil_image, source):
    """EXIF Date taken (DateTimeOriginal → DateTimeDigitized → DateTime), else mtime."""
    candidates = []
    try:
        exif = pil_image.getexif()
    except Exception:
        exif = None
    if exif:
        try:
            sub = exif.get_ifd(0x8769)
        except Exception:
            sub = None
        if sub:
            candidates.append(sub.get(0x9003))
            candidates.append(sub.get(0x9004))
        candidates.append(exif.get(0x0132))
        candidates.append(exif.get(0x9003))
    for raw in candidates:
        if not raw:
            continue
        text = str(raw).replace("\x00", "").strip()
        for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(text[:19], fmt)
            except ValueError:
                continue
    try:
        return datetime.fromtimestamp(source.stat().st_mtime)
    except OSError:
        return datetime.now()


def process_image(path, mode="compress", output_format=None, quality=85,
                  output_dir=None, cancel_event=None, *, resize=None, watermark=None,
                  name_template=None, start_number=1, sequence_index=0, dpi=None):
    """Compress/convert one JPEG or PNG without modifying the input.

    Optional keyword arguments:
      resize        — ``{"max_side": int}``, ``{"percent": 1..100}`` or
                      ``{"width": int, "height": int}`` plus ``no_upscale`` (default true).
      watermark     — ``{"text": ..., "image": PNG path, "position": "br",
                      "opacity": 0..100, "scale_pct": 0..100 (0 = auto), "color": "#FFFFFF",
                      "shadow": true, "margin_pct": 2}``.
      name_template — FastStone-style template for the output name (without extension):
                      ``*`` source stem, ``$P`` parent folder, ``$Y $M $D $H $N $S`` date/time,
                      ``#`` digits of the zero-padded number ``start_number + sequence_index``.
      dpi           — optional 24..1200 output DPI written into JPEG/PNG metadata.

    Returns a dict with output_path (None when compression cannot save bytes),
    output_name, input_bytes, output_bytes, saved_bytes and resized_to.
    """
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise RuntimeError("Для обработки изображений требуется Pillow") from exc

    source = Path(path)
    if source.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        raise ValueError("Поддерживаются изображения JPEG и PNG")
    if mode not in ("compress", "convert"):
        raise ValueError("Неизвестная операция с изображением")
    if not 1 <= int(quality) <= 100:
        raise ValueError("Качество JPEG должно быть от 1 до 100")
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Обработка отменена")

    dpi_value = None
    if dpi not in (None, "", 0):
        try:
            dpi_value = int(dpi)
        except (TypeError, ValueError) as exc:
            raise ValueError("DPI должен быть целым числом от 24 до 1200") from exc
        if not 24 <= dpi_value <= 1200:
            raise ValueError("DPI должен быть от 24 до 1200")
    try:
        start_value = int(start_number) if start_number is not None else 1
        sequence = int(sequence_index) if sequence_index is not None else 0
    except (TypeError, ValueError) as exc:
        raise ValueError("Стартовый номер и порядковый номер должны быть целыми числами") from exc
    if start_value < 0 or sequence < 0:
        raise ValueError("Стартовый номер и порядковый номер не могут быть отрицательными")
    template = str(name_template).strip() if name_template is not None else ""
    resize_spec = _validate_resize(resize)
    watermark_spec = _validate_watermark(watermark)

    input_bytes = source.stat().st_size
    target_format = (output_format or "").upper()
    if mode == "compress":
        target_format = "PNG" if source.suffix.lower() == ".png" else "JPEG"
    if target_format in ("JPG", "JPE"):
        target_format = "JPEG"
    if target_format not in _FORMATS:
        raise ValueError("Выходной формат должен быть JPEG или PNG")

    Image.MAX_IMAGE_PIXELS = _MAX_IMAGE_PIXELS

    out_dir = Path(output_dir) if output_dir else source.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    output = None
    temp_path = None
    try:
        with Image.open(source) as original:
            if original.width * original.height > _MAX_IMAGE_PIXELS:
                raise ValueError("Изображение превышает безопасный лимит 50 мегапикселей")
            icc_profile = original.info.get("icc_profile")
            taken_at = _image_taken_at(original, source) if template else None
            extension = _FORMATS[target_format]
            if template:
                stem = render_name_template(template, source, sequence, start_value, taken_at)
                if stem.lower().endswith(extension) and len(stem) > len(extension):
                    stem = stem[:-len(extension)].strip(" .") or "image"
            elif mode == "compress":
                stem = source.stem + "_сжатый"
            else:
                stem = source.stem + ("_jpg" if target_format == "JPEG" else "_png")
            output = reserve_output_path(out_dir, stem, extension)
            fd, temporary = tempfile.mkstemp(prefix=".cu_image_", suffix=extension, dir=str(out_dir))
            os.close(fd)
            temp_path = Path(temporary)

            image = ImageOps.exif_transpose(original)
            if resize_spec:
                new_size = compute_resize_size(image.width, image.height, resize_spec)
                if new_size != image.size:
                    image = image.resize(new_size, _lanczos(Image))
            if watermark_spec:
                image = apply_watermark(image, watermark_spec)
            resized_to = tuple(image.size)

            save_kwargs = {}
            if dpi_value:
                save_kwargs["dpi"] = (dpi_value, dpi_value)
            if target_format == "JPEG":
                if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                    rgba = image.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    image = background
                else:
                    image = image.convert("RGB")
                image.save(temp_path, "JPEG", quality=int(quality), optimize=True,
                           progressive=True, icc_profile=icc_profile, **save_kwargs)
            else:
                if image.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16"):
                    image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                image.save(temp_path, "PNG", optimize=True, compress_level=9,
                           icc_profile=icc_profile, **save_kwargs)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Обработка отменена")
        output_bytes = temp_path.stat().st_size
        if mode == "compress" and output_bytes >= input_bytes:
            output.unlink(missing_ok=True)
            temp_path.unlink(missing_ok=True)
            return {"output_path": None, "output_name": None, "input_bytes": input_bytes,
                    "output_bytes": input_bytes, "saved_bytes": 0, "resized_to": resized_to}
        os.chmod(temp_path, stat.S_IMODE(output.stat().st_mode))
        os.replace(str(temp_path), str(output))
        return {"output_path": output, "output_name": output.name,
                "input_bytes": input_bytes, "output_bytes": output_bytes,
                "saved_bytes": input_bytes - output_bytes, "resized_to": resized_to}
    except BaseException:
        try:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        finally:
            if output is not None:
                output.unlink(missing_ok=True)
        raise
