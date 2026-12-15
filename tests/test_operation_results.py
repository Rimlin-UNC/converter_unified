import queue
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
import converter_gui as gui
import converter_unified as cu
from operation_results import OperationResults


class OperationResultTests(unittest.TestCase):
    def app(self):
        app = object.__new__(gui.ConverterApp)
        app._ui_queue = queue.Queue()
        app._cancel_event = threading.Event()
        return app

    def records(self, app):
        messages = list(app._ui_queue.queue)
        return next(payload for kind, payload in messages if kind == 'batch_results')

    def test_order_duplicate_names_and_cancelled_tail(self):
        with tempfile.TemporaryDirectory() as root:
            files = [Path(root) / folder / 'same.pdf' for folder in ('a', 'b')]
            for path in files:
                path.parent.mkdir()
                path.write_bytes(b'input')
            results = OperationResults(files)
            results.update(0, status='Ошибка', message='broken', elapsed=0.1)
            records = results.finish(True)
            self.assertEqual([r['status'] for r in records], ['Ошибка', 'Отменено'])
            self.assertNotEqual(records[0]['file'], records[1]['file'])
            self.assertEqual(results.success, 0)

    def test_office_reports_review_error_and_real_output(self):
        with tempfile.TemporaryDirectory() as root:
            sources = [Path(root) / (name + '.pdf') for name in ('ok', 'bad')]
            for path in sources:
                path.write_bytes(b'input')
            output = sources[0].with_suffix('.docx')
            output.write_bytes(b'output')
            app = self.app()
            with patch.object(cu, 'pdf_to_office', side_effect=[output, ValueError('bad PDF')]):
                app._run_worker(sources, {'mode': 'pdfdocx', 'ocr_lang': 'eng'})
            records = self.records(app)
            self.assertEqual([r['status'] for r in records], ['Проверить', 'Ошибка'])
            self.assertEqual(records[0]['output_path'], str(output.resolve()))
            self.assertEqual(records[0]['output_bytes'], 6)
            self.assertIn('bad PDF', records[1]['message'])

    def test_image_cancel_does_not_claim_success_or_output(self):
        with tempfile.TemporaryDirectory() as root:
            files = [Path(root) / (name + '.png') for name in ('first', 'second')]
            for path in files:
                path.write_bytes(b'input')
            app = self.app()
            def cancel(*args, **kwargs):
                app._cancel_event.set()
                raise InterruptedError()
            params = {'mode': 'image-convert', 'image_format': 'jpeg', 'image_quality': 85}
            with patch.object(cu, 'process_image', side_effect=cancel):
                app._run_worker(files, params)
            self.assertEqual([r['status'] for r in self.records(app)], ['Отменено', 'Отменено'])
            self.assertTrue(all(not r['output_path'] for r in self.records(app)))

    def test_compression_callbacks_distinguish_success_skip_and_failure(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'input.pdf'
            with pymupdf.open() as doc:
                page = doc.new_page()
                for index in range(60):
                    page.insert_text((20, 20 + index * 10), 'Repeated compression test')
                doc.save(source)
            original = source.read_bytes()
            bad = Path(root) / 'bad.pdf'
            bad.write_bytes(b'not PDF')
            records = []
            callback = lambda index, record: records.append((index, record))
            self.assertEqual(cu.compress_batch([source, bad], log_callback=lambda *_: None,
                                               result_callback=callback), 1)
            self.assertEqual([r['status'] for _, r in records], ['Готово', 'Ошибка'])
            target = records[0][1]['output_path']
            snapshot = target.read_bytes()
            records.clear()
            self.assertEqual(cu.compress_batch([source], log_callback=lambda *_: None,
                                               result_callback=callback), 0)
            self.assertEqual(records[0][1]['status'], 'Пропущено')
            self.assertIsNone(records[0][1]['output_path'])  # Existing file is not this run's output.
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(target.read_bytes(), snapshot)

    def test_compression_gui_reports_partial_failure_not_negative_success(self):
        with tempfile.TemporaryDirectory() as root:
            files = [Path(root) / (name + '.pdf') for name in ('one', 'two')]
            for path in files:
                path.write_bytes(b'input')
            app = self.app()
            def compress(files, **kwargs):
                kwargs['result_callback'](0, {'status': 'Пропущено', 'message': 'без экономии'})
                kwargs['result_callback'](1, {'status': 'Ошибка', 'message': 'bad PDF'})
                return 1
            with patch.object(cu, 'compress_batch', side_effect=compress):
                app._run_worker(files, {'mode': 'compress'})
            done = next(payload for kind, payload in app._ui_queue.queue if kind == 'done')
            self.assertEqual(done[:2], (2, 1))
            self.assertEqual(len(self.records(app)), 2)

    def test_report_cannot_replace_source_or_output(self):
        with tempfile.TemporaryDirectory() as root:
            source, output = Path(root) / 'in.png', Path(root) / 'out.png'
            source.write_bytes(b'original')
            output.write_bytes(b'converted')
            results = OperationResults([source])
            results.update(0, status='Готово', message='ok', output_path=output)
            for path in (source, output):
                app = self.app()
                app._publish_operation_results(results, {'report_path': str(path)})
                self.assertEqual(len(self.records(app)), 1)
            self.assertEqual(source.read_bytes(), b'original')
            self.assertEqual(output.read_bytes(), b'converted')

    def test_missing_source_stays_in_gui_result_table(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'missing.pdf'
            # An old unrelated output must not turn a missing source into a skip/success.
            source.with_stem('missing_сжатый').write_bytes(b'old output')
            app = self.app()
            app._run_worker([source], {'mode': 'compress'})
            records = self.records(app)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]['status'], 'Ошибка')
            self.assertFalse(records[0]['output_path'])

    def test_invalid_compression_result_is_not_published(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / 'input.pdf'
            with pymupdf.open() as doc:
                doc.new_page().insert_text((20, 20), 'Original')
                doc.save(source)
            snapshot = source.read_bytes()
            records = []
            with patch('result_validation.validate_output', side_effect=ValueError('invalid result')):
                rc = cu.compress_batch([source], log_callback=lambda *_: None,
                    result_callback=lambda i, record: records.append(record))
            self.assertEqual(rc, 1)
            self.assertEqual(records[0]['status'], 'Ошибка')
            self.assertFalse(source.with_stem('input_сжатый').exists())
            self.assertEqual(source.read_bytes(), snapshot)
