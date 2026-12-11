import tempfile
import subprocess
import sys
import threading
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import converter_unified as cu

try:
    import pymupdf
except ImportError:
    pymupdf = None


@unittest.skipUnless(pymupdf, 'PyMuPDF is required')
class PdfOfficeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / 'Example [1].pdf'
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((40, 50), 'Name')
            page.insert_text((200, 50), 'Value')
            page.insert_text((40, 80), 'Alpha')
            page.insert_text((200, 80), '42')
            doc.new_page().insert_text((40, 50), 'Second page')
            doc.save(self.source)
        self.original = self.source.read_bytes()

    def tearDown(self):
        self.tmp.cleanup()

    def test_both_formats_valid_xml_and_unique_outputs(self):
        for excel, ext, name in ((False, '.docx', 'word/document.xml'),
                                 (True, '.xlsx', 'xl/worksheets/sheet1.xml')):
            result = cu.pdf_to_office(self.source, excel=excel)
            self.assertEqual(result.suffix, ext)
            with zipfile.ZipFile(result) as z:
                for part in z.namelist():
                    if part.endswith(('.xml', '.rels')):
                        ET.fromstring(z.read(part))
                text = z.read(name).decode()
                self.assertIn('Alpha', text)
                self.assertIn('42', text)
                if excel:
                    self.assertIn('r="B1"', text)
                    self.assertIn('t="inlineStr"', text)
                    self.assertIn('xl/worksheets/sheet2.xml', z.namelist())
                else:
                    self.assertIn('w:type="page"', text)
            self.assertEqual(cu.pdf_to_office(self.source, excel=excel).name, 'Example [1]_1' + ext)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_missing_text_and_cancel_leave_no_output(self):
        with pymupdf.open() as doc:
            doc.new_page()
            blank = self.root / 'blank.pdf'
            doc.save(blank)
        with self.assertRaisesRegex(ValueError, 'текстового слоя'):
            cu.pdf_to_office(blank)
        event = threading.Event()
        event.set()
        with self.assertRaises(InterruptedError):
            cu.pdf_to_office(self.source, cancel_event=event)
        self.assertFalse(list(self.root.glob('*.docx')))
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_xml_escaping_and_formula_injection(self):
        output = self.root / 'test.xlsx'
        with zipfile.ZipFile(output, 'w') as z:
            cu._write_office_zip(z, [[[(10, '=1+1 & <x>')]]], True, lambda: False)
        with zipfile.ZipFile(output) as z:
            sheet = z.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('=1+1 &amp; &lt;x&gt;', sheet)
            self.assertIn('t="inlineStr"', sheet)
            self.assertNotIn('<f>', sheet)

    def test_cli_modes_and_output_directory(self):
        script = Path(cu.__file__).resolve()
        output_dir = self.root / 'Результат'
        for mode, ext in (('pdfdocx', '.docx'), ('pdfxlsx', '.xlsx')):
            result = subprocess.run([sys.executable, str(script), '--auto', '--mode', mode,
                                     '--output', str(output_dir), str(self.source)],
                                    capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(zipfile.is_zipfile(output_dir / (self.source.stem + ext)))

    def test_rejects_encrypted_pdf(self):
        encrypted = self.root / 'encrypted.pdf'
        with pymupdf.open(self.source) as doc:
            doc.save(encrypted, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='')
        with self.assertRaisesRegex(ValueError, 'Зашифрованный'):
            cu.pdf_to_office(encrypted)
        self.assertFalse(encrypted.with_suffix('.docx').exists())
