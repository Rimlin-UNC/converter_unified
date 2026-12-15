import tempfile
import unittest
from pathlib import Path
import pymupdf
from preflight import build_preflight
from ocr_quality import text_warnings, markdown_page_warnings
from result_validation import validate_output


class QualityPreflightTests(unittest.TestCase):
    def test_text_heuristics_do_not_claim_confidence(self):
        self.assertFalse(text_warnings('Сумма 1200,50 EUR. Дата 15.12.2026'))
        self.assertTrue(text_warnings(''))
        self.assertTrue(text_warnings('bad\ufffdtext'))
        self.assertTrue(text_warnings('!@#$%^&*()' * 4))
        self.assertFalse(text_warnings('...'))  # Short punctuation is not enough evidence.

    def test_page_warnings_reach_structural_validation(self):
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / 'out.md'
            output.write_text('## Страница 1\n\n\n## Страница 2\n\nGood text\n', encoding='utf-8')
            warnings = validate_output(output)
            self.assertEqual(len(warnings), 1)
            self.assertIn('Страница 1', warnings[0])
            self.assertTrue(markdown_page_warnings('## Страница 1\n\n', limit=1))

    def test_encrypted_and_malformed_inputs_block_preflight(self):
        with tempfile.TemporaryDirectory() as root:
            encrypted = Path(root) / 'locked.pdf'
            with pymupdf.open() as doc:
                doc.new_page()
                doc.save(encrypted, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                         owner_pw='owner', user_pw='secret')
            self.assertTrue(build_preflight([encrypted], 'pdf')['errors'])
            broken = Path(root) / 'broken.pdf'
            broken.write_bytes(b'%PDF-1.4')
            self.assertTrue(build_preflight([broken], 'md')['errors'])

    def test_budget_and_collision_warning_leave_files_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'input.pdf'
            with pymupdf.open() as doc:
                doc.new_page()
                doc.save(source)
            existing = source.with_stem('input_сжатый')
            existing.write_bytes(b'old')
            snapshot = source.read_bytes()
            plan = build_preflight([source], 'compress')
            self.assertFalse(plan['errors'])
            self.assertIn('уже существует', ' '.join(plan['warnings']))
            self.assertIn('временная папка', ' '.join(plan['warnings']))
            limited = build_preflight([source], 'pdf', metadata_bytes=1)
            self.assertFalse(limited['errors'])
            self.assertIn('не проверены', ' '.join(limited['warnings']))
            self.assertEqual(source.read_bytes(), snapshot)
            self.assertEqual(existing.read_bytes(), b'old')

    def test_real_ocr_page_loop_reports_blank_page_and_keeps_useful_text(self):
        from unittest.mock import patch
        import converter_unified as cu
        with tempfile.TemporaryDirectory() as root:
            source, output = Path(root) / 'input.pdf', Path(root) / 'output.md'
            with pymupdf.open() as doc:
                doc.new_page(width=72, height=72)
                doc.new_page(width=72, height=72)
                doc.save(source)
            logs = []
            with patch.object(cu, '_engine_installed', return_value=True), \
                 patch.object(cu, 'perform_ocr', side_effect=['Useful recognized text', '']):
                self.assertTrue(cu.pdf_to_markdown_ocr(source, output, dpi=72,
                    preprocess=False, log_callback=logs.append))
            self.assertTrue(any('Страница 2' in log and 'пуст' in log for log in logs))
            self.assertTrue(any('Страница 2' in warning for warning in validate_output(output)))
            self.assertIn('Useful recognized text', output.read_text(encoding='utf-8'))

    def test_empty_preprocessed_ocr_retries_original_without_relaxing_failure(self):
        from unittest.mock import patch
        import converter_unified as cu
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'input.pdf'
            with pymupdf.open() as doc:
                doc.new_page(width=72, height=72)
                doc.save(source)
            for recognized, expected in [('Recovered text', True), ('', False)]:
                output = Path(root) / ('good.md' if expected else 'bad.md')
                with patch.object(cu, '_engine_installed', return_value=True), \
                     patch.object(cu, 'analyze_scan_quality', return_value={}), \
                     patch.object(cu, 'smart_preprocess', side_effect=lambda image, *a, **kw: image), \
                     patch.object(cu, 'perform_ocr', side_effect=['', recognized]) as ocr:
                    self.assertEqual(cu.pdf_to_markdown_ocr(source, output, dpi=72,
                        preprocess=True, preprocess_tesseract=True, log_callback=lambda *_: None), expected)
                    self.assertEqual(ocr.call_count, 2)
                self.assertEqual(output.exists(), expected)
