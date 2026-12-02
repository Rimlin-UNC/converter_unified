import tempfile
import unittest
from pathlib import Path
import pymupdf
from converter_unified import compress_batch


class CompressionTest(unittest.TestCase):
    def test_preserves_page_and_skips_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'Договор.pdf'
            with pymupdf.open() as doc:
                page = doc.new_page()
                for i in range(60):
                    page.insert_text((30, 20 + 12*i), 'Quality test 123')
                doc.set_toc([[1, 'Bookmark', 1]])
                doc.save(src)
            original = src.read_bytes()
            self.assertEqual(compress_batch([src]), 0)
            out = src.with_stem('Договор_сжатый')
            snapshot = out.read_bytes()
            self.assertLess(len(snapshot), len(original))
            with pymupdf.open(src) as a, pymupdf.open(out) as b:
                self.assertEqual(a[0].get_text(), b[0].get_text())
                self.assertEqual(a[0].get_pixmap().samples, b[0].get_pixmap().samples)
                self.assertEqual(a.get_toc(), b.get_toc())
            self.assertEqual(compress_batch([src]), 0)
            self.assertEqual(out.read_bytes(), snapshot)
            self.assertEqual(src.read_bytes(), original)
