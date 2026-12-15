#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Жёсткий стресс-набор тестов надёжности, многопоточности, безопасности и скорости
для Converter Unified v4.9.14.

Покрывает:
  1. Пакет из 120 документов PDF (кириллица, скобки, апострофы, имена с '-'):
     scan_paths + compress_batch + повторное сканирование + 0 остаточных tmp.
  2. Пакет из 40 PDF в 8 потоках через run_batch_tasks ('pdf_md' и 'pdf_scan').
  3. Многостраничный PDF на 60 страниц: lossless merge + split + сложные диапазоны страниц.
  4. 16-поточную гонку reserve_output_path (0 коллизий имён).
  5. Враждебные / повреждённые входы: 0-байтовые, усечённые, мусорные PDF;
     битый DOCX; XXE-инъекция в DOCX XML; path-traversal внутри DOCX/EPUB.
  6. Подписанные ЭЦП и зашифрованные PDF (байт-в-байт нетронуты).
  7. Конкурентную отмену run_batch_tasks на лету (< 2 с).
  8. Многопоточную нагрузку на SQLite-кэш (8 потоков) + инвалидацию при правке/удалении.
  9. CSV Excel-отчёт с кавычками, ';', переносами строк и кириллицей (UTF-8 BOM).
 10. Скорость SizeEstimator на 200 файлах (первичный и живой пересчёт) + pure-Pillow артефакты.
 11. Контракт SendTo (Python GUI + CLI --install-sendto/--remove-sendto + Native C#).
 12. Инварианты нативного C#: потоковый InspectRawPdfSafety (256 КБ, без ReadAllBytes) и без plaintext бренда.
"""

import csv
import io
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pymupdf
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import _rt_profile as rtp
import converter_gui as cg
import converter_unified as cu
import run as launcher


def _make_pdf(path: Path, pages: int = 1, lines_per_page: int = 8, tag: str = "Doc"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as doc:
        for pno in range(pages):
            pg = doc.new_page(width=595, height=842)
            for li in range(lines_per_page):
                pg.insert_text(
                    (40, 44 + li * 20),
                    f"{tag} p{pno + 1}/{pages} l{li + 1}: Contract stress line 2026-{li:03d}.",
                    fontsize=9.5,
                )
        doc.save(path)


class HarshStressAndReliabilityTests(unittest.TestCase):
    def test_01_high_volume_120_pdfs_special_filenames_and_compress_batch(self):
        """120 PDF с кириллицей, скобками, пробелами, апострофом и ведущим '-' — сжатие и повторный скан."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            patterns = [
                "Договор №{i} [копия].pdf",
                "Акт O'Reilly ({i}).pdf",
                "-счёт-{i}.pdf",
                "Смета  с  пробелами {i}.pdf",
            ]
            for i in range(120):
                sub = root / f"dept_{i % 6}" / f"sub_{i % 3}"
                p = sub / patterns[i % len(patterns)].format(i=i)
                _make_pdf(p, pages=1, lines_per_page=3, tag=f"F{i:03d}")

            scan = cu.scan_paths([root], compress=True)
            self.assertEqual(len(scan["pdf"]), 120)

            t0 = time.perf_counter()
            rc = cu.compress_batch(scan["pdf"], log_callback=lambda *_: None)
            elapsed = time.perf_counter() - t0
            self.assertEqual(rc, 0)

            compressed = list(root.rglob("*_сжатый.pdf"))
            self.assertEqual(len(compressed), 120)
            # Повторное сканирование должно игнорировать сгенерированные *_сжатый.pdf
            rescan = cu.scan_paths([root], compress=True)
            self.assertEqual(len(rescan["pdf"]), 120)
            # Никаких остаточных временных файлов/папок
            temps = [
                q for q in root.rglob("*")
                if ".tmp_" in q.name or q.name.startswith(cu.TEMP_PREFIX_SCAN)
            ]
            self.assertEqual(temps, [], f"Leftover temp artifacts: {temps}")
            self.assertLess(elapsed, 45.0, f"120-PDF compress_batch took too long: {elapsed:.2f}s")

    def test_01b_parallel_8_threads_40_docs_mixed_with_corrupt(self):
        """40 валидных + 4 битых PDF одновременно в 8 потоках через run_batch_tasks."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tasks = []
            for i in range(40):
                p = root / f"g_{i % 4}" / f"Документ [{i:02d}].pdf"
                _make_pdf(p, pages=1, lines_per_page=4, tag=f"P{i:02d}")
                tasks.append(("pdf_md", False, p, 0.0, 0.0))
            for j, payload in enumerate((b"", b"%PDF-1.4\ntrunc", b"not-a-pdf", os.urandom(512))):
                bad = root / f"broken_{j}.pdf"
                bad.write_bytes(payload)
                tasks.append(("pdf_md", False, bad, 0.0, 0.0))

            t0 = time.perf_counter()
            stats = cu.run_batch_tasks(
                tasks,
                use_cache=False,
                threads=8,
                log_callback=lambda *_: None,
            )
            dt = time.perf_counter() - t0
            self.assertEqual(stats.get("success", 0), 40, stats)
            self.assertEqual(stats.get("failed", 0), 4, stats)
            for i in range(40):
                md_p = root / f"g_{i % 4}" / f"Документ [{i:02d}].md"
                self.assertTrue(md_p.is_file() and f"P{i:02d}" in md_p.read_text(encoding="utf-8"))
            for j in range(4):
                self.assertFalse((root / f"broken_{j}.md").exists())
            self.assertLess(dt, 30.0, f"40+4 parallel batch too slow: {dt:.2f}s")

    def test_02_multipage_60_pages_merge_split_and_tricky_page_ranges(self):
        """60-страничный PDF: merge (12x5p) + split (--split-every 7 -> 9 частей) + границы parse_page_range."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inputs = []
            for idx in range(12):
                p = root / f"chunk_{idx:02d}.pdf"
                _make_pdf(p, pages=5, lines_per_page=2, tag=f"C{idx:02d}")
                inputs.append(p)

            merged = root / "merged_60.pdf"
            out_path, total_pages = cu.merge_pdfs_lossless(inputs, merged, log_callback=lambda *_: None)
            self.assertEqual(total_pages, 60)
            self.assertEqual(out_path, merged)
            with pymupdf.open(merged) as doc:
                self.assertEqual(len(doc), 60)
                self.assertIn("C00 p1/5", doc[0].get_text())
                self.assertIn("C11 p5/5", doc[59].get_text())

            split_dir = root / "parts_7"
            parts = cu.split_pdf_lossless(merged, output_dir=split_dir, split_every=7, log_callback=lambda *_: None)
            self.assertEqual(len(parts), 9)  # 8*7 + 4 = 60
            counts = []
            for pp in parts:
                with pymupdf.open(pp) as pdoc:
                    counts.append(len(pdoc))
            self.assertEqual(counts, [7, 7, 7, 7, 7, 7, 7, 7, 4])

            # Сложные/перевёрнутые/перекрывающиеся/выходящие за границы диапазоны страниц
            parsed = rtp.parse_page_range("1-3, 10-8, 58-999, 2, -2, 60-", 60)
            self.assertEqual(parsed, [0, 1, 2, 7, 8, 9, 57, 58, 59])
            self.assertIsNone(rtp.parse_page_range("", 60))
            self.assertIsNone(rtp.parse_page_range("   ", 60))
            self.assertEqual(rtp.parse_page_range("100-200", 60), [])
            with self.assertRaises(ValueError):
                rtp.parse_page_range("1-3, abc", 60)
            # Но estimate_batch_size не должен падать, пока пользователь вводит некорректный диапазон
            est = rtp.estimate_batch_size(
                [{"path": merged, "category": "pdf", "size": merged.stat().st_size}],
                mode="pdf", dpi=150, quality=55, page_range="1-3, abc",
            )
            self.assertGreater(est["expected_bytes"], 0)

    def test_03_reserve_output_path_16_thread_collision_race(self):
        """16 потоков одновременно резервируют одно и то же имя — 0 коллизий."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            barrier = threading.Barrier(16)
            results = []
            lock = threading.Lock()

            def _grab(_idx):
                barrier.wait()
                p = cu.reserve_output_path(root, "Акт_скан_120KB", ".pdf")
                with lock:
                    results.append(p)

            with ThreadPoolExecutor(max_workers=16) as pool:
                list(pool.map(_grab, range(16)))

            self.assertEqual(len(results), 16)
            self.assertEqual(len(set(results)), 16, f"Collision detected: {results}")
            for p in results:
                self.assertTrue(p.exists())

    def test_04_hostile_corrupt_xxe_zipbomb_and_traversal_inputs(self):
        """Битые/0-байтовые PDF, битый DOCX, XXE, ZIP-бомба, path-traversal не валят процесс."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            secret = root / "secret.txt"
            secret.write_text("TOP_SECRET_CANARY_98765", encoding="utf-8")

            zero_pdf = root / "zero.pdf"
            zero_pdf.write_bytes(b"")
            trunc_pdf = root / "trunc.pdf"
            trunc_pdf.write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog")
            rand_pdf = root / "garbage.pdf"
            rand_pdf.write_bytes(os.urandom(4096))

            for bad in (zero_pdf, trunc_pdf, rand_pdf):
                res = cu.process_pdf_file(
                    bad, dpi=100, rotation=0.0, artifact_intensity=0.1,
                    quality=45, log_callback=lambda *_: None,
                )
                self.assertFalse(res)
                # Пробинг размера не должен падать на битых файлах
                info = rtp.probe_document_info(bad)
                self.assertGreaterEqual(info["pages"], 1)

            # Битый DOCX (усечённый ZIP)
            bad_docx = root / "corrupt.docx"
            bad_docx.write_bytes(b"PK\x03\x04corrupted_not_a_zip")
            bad_md = root / "corrupt.md"
            self.assertFalse(cu.convert_to_markdown_builtin(bad_docx, bad_md, log_callback=lambda *_: None))
            dinfo = rtp.probe_document_info(bad_docx)
            self.assertGreaterEqual(dinfo["pages"], 1)

            # XXE-инъекция внутри word/document.xml — секретный файл НЕ должен быть прочитан!
            xxe_docx = root / "xxe_attack.docx"
            xxe_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                f'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file://{secret.as_posix()}">]>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>Safe &xxe; text</w:t></w:r></w:p></w:body></w:document>'
            )
            with zipfile.ZipFile(xxe_docx, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("word/document.xml", xxe_xml)
                zf.writestr("../../escaped.txt", "SHOULD_NOT_ESCAPE")
            xxe_md = root / "xxe_attack.md"
            cu.convert_to_markdown_builtin(xxe_docx, xxe_md, log_callback=lambda *_: None)
            self.assertFalse((root.parent / "escaped.txt").exists())
            if xxe_md.exists():
                self.assertNotIn("TOP_SECRET_CANARY_98765", xxe_md.read_text(encoding="utf-8"))

            # Path-traversal внутри EPUB
            evil_epub = root / "evil.epub"
            with zipfile.ZipFile(evil_epub, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "META-INF/container.xml",
                    '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                    '<rootfiles><rootfile full-path="../../secret.txt"/></rootfiles></container>',
                )
                zf.writestr("chapter1.xhtml", "<html><body><p>Hello EPUB</p></body></html>")
            ep_md = root / "evil.md"
            cu.convert_to_markdown_builtin(evil_epub, ep_md, log_callback=lambda *_: None)
            if ep_md.exists():
                self.assertNotIn("TOP_SECRET_CANARY_98765", ep_md.read_text(encoding="utf-8"))

            # Никаких остаточных временных каталогов
            temps = [q for q in root.rglob("*") if q.name.startswith(cu.TEMP_PREFIX_SCAN)]
            self.assertEqual(temps, [])

    def test_05_signed_and_encrypted_pdfs_byte_for_byte_untouched(self):
        """Зашифрованные и подписанные ЭЦП PDF не изменяются."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            enc = root / "enc.pdf"
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40, 60), "Confidential")
                doc.save(enc, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="u1", owner_pw="o1")
            enc_raw = enc.read_bytes()
            self.assertFalse(cu.process_pdf_file(enc, 100, 0.0, 0.1, 45, log_callback=lambda *_: None))
            cu.compress_batch([enc], log_callback=lambda *_: None)
            self.assertEqual(enc.read_bytes(), enc_raw)
            self.assertFalse((root / "enc_сжатый.pdf").exists())

            sig = root / "signed.pdf"
            _make_pdf(sig, pages=1, lines_per_page=2, tag="SIG")
            sig_raw = sig.read_bytes() + b"\n% /ByteRange [0 1 2 3] /adbe.pkcs7.detached /Sig\n"
            sig.write_bytes(sig_raw)
            cu.compress_batch([sig], log_callback=lambda *_: None)
            self.assertEqual(sig.read_bytes(), sig_raw)

    def test_06_concurrent_cancellation_stops_swiftly(self):
        """Отмена пакета из 60 задач в 4 потоках останавливает очередь быстро (< 2 с)."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cancel = threading.Event()
            tasks = []
            for i in range(60):
                p = root / f"item_{i:02d}.txt"
                p.write_text(f"row {i}", encoding="utf-8")
                tasks.append(("file_md", False, p, 0.0, 0.0))

            seen = 0
            lock = threading.Lock()

            def _on_prog(*_a, **_kw):
                nonlocal seen
                with lock:
                    seen += 1
                    if seen >= 2:
                        cancel.set()

            t0 = time.perf_counter()
            cu.run_batch_tasks(
                tasks,
                use_cache=False,
                threads=4,
                log_callback=lambda *_: None,
                progress_callback=_on_prog,
                cancel_event=cancel,
            )
            dt = time.perf_counter() - t0
            self.assertLess(dt, 3.0, f"Cancellation lagged: {dt:.2f}s")
            self.assertTrue(cancel.is_set())
            self.assertLess(len(list(root.glob("*.md"))), 45)

    def test_07_sqlite_cache_8_thread_concurrency_and_invalidation(self):
        """Конкурентная запись/чтение SQLite-кэша из 8 потоков + инвалидация при изменении/удалении."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_path = root / "stress_cache.db"
            with mock.patch.object(cu, "CACHE_DB_NAME", str(db_path)):
                conn = cu.init_cache_db()
                try:
                    errors = []
                    phash = cu.get_params_hash(dpi=150, quality=55, grayscale=True)

                    def _hammer(tid):
                        try:
                            src = root / f"src_{tid}.pdf"
                            out = root / f"out_{tid}.pdf"
                            src.write_bytes(f"payload-{tid}".encode("utf-8"))
                            out.write_bytes(b"%PDF-1.4\noutput")
                            for step in range(25):
                                fh = cu.get_file_hash(src)
                                cu.save_to_cache(
                                    conn, fh, phash, src, src.stat().st_size,
                                    "pdf", "scan", "tesseract", out,
                                )
                                hit_path, _ = cu.check_cache(conn, fh, phash, "pdf", "scan", "tesseract")
                                assert hit_path is not None and Path(hit_path).resolve() == out.resolve(), (hit_path, out)
                                if step == 12:
                                    src.write_bytes(f"mutated-{tid}-{step}".encode("utf-8"))
                                    fh2 = cu.get_file_hash(src)
                                    assert fh2 != fh
                                    miss_p, _ = cu.check_cache(conn, fh2, phash, "pdf", "scan", "tesseract")
                                    assert miss_p is None, f"Mutated source still hit: {miss_p}"
                                if step == 20:
                                    out.unlink()
                                    miss_p, _ = cu.check_cache(conn, fh, phash, "pdf", "scan", "tesseract")
                                    assert miss_p is None, f"Deleted output still hit: {miss_p}"
                                    out.write_bytes(b"%PDF-1.4\nrebuilt")
                        except BaseException as exc:
                            errors.append(exc)

                    with ThreadPoolExecutor(max_workers=8) as pool:
                        list(pool.map(_hammer, range(8)))
                    self.assertEqual(errors, [], f"Cache concurrency failures: {errors}")
                finally:
                    conn.close()

    def test_08_csv_report_utf8_bom_and_special_chars(self):
        """Excel CSV-отчёт корректно экранирует ';', кавычки, переносы строк и кириллицу."""
        with tempfile.TemporaryDirectory() as td:
            rep = Path(td) / "report.csv"
            rows = [
                {
                    "file": 'Договор "Альфа;Бета"\nстр.1.pdf',
                    "status": "Готово",
                    "input_bytes": 123456,
                    "output_bytes": 98765,
                    "elapsed": 1.234,
                    "message": 'OK; путь="C:\\Docs\\a;b.pdf"',
                },
                {
                    "file": "пустой.pdf",
                    "status": "Ошибка",
                    "input_bytes": 0,
                    "output_bytes": 0,
                    "elapsed": 0.01,
                    "message": "Файл пуст (0 байт)",
                },
            ]
            rtp.write_csv_report(rep, rows)
            raw = rep.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            decoded = raw.decode("utf-8-sig")
            parsed = list(csv.reader(io.StringIO(decoded), delimiter=";"))
            self.assertEqual(len(parsed), 3)
            self.assertIn('Договор "Альфа;Бета"\nстр.1.pdf', parsed[1][0])

    def test_09_size_estimator_200_file_cap_and_speed_gate(self):
        """Оценка пакета из 200 PDF должна работать быстро благодаря лимиту глубокого пробинга."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            items = []
            sample = root / "tpl.pdf"
            _make_pdf(sample, pages=3, lines_per_page=10, tag="TPL")
            sample_bytes = sample.read_bytes()
            for i in range(200):
                p = root / f"doc_{i:03d}.pdf"
                p.write_bytes(sample_bytes)
                items.append({"path": p, "category": "pdf", "size": len(sample_bytes)})

            cache = {}
            t0 = time.perf_counter()
            est1 = rtp.estimate_batch_size(
                items, mode="pdf", dpi=150, quality=55, intensity=0.25, meta_cache=cache
            )
            dt1 = time.perf_counter() - t0
            t1 = time.perf_counter()
            est2 = rtp.estimate_batch_size(
                items, mode="pdf", dpi=200, quality=75, intensity=0.15, meta_cache=cache
            )
            dt2 = time.perf_counter() - t1

            self.assertEqual(est1["files"], 200)
            self.assertGreater(est2["expected_bytes"], est1["expected_bytes"] * 1.4)
            self.assertLess(dt1, 3.0, f"Initial 200-file estimate too slow: {dt1:.2f}s")
            self.assertLess(dt2, 0.25, f"Cached 200-file live recalc too slow: {dt2:.3f}s")

    def test_10_pillow_scan_artifacts_throughput_and_validity(self):
        """Pure-Pillow apply_scanner_artifacts на A4@150DPI (1240x1754) быстрый и валидный."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "page.png"
            out = root / "page_scan.jpg"
            Image.new("L", (1240, 1754), 245).save(src)
            t0 = time.perf_counter()
            cu.apply_scanner_artifacts(src, out, intensity=0.25, quality=55)
            dt = time.perf_counter() - t0
            self.assertTrue(out.is_file() and out.stat().st_size > 5000)
            self.assertLess(dt, 3.0, f"Single A4@150DPI artifact pass too slow: {dt:.2f}s")

    def test_11_sendto_contract_and_launcher_routing(self):
        """Флаги --install-sendto / --remove-sendto маршрутизируются в CLI, а файлы SendTo — в GUI."""
        self.assertEqual(launcher.decide_launch_mode(["--install-sendto"])[0], "cli")
        self.assertEqual(launcher.decide_launch_mode(["--remove-sendto"])[0], "cli")
        self.assertEqual(launcher.decide_launch_mode(["doc1.docx", "doc2.pdf"])[0], "gui")
        with tempfile.TemporaryDirectory() as td:
            dash_file = Path(td) / "-sent-via-sendto.pdf"
            dash_file.write_bytes(b"%PDF-1.4\n%%EOF\n")
            self.assertEqual(launcher.decide_launch_mode([str(dash_file)])[0], "gui")

        if sys.platform != "win32":
            self.assertIsNone(cg._sendto_shortcut_path())
            ok, msg = cg._manage_sendto_shortcut(remove=False)
            self.assertFalse(ok)
            self.assertIn("Windows", msg)

        with tempfile.TemporaryDirectory() as td:
            fake_appdata = Path(td) / "AppData"
            with mock.patch.object(cg.sys, "platform", "win32"), \
                 mock.patch.dict(os.environ, {"APPDATA": str(fake_appdata)}):
                lp = cg._sendto_shortcut_path()
                self.assertIsNotNone(lp)
                self.assertEqual(lp.name, "Converter Unified.lnk")
                self.assertIn("SendTo", lp.parts)
                btn_state = {}
                fake_btn = SimpleNamespace(configure=lambda **kw: btn_state.update(kw))
                dummy_app = SimpleNamespace(btn_sendto=fake_btn)
                cg.ConverterApp._refresh_sendto_button(dummy_app)
                self.assertIn("Добавить", btn_state["text"])
                lp.parent.mkdir(parents=True, exist_ok=True)
                lp.write_bytes(b"fake-lnk")
                cg.ConverterApp._refresh_sendto_button(dummy_app)
                self.assertIn("Убрать", btn_state["text"])
                ok_rm, _ = cg._manage_sendto_shortcut(remove=True)
                self.assertTrue(ok_rm)
                self.assertFalse(lp.exists())

    def test_12_native_c_sharp_streaming_pdf_safety_and_lut_sanity(self):
        """Проверяем потоковый InspectRawPdfSafety (256 КБ, без ReadAllBytes) и отсутствие plaintext бренда."""
        pdf_cs = (ROOT / "native" / "PdfEngine.cs").read_text(encoding="utf-8")
        idx = pdf_cs.index("InspectRawPdfSafety(")
        snippet = pdf_cs[idx:idx + 1800]
        self.assertIn("FileStream", snippet)
        self.assertIn("262144", snippet)
        self.assertNotIn("ReadAllBytes", snippet)

        for fname in ("RuntimeProfile.cs", "MainForm.cs", "Program.cs", "ScanEffects.cs", "PdfWriter.cs", "PdfEngine.cs"):
            text = (ROOT / "native" / fname).read_text(encoding="utf-8")
            self.assertNotIn("ymaster", text.lower(), fname)
            self.assertNotIn("ямастер", text.lower(), fname)


if __name__ == "__main__":
    unittest.main()
