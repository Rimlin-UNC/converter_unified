"""Real-output checks, cache migration/integrity, and preflight contracts."""
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf

from cache_store import CacheStore
from preflight import build_preflight, format_preflight
from result_validation import validate_output


class ResultValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def pdf(self, count=2):
        path = self.root / "source.pdf"
        with pymupdf.open() as doc:
            for _ in range(count):
                doc.new_page().insert_text((72, 72), "Example text")
            doc.save(path)
        return path

    def test_pdf_page_count_and_source_preservation(self):
        path = self.pdf()
        before = path.read_bytes()
        self.assertEqual(validate_output(path, 2), [])
        with self.assertRaises(ValueError):
            validate_output(path, 3)
        self.assertEqual(path.read_bytes(), before)

    def test_corrupt_pdf_is_rejected(self):
        path = self.root / "bad.pdf"
        path.write_bytes(b"not a PDF")
        with self.assertRaises(Exception):
            validate_output(path)

    def test_missing_and_empty_outputs_are_rejected(self):
        path = self.root / "missing.md"
        with self.assertRaises(ValueError):
            validate_output(path)
        path.touch()
        with self.assertRaises(ValueError):
            validate_output(path)

    def test_whitespace_markdown_warns_without_claiming_ocr_accuracy(self):
        path = self.root / "blank.md"
        path.write_text("  \n", encoding="utf-8")
        self.assertTrue(validate_output(path))

    def test_corrupt_image_is_rejected(self):
        path = self.root / "broken.png"
        path.write_bytes(b"not an image")
        with self.assertRaises(Exception):
            validate_output(path)

    def test_valid_image(self):
        from PIL import Image
        path = self.root / "image.png"
        with Image.new("RGB", (20, 30)) as image:
            image.save(path)
        self.assertEqual(validate_output(path), [])

    def test_office_requires_package_parts(self):
        path = self.root / "bad.docx"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("word/document.xml", "<document/>")
        with self.assertRaises(KeyError):
            validate_output(path)

    def test_office_real_export_is_validated(self):
        import converter_unified as cu
        for excel in (False, True):
            output = cu.pdf_to_office(self.pdf() if not excel else self.root / "source.pdf",
                                      excel=excel, log_callback=lambda *_: None)
            self.assertTrue(validate_output(output))  # Explicit review warning.

    def test_preflight_reports_rasterization_and_does_not_change_source(self):
        path = self.pdf()
        before = set(self.root.iterdir())
        plan = build_preflight([path], "pdf")
        self.assertFalse(plan["errors"])
        self.assertTrue(any("растеризует" in w for w in plan["warnings"]))
        self.assertIn("Файлов к обработке: 1", format_preflight(plan))
        self.assertEqual(set(self.root.iterdir()), before)

    def test_preflight_blocks_silently_ignored_output_directory(self):
        plan = build_preflight([self.pdf()], "md", str(self.root / "destination"))
        self.assertTrue(plan["errors"])
        self.assertFalse((self.root / "destination").exists())

    def test_preflight_allows_missing_image_output_folder_without_creating_it(self):
        plan = build_preflight([self.pdf()], "image-convert", str(self.root / "new"))
        self.assertFalse(plan["errors"])
        self.assertFalse((self.root / "new").exists())

    def test_preflight_cancel_stops_before_file_io(self):
        import threading
        cancelled = threading.Event()
        cancelled.set()
        with patch("preflight.tempfile.TemporaryFile") as probe:
            plan = build_preflight([self.root / "missing.pdf"], "md", cancel_event=cancelled)
        self.assertEqual(plan["errors"], ["Проверка отменена"])
        probe.assert_not_called()

    def test_invalid_generated_pdf_is_not_cached_or_reported_successful(self):
        import converter_unified as cu
        source = self.pdf()
        output = self.root / "generated.pdf"
        output.write_bytes(b"broken output")
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        cu._CACHE_STORE.initialize(conn, cu.CACHE_SCHEMA_VERSION)
        with patch.object(cu, "process_pdf_file", return_value=output), \
             patch.object(cu, "resolve_actual_engine", return_value="tesseract"), \
             patch.object(cu, "save_to_cache") as save:
            outcome = cu.process_single_task(
                ("pdf_scan", None, source, 0.0, 0.0), 200, 75, False,
                "tesseract", True, cache_conn=conn, log_callback=lambda *_: None)
        self.assertFalse(outcome[0])
        save.assert_not_called()
        self.assertEqual(validate_output(source, 2), [])

    def test_preflight_missing_input_and_unwritable_destination(self):
        plan = build_preflight([self.root / "missing.pdf"], "md")
        self.assertTrue(plan["errors"])
        with patch("preflight.tempfile.TemporaryFile", side_effect=PermissionError("denied")):
            plan = build_preflight([self.pdf()], "md")
        self.assertTrue(plan["errors"])


class CacheIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "result.md"
        self.path.write_text("first result", encoding="utf-8")
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.store = CacheStore()
        self.store.initialize(self.conn, 2)

    def save(self):
        self.store.save(self.conn, "in", "params", "input.txt", 1,
                        "md", "", "", self.path)

    def check(self):
        return self.store.check(self.conn, "in", "params", "md", "", "")

    def test_unchanged_result_is_hit(self):
        self.save()
        self.assertEqual(self.check()[0], str(self.path.resolve()))

    def test_same_size_user_edit_is_cache_miss(self):
        self.save()
        self.path.write_text("other result", encoding="utf-8")
        self.assertEqual(self.check(), (None, None))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "other result")

    def test_deleted_or_truncated_result_is_miss(self):
        self.save()
        self.path.write_bytes(b"")
        self.assertEqual(self.check(), (None, None))
        self.path.unlink()
        self.assertEqual(self.check(), (None, None))

    def test_old_row_without_fingerprint_is_miss_not_trusted(self):
        self.save()
        self.conn.execute("UPDATE processed_files SET output_hash = NULL")
        self.assertEqual(self.check(), (None, None))

    def test_additive_migration_preserves_old_rows(self):
        self.conn.close()
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("PRAGMA user_version=2")
        self.conn.execute("""CREATE TABLE processed_files (
            file_hash TEXT, params_hash TEXT, file_path TEXT, file_size INTEGER,
            mode TEXT, word_mode TEXT, ocr_engine TEXT, output_path TEXT,
            processed_at TEXT, PRIMARY KEY(file_hash, params_hash))""")
        self.conn.execute("INSERT INTO processed_files VALUES ('in','params','input',1,'md','','',?,'date')",
                          (str(self.path),))
        self.store.initialize(self.conn, 2)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM processed_files").fetchone()[0], 1)
        self.assertEqual(self.check(), (None, None))
        self.save()
        self.assertEqual(self.check()[0], str(self.path.resolve()))


if __name__ == "__main__":
    unittest.main()
