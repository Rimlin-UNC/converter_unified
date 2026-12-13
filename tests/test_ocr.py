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
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if os.environ.get('CONVERTER_TEST_OCR') == '1':
            from converter_unified import detect_tesseract_info

            executable, languages, tessdata = detect_tesseract_info()
            missing = sorted({'rus', 'eng'} - set(languages))
            if not executable or missing:
                raise RuntimeError(
                    'CONVERTER_TEST_OCR=1 requires Tesseract and rus+eng; '
                    f'executable={executable!r}, missing={missing}, tessdata={tessdata!r}'
                )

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

    def test_mixed_pdf_timing_and_content(self):
        from converter_unified import process_pdf_to_md
        from time import perf_counter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'mixed.pdf'
            exact = 'Ref: 0O1Il-2026 / 000173'
            with pymupdf.open() as doc:
                for _ in range(5):
                    doc.new_page().insert_text((40, 60), exact, fontsize=14)
                image = Image.new('RGB', (800, 140), 'white')
                font = ImageFont.truetype('arial.ttf' if os.name == 'nt' else 'DejaVuSans.ttf', 50)
                ImageDraw.Draw(image).text((20, 20), 'Проверка Invoice', font=font, fill='black')
                buf = io.BytesIO()
                image.save(buf, 'PNG')
                page = doc.new_page(width=400, height=70)
                page.insert_image(page.rect, stream=buf.getvalue())
                doc.save(source)
            for force in (True, False):
                out = root / f'{force}.md'
                start = perf_counter()
                self.assertTrue(process_pdf_to_md(source, out, force_ocr=force))
                print(f'mixed benchmark force_ocr={force}: {perf_counter()-start:.3f}s')
                if not force:
                    text = out.read_text(encoding='utf8')
                    self.assertEqual(text.count(exact), 5)
                    self.assertIn('Проверка Invoice', text.split('## Страница 6')[1])
