#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Генерирует многоразмерную иконку ConverterUnified.ico для Windows .exe."""

import sys
from pathlib import Path
from PIL import Image, ImageDraw


def build_icon(output_path):
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Закруглённый синий фон
    draw.rounded_rectangle(
        (28, 28, size - 28, size - 28),
        radius=96,
        fill=(29, 78, 216, 255),
    )
    # Тонкая светлая рамка внутри
    draw.rounded_rectangle(
        (44, 44, size - 44, size - 44),
        radius=82,
        outline=(96, 165, 250, 140),
        width=6,
    )

    # Белый лист документа с загнутым уголком
    doc_poly = [
        (132, 108),
        (308, 108),
        (380, 180),
        (380, 404),
        (132, 404),
    ]
    draw.polygon(doc_poly, fill=(248, 250, 252, 255))
    # Загнутый уголок
    fold_poly = [
        (308, 108),
        (308, 180),
        (380, 180),
    ]
    draw.polygon(fold_poly, fill=(191, 219, 254, 255))

    # Строки текста на документе
    bar_color = (51, 65, 85, 220)
    draw.rounded_rectangle((168, 208, 340, 228), radius=8, fill=bar_color)
    draw.rounded_rectangle((168, 250, 312, 270), radius=8, fill=bar_color)
    draw.rounded_rectangle((168, 292, 270, 312), radius=8, fill=bar_color)

    # Зелёный акцентный значок конвертации (стрелка в круге)
    cx, cy, r = 342, 344, 72
    draw.ellipse((cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8),
                 fill=(29, 78, 216, 255))
    draw.ellipse((cx - r, cy - r, cx + r, cy + r),
                 fill=(22, 163, 74, 255))
    # Стрелка вправо
    draw.rounded_rectangle((cx - 34, cy - 10, cx + 10, cy + 10),
                           radius=6, fill=(255, 255, 255, 255))
    draw.polygon(
        [(cx + 2, cy - 30), (cx + 38, cy), (cx + 2, cy + 30)],
        fill=(255, 255, 255, 255),
    )

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    img.save(out, format="ICO", sizes=sizes)
    print(f"Generated icon: {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    dest = sys.argv[1] if len(sys.argv) > 1 else "ConverterUnified.ico"
    build_icon(dest)
