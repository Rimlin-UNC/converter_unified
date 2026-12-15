"""Unit tests for GUI file selection model, checkboxes, defaults, and path helpers."""
import os
import queue
import tempfile
import threading
import unittest
from pathlib import Path

import converter_gui as gui


class GuiSelectionModelTests(unittest.TestCase):
    def test_defaults_are_word_to_pdf_with_scan_effect(self):
        self.assertEqual(gui.DEFAULT_MODE, 'word')
        self.assertEqual(gui.DEFAULT_WORD_MODE, 'scan')
        self.assertEqual(gui.MODE_ITEMS[0][0], 'word')
        self.assertEqual(gui.WORD_MODE_ITEMS[0][0], 'scan')

    def test_split_dialog_paths_handles_tuples_paths_and_tcl_strings(self):
        self.assertEqual(gui.split_dialog_paths(''), [])
        self.assertEqual(gui.split_dialog_paths(()), [])
        self.assertEqual(gui.split_dialog_paths(None), [])
        self.assertEqual(
            gui.split_dialog_paths(('C:/docs/a.docx', 'C:/docs/b [1].pdf')),
            ['C:/docs/a.docx', 'C:/docs/b [1].pdf'],
        )
        # Raw Tcl braced string returned in some Tk builds
        tcl_raw = '{C:/My Docs/Договор [1].docx} C:/Simple/file.rtf {D:/a {b}/c.pdf}'
        self.assertEqual(
            gui.split_dialog_paths(tcl_raw),
            ['C:/My Docs/Договор [1].docx', 'C:/Simple/file.rtf', 'D:/a {b}/c.pdf'],
        )
        # Backslashes in Windows paths outside braces must stay intact
        win_tcl = r'{C:\My Docs\a.docx} C:\Folder\b.docx'
        self.assertEqual(
            gui.split_dialog_paths(win_tcl),
            [r'C:\My Docs\a.docx', r'C:\Folder\b.docx'],
        )
        # Custom splitlist hook (as provided by root.tk.splitlist)
        self.assertEqual(
            gui.split_dialog_paths('a b', splitlist=lambda _s: ('x.docx', 'y.docx')),
            ['x.docx', 'y.docx'],
        )
        # Single existing file with spaces in its path must not be split on spaces
        with tempfile.TemporaryDirectory() as tmp:
            spaced = Path(tmp) / 'Договор номер 1.docx'
            spaced.write_bytes(b'PK')
            self.assertEqual(gui.split_dialog_paths(str(spaced)), [str(spaced)])

    def test_clean_raw_path_preserves_internal_and_existing_apostrophes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "'Оферта' O'Brien [1].docx"
            p.write_bytes(b'PK')
            self.assertEqual(gui.clean_raw_path(str(p)), Path(os.path.normpath(str(p))))
            self.assertEqual(
                gui.clean_raw_path(f'"{p}"'),
                Path(os.path.normpath(str(p))),
            )

    def test_tk_safe_strips_non_bmp_emojis_and_keeps_checkboxes(self):
        sample = f"{gui.CHECK_ON} {gui.CHECK_OFF} 💾 Кэш 📄 файл.docx 📁 папка 🔄 старт"
        cleaned = gui.tk_safe(sample)
        self.assertTrue(all(ord(ch) <= 0xFFFF for ch in cleaned))
        self.assertIn(gui.CHECK_ON, cleaned)
        self.assertIn(gui.CHECK_OFF, cleaned)
        self.assertIn('[Кэш]', cleaned)
        self.assertIn('[Файл]', cleaned)
        self.assertIn('[Папка]', cleaned)

    def test_folder_checklist_selective_conversion_and_mode_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'Договоры'
            sub = root / '2026'
            sub.mkdir(parents=True)
            w1 = root / 'акт_1.docx'
            w2 = sub / 'договор_2.doc'
            w3 = sub / 'письмо.rtf'
            pdf = root / 'скан.pdf'
            txt = root / 'заметка.txt'
            comp = root / 'скан_сжатый.pdf'
            gen_scan = root / 'скан_скан_12KB.pdf'
            lock = root / '~$акт_1.docx'
            img = root / 'photo.png'
            for f in (w1, w2, w3, pdf, txt, comp, gen_scan, lock, img):
                f.write_bytes(b'data')

            model = gui.FileSelectionModel()
            added, upgraded, warnings = model.ingest_paths([str(root)])
            self.assertEqual(warnings, [])
            self.assertEqual(upgraded, 0)
            # gen_scan, lock (~$) are skipped; JPEG/PNG images are now catalogued.
            self.assertEqual(added, 7)
            self.assertEqual(model.get_runnable_files('image-compress'), [img])

            # Default mode = word: only 3 Word/RTF files are runnable
            self.assertEqual(set(model.get_runnable_files('word')), {w1, w2, w3})

            # Uncheck two Word files -> only w2 should run!
            keys_by_name = {e.name: e.key for e in model.entries}
            model.toggle(keys_by_name['акт_1.docx'])
            model.toggle(keys_by_name['письмо.rtf'])
            self.assertEqual(model.get_runnable_files('word'), [w2])

            # Relative folder location is nicely displayed
            w2_entry = model.get(keys_by_name['договор_2.doc'])
            self.assertEqual(w2_entry.location_label, os.path.join('Договоры', '2026'))

            # Re-adding the same folder preserves user checkmarks
            added2, _, _ = model.ingest_paths([str(root)])
            self.assertEqual(added2, 0)
            self.assertEqual(model.get_runnable_files('word'), [w2])

            # Switching mode to compress skips folder *_сжатый.pdf, keeps sкан.pdf
            self.assertEqual(model.get_runnable_files('compress'), [pdf])

            # Explicitly picking *_сжатый.pdf upgrades explicit=True so user can force it
            added3, upgraded3, _ = model.ingest_paths([str(comp)])
            self.assertEqual(added3, 0)
            self.assertEqual(upgraded3, 1)
            self.assertEqual(set(model.get_runnable_files('compress')), {pdf, comp})

            # Switching back to word STILL preserves unchecked акт_1.docx / письмо.rtf!
            self.assertEqual(model.get_runnable_files('word'), [w2])

            # Explicitly picking an unchecked file re-checks it
            model.ingest_paths([str(w1)])
            self.assertEqual(set(model.get_runnable_files('word')), {w1, w2})

            # Filtering & only_compatible
            vis_compat = model.get_visible_entries('word', only_compatible=True)
            self.assertEqual({e.path for e in vis_compat}, {w1, w2, w3})
            vis_query = model.get_visible_entries('word', query='2026')
            self.assertEqual({e.path for e in vis_query}, {w2, w3})

            # toggle_group: mixed selection -> checks all; all checked -> unchecks all
            grp = [keys_by_name['акт_1.docx'], keys_by_name['письмо.rtf']]
            self.assertTrue(model.toggle_group(grp))
            self.assertTrue(model.get(keys_by_name['письмо.rtf']).checked)
            self.assertFalse(model.toggle_group(grp))
            self.assertFalse(model.get(keys_by_name['акт_1.docx']).checked)

    def test_explicit_unsupported_and_lock_files_emit_clear_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xlsx = root / 'table.xlsx'
            lock = root / '~$draft.docx'
            empty_dir = root / 'empty'
            xlsx.write_bytes(b'PK')
            lock.write_bytes(b'PK')
            empty_dir.mkdir()

            model = gui.FileSelectionModel()
            added, _, warnings = model.ingest_paths([
                str(xlsx), str(lock), str(empty_dir), str(root / 'missing.docx'),
            ])
            self.assertEqual(added, 0)
            joined = '\n'.join(warnings)
            self.assertIn('.xlsx', joined)
            self.assertIn('~$draft.docx', joined)
            self.assertIn('не найдено поддерживаемых', joined)
            self.assertIn('Путь не найден', joined)

    def test_suggest_mode_for_mismatched_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docx = root / 'a.docx'
            pdf = root / 'b.pdf'
            txt = root / 'c.txt'
            for f in (docx, pdf, txt):
                f.write_bytes(b'x')

            m_word = gui.FileSelectionModel()
            m_word.ingest_paths([str(docx)])
            self.assertEqual(
                gui.suggest_mode_for_entries(m_word.entries, 'pdf')[0], 'word'
            )
            self.assertEqual(
                gui.suggest_mode_for_entries(m_word.entries, 'compress')[0], 'word'
            )

            m_pdf = gui.FileSelectionModel()
            m_pdf.ingest_paths([str(pdf)])
            self.assertEqual(
                gui.suggest_mode_for_entries(m_pdf.entries, 'word')[0], 'pdf'
            )

            m_txt = gui.FileSelectionModel()
            m_txt.ingest_paths([str(txt)])
            self.assertEqual(
                gui.suggest_mode_for_entries(m_txt.entries, 'word')[0], 'md'
            )

            m_mix = gui.FileSelectionModel()
            m_mix.ingest_paths([str(docx), str(pdf)])
            self.assertEqual(
                gui.suggest_mode_for_entries(m_mix.entries, 'compress')[0], 'md'
            )

    def test_run_worker_processes_only_checked_files_from_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keep = root / 'нужный.txt'
            skip = root / 'пропустить.txt'
            keep.write_text('Конвертировать это', encoding='utf-8')
            skip.write_text('Не трогать это', encoding='utf-8')

            model = gui.FileSelectionModel()
            model.ingest_paths([str(root)])
            skip_key = [e.key for e in model.entries if e.path == skip][0]
            model.toggle(skip_key)
            runnable = model.get_runnable_files('md')
            self.assertEqual(runnable, [keep])

            # Invoke ConverterApp._run_worker with a minimal headless stub (no tkinter required)
            from unittest.mock import patch
            import converter_unified as cu

            stub = object.__new__(gui.ConverterApp)
            stub._ui_queue = queue.Queue()
            stub._cancel_event = threading.Event()
            stub._run_started = 0.0
            params = {
                'mode': 'md',
                'word_mode': 'scan',
                'dpi': 100,
                'quality': 50,
                'grayscale': False,
                'ocr_engine': 'tesseract',
                'ocr_lang': 'rus+eng',
                'force_ocr': False,
                'smart_ocr': False,
                'clean_regex': True,
                'preprocess_tesseract': False,
                'auto_source': False,
                'use_cache': False,
                'threads': 1,
                'rules': [('all', 0.0, 0.0)],
            }
            with patch.object(cu, 'CORRECTIONS_DB_NAME', str(root / '.test_corr.db')):
                stub._run_worker(runnable, params)

            self.assertTrue(keep.with_suffix('.md').is_file())
            self.assertIn('Конвертировать это', keep.with_suffix('.md').read_text(encoding='utf-8'))
            self.assertFalse(skip.with_suffix('.md').exists())

            events = []
            while not stub._ui_queue.empty():
                events.append(stub._ui_queue.get_nowait())
            done_events = [payload for kind, payload in events if kind == 'done']
            self.assertEqual(len(done_events), 1)
            total, success, _cache, cancelled, _elapsed = done_events[0]
            self.assertEqual((total, success, cancelled), (1, 1, False))

    def test_converter_app_headless_tk_lifecycle_and_mode_switch_prompt(self):
        import sys
        import types
        from unittest.mock import patch

        class FakeVar:
            def __init__(self, value=None):
                self._val = value
                self._traces = []

            def get(self):
                return self._val

            def set(self, value):
                self._val = value
                for cb in list(self._traces):
                    cb()

            def trace_add(self, _mode, cb):
                self._traces.append(cb)

        class FakeWidget:
            def __init__(self, *args, **kwargs):
                self.kwargs = dict(kwargs)
                self._children = []
                if args and isinstance(args[0], FakeWidget):
                    args[0]._children.append(self)

            def pack(self, **_kw): return self
            def grid(self, **_kw): return self
            def columnconfigure(self, *_a, **_kw): pass
            def rowconfigure(self, *_a, **_kw): pass
            def configure(self, **kw): self.kwargs.update(kw)
            def bind(self, *_a, **_kw): pass
            def winfo_children(self): return list(self._children)
            def destroy(self): self._children.clear()
            def yview(self, *_a): pass
            def set(self, *_a): pass
            def insert(self, *_a, **_kw): pass
            def delete(self, *_a, **_kw): pass
            def see(self, *_a): pass
            def get(self, *_a): return ''
            def tag_configure(self, *_a, **_kw): pass
            def add_command(self, **_kw): pass
            def add_separator(self): pass
            def entryconfig(self, *_a, **_kw): pass
            def tk_popup(self, *_a): pass
            def grab_release(self): pass

        class FakeTree(FakeWidget):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._rows = {}
                self._order = []
                self._sel = []
                self._headings = {}

            def heading(self, col, **kw):
                self._headings[col] = kw

            def column(self, *_a, **_kw):
                pass

            def get_children(self):
                return tuple(self._order)

            def insert(self, _parent, _idx, iid=None, values=(), tags=()):
                self._rows[iid] = {'values': values, 'tags': tags}
                self._order.append(iid)
                return iid

            def delete(self, *iids):
                for iid in iids:
                    self._rows.pop(iid, None)
                    if iid in self._order:
                        self._order.remove(iid)
                self._sel = [s for s in self._sel if s in self._rows]

            def exists(self, iid):
                return iid in self._rows

            def item(self, iid, values=None, tags=None):
                if values is not None:
                    self._rows[iid]['values'] = values
                if tags is not None:
                    self._rows[iid]['tags'] = tags
                return self._rows[iid]

            def selection(self):
                return tuple(self._sel)

            def selection_set(self, items):
                self._sel = [items] if isinstance(items, str) else list(items)

            def identify_region(self, x, y):
                return 'heading' if y == 0 else 'cell'

            def identify_column(self, x):
                return '#1' if x < 42 else '#2'

            def identify_row(self, y):
                return self._order[y - 1] if 1 <= y <= len(self._order) else ''

        class FakeStyle:
            def __init__(self, _root): pass
            def theme_names(self): return ('clam',)
            def theme_use(self, _name): pass
            def configure(self, *_a, **_kw): pass
            def map(self, *_a, **_kw): pass

        class FakeRoot(FakeWidget):
            def __init__(self):
                super().__init__()
                self.tk = types.SimpleNamespace(splitlist=lambda s: tuple(gui._split_tcl_list(s)))
                self.after_calls = []

            def title(self, *_a): pass
            def geometry(self, *_a): pass
            def minsize(self, *_a): pass
            def protocol(self, *_a): pass
            def after(self, ms, cb): self.after_calls.append((ms, cb))
            def winfo_exists(self): return True

        fake_msg = types.SimpleNamespace(
            showwarning=lambda *a, **kw: None,
            showerror=lambda *a, **kw: None,
            showinfo=lambda *a, **kw: None,
            askyesno=lambda *a, **kw: True,
        )
        fake_fd = types.SimpleNamespace(
            askopenfilenames=lambda **_kw: (),
            askdirectory=lambda **_kw: '',
            asksaveasfilename=lambda **_kw: '',
        )
        fake_ttk = types.SimpleNamespace(
            Style=FakeStyle, Frame=FakeWidget, Label=FakeWidget, Button=FakeWidget,
            Radiobutton=FakeWidget, Checkbutton=FakeWidget, Combobox=FakeWidget,
            Entry=FakeWidget, Spinbox=FakeWidget, Scrollbar=FakeWidget,
            Progressbar=FakeWidget, Treeview=FakeTree,
        )
        fake_tk = types.SimpleNamespace(
            StringVar=FakeVar, BooleanVar=FakeVar, DoubleVar=FakeVar,
            Frame=FakeWidget, Button=FakeWidget, Text=FakeWidget, Menu=FakeWidget,
            Toplevel=FakeWidget, ttk=fake_ttk, messagebox=fake_msg, filedialog=fake_fd,
        )

        with patch.dict(sys.modules, {
            'tkinter': fake_tk,
            'tkinter.ttk': fake_ttk,
            'tkinter.messagebox': fake_msg,
            'tkinter.filedialog': fake_fd,
        }), patch.object(gui.threading, 'Thread') as mock_thread:
            root = FakeRoot()
            app = gui.ConverterApp(root)

            # Default mode is Word -> PDF (scan)
            self.assertEqual(app.mode_var.get(), 'word')
            self.assertEqual(app._selected_word_mode_key(), 'scan')
            self.assertEqual(app._parse_params()['word_mode'], 'scan')

            with tempfile.TemporaryDirectory() as tmp:
                tdir = Path(tmp)
                d1 = tdir / 'договор [1].docx'
                d2 = tdir / 'акт {2}.docx'
                p1 = tdir / 'скан.pdf'
                d1.write_bytes(b'PK')
                d2.write_bytes(b'PK')
                import pymupdf
                with pymupdf.open() as document:
                    document.new_page()
                    document.save(p1)

                app.add_paths([str(tdir)], sync=True)
                self.assertEqual(len(app.file_tree.get_children()), 3)
                # Row IDs are safe opaque ASCII identifiers (no spaces/brackets/braces)
                self.assertTrue(all(iid.startswith('f') and iid[1:].isdigit()
                                    for iid in app.file_tree.get_children()))
                self.assertEqual(app.btn_start.kwargs['text'], '▶  Запустить (2)')

                # Click checkbox column on row 1 (акт {2}.docx) -> uncheck
                ev_chk = types.SimpleNamespace(x=10, y=1)
                self.assertEqual(app._on_tree_click(ev_chk), 'break')
                self.assertEqual(app.btn_start.kwargs['text'], '▶  Запустить (1)')

                # Uncheck all / check all / header toggle
                app._uncheck_all_visible()
                self.assertEqual(app.btn_start.kwargs['text'], '▶  Запустить обработку')
                app._check_all_visible()
                self.assertEqual(app.btn_start.kwargs['text'], '▶  Запустить (2)')

                # Clear and add ONLY a PDF while in default 'word' mode -> _start offers switch to 'pdf'
                app._clear_paths()
                app.add_paths(f'{{{p1}}}', sync=True)
                self.assertEqual(len(app.model), 1)
                mock_thread.reset_mock()
                app._start()
                self.assertEqual(app.mode_var.get(), 'pdf')
                mock_thread.assert_called_once()
                # Preflight runs off the UI thread; conversion starts only after confirmation.
                _, check_kwargs = mock_thread.call_args
                self.assertNotIn('args', check_kwargs)
                check_kwargs['target']()
                mock_thread.reset_mock()
                app._poll_queue()
                mock_thread.assert_called_once()
                _, t_kwargs = mock_thread.call_args
                self.assertEqual(t_kwargs['args'][0], [p1])
                self.assertEqual(t_kwargs['args'][1]['mode'], 'pdf')

            # Queue polling must reschedule itself even after an internal handler error
            root.after_calls.clear()
            app._ui_queue.put(('progress', ('bad', 'tuple')))
            app._poll_queue()
            self.assertEqual(len(root.after_calls), 1)

            # Cycle all modes & word submodes cleanly
            app._set_running(False)
            for mode in ('word', 'pdf', 'compress', 'md'):
                app.mode_var.set(mode)
                app._on_mode_change()
                if mode == 'word':
                    for _, label in gui.WORD_MODE_ITEMS:
                        app.word_mode_var.set(label)
                        app._on_mode_change()
                before_simple = app._parse_params()
                app.simple_mode_var.set(True)
                app._render_mode_options()
                self.assertEqual(app._parse_params(), before_simple)
                app.simple_mode_var.set(False)
                app._render_mode_options()


if __name__ == '__main__':
    unittest.main()
