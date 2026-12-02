"""Failure isolation, cache recovery and source integrity at the CLI boundary."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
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
