import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

SCRIPT = Path(__file__).resolve().parents[1] / 'converter_unified.py'


class BatchTests(unittest.TestCase):
    def run_batch(self, cwd, *args):
        run = subprocess.run([sys.executable, str(SCRIPT), '--auto', *args], cwd=cwd,
                             capture_output=True, encoding='utf-8', timeout=180)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def test_folder_and_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = []
            for i in range(100):
                path = root / 'Моя папка' / str(i // 10) / f'Отчёт [{i}].txt'
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('Одинаковый текст', encoding='utf-8')
                files.append(path)
            html = files[3].with_suffix('.html')
            html.write_text('<p>Unique HTML</p>', encoding='utf-8')
            listing = root / 'список.lst'
            listing.write_text('\n'.join(map(str, files[:3])), encoding='utf-8-sig')
            self.run_batch(root, '--mode', 'md', '--filelist', str(listing), str(files[0]))
            self.assertEqual(len(list(root.rglob('*.md'))), 3)
            args = ['--mode', 'md', '--threads', '8', str(root / 'Моя папка'), str(files[2])]
            self.run_batch(root, *args)
            self.assertEqual(len(list(root.rglob('*.md'))), 101)
            for path in files[:3] + files[4:]:
                self.assertIn('Одинаковый текст', path.with_suffix('.md').read_text(encoding='utf-8'))
            pair = [html.with_suffix('.md'), html.with_name(html.stem + '_1.md')]
            self.assertEqual({p.read_text(encoding='utf-8').strip() for p in pair},
                             {'Unique HTML', 'Одинаковый текст'})
            self.assertIn('Из кэша: 101', self.run_batch(root, *args))

    def test_pdf_folder_rerun(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i in range(3):
                with pymupdf.open() as doc:
                    doc.new_page().insert_text((40, 50), 'Batch test')
                    doc.save(root / f'Тест [{i}].pdf')
            args = ['--mode', 'pdf', '--dpi', '72', str(root)]
            self.run_batch(root, *args)
            self.assertIn('Из кэша: 3', self.run_batch(root, *args))
            self.assertEqual(len(list(root.glob('*.pdf'))), 6)
            for path in root.glob('*KB.pdf'):
                with pymupdf.open(path) as doc:
                    self.assertEqual(len(doc), 1)
                    self.assertTrue(doc[0].get_images())
