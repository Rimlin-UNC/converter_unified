"""Excel COM contract fakes; real installed-Excel acceptance is separate."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock

import converter_gui as gui
import converter_unified as cu
from excel_export import export_excel_pdf, EXCEL_EXTENSIONS


class ExcelExportTests(unittest.TestCase):
    def fixture(self, output):
        book = Mock()
        scratch = Mock()
        book.ExportAsFixedFormat.side_effect = lambda **kw: output.write_bytes(b'%PDF-fake')
        app = Mock()
        app.Workbooks.Open.return_value = book
        app.Workbooks.Add.return_value = scratch
        client = Mock()
        client.DispatchEx.return_value = app
        return client, app, book, scratch

    def test_safe_open_export_and_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            source, output = Path(d)/'данные [1].xlsx', Path(d)/'out.pdf'
            source.write_bytes(b'original')
            client, app, book, scratch = self.fixture(output)
            def claim(owned):
                self.assertIs(owned, app)
                app.Workbooks.Open.assert_not_called()
            self.assertTrue(export_excel_pdf(client, source, output, claim))
            client.DispatchEx.assert_called_once_with('Excel.Application')
            self.assertEqual(app.AutomationSecurity, 3)
            self.assertFalse(app.EnableEvents)
            self.assertEqual(app.Calculation, -4135)
            opened = app.Workbooks.Open.call_args.kwargs
            self.assertTrue(opened['ReadOnly'])
            self.assertEqual(opened['UpdateLinks'], 0)
            self.assertEqual(opened['Password'], '')
            self.assertFalse(opened['AddToMru'])
            self.assertFalse(book.ExportAsFixedFormat.call_args.kwargs['IgnorePrintAreas'])
            self.assertFalse(book.ExportAsFixedFormat.call_args.kwargs['IncludeDocProperties'])
            book.Close.assert_called_once_with(SaveChanges=False)
            scratch.Close.assert_called_once_with(SaveChanges=False)
            app.Quit.assert_called_once()
            self.assertEqual(source.read_bytes(), b'original')

    def test_unowned_instance_is_never_closed_or_used(self):
        with tempfile.TemporaryDirectory() as d:
            client, app, book, scratch = self.fixture(Path(d)/'out.pdf')
            with self.assertRaisesRegex(RuntimeError, 'unowned'):
                export_excel_pdf(client, 'a.xlsx', 'out.pdf', Mock(side_effect=RuntimeError('unowned')))
            app.Quit.assert_not_called()
            app.Workbooks.Open.assert_not_called()
            app.Workbooks.Add.assert_not_called()

    def test_no_unsupervised_export(self):
        client = Mock()
        with self.assertRaises(RuntimeError):
            export_excel_pdf(client, 'a.xlsx', 'b.pdf', None)
        client.DispatchEx.assert_not_called()

    def test_export_failure_still_closes_without_saving(self):
        with tempfile.TemporaryDirectory() as d:
            client, app, book, scratch = self.fixture(Path(d)/'out.pdf')
            book.ExportAsFixedFormat.side_effect = RuntimeError('export failed')
            with self.assertRaisesRegex(RuntimeError, 'export failed'):
                export_excel_pdf(client, 'a.xlsx', 'b.pdf', lambda app: None)
            book.Close.assert_called_once_with(SaveChanges=False)
            scratch.Close.assert_called_once_with(SaveChanges=False)
            app.Quit.assert_called_once()

    def test_missing_pdf_is_failure(self):
        with tempfile.TemporaryDirectory() as d:
            client, app, book, scratch = self.fixture(Path(d)/'out.pdf')
            book.ExportAsFixedFormat.side_effect = None
            with self.assertRaisesRegex(RuntimeError, 'не создал'):
                export_excel_pdf(client, 'a.xlsx', Path(d)/'out.pdf', lambda app: None)
            app.Quit.assert_called_once()

    def test_classification_filtering_and_no_markdown_regression(self):
        with tempfile.TemporaryDirectory() as d:
            for ext in EXCEL_EXTENSIONS:
                source = Path(d)/('table' + ext)
                source.touch()
                self.assertTrue(cu.is_valid_word_file(source))
                self.assertEqual(cu.classify_file_category(source), 'excel')
                self.assertNotIn(ext, cu.MD_CONVERTIBLE_EXTS)
                entry = SimpleNamespace(category='excel', path=source)
                self.assertTrue(gui.is_entry_compatible(entry, 'word'))
                self.assertFalse(gui.is_entry_compatible(entry, 'md'))
            self.assertEqual(len(cu.scan_paths([d])['excel']), 4)
            self.assertIsNone(cu.classify_file_category(Path(d)/'~$table.xlsx'))

    def test_image_ui_has_one_mode_and_legacy_backend_remains(self):
        self.assertNotIn('image-compress', [item[0] for item in gui.MODE_ITEMS])
        self.assertIn('image-convert', [item[0] for item in gui.MODE_ITEMS])
        native = Path('native/MainForm.cs').read_text(encoding='utf-8')
        self.assertNotIn('AddModeButton(modeFlow, "image-compress"', native)
        self.assertIn('mode == "image-compress"', Path('native/Models.cs').read_text(encoding='utf-8'))

    def test_native_excel_stays_in_supervised_worker(self):
        source = Path('native/ExcelInterop.cs').read_text(encoding='utf-8')
        self.assertIn('claim(app)', source)
        self.assertLess(source.index('claim(app)'), source.index('"Open", Path.GetFullPath(source)'))
        self.assertIn('"AutomationSecurity", 3', source)
        self.assertIn('"Close", false', source)
        supervisor = Path('native/WordProcessSupervisor.cs').read_text(encoding='utf-8')
        self.assertIn('AppConstants.IsExcel(source)) ExcelInterop.Export', supervisor)
        for path in ('native/ConverterUnified.csproj', 'native/build-native.ps1'):
            self.assertIn('ExcelInterop.cs', Path(path).read_text(encoding='utf-8'))
