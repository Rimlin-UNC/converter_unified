import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
import converter_unified as cu
from batch_journal import BatchJournal


class CompressJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, self.journal = self.root / 'input.pdf', self.root / 'job.cujob'
        with pymupdf.open() as doc:
            page = doc.new_page()
            for i in range(60):
                page.insert_text((30, 20 + i * 10), 'Compression journal quality 123')
            doc.save(self.source)
        self.original = self.source.read_bytes()

    def run_job(self, resume=False, **kwargs):
        return cu.run_batch_tasks([] if resume else [('pdf_compress', None, self.source, 0., 0.)],
            journal_path=self.journal, resume=resume, use_cache=False, log_callback=lambda *_: None, **kwargs)

    def test_real_compression_reuse_and_modified_output_gets_unique_copy(self):
        stats = self.run_job()
        self.assertEqual(stats['success'], 1)
        output = Path(stats['records'][0]['output_path'])
        self.assertLess(output.stat().st_size, len(self.original))
        self.assertEqual(self.run_job(True)['journal_reused'], 1)
        edited = bytearray(output.read_bytes())
        edited[-1] ^= 1
        output.write_bytes(edited)
        repeated = self.run_job(True)
        self.assertEqual(repeated['success'], 1)
        self.assertEqual(repeated['journal_reused'], 0)
        self.assertNotEqual(repeated['records'][0]['output_path'], str(output.resolve()))
        self.assertEqual(output.read_bytes(), edited)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_existing_nonjournal_copy_is_not_reused_or_overwritten(self):
        old = self.source.with_stem('input_сжатый')
        old.write_bytes(b'user file')
        result = self.run_job()
        self.assertEqual(result['success'], 1)
        self.assertNotEqual(result['records'][0]['output_path'], str(old.resolve()))
        self.assertEqual(old.read_bytes(), b'user file')

    def test_no_savings_is_durable_without_inventing_output(self):
        # A deterministic already-optimized PDF exercises the real no-savings branch.
        with pymupdf.open() as doc:
            doc.new_page()
            doc.save(self.source, garbage=4, deflate=True, use_objstms=1)
        stats = self.run_job()
        self.assertEqual(stats['success'], 1)
        self.assertEqual(stats['records'][0]['status'], 'Пропущено')
        self.assertFalse(stats['records'][0]['output_path'])
        data = json.loads(self.journal.read_text(encoding='utf-8'))
        self.assertTrue(data['finished'])
        self.assertEqual(data['items'][0]['state'], 'no_output')
        with patch.object(cu, 'compress_batch', side_effect=AssertionError('should not recompress')):
            resumed = self.run_job(True)
        self.assertEqual(resumed['journal_reused'], 1)
        self.assertEqual(resumed['records'][0]['status'], 'Пропущено (из журнала)')
        self.assertEqual(list(self.root.glob('*сжатый*')), [])

    def test_cancel_before_start_is_pending_for_retry(self):
        event = threading.Event()
        event.set()
        cancelled = self.run_job(cancel_event=event)
        self.assertEqual(cancelled['success'], 0)
        resumed = self.run_job(True)
        self.assertEqual(resumed['success'], 1)
        self.assertEqual(resumed['journal_reused'], 0)

    def test_no_output_is_not_reusable_for_arbitrary_failed_task(self):
        self.run_job()
        with BatchJournal(self.journal) as journal:
            journal.load(cu.VERSION)
            item = journal.data['items'][0]
            item.update(state='no_output', result={'completion_reason': 'unknown', 'output_path': ''})
            self.assertFalse(journal.reusable(0))
            item['task'][0] = 'file_md'
            item['result']['completion_reason'] = 'no_savings'
            self.assertFalse(journal.reusable(0))

    def test_publish_failure_removes_only_owned_placeholder(self):
        old = self.source.with_stem('input_сжатый')
        old.write_bytes(b'user copy')
        with patch.object(cu.os, 'replace', side_effect=OSError('disk failure')):
            self.assertEqual(cu.compress_batch([self.source], unique_output=True, log_callback=lambda *_: None), 1)
        self.assertEqual(old.read_bytes(), b'user copy')
        self.assertEqual(list(self.root.glob('*сжатый*')), [old])
        self.assertEqual(self.source.read_bytes(), self.original)
