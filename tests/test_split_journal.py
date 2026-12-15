import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import pymupdf
import converter_unified as cu
from preflight import build_resume_preflight


class SplitJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'input.pdf'
        self.journal = self.root / 'job.cujob'
        self.destination = self.root / 'parts'
        with pymupdf.open() as doc:
            for i in range(5):
                doc.new_page().insert_text((30, 30), f'Page {i + 1} value 42.50')
            doc.save(self.source)
        self.original = self.source.read_bytes()

    def run_job(self, resume=False):
        return cu.run_batch_tasks([] if resume else [('pdf_split', {
            'output_dir': str(self.destination.resolve()), 'split_every': 2, 'page_range': '2-5'},
            self.source, 0., 0.)], journal_path=self.journal, resume=resume,
            use_cache=False, log_callback=lambda *_: None)

    def test_all_parts_validated_hashed_and_reused(self):
        stats = self.run_job()
        self.assertEqual(stats['success'], 1)
        record = stats['records'][0]
        parts = list(map(Path, record['output_paths']))
        self.assertEqual(len(parts), 2)
        self.assertEqual(record['output_bytes'], sum(p.stat().st_size for p in parts))
        with pymupdf.open(parts[0]) as doc:
            self.assertEqual(len(doc), 2)
            self.assertIn('Page 2', doc[0].get_text())
        with patch.object(cu, 'split_pdf_lossless', side_effect=AssertionError('should reuse')):
            self.assertEqual(self.run_job(True)['journal_reused'], 1)
        data = json.loads(self.journal.read_text(encoding='utf-8'))
        self.assertEqual(len(data['items'][0]['result']['output_hashes']), 2)
        self.assertFalse(build_resume_preflight(data)['errors'])
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_edit_nonfirst_part_same_size_preserves_all_old_outputs(self):
        result = self.run_job()
        parts = list(map(Path, result['records'][0]['output_paths']))
        edited = bytearray(parts[1].read_bytes())
        edited[-1] ^= 1
        parts[1].write_bytes(edited)
        before = {p: p.read_bytes() for p in parts}
        repeated = self.run_job(True)
        self.assertEqual(repeated['journal_reused'], 0)
        self.assertEqual(repeated['success'], 1)
        self.assertFalse(set(map(Path, repeated['records'][0]['output_paths'])) & set(parts))
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)

    def test_deleted_part_prevents_reuse(self):
        result = self.run_job()
        Path(result['records'][0]['output_paths'][-1]).unlink()
        self.assertEqual(self.run_job(True)['journal_reused'], 0)

    def test_plain_split_also_preserves_existing_user_files(self):
        self.destination.mkdir()
        old = self.destination / 'input_стр_01.pdf'
        old.write_bytes(b'user data')
        parts = cu.split_pdf_lossless(self.source, self.destination, log_callback=lambda *_: None)
        self.assertNotIn(old, parts)
        self.assertEqual(old.read_bytes(), b'user data')
        self.assertEqual(len(parts), 5)

    def test_failed_second_part_rolls_back_only_new_files(self):
        self.destination.mkdir()
        old = self.destination / 'input_стр_01.pdf'
        old.write_bytes(b'user data')
        real_validate = cu.validate_output
        count = 0
        def validate(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                raise ValueError('invalid part')
            return real_validate(*args, **kwargs)
        with patch.object(cu, 'validate_output', side_effect=validate):
            with self.assertRaisesRegex(ValueError, 'invalid part'):
                cu.split_pdf_lossless(self.source, self.destination, log_callback=lambda *_: None)
        self.assertEqual(list(self.destination.iterdir()), [old])
        self.assertEqual(old.read_bytes(), b'user data')
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_cancel_before_publish_leaves_no_parts(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(InterruptedError):
            cu.split_pdf_lossless(self.source, self.destination, cancel_event=event)
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_cli_journal_and_resume(self):
        command = [sys.executable, str(Path(cu.__file__).resolve())]
        for args in [['--auto', '--mode', 'split', '--split-every', '2', '--pages', '2-5',
                      '--journal', str(self.journal), '-o', str(self.destination), str(self.source)],
                     ['--resume-job', str(self.journal)]]:
            completed = subprocess.run(command + args, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(len(list(self.destination.rglob('*.pdf'))), 2)

    def test_report_cannot_replace_nonfirst_part(self):
        result = self.run_job()
        records = result['records']
        part = Path(records[0]['output_paths'][1])
        before = part.read_bytes()
        with self.assertRaises(ValueError):
            cu._validate_report_destination(part, [(None, None, self.source)], records)
        self.assertEqual(part.read_bytes(), before)
