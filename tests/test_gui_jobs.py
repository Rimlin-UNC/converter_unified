import queue
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import MagicMock, patch

import converter_gui as gui
import converter_unified as cu


class GuiJobTests(unittest.TestCase):
    def test_resume_inspection_confirmation_and_actual_job_use_saved_parameters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.txt"
            source.write_text("original", encoding="utf-8")
            journal = root / "job.cujob"
            cu.run_batch_tasks([("file_md", False, source, 0., 0.)], journal_path=journal,
                               use_cache=False, log_callback=lambda *_: None)
            before = list(root.glob("*.md"))
            app = object.__new__(gui.ConverterApp)
            app.root = MagicMock()
            app._running = False
            app._active_scans = 0
            app._cancel_event = threading.Event()
            app._ui_queue = queue.Queue()
            app.status_var = MagicMock()
            app.progress_var = MagicMock()
            app.add_paths = MagicMock()
            app._set_running = MagicMock(side_effect=lambda active: setattr(app, "_running", active))
            messages = MagicMock()
            messages.askyesno.return_value = True
            fake_tk = types.SimpleNamespace(messagebox=messages,
                filedialog=types.SimpleNamespace(askopenfilename=lambda **kwargs: str(journal)))
            with patch.dict(sys.modules, {"tkinter": fake_tk}), patch.object(gui.threading, "Thread") as thread:
                app._resume_job()
                self.assertTrue(app._running)
                thread.call_args.kwargs["target"]()  # Inspect in place of background thread.
                kind, payload = app._ui_queue.get_nowait()
                self.assertEqual(kind, "resume_ready")
                thread.reset_mock()
                app._finish_resume_preflight(*payload)
                self.assertIn("сохранённые параметры", messages.askyesno.call_args.args[1])
                app.add_paths.assert_called_once_with([str(source.resolve())], sync=True)
                thread.call_args.kwargs["target"]()
            events = []
            while not app._ui_queue.empty():
                events.append(app._ui_queue.get_nowait())
            results = [payload for kind, payload in events if kind == "batch_results"]
            self.assertEqual(results[0][0]["status"], "Из журнала")
            self.assertEqual(list(root.glob("*.md")), before)

    def test_cancelled_inspection_does_not_start_resume(self):
        app = object.__new__(gui.ConverterApp)
        app._cancel_event = threading.Event()
        app._cancel_event.set()
        app._set_running = MagicMock()
        app.status_var = MagicMock()
        fake_tk = types.SimpleNamespace(messagebox=MagicMock())
        with patch.dict(sys.modules, {"tkinter": fake_tk}), patch.object(gui.threading, "Thread") as thread:
            app._finish_resume_preflight("job.cujob", None, {"errors": []})
        thread.assert_not_called()


if __name__ == "__main__":
    unittest.main()
