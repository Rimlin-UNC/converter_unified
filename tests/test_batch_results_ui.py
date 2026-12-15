"""Headless behavior checks, not a substitute for visual Tk testing."""
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import MagicMock, patch

import converter_gui as gui


class BatchResultsUiTests(unittest.TestCase):
    def test_duplicate_names_are_distinguished_by_full_path_and_report_exports_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            files = [root / folder / "same.txt" for folder in ("one", "two")]
            for source in files:
                source.parent.mkdir()
                source.write_text("test", encoding="utf-8")
            output = files[0].with_suffix(".md")
            output.write_text("converted", encoding="utf-8")
            records = [
                {"file": str(files[0]), "status": "Готово", "input_bytes": 4,
                 "output_bytes": 9, "output_path": str(output)},
                {"file": str(files[1]), "status": "Ошибка", "message": "failed"},
            ]
            app = object.__new__(gui.ConverterApp)
            window, table = MagicMock(), MagicMock()
            app.tk = types.SimpleNamespace(Toplevel=MagicMock(return_value=window))
            commands = {}
            def button(_parent, **kwargs):
                commands[kwargs["text"]] = kwargs["command"]
                return MagicMock()
            app.ttk = types.SimpleNamespace(Treeview=MagicMock(return_value=table),
                                            Scrollbar=MagicMock(), Frame=MagicMock(), Button=button)
            app.root = MagicMock()
            app._running = False
            app.model = gui.FileSelectionModel()
            app.model.ingest_paths([str(p) for p in files])
            app._refresh_tree = MagicMock()
            app.status_var = MagicMock()
            csv = root / "report.csv"
            fake_tk = types.SimpleNamespace(messagebox=MagicMock(),
                                            filedialog=types.SimpleNamespace(
                                                asksaveasfilename=lambda **kw: str(csv)))
            with patch.dict(sys.modules, {"tkinter": fake_tk}):
                app._show_batch_results(records)
                self.assertEqual(table.insert.call_count, 2)
                commands["Отметить ошибки в основном списке"]()
                self.assertEqual(app.model.get_runnable_files("md"), [files[1]])
                commands["Сохранить CSV"]()
                report = csv.read_text(encoding="utf-8-sig")
                self.assertIn("Путь результата", report)
                self.assertIn(str(output), report)
                table.selection.return_value = ["0"]
                with patch.object(gui, "_open_in_file_manager") as locate:
                    commands["Показать в папке"]()
                locate.assert_called_once_with(str(output))


if __name__ == "__main__":
    unittest.main()
