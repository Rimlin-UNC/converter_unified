#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Тесты облегчённого ядра v4.1.0: встроенные Markdown-конвертеры, Pillow-fallback, целостность и PDF-утилиты."""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw
import pymupdf

import converter_unified as cu


def _write_docx(path: Path, body_xml: str):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body>{body_xml}</w:body></w:document>',
        )


def _write_epub(path: Path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf">'
            '<manifest>'
            '<item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
            '</manifest>'
            '<spine><itemref idref="ch1"/><itemref idref="ch2"/></spine>'
            '</package>',
        )
        zf.writestr("OEBPS/ch1.xhtml", "<html><body><h1>Глава 1</h1><p>Первый абзац</p></body></html>")
        zf.writestr("OEBPS/ch2.xhtml", "<html><body><h2>Глава 2</h2><p>Второй абзац</p></body></html>")


class TestSlimCoreV4(unittest.TestCase):
    def test_version_is_4_6_0(self):
        self.assertEqual(cu.VERSION, "4.7.5")

    def test_brand_logo_asset_valid_and_compact(self):
        logo_p = cu.find_brand_logo_path()
        self.assertIsNotNone(logo_p, "assets/brand_logo.png must exist")
        self.assertTrue(logo_p.is_file())
        self.assertLess(logo_p.stat().st_size, 65 * 1024, "Logo PNG should stay compact (<65 KB)")
        with Image.open(logo_p) as im:
            self.assertEqual(im.mode, "RGBA")
            self.assertGreaterEqual(im.width, 160)
            self.assertGreaterEqual(im.height, 120)

    def test_size_estimator_monotonicity_and_real_pdf_accuracy(self):
        # 1. Монотонность по DPI, качеству JPEG, шуму, цвету и штампу (оба движка)
        for eng in ("python", "native"):
            k_lo_dpi = cu.estimate_scan_page_kb(100, 55, 0.25, True, 0.0, None, 1.0, 1.0, engine=eng)
            k_hi_dpi = cu.estimate_scan_page_kb(300, 55, 0.25, True, 0.0, None, 1.0, 1.0, engine=eng)
            self.assertGreater(k_hi_dpi, k_lo_dpi * 2.5)

            k_lo_q = cu.estimate_scan_page_kb(150, 25, 0.25, True, 0.0, None, 1.0, 1.0, engine=eng)
            k_hi_q = cu.estimate_scan_page_kb(150, 90, 0.25, True, 0.0, None, 1.0, 1.0, engine=eng)
            self.assertGreater(k_hi_q, k_lo_q * 2.5)

            k_gray = cu.estimate_scan_page_kb(150, 65, 0.12, True, 0.0, None, 1.0, 1.0, engine=eng)
            k_col = cu.estimate_scan_page_kb(150, 65, 0.12, False, 0.0, None, 1.0, 1.0, engine=eng)
            self.assertGreater(k_col, k_gray)

            k_plain = cu.estimate_scan_page_kb(150, 55, 0.25, True, 0.0, None, 1.0, 1.0, engine=eng)
            k_stamp = cu.estimate_scan_page_kb(150, 55, 0.25, True, 0.0, "КОПИЯ ВЕРНА", 1.0, 1.0, engine=eng)
            self.assertGreater(k_stamp, k_plain)

            k_n0 = cu.estimate_scan_page_kb(150, 55, 0.10, True, 0.0, None, 1.0, 1.0, engine=eng)
            k_n1 = cu.estimate_scan_page_kb(150, 55, 0.85, True, 0.0, None, 1.0, 1.0, engine=eng)
            self.assertGreater(k_n1, k_n0)

        # 2. Эталон при 0 файлов должен показывать прогноз на 1 стр. A4 и меняться от DPI
        e0_lo = cu.estimate_batch_size([], mode="pdf", dpi=100, quality=45)
        e0_hi = cu.estimate_batch_size([], mode="pdf", dpi=300, quality=80)
        self.assertIn("стр. A4", e0_lo["headline"])
        self.assertGreater(e0_hi["per_page_bytes"], e0_lo["per_page_bytes"] * 3)

        # 3. Пробинг DOCX (<Pages> из docProps/app.xml) и реального PDF + точность против process_pdf_file
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dx = root / "report.docx"
            with zipfile.ZipFile(dx, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", "<w:document/>")
                zf.writestr(
                    "docProps/app.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                    '<Pages>12</Pages><Characters>21600</Characters></Properties>',
                )
            dinfo = cu.probe_document_info(dx)
            self.assertTrue(dinfo["exact_pages"])
            self.assertEqual(dinfo["pages"], 12)
            self.assertAlmostEqual(dinfo["avg_chars"], 1800.0, delta=1.0)

            pdf_p = root / "contract_3p.pdf"
            with pymupdf.open() as doc:
                for pno in range(3):
                    pg = doc.new_page(width=595, height=842)
                    for i in range(42):
                        pg.insert_text(
                            (42, 46 + i * 17.5),
                            f"Clause {pno + 1}.{i + 1}: Standard construction contract delivery terms ref 2026-{i:03d}.",
                            fontsize=9.2,
                        )
                doc.save(pdf_p)

            items = [{"path": pdf_p, "category": "pdf", "size": pdf_p.stat().st_size}]
            # Проверка диапазона страниц и режимов
            e_all = cu.estimate_batch_size(items, mode="pdf", dpi=150, quality=55, intensity=0.25)
            e_one = cu.estimate_batch_size(items, mode="pdf", dpi=150, quality=55, intensity=0.25, page_range="1")
            self.assertEqual(e_all["pages"], 3)
            self.assertEqual(e_one["pages"], 1)
            self.assertGreater(e_all["expected_bytes"], e_one["expected_bytes"] * 2.5)

            e_split1 = cu.estimate_batch_size(items, mode="split", split_every=1)
            e_split2 = cu.estimate_batch_size(items, mode="split", split_every=2)
            self.assertEqual(e_split1["output_files"], 3)
            self.assertEqual(e_split2["output_files"], 2)

            e_cmp = cu.estimate_batch_size(items, mode="compress")
            self.assertGreater(e_cmp["expected_bytes"], 0)
            self.assertLessEqual(e_cmp["expected_bytes"], pdf_p.stat().st_size)

            e_md = cu.estimate_batch_size(items, mode="md")
            self.assertGreater(e_md["expected_bytes"], 2000)

            # Реальный прогон process_pdf_file (economy & standard) и проверка точности прогноза
            rel_errs = []
            for dpi, q, inten in ((120, 45, 0.15), (150, 55, 0.25), (200, 75, 0.15)):
                pred = cu.estimate_batch_size(
                    items, mode="pdf", dpi=dpi, quality=q, intensity=inten, engine="python"
                )["expected_bytes"]
                out_pdf = cu.process_pdf_file(
                    pdf_p, dpi=dpi, rotation=0.0, artifact_intensity=inten,
                    quality=q, log_callback=lambda *_: None,
                )
                self.assertTrue(out_pdf and out_pdf.is_file())
                actual = out_pdf.stat().st_size
                out_pdf.unlink()
                rel_errs.append(abs(pred - actual) / actual)
            mape = sum(rel_errs) / len(rel_errs)
            self.assertLess(mape, 0.25, f"Real PDF estimator MAPE too high: {mape:.3f} ({rel_errs})")

    def test_runtime_profile_integrity_and_tamper_resistance(self):
        import _rt_profile as rtp
        import run as entry

        rtp._reset_cache_for_test()
        self.assertTrue(rtp.ensure_verified())
        self.assertEqual(rtp.owner_name(), 'ООО "Ямастер"')
        self.assertEqual(rtp.site_url(), "https://ymaster.ru/")
        self.assertEqual(rtp.release_year(), "2026")
        self.assertEqual(len(rtp.key_fingerprint()), 16)
        self.assertIn('ООО "Ямастер"', rtp.format_pdf_producer(cu.VERSION))
        self.assertIn("https://ymaster.ru/", rtp.format_pdf_producer(cu.VERSION))

        # Изменённый или повреждённый logo-файл должен провалить profile verification.
        with tempfile.TemporaryDirectory() as td:
            counterfeit = Path(td) / "brand_logo.png"
            counterfeit.write_bytes(b"tampered official logo")
            try:
                with patch.object(rtp, "find_brand_logo_path", return_value=counterfeit):
                    rtp._reset_cache_for_test()
                    self.assertFalse(rtp.ensure_verified())
                    with self.assertRaises(rtp.ProfileIntegrityError):
                        rtp.require_valid()
            finally:
                rtp._reset_cache_for_test()
        self.assertTrue(rtp.ensure_verified())

        # В исходниках Python не должно быть открытых литералов бренда
        for py_name in ("_rt_profile.py", "converter_unified.py", "converter_gui.py", "run.py"):
            src = (ROOT / py_name).read_text(encoding="utf-8").lower()
            self.assertNotIn("ямастер", src, f"Plaintext owner found in {py_name}")
            self.assertNotIn("ymaster.ru", src, f"Plaintext URL found in {py_name}")

        # Подмена любого байта ключа/слота должна блокировать запуск с кодом 77
        bad_vec = (0x46, 0x91, 0x2C, 0xE5, 0x18, 0x73, 0xBA, 0x0F)
        try:
            with patch.object(cu, "_rt_slot_alpha", return_value=bad_vec):
                rtp._reset_cache_for_test()
                self.assertFalse(rtp.ensure_verified())
                with self.assertRaises(rtp.ProfileIntegrityError):
                    rtp.require_valid()
                self.assertEqual(cu.main(["--version"]), rtp.INTEGRITY_EXIT_CODE)
                self.assertEqual(entry.main(["--version"]), rtp.INTEGRITY_EXIT_CODE)
        finally:
            rtp._reset_cache_for_test()
        self.assertTrue(rtp.ensure_verified())

    def test_parse_page_range_presets_stamp_merge_split_and_csv(self):
        self.assertIsNone(cu.parse_page_range("", 10))
        self.assertEqual(cu.parse_page_range("1-3,5,8-", 10), [0, 1, 2, 4, 7, 8, 9])
        self.assertEqual(cu.parse_page_range("5-2; 1", 6), [0, 1, 2, 3, 4])
        self.assertEqual(cu.parse_page_range("99", 5), [])
        for pid in ("economy", "standard", "high", "color", "ocr"):
            self.assertIn(pid, cu.SCAN_PRESETS)

        # Штамп (угловой и диагональный) на чистом Pillow изменяет пиксели
        blank = Image.new("RGB", (400, 300), (255, 255, 255))
        stamped = cu.apply_office_stamp(blank, "КОПИЯ ВЕРНА", color_stamp=True)
        self.assertEqual(stamped.size, blank.size)
        self.assertNotEqual(stamped.tobytes(), blank.tobytes())
        diag = cu.apply_office_stamp(blank.convert("L"), "/ЧЕРНОВИК", color_stamp=False)
        self.assertEqual(diag.mode, "L")
        self.assertNotEqual(diag.tobytes(), blank.convert("L").tobytes())

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = root / "a.pdf"
            p2 = root / "b.pdf"
            for pdf_p, label in ((p1, "DOC-A"), (p2, "DOC-B")):
                with pymupdf.open() as d:
                    for n in range(1, 3):
                        d.new_page().insert_text((40, 60), f"{label}-P{n}")
                    d.save(pdf_p)

            merged = root / "merged.pdf"
            out_p, total_pg = cu.merge_pdfs_lossless([p1, p2], merged, log_callback=lambda *_: None)
            self.assertEqual(out_p, merged)
            self.assertEqual(total_pg, 4)
            with pymupdf.open(merged) as md:
                self.assertEqual(len(md), 4)
                meta = md.metadata or {}
                self.assertIn("ymaster.ru", meta.get("producer", ""))

            parts = cu.split_pdf_lossless(
                merged, output_dir=root / "parts", split_every=2,
                log_callback=lambda *_: None,
            )
            self.assertEqual(len(parts), 2)
            for pt in parts:
                with pymupdf.open(pt) as pd:
                    self.assertEqual(len(pd), 2)

            parts_range = cu.split_pdf_lossless(
                merged, output_dir=root / "parts_r", split_every=1,
                page_range="1,4", log_callback=lambda *_: None,
            )
            self.assertEqual(len(parts_range), 2)

            csv_out = root / "report.csv"
            cu.write_csv_report(csv_out, [{
                "file": "a.pdf", "status": "Готово", "input_bytes": 1000,
                "output_bytes": 500, "elapsed": 1.25, "message": "ok",
            }])
            raw = csv_out.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            txt = raw.decode("utf-8-sig")
            self.assertIn("Файл;Статус;", txt)
            self.assertIn("50.0", txt)

    def test_docx_builtin_headings_styles_list_and_table(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "Договор [1].docx"
            out = Path(td) / "Договор [1].md"
            body = (
                '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
                '<w:r><w:t>Договор поставки</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Обычный </w:t></w:r>'
                '<w:r><w:rPr><w:b/></w:rPr><w:t>жирный</w:t></w:r>'
                '<w:r><w:t> и </w:t></w:r>'
                '<w:r><w:rPr><w:i/></w:rPr><w:t>курсив</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/></w:numPr></w:pPr>'
                '<w:r><w:t>Пункт списка</w:t></w:r></w:p>'
                '<w:tbl>'
                '<w:tr><w:tc><w:p><w:r><w:t>Товар</w:t></w:r></w:p></w:tc>'
                '<w:tc><w:p><w:r><w:t>Цена</w:t></w:r></w:p></w:tc></w:tr>'
                '<w:tr><w:tc><w:p><w:r><w:t>Бумага</w:t></w:r></w:p></w:tc>'
                '<w:tc><w:p><w:r><w:t>450</w:t></w:r></w:p></w:tc></w:tr>'
                '</w:tbl>'
            )
            _write_docx(p, body)
            with patch.object(cu, "_get_markitdown_instance", return_value=None):
                ok = cu.process_file_to_md(p, out, log_callback=lambda *_: None)
            self.assertTrue(ok)
            md = out.read_text(encoding="utf-8")
            self.assertIn("# Договор поставки", md)
            self.assertIn("**жирный**", md)
            self.assertIn("*курсив*", md)
            self.assertIn("- Пункт списка", md)
            self.assertIn("| Товар | Цена |", md)
            self.assertIn("| Бумага | 450 |", md)

            # extract_text_from_source также работает без python-docx и markitdown
            extracted = cu.extract_text_from_source(p, log_callback=lambda *_: None)
            self.assertIn("Договор поставки", extracted)

    def test_docx_zip_bomb_limit(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "big.docx"
            _write_docx(p, "<w:p><w:r><w:t>hello</w:t></w:r></w:p>")
            with patch.object(cu, "_MAX_ZIP_ENTRY_BYTES", 32):
                with zipfile.ZipFile(p, "r") as zf:
                    with self.assertRaises(ValueError):
                        cu._read_zip_member_limited(zf, "word/document.xml", limit=32)

    def test_html_epub_csv_json_xml_rtf_builtin(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            html_p = root / "page.html"
            html_p.write_text(
                "<html><head><style>.x{color:red}</style></head><body>"
                "<h1>Заголовок</h1><script>alert(1)</script>"
                "<p>Текст &amp; <a href='https://example.com'>ссылка</a></p>"
                "<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
                "</body></html>",
                encoding="utf-8",
            )
            epub_p = root / "book.epub"
            _write_epub(epub_p)
            csv_p = root / "table.csv"
            csv_p.write_text("Имя;Сумма\nАкт 1;1200\n", encoding="utf-8")
            json_p = root / "data.json"
            json_p.write_text('{"ключ": 42}', encoding="utf-8")
            xml_p = root / "cfg.xml"
            xml_p.write_text("<root><item>тест</item></root>", encoding="utf-8")
            # RTF с CP1251 кириллицей ("Привет") и Unicode (\u1052? -> 'М')
            rtf_p = root / "note.rtf"
            rtf_p.write_bytes(
                rb"{\rtf1\ansi\ansicpg1251{\fonttbl{\f0 Arial;}}"
                rb"\'cf\'f0\'e8\'e2\'e5\'f2 \u1052?\par line2}"
            )

            with patch.object(cu, "_get_markitdown_instance", return_value=None):
                for src, expected in (
                    (html_p, ("# Заголовок", "[ссылка](https://example.com)", "| A | B |")),
                    (epub_p, ("# Глава 1", "## Глава 2")),
                    (csv_p, ("| Имя | Сумма |", "| Акт 1 | 1200 |")),
                    (json_p, ("```json", '"ключ": 42')),
                    (xml_p, ("```xml", "<item>тест</item>")),
                    (rtf_p, ("Привет М", "line2")),
                ):
                    dst = src.with_suffix(".md")
                    ok = cu.process_file_to_md(src, dst, log_callback=lambda *_: None)
                    self.assertTrue(ok, f"Failed for {src.name}")
                    content = dst.read_text(encoding="utf-8")
                    for token in expected:
                        self.assertIn(token, content, f"Missing {token!r} in {src.name}: {content!r}")
                # script/style должны быть вырезаны
                html_md = html_p.with_suffix(".md").read_text(encoding="utf-8")
                self.assertNotIn("alert(1)", html_md)
                self.assertNotIn("color:red", html_md)
                # порядок spine в EPUB: Глава 1 раньше Главы 2
                epub_md = epub_p.with_suffix(".md").read_text(encoding="utf-8")
                self.assertLess(epub_md.index("Глава 1"), epub_md.index("Глава 2"))
                # fonttbl в RTF пропущен
                rtf_md = rtf_p.with_suffix(".md").read_text(encoding="utf-8")
                self.assertNotIn("Arial", rtf_md)

    def test_text_pdf_to_md_without_markitdown_or_pymupdf4llm(self):
        with tempfile.TemporaryDirectory() as td:
            pdf_p = Path(td) / "contract.pdf"
            out_md = Path(td) / "contract.md"
            with pymupdf.open() as doc:
                p1 = doc.new_page()
                for i in range(15):
                    p1.insert_text((36, 40 + 18 * i), f"Contract line number {i} sample text")
                p2 = doc.new_page()
                p2.insert_text((36, 40), "Second page unique marker XYZ987")
                doc.save(pdf_p)

            with patch.object(cu, "_ensure_markitdown", return_value=None), \
                 patch.object(cu, "_ensure_pymupdf4llm", return_value=None):
                ok = cu.process_pdf_to_md(pdf_p, out_md, log_callback=lambda *_: None)
            self.assertTrue(ok)
            md = out_md.read_text(encoding="utf-8")
            self.assertIn("## Страница 1", md)
            self.assertIn("Contract line number 0", md)
            self.assertIn("## Страница 2", md)
            self.assertIn("XYZ987", md)

    def test_scanner_artifacts_and_preprocess_pure_pillow_without_numpy_cv2(self):
        with tempfile.TemporaryDirectory() as td:
            src_img = Path(td) / "page.jpg"
            out_img = Path(td) / "scan.jpg"
            img = Image.new("RGB", (320, 240), (245, 245, 245))
            draw = ImageDraw.Draw(img)
            draw.rectangle((40, 60, 280, 90), fill=(20, 20, 20))
            img.save(src_img, "JPEG", quality=90)

            with patch.object(cu, "_try_numpy", return_value=None), \
                 patch.object(cu, "_try_cv2", return_value=None):
                cu.apply_scanner_artifacts(src_img, out_img, intensity=0.45, quality=55)
                self.assertTrue(out_img.is_file() and out_img.stat().st_size > 500)
                with Image.open(out_img) as scan:
                    self.assertEqual(scan.size, (320, 240))
                    self.assertEqual(scan.mode, "L")

                q_clean = cu.analyze_scan_quality(img, log_callback=lambda *_: None)
                self.assertIn("contrast", q_clean)
                self.assertIn("noise", q_clean)

                # Тёмное малоконтрастное изображение должно пройти Pillow-препроцессинг
                dark = Image.new("RGB", (160, 120), (50, 50, 50))
                q_dark = cu.analyze_scan_quality(dark, log_callback=lambda *_: None)
                self.assertTrue(q_dark["needs_preprocessing"])
                processed = cu.smart_preprocess(dark, q_dark, log_callback=lambda *_: None)
                self.assertEqual(processed.size, (160, 120))
                self.assertEqual(processed.mode, "RGB")

    def test_ocr_corpus_degrade_works_without_numpy(self):
        import random
        from benchmarks import ocr_corpus
        img = Image.new("RGB", (120, 80), (220, 220, 220))
        with patch.object(ocr_corpus, "np", None):
            out = ocr_corpus._degrade_noisy_low_contrast(img, random.Random(42))
        self.assertEqual(out.size, (120, 80))
        self.assertEqual(out.mode, "RGB")


if __name__ == "__main__":
    unittest.main()
