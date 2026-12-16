import queue
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
import pymupdf
import converter_gui as gui


class GuiPdfStructureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sources = [self.root / f'{i}.pdf' for i in (1, 2)]
        for i, source in enumerate(self.sources, 1):
            with pymupdf.open() as doc:
                doc.new_page().insert_text((30, 30), f'Document {i}')
                doc.new_page().insert_text((30, 30), 'Second page')
                doc.save(source)
        self.journal = self.root / 'job.cujob'
        self.app = object.__new__(gui.ConverterApp)
        self.app.root = MagicMock()
        self.app._running = False
        self.app._active_scans = 0
        self.app._cancel_event = threading.Event()
        self.app._ui_queue = queue.Queue()
        self.app.model = gui.FileSelectionModel()
        self.app.model.ingest_paths(self.sources)
        self.app.status_var = MagicMock()
        self.app.progress_var = MagicMock()
        self.app._set_running = MagicMock(side_effect=lambda state: setattr(self.app, '_running', state))
        self.messages = MagicMock()
        self.messages.askyesno.return_value = True
        self.dialogs = types.SimpleNamespace(
            asksaveasfilename=MagicMock(side_effect=[str(self.root / 'joined.pdf'), str(self.journal)]),
            askdirectory=MagicMock(return_value=str(self.root / 'parts')))
        self.simple = types.SimpleNamespace(askstring=MagicMock(return_value='2,1'),
                                            askinteger=MagicMock(return_value=1))
        self.tk = types.SimpleNamespace(messagebox=self.messages, filedialog=self.dialogs, simpledialog=self.simple)

    def inspect(self, mode, thread):
        self.app._start_pdf_structure_job(mode)
        thread.call_args.kwargs['target']()
        kind, payload = self.app._ui_queue.get_nowait()
        self.assertEqual(kind, 'pdf_job_ready')
        thread.reset_mock()
        return payload

    def test_merge_runs_after_preflight_confirmation_in_selected_order(self):
        with patch.dict('sys.modules', {'tkinter': self.tk}), patch.object(gui.threading, 'Thread') as thread:
            payload = self.inspect('merge', thread)
            self.assertFalse(self.journal.exists())
            self.app._finish_pdf_structure_job(*payload)
            run_worker = thread.call_args.kwargs['target']
        run_worker()
        records = next(payload for kind, payload in self.app._ui_queue.queue if kind == 'batch_results')
        self.assertTrue(self.journal.exists())
        with pymupdf.open(records[0]['output_path']) as doc:
            self.assertEqual(len(doc), 4)
            self.assertIn('Document 2', doc[0].get_text())
        self.assertEqual(records[0]['input_paths'], [str(path.resolve()) for path in reversed(self.sources)])

    def test_split_tasks_use_saved_settings_and_actual_outputs(self):
        self.simple.askstring.return_value = '1'
        self.dialogs.asksaveasfilename.side_effect = [str(self.journal)]
        with patch.dict('sys.modules', {'tkinter': self.tk}), patch.object(gui.threading, 'Thread') as thread:
            payload = self.inspect('split', thread)
            self.app._finish_pdf_structure_job(*payload)
            run_worker = thread.call_args.kwargs['target']
        run_worker()
        records = next(payload for kind, payload in self.app._ui_queue.queue if kind == 'batch_results')
        self.assertEqual(len(records), 2)
        self.assertTrue(all(len(record['output_paths']) == 1 for record in records))
        self.assertTrue(all(Path(record['output_path']).is_file() for record in records))

    def test_cancel_confirmation_does_not_create_journal_or_output(self):
        self.messages.askyesno.return_value = False
        with patch.dict('sys.modules', {'tkinter': self.tk}), patch.object(gui.threading, 'Thread') as thread:
            payload = self.inspect('merge', thread)
            self.app._finish_pdf_structure_job(*payload)
            thread.assert_not_called()
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.root / 'joined.pdf').exists())

    def test_invalid_order_rejected_before_preflight(self):
        self.simple.askstring.return_value = '1,1'
        with patch.dict('sys.modules', {'tkinter': self.tk}), patch.object(gui.threading, 'Thread') as thread:
            self.app._start_pdf_structure_job('merge')
            thread.assert_not_called()
        self.messages.showerror.assert_called_once()
        self.assertFalse(self.journal.exists())

    def test_corrupt_pdf_blocks_start(self):
        self.sources[1].write_bytes(b'bad PDF')
        with patch.dict('sys.modules', {'tkinter': self.tk}), patch.object(gui.threading, 'Thread') as thread:
            payload = self.inspect('merge', thread)
            self.app._finish_pdf_structure_job(*payload)
            thread.assert_not_called()
        self.messages.showerror.assert_called_once()
        self.assertFalse(self.journal.exists())
