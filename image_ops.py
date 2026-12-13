"""Small, safe Pillow-backed image operations used by the Python client."""
from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

from file_safety import reserve_output_path

SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
_FORMATS = {"JPEG": ".jpg", "PNG": ".png"}
_MAX_IMAGE_PIXELS = 50_000_000


def process_image(path, mode="compress", output_format=None, quality=85,
                  output_dir=None, cancel_event=None):
    """Compress/convert one JPEG or PNG without modifying the input.

    Returns a dict with output_path (None when compression cannot save bytes),
    input_bytes, output_bytes, and saved_bytes.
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

    input_bytes = source.stat().st_size
    target_format = (output_format or "").upper()
    if mode == "compress":
        target_format = "PNG" if source.suffix.lower() == ".png" else "JPEG"
    if target_format in ("JPG", "JPE"):
        target_format = "JPEG"
    if target_format not in _FORMATS:
        raise ValueError("Выходной формат должен быть JPEG или PNG")

    from PIL import Image
    Image.MAX_IMAGE_PIXELS = _MAX_IMAGE_PIXELS

    out_dir = Path(output_dir) if output_dir else source.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    if mode == "compress":
        stem = source.stem + "_сжатый"
    else:
        stem = source.stem + ("_jpg" if target_format == "JPEG" else "_png")
    output = reserve_output_path(out_dir, stem, _FORMATS[target_format])
    fd, temporary = tempfile.mkstemp(prefix=".cu_image_", suffix=_FORMATS[target_format], dir=str(out_dir))
    os.close(fd)
    temp_path = Path(temporary)
    try:
        with Image.open(source) as original:
            if original.width * original.height > _MAX_IMAGE_PIXELS:
                raise ValueError("Изображение превышает безопасный лимит 50 мегапикселей")
            icc_profile = original.info.get("icc_profile")
            image = ImageOps.exif_transpose(original)
            if target_format == "JPEG":
                if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                    rgba = image.convert("RGBA")
                    background = Image.new("RGB", rgba.size, (255, 255, 255))
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    image = background
                else:
                    image = image.convert("RGB")
                image.save(temp_path, "JPEG", quality=int(quality), optimize=True,
                           progressive=True, icc_profile=icc_profile)
            else:
                if image.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16"):
                    image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                image.save(temp_path, "PNG", optimize=True, compress_level=9,
                           icc_profile=icc_profile)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Обработка отменена")
        output_bytes = temp_path.stat().st_size
        if mode == "compress" and output_bytes >= input_bytes:
            output.unlink(missing_ok=True)
            return {"output_path": None, "input_bytes": input_bytes,
                    "output_bytes": input_bytes, "saved_bytes": 0}
        os.chmod(temp_path, stat.S_IMODE(output.stat().st_mode))
        os.replace(str(temp_path), str(output))
        return {"output_path": output, "input_bytes": input_bytes,
                "output_bytes": output_bytes, "saved_bytes": input_bytes - output_bytes}
    except BaseException:
        try:
            temp_path.unlink(missing_ok=True)
        finally:
            output.unlink(missing_ok=True)
        raise
