import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

import converter_unified as cu
from image_job import make_spec, validate_spec
from preflight import build_resume_preflight


class ImageJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'input.png'
        Image.new('RGB', (120, 100), 'blue').save(self.source)
        self.original = self.source.read_bytes()
        self.journal = self.root / 'batch.cujob'

    def spec(self, **changes):
        settings = dict(mode='convert', output_format='jpeg', quality=85, output_dir=self.root / 'outputs',
            resize={'max_side': 60, 'no_upscale': True}, watermark=None,
            name_template='image_###', start_number=10, sequence_index=3, dpi=None)
        settings.update(changes)
        return make_spec(**settings)

    def run_job(self, resume=False, spec=None):
        tasks = [] if resume else [('image', spec or self.spec(), self.source, 0., 0.)]
        return cu.run_batch_tasks(tasks, journal_path=self.journal, resume=resume,
            use_cache=False, log_callback=lambda *_: None)

    def test_conversion_saved_settings_and_same_size_mutation(self):
        result = self.run_job()
        self.assertEqual(result['success'], 1)
        output = Path(result['records'][0]['output_path'])
        self.assertEqual(output.name, 'image_013.jpg')
        with Image.open(output) as image:
            self.assertEqual(image.size, (60, 50))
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

    def test_no_savings_reuses_no_output_without_reprocessing(self):
        Image.new('RGB', (120, 100), 'blue').save(self.source, optimize=True)
        result = self.run_job(spec=self.spec(mode='compress', output_format='png', resize=None,
                                            name_template=None))
        self.assertEqual(result['records'][0]['status'], 'Пропущено')
        with patch.object(cu, 'process_image', side_effect=AssertionError('unexpected work')):
            self.assertEqual(self.run_job(True)['journal_reused'], 1)

    def test_unknown_fields_relative_destination_and_logo_rejected(self):
        for changes in ({'execute': 'anything'}, {'output_dir': 'relative'},
                        {'quality': True}, {'watermark': {'text': 'x', 'image': 'logo.png'}}):
            spec = self.spec()
            spec.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_spec(spec)

    def test_invalid_spec_fails_before_first_checkpoint(self):
        spec = self.spec()
        spec['quality'] = 900
        with self.assertRaises(ValueError):
            self.run_job(spec=spec)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.root / 'outputs').exists())

    def test_resume_uses_recorded_destination_not_source_parent(self):
        self.run_job()
        data = json.loads(self.journal.read_text(encoding='utf-8'))
        plan = build_resume_preflight(data)
        self.assertFalse(plan['errors'])
        self.assertEqual({path for path, _ in plan['destinations']}, {str((self.root / 'outputs').resolve())})
        self.assertIn('номера последовательности', ' '.join(plan['warnings']))

    def test_changed_source_blocks_resume(self):
        self.run_job()
        self.source.write_bytes(b'changed source')
        with self.assertRaisesRegex(ValueError, 'Исходник изменён'):
            self.run_job(True)

    def test_gui_image_job_uses_recorded_specs(self):
        import queue
        import threading
        import converter_gui as gui
        app = object.__new__(gui.ConverterApp)
        app._ui_queue = queue.Queue()
        app._cancel_event = threading.Event()
        params = dict(mode='image-convert', journal_path=self.journal, output_dir=self.root / 'gui_outputs',
            image_format='jpeg', image_quality=80, image_start_number=7, image_name_template='###',
            image_resize={'max_side': 60}, image_watermark={'text': 'COPY', 'opacity': 50})
        app._run_worker([self.source], params)
        events = list(app._ui_queue.queue)
        records = next(payload for kind, payload in events if kind == 'batch_results')
        self.assertEqual(len(records), 1)
        self.assertEqual(Path(records[0]['output_path']).name, '007.jpg')
        self.assertTrue(self.journal.exists())
        with patch.object(cu, 'process_image', side_effect=AssertionError('unexpected reprocessing')):
            self.assertEqual(self.run_job(True)['journal_reused'], 1)

    def test_cli_image_journal_and_resume(self):
        import subprocess
        import sys
        command = [sys.executable, str(Path(cu.__file__).resolve())]
        for arguments in [
                ['--auto', '--mode', 'image-convert', '--journal', str(self.journal),
                 '--image-format', 'jpeg', '--image-name-template', 'cli_###', str(self.source)],
                ['--resume-job', str(self.journal)]]:
            result = subprocess.run(command + arguments, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(list(self.root.glob('cli_*.jpg'))), 1)
        self.assertEqual(self.source.read_bytes(), self.original)
