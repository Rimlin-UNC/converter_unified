import tempfile
import unittest
from pathlib import Path

import pymupdf
from converter_unified import detect_pdf_type


class PdfDetectionTests(unittest.TestCase):
    def test_short_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Отчёт [1].pdf'
            for pages, chars, expected in [(1, 50, 'text'), (2, 50, 'text'),
                                            (1, 49, 'scanned'), (3, 0, 'scanned')]:
                with self.subTest(pages=pages, chars=chars):
                    with pymupdf.open() as doc:
                        for _ in range(pages):
                            doc.new_page().insert_text((40, 50), 'A' * chars)
                        doc.save(path)
                    self.assertEqual(detect_pdf_type(path), expected)
                    path.unlink()
