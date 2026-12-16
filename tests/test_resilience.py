"""Failure isolation, cache recovery and source integrity at the CLI boundary."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
import converter_unified as cu
from converter_unified import compress_batch

SCRIPT = Path(__file__).resolve().parents[1] / 'converter_unified.py'


class ResilienceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, code=0):
        result = subprocess.run([sys.executable, str(SCRIPT), '--auto', *map(str, args)],
                                cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding='utf-8', timeout=45)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout

    def test_corrupt_document_does_not_abort_batch_or_leave_partial_output(self):
        bad = self.root / 'bad.pdf'
        bad.write_bytes(b'not a document')
        good = self.root / 'Отчёт [1].txt'
        good.write_text('Контроль 00017', encoding='utf-8')
        self.cli('--mode', 'md', bad, good, code=1)
        self.assertFalse(bad.with_suffix('.md').exists())
        self.assertEqual(bad.read_bytes(), b'not a document')
        self.assertEqual(good.with_suffix('.md').read_text(encoding='utf-8').strip(), 'Контроль 00017')

    def test_cache_invalidated_after_source_edit_or_output_deletion(self):
        source = self.root / 'note.txt'
        source.write_text('Version one', encoding='utf-8')
        args = ('--mode', 'md', source)
        self.cli(*args)
        source.write_text('Version two', encoding='utf-8')  # Same path and byte count.
        self.cli(*args)
        old, new = source.with_suffix('.md'), self.root / 'note_1.md'
        self.assertEqual(old.read_text().strip(), 'Version one')
        self.assertEqual(new.read_text().strip(), 'Version two')
        new.unlink()
        self.cli(*args)
        self.assertEqual(new.read_text().strip(), 'Version two')
        self.assertIn('Из кэша: 1', self.cli(*args))

    def test_merge_never_overwrites_inputs_or_existing_output_and_cleans_failures(self):
        first = self.root / 'source.pdf'
        second = self.root / 'second.pdf'
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 50), 'First source')
            doc.save(first)
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 50), 'Second source')
            doc.save(second)
        first_bytes = first.read_bytes()
        second_bytes = second.read_bytes()

        from converter_unified import merge_pdfs_lossless
        result, pages = merge_pdfs_lossless([first, second], first, log_callback=lambda *_: None)
        self.assertEqual(result, self.root / 'source_1.pdf')
        self.assertEqual(pages, 2)
        self.assertEqual(first.read_bytes(), first_bytes)
        self.assertEqual(second.read_bytes(), second_bytes)
        with pymupdf.open(result) as merged:
            self.assertEqual(len(merged), 2)

        requested = self.root / 'previous-merge.pdf'
        requested.write_bytes(b'user data')
        unique, _ = merge_pdfs_lossless([first, second], requested, log_callback=lambda *_: None)
        self.assertEqual(unique, self.root / 'previous-merge_1.pdf')
        self.assertEqual(requested.read_bytes(), b'user data')

        corrupt = self.root / 'broken.pdf'
        corrupt.write_bytes(b'not a PDF')
        before = set(self.root.iterdir())
        with self.assertRaises(Exception):
            merge_pdfs_lossless([first, corrupt], self.root / 'failed.pdf', log_callback=lambda *_: None)
        self.assertEqual(set(self.root.iterdir()), before)

    def test_cache_ignores_empty_or_non_file_outputs(self):
        import sqlite3

        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        cu._CACHE_STORE.initialize(conn, cu.CACHE_SCHEMA_VERSION)
        output = self.root / "empty.md"
        output.write_bytes(b"")
        cu.save_to_cache(conn, "input-hash", "params-hash", "source.txt", 1,
                         "md", "", "tesseract", output)
        self.assertEqual(
            cu.check_cache(conn, "input-hash", "params-hash", "md", "", "tesseract"),
            (None, None),
        )
        output.write_text("valid output", encoding="utf-8")
        cached, _ = cu.check_cache(conn, "input-hash", "params-hash", "md", "", "tesseract")
        self.assertIsNone(cached)  # Empty results are never registered retroactively.
        cu.save_to_cache(conn, "input-hash", "params-hash", "source.txt", 1,
                         "md", "", "tesseract", output)
        cached, _ = cu.check_cache(conn, "input-hash", "params-hash", "md", "", "tesseract")
        self.assertEqual(cached, str(output.resolve()))

    def test_failed_image_replacement_cleans_temporary_directories(self):
        from io import BytesIO
        from PIL import Image

        source = self.root / "images.pdf"
        output = self.root / "images_out.pdf"
        buffer = BytesIO()
        Image.new("RGBA", (12, 12), (255, 0, 0, 255)).save(buffer, format="PNG")
        with pymupdf.open() as document:
            document.new_page().insert_image(pymupdf.Rect(10, 10, 22, 22), stream=buffer.getvalue())
            document.save(source)

        real_tempdir = cu.tempfile.TemporaryDirectory
        created = []

        def track_tempdir(*args, **kwargs):
            temporary = real_tempdir(*args, **kwargs)
            created.append(Path(temporary.name))
            return temporary

        with patch.object(cu.tempfile, "TemporaryDirectory", side_effect=track_tempdir), \
             patch.object(pymupdf.Page, "replace_image", side_effect=RuntimeError("simulated failure")):
            replaced, failed = cu.replace_images_with_transparent(
                source, output, log=lambda *_: None)
        self.assertEqual((replaced, failed), (0, 1))
        self.assertTrue(output.is_file())
        self.assertTrue(created)
        self.assertTrue(all(not path.exists() for path in created))

    def test_password_protected_pdf_is_untouched(self):
        source = self.root / 'locked.pdf'
        with pymupdf.open() as doc:
            doc.new_page()
            doc.save(source, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw='reader', owner_pw='owner')
        original = source.read_bytes()
        self.cli('--mode', 'compress', source, code=1)
        self.assertEqual(list(self.root.iterdir()), [source])
        self.assertEqual(source.read_bytes(), original)

    def test_failed_copy_rolls_back_partial_pdf(self):
        source = self.root / 'text.pdf'
        with pymupdf.open() as doc:
            page = doc.new_page()
            for n in range(80):
                page.insert_text((30, 40 + n * 8), 'Redundant sample to compress')
            doc.save(source)
        original = source.read_bytes()

        def disk_full(src, dst):
            dst.write(src.read(12))
            raise OSError('simulated disk full')

        with patch('converter_unified.shutil.copyfileobj', side_effect=disk_full) as writer:
            self.assertEqual(compress_batch([source]), 1)
            writer.assert_called_once()
        self.assertEqual(list(self.root.iterdir()), [source])
        self.assertEqual(source.read_bytes(), original)
