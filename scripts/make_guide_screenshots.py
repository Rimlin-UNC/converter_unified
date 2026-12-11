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
    label(draw, (39, 68), f"Версия {app_version}  ·  Word, PDF и OCR  ·  оригиналы сохраняются", 13, MUTED)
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
    section_card(d, (32, 120, 1148, 378), "Документы для обработки", "3 файла · 2 подходят для выбранного режима")
    button(d, (718, 136, 814, 170), "+ Файлы", small=True)
    button(d, (822, 136, 915, 170), "+ Папка", small=True)
    button(d, (923, 136, 1018, 170), "Убрать", small=True)
    button(d, (1026, 136, 1128, 170), "Очистить", small=True)
    # Table headings
    d.rectangle((48, 181, 1132, 214), fill="#F4F4F6")
    for x, text in ((67, "✓"), (112, "Файл"), (510, "Тип"), (628, "Для режима"), (802, "Размер"), (910, "Папка")):
        label(d, (x, 190), text, 12, MUTED, True)
    rows = [
        ("☑", "Договор_2026.docx", "Word/RTF", "Подходит", "245 КБ", "Документы"),
        ("☑", "Скан_паспорта.pdf", "PDF", "Подходит", "1.8 МБ", "Документы"),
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
        ("◉  Word / RTF → PDF (скан)", True),
        ("○  PDF → PDF с эффектами скана", False),
        ("○  Сжать PDF без потерь", False),
        ("○  Конвертировать в Markdown", False),
        ("○  PDF → Word", False),
        ("○  PDF → Excel", False),
    ]
    y = 458
    for text, selected in modes:
        label(d, (57, y), text, 14, ACCENT if selected else TEXT, selected)
        y += 25
    d.line((420, 432, 420, 612), fill=LINE, width=2)
    label(d, (448, 438), "ПАРАМЕТРЫ РЕЖИМА", 12, MUTED, True)
    label(d, (450, 469), "Подрежим", 13, MUTED)
    button(d, (554, 459, 1108, 493), "scan — PDF с эффектом сканера", small=True)
    label(d, (450, 510), "DPI  150", 13, TEXT)
    label(d, (632, 510), "JPEG  55%", 13, TEXT)
    label(d, (812, 510), "Поворот  0°", 13, TEXT)
    label(d, (450, 548), "Артефакты  25%", 13, TEXT)
    label(d, (632, 548), "Оттенки серого  □", 13, TEXT)
    rounded(d, (448, 573, 1110, 615), ACCENT_LIGHT, ACCENT_BORDER, radius=9)
    label(d, (463, 584), "Возможный размер: 1.2–1.6 МБ", 14, ACCENT, True)
    label(d, (835, 587), "оценка меняется с настройками", 11, MUTED)

    # Start and log
    button(d, (48, 650, 280, 693), "▶  Запустить обработку", filled=True)
    button(d, (291, 650, 420, 693), "■  Остановить", small=True)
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
    mode_boxes = [
        (34, 115, 186, 150, "Word → PDF"),
        (194, 115, 334, 150, "PDF → Скан"),
        (342, 115, 480, 150, "Сжать PDF"),
        (488, 115, 638, 150, "Склеить PDF"),
        (646, 115, 808, 150, "Разделить PDF"),
        (816, 115, 964, 150, "→ Markdown"),
        (972, 115, 1138, 150, "PDF → Word  →"),
    ]
    for i, (x1, y1, x2, y2, text) in enumerate(mode_boxes):
        button(d, (x1, y1, x2, y2), text, filled=(i == 0), small=True)

    # Settings column
    section_card(d, (32, 164, 336, 666), "Параметры")
    rounded(d, (48, 207, 320, 267), ACCENT_LIGHT, ACCENT_BORDER, radius=9)
    label(d, (60, 217), "Возможный размер", 12, ACCENT, True)
    label(d, (60, 238), "≈ 1.5 МБ · 3 страницы", 13, TEXT, True)
    label(d, (50, 285), "Подрежим Word → PDF", 13, TEXT, True)
    label(d, (54, 313), "◉  Со сканом", 12, ACCENT, True)
    label(d, (54, 337), "○  Обычный PDF", 12, TEXT)
    label(d, (54, 361), "○  Объединить в один PDF", 12, TEXT)
    label(d, (54, 385), "○  Объединить + скан", 12, TEXT)
    d.line((49, 414, 318, 414), fill=LINE, width=1)
    label(d, (50, 430), "Пресет скана", 12, MUTED)
    button(d, (50, 451, 315, 481), "Стандартный · 150 DPI", small=True)
    label(d, (50, 492), "Качество JPEG  55%", 12, TEXT)
    label(d, (50, 518), "Зерно  0.25  ·  Поворот 0°", 12, TEXT)
    label(d, (50, 544), "☑ Серый цвет", 12, TEXT)
    label(d, (50, 575), "Папка вывода: рядом с файлами", 11, MUTED)
    label(d, (50, 602), "☑ Не перезаписывать  ·  ☑ Кэш", 11, MUTED)
    label(d, (50, 627), "Потоков: 2  ·  Подпапки: да", 11, MUTED)

    # File selection card
    section_card(d, (350, 164, 1148, 666), "Документы для обработки", "Перетащите файлы в окно или добавьте кнопками")
    button(d, (545, 214, 625, 245), "+ Файлы", small=True)
    button(d, (631, 214, 710, 245), "+ Папка", small=True)
    button(d, (716, 214, 758, 245), "▲", small=True)
    button(d, (764, 214, 806, 245), "▼", small=True)
    button(d, (812, 214, 866, 245), "Все", small=True)
    button(d, (872, 214, 930, 245), "Снять", small=True)
    button(d, (936, 214, 1004, 245), "Убрать", small=True)
    button(d, (1010, 214, 1129, 245), "Очистить", small=True)
    d.rectangle((368, 253, 1129, 289), fill="#F4F4F6")
    label(d, (381, 264), "□", 12, MUTED, True)
    label(d, (411, 264), "Файл", 12, MUTED, True)
    label(d, (670, 264), "Тип", 12, MUTED, True)
    label(d, (752, 264), "Размер", 12, MUTED, True)
    label(d, (842, 264), "Статус", 12, MUTED, True)
    label(d, (955, 264), "Папка", 12, MUTED, True)
    rows = [
        ("☑", "Акт_2026.docx", "Word", "245 КБ", "В очереди", "Документы"),
        ("☑", "Скан_договор.pdf", "PDF", "1.8 МБ", "В очереди", "Документы"),
        ("☑", "Реестр.xlsx", "Другое", "82 КБ", "Не подходит", "Архив"),
        ("☐", "Письмо.rtf", "Word", "96 КБ", "Снято", "Входящие"),
    ]
    y = 291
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
    label(d, (370, 475), "Совместимые файлы отмечены; порядок можно менять стрелками.", 11, MUTED)
    rounded(d, (370, 496, 1129, 622), "#FBFBFC", LINE, radius=9)
    label(d, (386, 507), "ОБРАБОТКА", 11, MUTED, True)
    label(d, (386, 530), "Перетащите ещё файлы или проверьте параметры слева.", 12, TEXT)
    label(d, (386, 555), "Автоподбор режима предложит переключение, если форматы не совпадают.", 11, MUTED)
    label(d, (386, 588), "PDF · Word/RTF · HTML · TXT · CSV/JSON/XML · EPUB", 11, MUTED)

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
    label(d, (851, 725), "2 из 3  ·  один файл пропущен", 11, MUTED)
    rounded(d, (34, 741, 1148, 791), WHITE, LINE, radius=9)
    label(d, (51, 751), "ЖУРНАЛ", 11, MUTED, True)
    label(d, (51, 770), "[ГОТОВО] PDF создан. [ПРЕДУПРЕЖДЕНИЕ] Формат файла не поддерживается выбранным режимом.", 11, TEXT)

    highlight(d, (27, 108, 975, 156), 1, (46, 119))
    highlight(d, (40, 173, 328, 655), 2, (317, 188))
    highlight(d, (359, 173, 1138, 466), 3, (1122, 188))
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
