import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageFont
import pymupdf


@unittest.skipUnless(os.environ.get('CONVERTER_TEST_OCR') == '1', 'requires external Tesseract and rus+eng')
class OcrTest(unittest.TestCase):
    def test_image_only_pdf(self):
        script = Path(__file__).resolve().parents[1] / 'converter_unified.py'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'Скан.pdf'
            image = Image.new('RGB', (1400, 300), 'white')
            font = ImageFont.truetype('arial.ttf' if os.name == 'nt' else 'DejaVuSans.ttf', 65)
            ImageDraw.Draw(image).text((60, 80), 'Проверка документа Invoice', font=font, fill='black')
            png = io.BytesIO()
            image.save(png, 'PNG')
            with pymupdf.open() as doc:
                page = doc.new_page(width=560, height=120)
                page.insert_image(page.rect, stream=png.getvalue())
                doc.save(path)
            cmd = [sys.executable, str(script), '--auto', '--no-cache', '--mode', 'md', str(path)]
            ok = subprocess.run(cmd, cwd=tmp, capture_output=True, encoding='utf-8', timeout=90)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            text = path.with_suffix('.md').read_text(encoding='utf-8').lower()
            for word in ('проверка', 'документа', 'invoice'):
                self.assertIn(word, text)
            bad = subprocess.run(cmd + ['--ocr-lang', 'missing_model'], cwd=tmp, capture_output=True, timeout=90)
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(len(list(Path(tmp).glob('*.md'))), 1)
