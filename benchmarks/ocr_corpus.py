#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Генератор обезличенного синтетического корпуса сканов и эталонных текстов.

Создаёт воспроизводимый набор (seed=42) из 6 PDF-документов с парными `.txt`
эталонами для измерения CER / WER и времени OCR-обработки без хранения
крупных бинарных PDF в Git.
"""

import io
import json
import os
import random
import sys
from pathlib import Path

try:
    import numpy as np
except ImportError:
    np = None
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
import pymupdf

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def find_ttf_font(mono=False):
    """Возвращает путь к TrueType-шрифту с поддержкой кириллицы и латиницы."""
    if os.name == "nt":
        fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        names = (
            ["consola.ttf", "cour.ttf", "lucon.ttf", "arial.ttf"]
            if mono
            else ["arial.ttf", "segoeui.ttf", "calibri.ttf", "tahoma.ttf"]
        )
        for name in names:
            candidate = fonts_dir / name
            if candidate.is_file():
                return str(candidate)
        return "cour.ttf" if mono else "arial.ttf"

    linux_candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
        if mono
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        ]
    )
    for path in linux_candidates:
        if Path(path).is_file():
            return path
    return "DejaVuSansMono.ttf" if mono else "DejaVuSans.ttf"


def _render_lines_image(
    lines,
    *,
    width=1650,
    margin_x=90,
    margin_y=90,
    font_size=36,
    line_gap=18,
    mono=False,
    bg=255,
    fg=0,
):
    font_path = find_ttf_font(mono=mono)
    font = ImageFont.truetype(font_path, font_size)
    height = max(500, margin_y * 2 + len(lines) * (font_size + line_gap) + 60)
    img = Image.new("RGB", (width, height), (bg, bg, bg))
    draw = ImageDraw.Draw(img)
    y = margin_y
    for line in lines:
        if line:
            draw.text((margin_x, y), line, font=font, fill=(fg, fg, fg))
        y += font_size + line_gap
    return img


def _save_image_pdf(images, out_pdf, dpi=200):
    """Сохраняет список PIL Image как растровый PDF без текстового слоя."""
    with pymupdf.open() as doc:
        for img in images:
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            w_pt = img.width * 72.0 / dpi
            h_pt = img.height * 72.0 / dpi
            page = doc.new_page(width=w_pt, height=h_pt)
            page.insert_image(page.rect, stream=buf.getvalue())
        doc.save(out_pdf, no_new_id=True)


def _degrade_noisy_low_contrast(img, rng):
    """Имитирует шумную малоконтрастную ксерокопию (детерминированно)."""
    blurred = img.filter(ImageFilter.GaussianBlur(radius=0.8))
    if np is not None:
        arr = np.array(blurred, dtype=np.float32)
        # Лёгкий градиент освещённости слева направо
        grad = np.linspace(-10.0, 12.0, arr.shape[1], dtype=np.float32)[None, :, None]
        noise = rng.normal(0.0, 16.0, arr.shape).astype(np.float32)
        arr = np.clip(arr + grad + noise, 0, 255).astype(np.uint8)
        out = Image.fromarray(arr)
        h, w = arr.shape[:2]
        next_int = lambda lo, hi: int(rng.integers(lo, hi))
    else:
        w, h = blurred.size
        gray = blurred.convert("L")
        grad_row = bytes(
            max(0, min(255, int(round(128.0 + (-10.0 + 22.0 * x / max(1, w - 1))))))
            for x in range(w)
        )
        grad_img = Image.frombytes("L", (w, 1), grad_row).resize((w, h))
        mid = Image.new("L", (w, h), 128)
        gray = ImageChops.subtract(
            ImageChops.add(gray, ImageChops.subtract(grad_img, mid)),
            ImageChops.subtract(mid, grad_img),
        )
        # Детерминированный шум без numpy (строка пикселей с шагом rng)
        px = bytearray(gray.tobytes())
        for i in range(len(px)):
            val = px[i] + int(rng.gauss(0.0, 16.0))
            px[i] = 0 if val < 0 else (255 if val > 255 else val)
        out = Image.frombytes("L", (w, h), bytes(px)).convert("RGB")
        next_int = lambda lo, hi: int(rng.randrange(lo, hi))
    draw = ImageDraw.Draw(out)
    # Несколько мелких точек пыли вне текста
    for _ in range(40):
        x = next_int(10, w - 10)
        y = next_int(10, h - 10)
        r = next_int(1, 3)
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(90, 90, 90))
    return out


def _render_table_invoice():
    rows = [
        ("1", "Бумага офисная A4", "10", "450", "4500"),
        ("2", "Картридж лазерный", "2", "3200", "6400"),
        ("3", "Папка архивная", "15", "120", "1800"),
        ("4", "Маркер перманентный", "5", "140", "700"),
    ]
    font_path = find_ttf_font(mono=False)
    font_title = ImageFont.truetype(font_path, 40)
    font = ImageFont.truetype(font_path, 32)
    width, height = 1700, 760
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    title = "Счет на оплату No 408 от 15.11.2026"
    draw.text((80, 65), title, font=font_title, fill=(0, 0, 0))

    col_x = [80, 180, 860, 1080, 1320, 1600]
    row_h = 78
    top = 160
    headers = ("No", "Наименование", "Кол-во", "Цена", "Сумма")

    # Заголовок и строки таблицы
    all_rows = [headers, *rows]
    for r_idx, row in enumerate(all_rows):
        y0 = top + r_idx * row_h
        y1 = y0 + row_h
        if r_idx == 0:
            draw.rectangle((col_x[0], y0, col_x[-1], y1), fill=(238, 242, 247))
        draw.rectangle((col_x[0], y0, col_x[-1], y1), outline=(40, 40, 40), width=2)
        for c_idx, cell in enumerate(row):
            if c_idx > 0:
                draw.line((col_x[c_idx], y0, col_x[c_idx], y1), fill=(40, 40, 40), width=2)
            draw.text((col_x[c_idx] + 18, y0 + 20), cell, font=font, fill=(0, 0, 0))

    total_line = "Итого к оплате: 13 400 руб. Currency: RUB"
    draw.text((80, top + len(all_rows) * row_h + 45), total_line, font=font_title, fill=(0, 0, 0))

    ref_lines = [title, " ".join(headers)]
    ref_lines.extend(" ".join(r) for r in rows)
    ref_lines.append(total_line)
    return img, "\n".join(ref_lines)


def build_synthetic_corpus(output_dir, seed=42):
    """
    Создаёт 6 обезличенных PDF-файлов + эталонных `.txt` в `output_dir`.
    Возвращает список словарей-описаний (id, category, pages, pdf, txt).
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed) if np is not None else random.Random(seed)
    items = []

    def record(doc_id, category, pages, pdf_path, ref_text):
        txt_path = out / f"{doc_id}.txt"
        txt_path.write_text(ref_text.strip() + "\n", encoding="utf-8")
        items.append({
            "id": doc_id,
            "category": category,
            "pages": pages,
            "pdf": str(pdf_path),
            "txt": str(txt_path),
        })

    # 1. Чистый двуязычный деловой скан
    clean_lines = [
        "Уведомление о поставке оборудования",
        "Дата документа: 15.11.2026 | Project: Northwind Alpha",
        "Настоящим подтверждаем готовность партии товаров к отгрузке.",
        "Общая стоимость контракта составляет 250 000 руб. без учета доставки.",
        "Срок выполнения работ: 14 рабочих дней с момента подписания акта.",
        "Contact department: logistics division, building 4, office 210.",
        "Проверка корректности распознавания кириллицы и Latin characters.",
    ]
    p1 = out / "01_clean_bilingual.pdf"
    _save_image_pdf([_render_lines_image(clean_lines)], p1)
    record("01_clean_bilingual", "clean", 1, p1, "\n".join(clean_lines))

    # 2. Скан с наклоном +4.0 градуса (выше порога deskew 3.0)
    skew_lines = [
        "Договор оказания услуг No 74",
        "Исполнитель обязуется выполнить технический аудит системы",
        "в соответствии с утвержденным регламентом качества.",
        "Заказчик принимает результат в течение 5 рабочих дней.",
        "Оплата производится безналичным переводом в сумме 84 500 руб.",
        "Reference agreement code: SVC-2026-074.",
    ]
    img_skew = _render_lines_image(skew_lines, width=1700, margin_x=130, margin_y=140)
    img_skew = img_skew.rotate(4.0, resample=Image.BICUBIC, expand=False, fillcolor=(255, 255, 255))
    p2 = out / "02_skewed_4deg.pdf"
    _save_image_pdf([img_skew], p2)
    record("02_skewed_4deg", "skewed", 1, p2, "\n".join(skew_lines))

    # 3. Шумный малоконтрастный скан (имитация бледной ксерокопии)
    noisy_lines = [
        "Акт приемки выполненных работ",
        "Комиссия проверила состояние архивных документов за третий квартал.",
        "Замечаний по комплектности и нумерации страниц не выявлено.",
        "Передано на хранение: 120 единиц, сумма оценки 15 000 руб.",
        "Status: approved for archive storage.",
    ]
    img_noisy = _render_lines_image(noisy_lines, bg=205, fg=88, font_size=38)
    img_noisy = _degrade_noisy_low_contrast(img_noisy, rng)
    p3 = out / "03_noisy_low_contrast.pdf"
    _save_image_pdf([img_noisy], p3)
    record("03_noisy_low_contrast", "noisy", 1, p3, "\n".join(noisy_lines))

    # 4. Сложные коды и похожие символы (0/O, 1/I/l, реквизиты)
    code_lines = [
        "Карточка тестового контрагента",
        "Организация: ООО Север",
        "ИНН 7701234567 КПП 770101001",
        "Invoice Ref: 0O1Il-2026 / 000173",
        "Serial: AB09-O1I2-8840",
        "Email: support@example.org",
        "Сумма платежа: 10 000 руб.",
    ]
    p4 = out / "04_codes_ambiguous.pdf"
    _save_image_pdf([_render_lines_image(code_lines, mono=True, font_size=38)], p4)
    record("04_codes_ambiguous", "codes", 1, p4, "\n".join(code_lines))

    # 5. Табличный документ (счёт с рамками)
    img_table, table_ref = _render_table_invoice()
    p5 = out / "05_table_invoice.pdf"
    _save_image_pdf([img_table], p5)
    record("05_table_invoice", "table", 1, p5, table_ref)

    # 6. Смешанный PDF: 3 векторные текстовые страницы + 1 страница-скан
    p6 = out / "06_mixed_native_and_scan.pdf"
    font_path = find_ttf_font(mono=False)
    native_blocks = [
        "Раздел 1. Общие положения контракта Ref: 0O1Il-2026 / 000173. Сумма этапа: 45 000 руб.",
        "Раздел 2. Технические требования к поставке. Код спецификации: SPEC-0092-ALPHA.",
        "Раздел 3. Порядок расчетов и приемки документов. Срок проверки: 10 рабочих дней.",
    ]
    scan_page_lines = [
        "Приложение A. Отсканированный лист согласования",
        "Согласовано отделом контроля качества 18.11.2026",
        "Document approved without remarks Invoice 9021",
    ]
    scan_img = _render_lines_image(scan_page_lines, width=1550, font_size=38)
    scan_buf = io.BytesIO()
    scan_img.save(scan_buf, format="PNG")

    with pymupdf.open() as doc:
        for block in native_blocks:
            page = doc.new_page(width=595, height=420)
            page.insert_text(
                (42, 72), block, fontsize=12,
                fontfile=font_path, fontname="cu_sans",
            )
            page.insert_text(
                (42, 108),
                "Дополнительная строка текстового слоя для уверенной классификации страницы.",
                fontsize=11,
                fontfile=font_path, fontname="cu_sans",
            )
        w_pt = scan_img.width * 72.0 / 200.0
        h_pt = scan_img.height * 72.0 / 200.0
        p_scan = doc.new_page(width=w_pt, height=h_pt)
        p_scan.insert_image(p_scan.rect, stream=scan_buf.getvalue())
        doc.save(p6, no_new_id=True)

    mixed_ref = []
    for block in native_blocks:
        mixed_ref.append(block)
        mixed_ref.append(
            "Дополнительная строка текстового слоя для уверенной классификации страницы."
        )
    mixed_ref.extend(scan_page_lines)
    record("06_mixed_native_and_scan", "mixed", 4, p6, "\n".join(mixed_ref))

    manifest = {"seed": seed, "documents": items}
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return items


def load_custom_corpus(corpus_dir):
    """Загружает пары `<name>.pdf` + `<name>.txt` из пользовательской папки."""
    root = Path(corpus_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"Папка корпуса не найдена: {root}")
    items = []
    for pdf_path in sorted(root.glob("*.pdf"), key=lambda p: p.name.lower()):
        txt_path = pdf_path.with_suffix(".txt")
        if not txt_path.is_file():
            continue
        with pymupdf.open(pdf_path) as doc:
            pages = len(doc)
        items.append({
            "id": pdf_path.stem,
            "category": "custom",
            "pages": pages,
            "pdf": str(pdf_path),
            "txt": str(txt_path),
        })
    if not items:
        raise ValueError(f"В папке {root} не найдено пар *.pdf + *.txt")
    return items


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("benchmarks/_generated")
    docs = build_synthetic_corpus(target)
    print(f"Generated {len(docs)} anonymized PDFs in {target}:")
    for item in docs:
        print(f"  - {item['id']} ({item['category']}, {item['pages']} стр.)")
