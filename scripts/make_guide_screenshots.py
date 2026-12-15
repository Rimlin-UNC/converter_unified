#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate compact, annotated interface illustrations used by the in-app guide.

The drawings mirror the current Python and native GUI layouts and use fictional
sample file names. Refresh them whenever the corresponding UI layout changes.
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "assets" / "user_guide"
WIDTH, HEIGHT = 1180, 820

BG = "#F5F5F7"
WINDOW = "#FBFBFC"
WHITE = "#FFFFFF"
TEXT = "#1D1D1F"
MUTED = "#6E6E73"
LINE = "#E2E2E7"
ACCENT = "#B6530B"
ACCENT_LIGHT = "#FFF2E8"
ACCENT_BORDER = "#E6B995"
GREEN = "#277547"
GREEN_LIGHT = "#EDF7F0"
AMBER = "#92560F"
AMBER_LIGHT = "#FFF4E8"
LOG_BG = "#FAFAFC"

FONT_REGULAR = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REGULAR
    try:
        return ImageFont.truetype(path, size=size)
    except OSError:
        return ImageFont.load_default()


def rounded(draw: ImageDraw.ImageDraw, box, fill, outline=None, radius=12, width=1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def label(draw, xy, text, size=16, color=TEXT, bold=False, anchor=None):
    draw.text(xy, text, font=font(size, bold), fill=color, anchor=anchor)


def button(draw, box, text, filled=False, small=False):
    fill = ACCENT if filled else WHITE
    border = ACCENT if filled else LINE
    color = WHITE if filled else TEXT
    rounded(draw, box, fill, border, radius=10, width=1)
    x1, y1, x2, y2 = box
    label(draw, ((x1 + x2) / 2, (y1 + y2) / 2), text,
          size=13 if small else 15, color=color, bold=filled, anchor="mm")


def section_card(draw, box, title, subtitle=None):
    rounded(draw, box, WHITE, LINE, radius=10, width=1)
    x1, y1, _, _ = box
    label(draw, (x1 + 18, y1 + 15), title, 18, TEXT, True)
    if subtitle:
        label(draw, (x1 + 18, y1 + 40), subtitle, 12, MUTED)


def badge(draw, center, number):
    x, y = center
    draw.ellipse((x - 17, y - 17, x + 17, y + 17), fill=ACCENT, outline=WHITE, width=2)
    label(draw, (x, y), str(number), 16, WHITE, True, anchor="mm")


def highlight(draw, box, number, badge_pos=None):
    draw.rounded_rectangle(box, radius=12, outline=ACCENT_BORDER, width=2)
    if badge_pos is None:
        badge_pos = (box[0] + 18, box[1] + 18)
    badge(draw, badge_pos, number)


def app_window(title, app_version):
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    rounded(draw, (14, 14, WIDTH - 14, HEIGHT - 14), WINDOW, LINE, radius=19, width=2)
    # Header / title bar
    rounded(draw, (16, 16, WIDTH - 16, 104), WHITE, radius=18)
    draw.rectangle((16, 82, WIDTH - 16, 104), fill=WHITE)
    label(draw, (38, 34), title, 22, TEXT, True)
    label(draw, (39, 68), f"Версия {app_version}  ·  документы, PDF и JPEG/PNG  ·  оригиналы сохраняются", 13, MUTED)
    return image, draw


def save(image: Image.Image, filename: str):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / filename
    image.save(path, format="PNG", optimize=True, compress_level=9)
    print(f"{path.relative_to(ROOT)}: {path.stat().st_size:,} bytes")


def draw_python(app_version: str):
    image, d = app_window("Converter Unified", app_version)
    # Header actions
    button(d, (635, 37, 770, 72), "Добавить в SendTo", small=True)
    button(d, (779, 37, 880, 72), "Диагностика", small=True)
    button(d, (889, 37, 1011, 72), "Инструкция  F1", small=True)
    button(d, (1020, 37, 1142, 72), "О программе", small=True)

    # Document list
    section_card(d, (32, 120, 1148, 378), "Файлы для обработки", "3 файла · 2 подходят для режима изображений")
    button(d, (718, 136, 814, 170), "+ Файлы", small=True)
    button(d, (822, 136, 915, 170), "+ Папка", small=True)
    button(d, (923, 136, 1018, 170), "Убрать", small=True)
    button(d, (1026, 136, 1128, 170), "Очистить", small=True)
    # Table headings
    d.rectangle((48, 181, 1132, 214), fill="#F4F4F6")
    for x, text in ((67, "✓"), (112, "Файл"), (510, "Тип"), (628, "Для режима"), (802, "Размер"), (910, "Папка")):
        label(d, (x, 190), text, 12, MUTED, True)
    rows = [
        ("☑", "Фото_улицы.jpg", "JPEG", "Подходит", "2.4 МБ", "Фото"),
        ("☑", "Скан_анкеты.png", "PNG", "Подходит", "3.1 МБ", "Сканы"),
        ("☐", "Архив.epub", "EPUB", "Не подходит", "410 КБ", "Книги"),
    ]
    y = 219
    for i, row in enumerate(rows):
        if i == 2:
            d.rectangle((49, y, 1130, y + 38), fill=AMBER_LIGHT)
        d.line((49, y + 38, 1131, y + 38), fill=LINE, width=1)
        label(d, (68, y + 9), row[0], 17, ACCENT, True)
        label(d, (112, y + 11), row[1], 14, TEXT)
        label(d, (510, y + 11), row[2], 13, MUTED)
        label(d, (628, y + 11), row[3], 13, GREEN if i < 2 else AMBER, i == 2)
        label(d, (802, y + 11), row[4], 13, MUTED)
        label(d, (910, y + 11), row[5], 13, MUTED)
        y += 39
    label(d, (50, 345), "✓ — включён в пакет   ·   Неподходящие файлы не запускаются", 12, MUTED)

    # Mode and current parameters
    section_card(d, (32, 394, 1148, 635), "Режим и параметры")
    label(d, (52, 438), "РЕЖИМ ОБРАБОТКИ", 12, MUTED, True)
    modes = [
        ("○  Word / RTF → PDF (скан)", False),
        ("○  PDF → PDF с эффектами скана", False),
        ("○  Сжать PDF без потерь", False),
        ("○  Конвертировать в Markdown", False),
        ("○  PDF → Word / Excel", False),
        ("◉  Сжать JPEG/PNG", True),
        ("○  Изменить формат изображения", False),
    ]
    y = 458
    for text, selected in modes:
        label(d, (57, y), text, 13, ACCENT if selected else TEXT, selected)
        y += 21
    d.line((420, 432, 420, 612), fill=LINE, width=2)
    label(d, (448, 438), "ПАРАМЕТРЫ РЕЖИМА", 12, MUTED, True)
    label(d, (950, 438), "☐ Простой режим", 11, MUTED)
    label(d, (450, 461), "Качество JPEG", 12, MUTED)
    button(d, (554, 452, 1108, 482), "85 · высокое качество", small=True)
    label(d, (450, 491), "Уменьшить размер: длинная сторона / % / ширина / высота", 12, TEXT)
    label(d, (450, 512), "Шаблон имени: foto_$Y$M$D_###", 12, TEXT)
    label(d, (450, 533), "Водяной знак: текст · позиция br · прозрачность 60%", 12, TEXT)
    label(d, (450, 554), "PNG без потерь · прозрачность JPEG → белый фон", 12, TEXT)
    rounded(d, (448, 576, 1110, 616), ACCENT_LIGHT, ACCENT_BORDER, radius=9)
    label(d, (463, 587), "Оригинал сохранён · копия только при экономии", 13, ACCENT, True)

    # Start and log
    button(d, (48, 650, 280, 693), "▶  Запустить обработку", filled=True)
    button(d, (291, 650, 420, 693), "■  Остановить", small=True)
    button(d, (432, 650, 558, 693), "Задания…", small=True)
    button(d, (570, 650, 680, 693), "Проба…", small=True)
    button(d, (974, 650, 1129, 693), "База OCR", small=True)
    section_card(d, (32, 705, 1148, 790), "Журнал и статус")
    d.rectangle((51, 746, 1129, 779), fill=LOG_BG)
    label(d, (64, 750), "[ГОТОВО] Выберите файлы и режим обработки.", 12, TEXT)
    label(d, (64, 765), "[ЗАЩИТА] Исходные документы не изменяются.", 11, GREEN)

    # Mark the key task zones with restrained orange outlines and numbers.
    highlight(d, (40, 128, 1140, 373), 1, (560, 148))
    highlight(d, (42, 430, 408, 617), 2, (390, 447))
    highlight(d, (437, 430, 1120, 622), 3, (1102, 448))
    highlight(d, (39, 642, 430, 701), 4, (48, 650))
    highlight(d, (46, 742, 1134, 783), 5, (1126, 750))
    save(image, "guide_python_main.png")


def draw_native(app_version: str):
    image, d = app_window("Converter Unified · Native", app_version)
    button(d, (458, 37, 584, 72), "Обновиться", small=True)
    button(d, (592, 37, 752, 72), "Добавить в SendTo", small=True)
    button(d, (760, 37, 866, 72), "Диагностика", small=True)
    button(d, (874, 37, 1004, 72), "Инструкция  F1", small=True)
    button(d, (1012, 37, 1142, 72), "О программе", small=True)

    # Processing modes; the actual bar is horizontally scrollable
    mode_labels = [
        ("Word → PDF", False),
        ("PDF → Скан", False),
        ("Сжать PDF", False),
        ("Склеить PDF", False),
        ("Разделить PDF", False),
        ("→ Markdown", False),
        ("PDF → Word", False),
        ("PDF → Excel", False),
        ("Сжать изображения", True),
    ]
    # Кнопки режимов подгоняются по ширине надписи, как в реальной горизонтальной полосе.
    x = 34
    for text, filled in mode_labels:
        text_w = d.textlength(text, font=font(12, filled))
        box_w = int(text_w) + 22
        button(d, (x, 115, x + box_w, 150), text, filled=filled, small=True)
        x += box_w + 6

    # Settings column
    section_card(d, (32, 164, 336, 666), "Параметры")
    rounded(d, (48, 207, 320, 267), ACCENT_LIGHT, ACCENT_BORDER, radius=9)
    label(d, (60, 217), "ОПЕРАЦИЯ", 12, ACCENT, True)
    label(d, (60, 238), "Сжать JPEG / PNG", 13, TEXT, True)
    label(d, (50, 278), "Формат результата", 12, TEXT, True)
    button(d, (50, 298, 315, 328), "JPEG  ▾", small=True)
    label(d, (50, 338), "Качество JPEG  85%", 12, TEXT)
    label(d, (50, 360), "Уменьшить: не менять ▾", 12, TEXT)
    label(d, (50, 382), "Шаблон имени: foto_$Y$M$D_###", 11, TEXT)
    label(d, (50, 404), "Водяной знак: текст · br · 60%", 11, TEXT)
    d.line((49, 424, 318, 424), fill=LINE, width=1)
    label(d, (50, 436), "PNG без потерь · JPEG → белый фон", 10, MUTED)
    label(d, (50, 456), "Ориентация EXIF применяется", 10, MUTED)
    label(d, (50, 476), "GPS / EXIF не копируются", 10, MUTED)
    label(d, (50, 504), "Папка вывода: рядом с файлами", 10, MUTED)
    label(d, (50, 530), "Оригиналы не перезаписываются", 11, GREEN, True)
    label(d, (50, 560), "Лимит размера: 40 Мп", 10, MUTED)
    label(d, (50, 590), "До 8 потоков для JPEG/PNG", 10, MUTED)
    label(d, (50, 616), "Шаблон задаёт имя только копии", 10, MUTED)

    # File selection card
    section_card(d, (350, 164, 1148, 666), "Документы для обработки")
    label(d, (368, 198), "Перетащите файлы в окно или добавьте кнопками", 11, MUTED)
    button(d, (545, 220, 625, 250), "+ Файлы", small=True)
    button(d, (631, 220, 710, 250), "+ Папка", small=True)
    button(d, (716, 220, 758, 250), "▲", small=True)
    button(d, (764, 220, 806, 250), "▼", small=True)
    button(d, (812, 220, 866, 250), "Все", small=True)
    button(d, (872, 220, 930, 250), "Снять", small=True)
    button(d, (936, 220, 1004, 250), "Убрать", small=True)
    button(d, (1010, 220, 1129, 250), "Очистить", small=True)
    d.rectangle((368, 259, 1129, 293), fill="#F4F4F6")
    label(d, (381, 269), "□", 12, MUTED, True)
    label(d, (411, 269), "Файл", 12, MUTED, True)
    label(d, (670, 269), "Тип", 12, MUTED, True)
    label(d, (752, 269), "Размер", 12, MUTED, True)
    label(d, (842, 269), "Статус", 12, MUTED, True)
    label(d, (955, 269), "Папка", 12, MUTED, True)
    rows = [
        ("☑", "Фото_улицы.jpg", "JPEG", "2.4 МБ", "В очереди", "Фото"),
        ("☑", "Скан_анкеты.png", "PNG", "3.1 МБ", "В очереди", "Сканы"),
        ("☑", "Архив.epub", "Другое", "410 КБ", "Не подходит", "Архив"),
        ("☐", "Лого.png", "PNG", "96 КБ", "Снято", "Входящие"),
    ]
    y = 296
    for i, row in enumerate(rows):
        if i == 2:
            d.rectangle((369, y, 1128, y + 42), fill=AMBER_LIGHT)
        elif i == 3:
            d.rectangle((369, y, 1128, y + 42), fill="#F7F7F9")
        d.line((368, y + 42, 1129, y + 42), fill=LINE, width=1)
        label(d, (381, y + 10), row[0], 16, ACCENT if row[0] == "☑" else MUTED, True)
        label(d, (411, y + 12), row[1], 13, TEXT)
        label(d, (670, y + 12), row[2], 12, MUTED)
        label(d, (752, y + 12), row[3], 12, MUTED)
        label(d, (842, y + 12), row[4], 11, AMBER if i == 2 else GREEN)
        label(d, (955, y + 12), row[5], 11, MUTED)
        y += 43
    label(d, (370, 487), "JPEG и PNG подходят; оригиналы защищены от перезаписи.", 11, MUTED)
    rounded(d, (370, 506, 1129, 632), "#FBFBFC", LINE, radius=9)
    label(d, (386, 517), "ОБРАБОТКА", 11, MUTED, True)
    label(d, (386, 540), "Копия создаётся с новым именем рядом с исходником.", 12, TEXT)
    label(d, (386, 565), "Сжатие сохраняет результат только при фактической экономии.", 11, MUTED)
    label(d, (386, 590), "Ресайз, шаблон имени и водяной знак — только для копии.", 11, MUTED)
    label(d, (386, 612), "JPEG: настройка качества  ·  PNG: без потерь", 11, MUTED)

    # Run / log area
    button(d, (34, 681, 246, 724), "▶  Запустить", filled=True)
    button(d, (255, 681, 348, 724), "⏸ Пауза", small=True)
    button(d, (355, 681, 432, 724), "■ Стоп", small=True)
    button(d, (440, 681, 585, 724), "Повторить ошибки", small=True)
    button(d, (592, 681, 694, 724), "Отчёт CSV", small=True)
    button(d, (701, 681, 829, 724), "Открыть папку", small=True)
    label(d, (851, 683), "Прогресс пакета", 11, MUTED)
    rounded(d, (851, 704, 1132, 717), LINE, radius=7)
    rounded(d, (851, 704, 1008, 717), ACCENT, radius=7)
    label(d, (851, 721), "2 из 3  ·  один файл пропущен", 10, MUTED)
    rounded(d, (34, 741, 1148, 791), WHITE, LINE, radius=9)
    label(d, (51, 751), "ЖУРНАЛ", 11, MUTED, True)
    label(d, (51, 770), "[ГОТОВО] PDF создан. [ПРЕДУПРЕЖДЕНИЕ] Формат файла не поддерживается выбранным режимом.", 11, TEXT)

    highlight(d, (27, 108, 1145, 156), 1, (1126, 119))
    highlight(d, (40, 173, 328, 655), 2, (317, 206))
    highlight(d, (359, 173, 1138, 480), 3, (1122, 188))
    highlight(d, (28, 674, 835, 733), 4, (48, 687))
    highlight(d, (842, 674, 1140, 732), 5, (1124, 687))
    save(image, "guide_native_main.png")


def main():
    guide = json.loads((ROOT / "docs" / "user_guide.json").read_text(encoding="utf-8"))
    app_version = guide["app_version"]
    draw_python(app_version)
    draw_native(app_version)


if __name__ == "__main__":
    main()
