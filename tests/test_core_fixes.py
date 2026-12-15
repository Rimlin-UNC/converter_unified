"""Unit tests for v3.5.0 core fixes, security invariants and launcher routing."""
import sqlite3
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import converter_unified as cu
import run as launcher

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'converter_unified.py'


class CoreFixesTests(unittest.TestCase):
    def test_optional_ocr_engines_reuse_models_per_language(self):
        class FakeNumpy:
            @staticmethod
            def array(image):
                return image

        class FakeEasyOCR:
            calls = []

            @classmethod
            def Reader(cls, languages, **_kwargs):
                cls.calls.append(tuple(languages))
                selected = "+".join(languages)
                return types.SimpleNamespace(
                    readtext=lambda _image, detail=0: [selected]
                )

        FakeEasyOCR.calls = []
        with patch.object(cu, "_ensure_easyocr", return_value=FakeEasyOCR), \
             patch.object(cu, "_ensure_numpy", return_value=FakeNumpy), \
             patch.object(cu, "np", FakeNumpy), \
             patch.object(cu, "_EASYOCR_MODEL_POOL", type(cu._EASYOCR_MODEL_POOL)()):
            self.assertEqual(cu.ocr_with_easyocr("img", "rus"), "ru")
            self.assertEqual(cu.ocr_with_easyocr("img", "eng"), "en")
            self.assertEqual(cu.ocr_with_easyocr("img", "rus"), "ru")
        self.assertEqual(FakeEasyOCR.calls, [("ru",), ("en",)])

        rapid_calls = []

        def build_rapid(language, _log):
            rapid_calls.append(language)
            return lambda _image: types.SimpleNamespace(txts=[language])

        with patch.object(cu, "_ensure_rapidocr", return_value=object()), \
             patch.object(cu, "_ensure_numpy", return_value=FakeNumpy), \
             patch.object(cu, "np", FakeNumpy), \
             patch.object(cu, "_init_rapidocr", side_effect=build_rapid), \
             patch.object(cu, "_RAPID_MODEL_POOL", type(cu._RAPID_MODEL_POOL)()):
            self.assertEqual(cu.ocr_with_rapidocr("img", "rus"), "ru")
            self.assertEqual(cu.ocr_with_rapidocr("img", "eng"), "en")
            self.assertEqual(cu.ocr_with_rapidocr("img", "rus"), "ru")
        self.assertEqual(rapid_calls, ["ru", "en"])

    def test_help_and_version_exit_cleanly(self):
        for flag in ('--version', '--help'):
            with self.subTest(flag=flag):
                res = subprocess.run(
                    [sys.executable, str(SCRIPT), flag],
                    capture_output=True, encoding='utf-8', timeout=30,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertIn(cu.VERSION, res.stdout)

    def test_auto_without_paths_and_invalid_threads_fail(self):
        for args in (['--auto'], ['--auto', '--threads', '0', '.']):
            with self.subTest(args=args):
                res = subprocess.run(
                    [sys.executable, str(SCRIPT), *args],
                    stdin=subprocess.DEVNULL, capture_output=True,
                    encoding='utf-8', timeout=30,
                )
                self.assertNotEqual(res.returncode, 0)

    def test_parse_rules_supports_range_and_single(self):
        rules = cu.parse_rules('range:2-4:rot=1.5,art=0.3;single:7:rot=-2;even:rot=0.5')
        self.assertEqual(cu.get_params_for_file(Path('doc.pdf'), 2, rules, 10), (1.5, 0.3))
        self.assertEqual(cu.get_params_for_file(Path('Акт №7.pdf'), 0, rules, 10), (-2.0, 0.0))
        self.assertEqual(cu.get_params_for_file(Path('Акт №6.pdf'), 0, rules, 10), (0.5, 0.0))
        # Invalid rule strings fall back cleanly
        fallback = cu.parse_rules('broken:rot=abc')
        self.assertEqual(cu.get_params_for_file(Path('a.pdf'), 0, fallback, 1), (0.0, 0.0))

    def test_apply_corrections_handles_backslashes_safely(self):
        conn = sqlite3.connect(':memory:')
        conn.execute('''
            CREATE TABLE corrections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                error_text TEXT NOT NULL,
                correct_text TEXT NOT NULL,
                engine TEXT,
                context_before TEXT DEFAULT '',
                context_after TEXT DEFAULT '',
                frequency INTEGER DEFAULT 1,
                created_at TEXT,
                updated_at TEXT,
                UNIQUE(error_text, correct_text, engine)
            )
        ''')
        cu.add_correction('ошбка', r'C:\new\1\test', 'tesseract', conn=conn,
                          log_callback=lambda _m: None)
        out, applied = cu.apply_corrections(
            'Тут была ошбка в пути.', engine='tesseract', conn=conn,
            log_callback=lambda _m: None,
        )
        conn.close()
        self.assertEqual(applied, 1)
        self.assertEqual(out, r'Тут была C:\new\1\test в пути.')

    def test_smart_clean_markdown_preserves_numbers_and_fixes_company(self):
        noop = lambda _m: None
        self.assertEqual(
            cu.smart_clean_markdown('Сумма: 10 000 руб. и 1 000 шт.', noop),
            'Сумма: 10 000 руб. и 1 000 шт.',
        )
        cleaned = cu.smart_clean_markdown('Договор с 000 «Ромашка» на 5 000 руб.', noop)
        self.assertIn('ООО «Ромашка»', cleaned)
        self.assertIn('5 000 руб.', cleaned)

    def test_convert_word_to_pdf_opens_readonly_and_never_saves_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'contract.docx'
            dst = Path(tmp) / 'contract.pdf'
            src.write_bytes(b'PK')

            def write_pdf(*args, **kwargs):
                target = Path(kwargs.get('OutputFileName') or args[0])
                target.write_bytes(b'%PDF-1.4\n%%EOF\n')

            fake_doc = MagicMock()
            fake_doc.ExportAsFixedFormat.side_effect = write_pdf
            fake_word = MagicMock()
            fake_word.Documents.Open.return_value = fake_doc
            fake_client = MagicMock()
            fake_client.Dispatch.return_value = fake_word
            fake_client.DispatchEx.return_value = fake_word
            fake_wc = types.SimpleNamespace(client=fake_client)

            with patch.object(cu, '_ensure_win32com', return_value=(fake_wc, object())):
                for use_export in (False, True):
                    dst.unlink(missing_ok=True)
                    fake_client.reset_mock()
                    fake_word.reset_mock()
                    fake_doc.reset_mock()
                    fake_doc.ExportAsFixedFormat.side_effect = write_pdf
                    self.assertTrue(cu._convert_word_to_pdf_in_process(src, dst, use_export=use_export))
                    fake_client.DispatchEx.assert_called_once_with(cu.WORD_COM_APP_EX)
                    fake_client.Dispatch.assert_not_called()
                    self.assertEqual(fake_word.AutomationSecurity, cu.WORD_AUTOMATION_SECURITY)
                    _, kwargs = fake_word.Documents.Open.call_args
                    self.assertTrue(kwargs.get('ReadOnly'))
                    self.assertFalse(kwargs.get('AddToRecentFiles'))
                    self.assertFalse(kwargs.get('Visible'))
                    self.assertFalse(kwargs.get('ConfirmConversions'))
                    _, exp_kwargs = fake_doc.ExportAsFixedFormat.call_args
                    self.assertEqual(exp_kwargs.get('ExportFormat'), cu.WORD_PDF_FORMAT)
                    self.assertNotIn('FileFormat', exp_kwargs)
                    fake_doc.Close.assert_called_once_with(False)

    def test_convert_word_to_pdf_fallbacks_and_protected_view_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'doc.docx'
            dst = Path(tmp) / 'doc.pdf'
            src.write_bytes(b'PK')

            # If DispatchEx cannot isolate Word, never fall back to Dispatch:
            # Dispatch could attach to and later quit the user's interactive session.
            fake_client = MagicMock()
            fake_client.DispatchEx.side_effect = RuntimeError('no isolated instance')
            fake_wc = types.SimpleNamespace(client=fake_client)
            with patch.object(cu, '_ensure_win32com', return_value=(fake_wc, object())):
                with self.assertRaisesRegex(RuntimeError, 'подключение к уже открытому Word запрещено'):
                    cu._convert_word_to_pdf_in_process(src, dst, retries=1, use_export=False)
                fake_client.Dispatch.assert_not_called()
                self.assertFalse(dst.exists())

            # ExportAsFixedFormat -> SaveAs2 -> SaveAs fallback on the isolated instance.
            fake_doc = MagicMock()
            fake_doc.ExportAsFixedFormat.side_effect = RuntimeError('no export')
            fake_doc.SaveAs2.side_effect = RuntimeError('no saveas2')
            fake_doc.SaveAs.side_effect = lambda out, FileFormat=17: Path(out).write_bytes(b'%PDF-1.4')
            fake_word = MagicMock()
            fake_word.Documents.Open.return_value = fake_doc
            fake_client.DispatchEx.side_effect = None
            fake_client.DispatchEx.return_value = fake_word
            with patch.object(cu, '_ensure_win32com', return_value=(fake_wc, object())):
                self.assertTrue(cu._convert_word_to_pdf_in_process(src, dst, retries=1, use_export=False))
                fake_doc.SaveAs.assert_called_once()
                fake_doc.Close.assert_called_once_with(False)

            # Protected View (Documents.Open returns None) gives actionable Russian error
            fake_word.Documents.Open.return_value = None
            with patch.object(cu, '_ensure_win32com', return_value=(fake_wc, object())):
                with self.assertRaises(RuntimeError) as ctx:
                    cu._convert_word_to_pdf_in_process(src, dst, retries=1, use_export=False)
                self.assertIn('Защищённый просмотр', str(ctx.exception))

            # Silent 0-byte output raises RuntimeError
            dst.unlink(missing_ok=True)
            empty_doc = MagicMock()
            empty_doc.ExportAsFixedFormat.side_effect = lambda **kw: Path(kw['OutputFileName']).write_bytes(b'')
            fake_word.Documents.Open.return_value = empty_doc
            with patch.object(cu, '_ensure_win32com', return_value=(fake_wc, object())):
                with self.assertRaises(RuntimeError) as ctx:
                    cu._convert_word_to_pdf_in_process(src, dst, retries=1, use_export=False)
                self.assertIn('без создания PDF', str(ctx.exception))

    def test_scan_paths_continues_after_unreadable_subfolder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / 'ok.docx'
            good.write_bytes(b'PK')

            def fake_walk(top, onerror=None):
                if onerror is not None:
                    err = PermissionError(13, 'Access denied', str(root / 'secret'))
                    onerror(err)
                yield str(root), ['secret'], ['ok.docx']

            with patch('converter_unified.os.walk', side_effect=fake_walk):
                res = cu.scan_paths([str(root)])
            self.assertEqual(res['word'], [good])

    def test_scan_paths_skips_generated_scan_and_compressed_in_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            orig = root / 'file.pdf'
            scan_out = root / 'file_скан_12KB.pdf'
            scan_dup = root / 'file_скан_12KB_1.pdf'
            comp_out = root / 'file_сжатый.pdf'
            for p in (orig, scan_out, scan_dup, comp_out):
                p.write_bytes(b'%PDF-1.4')

            res = cu.scan_paths([str(root)], compress=False)
            self.assertEqual(set(res['pdf']), {orig, comp_out})

            res_comp = cu.scan_paths([str(root)], compress=True)
            self.assertEqual(res_comp['pdf'], [orig])

            # Explicit file path is always accepted
            explicit = cu.scan_paths([str(scan_out)], compress=False)
            self.assertEqual(explicit['pdf'], [scan_out])

    def test_run_batch_tasks_respects_cancel_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.txt'
            src.write_text('hello', encoding='utf-8')
            cancel = threading.Event()
            cancel.set()
            with patch.object(cu, 'CORRECTIONS_DB_NAME', str(Path(tmp) / '.test_corr.db')):
                stats = cu.run_batch_tasks(
                    [('file_md', False, src, 0.0, 0.0)],
                    use_cache=False,
                    threads=1,
                    log_callback=lambda _m: None,
                    cancel_event=cancel,
                )
            self.assertTrue(stats['cancelled'])
            self.assertEqual(stats['success'], 0)
            self.assertFalse(src.with_suffix('.md').exists())

    def test_launcher_route_decisions(self):
        self.assertEqual(launcher.decide_launch_mode([]), ('gui', []))
        self.assertEqual(launcher.decide_launch_mode(['a.pdf', 'dir']), ('gui', ['a.pdf', 'dir']))
        self.assertEqual(launcher.decide_launch_mode(['--version']), ('version', []))
        self.assertEqual(launcher.decide_launch_mode(['--check']), ('check', []))
        self.assertEqual(
            launcher.decide_launch_mode(['--auto', '--mode', 'md', 'a.txt']),
            ('cli', ['--auto', '--mode', 'md', 'a.txt']),
        )
        self.assertEqual(launcher.decide_launch_mode(['--help']), ('cli', ['--help']))
        self.assertEqual(launcher.decide_launch_mode(['--cli', 'a.pdf']), ('cli', ['a.pdf']))
        self.assertEqual(launcher.decide_launch_mode(['--gui', 'a.pdf']), ('gui', ['a.pdf']))
        self.assertEqual(launcher.decide_launch_mode(['--gui-smoke']), ('gui_smoke', []))
        with tempfile.TemporaryDirectory() as tmp:
            dash_file = Path(tmp) / '-отчёт.docx'
            dash_file.write_bytes(b'PK')
            self.assertEqual(
                launcher.decide_launch_mode([str(dash_file)]),
                ('gui', [str(dash_file)]),
            )

    def test_smart_ocr_fallback_does_not_repeat_uninstalled_engines(self):
        calls = []

        def fake_perform(_img, engine='tesseract', lang='rus+eng', log_callback=print):
            calls.append(engine)
            return 'x'  # low score

        with patch.object(cu, 'perform_ocr', side_effect=fake_perform), \
             patch.object(cu, '_engine_installed', side_effect=lambda e: e == 'tesseract'):
            text, eng, _ = cu.smart_ocr_with_fallback(
                object(), 'tesseract', log_callback=lambda _m: None
            )
        self.assertEqual(calls, ['tesseract'])
        self.assertEqual(eng, 'tesseract')
        self.assertEqual(text, 'x')

    def test_non_ascii_ps1_scripts_have_utf8_bom_for_powershell_5(self):
        ps1_files = (
            list(ROOT.glob('*.ps1'))
            + list((ROOT / 'tests').glob('*.ps1'))
            + list((ROOT / 'scripts').glob('*.ps1'))
        )
        for ps1 in ps1_files:
            raw = ps1.read_bytes()
            if any(b >= 128 for b in raw):
                self.assertTrue(
                    raw.startswith(b'\xef\xbb\xbf'),
                    f'{ps1.name} must start with UTF-8 BOM for Windows PowerShell 5.1',
                )


if __name__ == '__main__':
    unittest.main()
