import tempfile
import threading
import unittest
from pathlib import Path

from preflight import build_resume_preflight, format_preflight


class ResumePreflightTests(unittest.TestCase):
    def plan(self, root, tasks):
        source = Path(root) / 'input.txt'
        source.write_text('original', encoding='utf-8')
        return {'items': [{'task': [kind, submode, str(source), 0, 0]}
                          for kind, submode in tasks],
                'params': {'dpi': 321, 'quality': 76, 'ocr_engine': 'rapidocr', 'ocr_lang': 'eng'}}

    def test_word_scan_is_not_lost_in_mixed_resume(self):
        with tempfile.TemporaryDirectory() as root:
            data = self.plan(root, [('word_pdf', 'scan'), ('file_md', False)])
            plan = build_resume_preflight(data)
            text = format_preflight(plan)
            self.assertFalse(plan['errors'])
            self.assertIn('растеризуются', text)
            self.assertIn('321', text)
            self.assertIn('rapidocr (eng)', text)
            self.assertIn('базы исправлений', text)
            self.assertEqual(plan['count'], 2)
            self.assertEqual(list(Path(root).iterdir()), [Path(root) / 'input.txt'])

    def test_normal_word_does_not_warn_about_scan(self):
        with tempfile.TemporaryDirectory() as root:
            plan = build_resume_preflight(self.plan(root, [('word_pdf', 'normal')]))
            self.assertNotIn('растеризуются', format_preflight(plan))

    def test_cancelled_or_missing_source_blocks_resume(self):
        with tempfile.TemporaryDirectory() as root:
            data = self.plan(root, [('pdf_scan', None)])
            event = threading.Event()
            event.set()
            self.assertTrue(build_resume_preflight(data, event)['errors'])
            (Path(root) / 'input.txt').unlink()
            self.assertTrue(build_resume_preflight(data)['errors'])
