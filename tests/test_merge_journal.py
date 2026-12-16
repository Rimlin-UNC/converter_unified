import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import pymupdf
import converter_unified as cu


class MergeJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = [self.root / f'{i}.pdf' for i in (1, 2)]
        for i, source in enumerate(self.inputs, 1):
            with pymupdf.open() as doc:
                doc.new_page().insert_text((30, 30), f'Input {i}')
                doc.save(source)
        self.journal = self.root / 'job.cujob'
        self.output = self.root / 'merged.pdf'

    def run_job(self, resume=False, **kwargs):
        tasks = [] if resume else [('pdf_merge', {'inputs': [str(p.resolve()) for p in reversed(self.inputs)],
                                  'output_path': str(self.output.resolve())}, self.inputs[-1], 0., 0.)]
        return cu.run_batch_tasks(tasks, journal_path=self.journal, resume=resume,
                                 use_cache=False, log_callback=lambda *_: None, **kwargs)

    def test_order_and_reuse(self):
        result = self.run_job()
        self.assertEqual(result['success'], 1)
        record = result['records'][0]
        self.assertEqual(record['input_bytes'], sum(p.stat().st_size for p in self.inputs))
        with pymupdf.open(record['output_path']) as doc:
            self.assertEqual(len(doc), 2)
            self.assertIn('Input 2', doc[0].get_text())
            self.assertIn('Input 1', doc[1].get_text())
        with patch.object(cu, 'merge_pdfs_lossless', side_effect=AssertionError('unexpected repeat')):
            self.assertEqual(self.run_job(True)['journal_reused'], 1)

    def test_second_input_change_blocks_resume(self):
        self.run_job()
        self.inputs[0].write_bytes(b'changed nonprimary input')
        with self.assertRaisesRegex(ValueError, 'Исходник изменён'):
            self.run_job(True)

    def test_modified_output_is_preserved_and_recomputed(self):
        result = self.run_job()
        output = Path(result['records'][0]['output_path'])
        output.write_bytes(b'user output')
        repeated = self.run_job(True)
        self.assertEqual(repeated['success'], 1)
        self.assertEqual(repeated['journal_reused'], 0)
        self.assertNotEqual(repeated['records'][0]['output_path'], str(output.resolve()))
        self.assertEqual(output.read_bytes(), b'user output')

    def test_report_cannot_replace_nonprimary_input(self):
        before = self.inputs[0].read_bytes()
        with self.assertRaises(ValueError):
            self.run_job(report_path=self.inputs[0])
        self.assertEqual(self.inputs[0].read_bytes(), before)
        self.assertFalse(self.output.exists())

    def test_invalid_merged_pdf_not_published(self):
        with patch.object(cu, 'validate_output', side_effect=ValueError('invalid merged PDF')):
            with self.assertRaises(ValueError):
                cu.merge_pdfs_lossless(self.inputs, self.output, log_callback=lambda *_: None)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob('.*tmp*')))

    def test_cli_merge_journal_and_resume(self):
        import subprocess
        import sys
        command = [sys.executable, str(Path(cu.__file__).resolve())]
        for args in [['--auto', '--mode', 'merge', '--journal', str(self.journal),
                      '--merge-name', 'joined', '-o', str(self.root / 'result'),
                      *map(str, self.inputs)], ['--resume-job', str(self.journal)]]:
            completed = subprocess.run(command + args, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        outputs = list((self.root / 'result').glob('*.pdf'))
        self.assertEqual(len(outputs), 1)
        with pymupdf.open(outputs[0]) as document:
            self.assertEqual(len(document), 2)

    def test_gui_report_protects_all_recorded_merge_inputs(self):
        result = self.run_job()
        records = result['records']
        with self.assertRaises(ValueError):
            cu._validate_report_destination(self.inputs[0], [(None, None, records[0]['file'])], records)
