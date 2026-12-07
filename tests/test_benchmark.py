"""Tests for OCR benchmark metrics and deterministic anonymized corpus generator."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

import converter_unified as cu
from benchmarks import ocr_benchmark
from benchmarks.ocr_benchmark import (
    compute_error_rates,
    format_markdown_report,
    levenshtein_distance,
    normalize_for_eval,
)
from benchmarks.ocr_corpus import build_synthetic_corpus, load_custom_corpus

ROOT = Path(__file__).resolve().parents[1]


class OcrBenchmarkTests(unittest.TestCase):
    def test_levenshtein_and_error_rates(self):
        self.assertEqual(levenshtein_distance('', ''), 0)
        self.assertEqual(levenshtein_distance('abc', 'abc'), 0)
        self.assertEqual(levenshtein_distance('кот', 'кит'), 1)
        self.assertEqual(levenshtein_distance(['a', 'b', 'c'], ['a', 'd', 'c', 'e']), 2)

        perfect = compute_error_rates(
            'Привет мир 123',
            '## Страница 1\n\nПривет   мир\n123\n',
        )
        self.assertEqual(perfect['cer'], 0.0)
        self.assertEqual(perfect['wer'], 0.0)

        diff = compute_error_rates('ООО Север 1000', '000 Север 1000')
        self.assertEqual(diff['char_errors'], 3)
        self.assertEqual(diff['word_errors'], 1)
        self.assertAlmostEqual(diff['wer'], 1 / 3, places=4)

        ic = compute_error_rates('Invoice Alpha', 'invoice alpha', ignore_case=True)
        self.assertEqual(ic['cer'], 0.0)
        self.assertEqual(normalize_for_eval('## Страница 12\n\nA\u00a0B'), 'A B')

    def test_synthetic_corpus_generates_six_valid_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            items = build_synthetic_corpus(root, seed=42)
            self.assertEqual(len(items), 6)
            self.assertTrue((root / 'manifest.json').is_file())
            manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['seed'], 42)

            for item in items:
                pdf = Path(item['pdf'])
                txt = Path(item['txt'])
                self.assertTrue(pdf.is_file())
                self.assertTrue(txt.is_file())
                self.assertTrue(txt.read_text(encoding='utf-8').strip())
                with pymupdf.open(pdf) as doc:
                    self.assertEqual(len(doc), item['pages'])

            # Mixed document: 3 text pages + 1 image-only page
            mixed = root / '06_mixed_native_and_scan.pdf'
            with pymupdf.open(mixed) as doc:
                self.assertEqual(len(doc), 4)
                for i in range(3):
                    self.assertGreater(len(doc[i].get_text().strip()), 50)
                self.assertEqual(doc[3].get_text().strip(), '')
                self.assertTrue(doc[3].get_images())

            # Custom loader picks up the exact same 6 pairs
            loaded = load_custom_corpus(root)
            self.assertEqual([d['id'] for d in loaded], [d['id'] for d in items])

    def test_markdown_report_with_baseline_delta(self):
        sample = {
            'version': '3.5.0',
            'platform': 'win32',
            'engine': 'tesseract',
            'lang': 'rus+eng',
            'dpi': 300,
            'corpus': 'synthetic(seed=42)',
            'doc_count': 1,
            'profiles': {
                'default': {
                    'label': 'default',
                    'documents': [{
                        'id': '01_clean', 'category': 'clean', 'pages': 1,
                        'ok': True, 'seconds': 0.8, 'ms_per_page': 800.0,
                        'cer_pct': 1.5, 'wer_pct': 3.0,
                    }],
                    'summary': {
                        'docs_ok': 1, 'docs_total': 1, 'pages': 1,
                        'micro_cer_pct': 1.5, 'micro_wer_pct': 3.0,
                        'total_seconds': 0.8, 'ms_per_page': 800.0,
                        'char_errors': 3, 'ref_chars': 200,
                    },
                },
            },
        }
        base = json.loads(json.dumps(sample))
        base['profiles']['default']['summary']['micro_cer_pct'] = 2.5
        base['profiles']['default']['summary']['total_seconds'] = 1.0
        md = format_markdown_report(sample, baseline=base)
        self.assertIn('01_clean', md)
        self.assertIn('-1.00', md)
        self.assertIn('-20.0%', md)

    def test_benchmark_cli_save_compare_and_regression_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus = root / 'corpus'
            corpus.mkdir()
            pdf_path = corpus / 'sample.pdf'
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40, 60), 'Reference OCR sample text 12345')
                doc.save(pdf_path)
            (corpus / 'sample.txt').write_text(
                'Reference OCR sample text 12345\n', encoding='utf-8'
            )

            base_json = root / 'baseline.json'
            summary_md = root / 'summary.md'

            def good_pdf_to_md(_pdf, out_md, **_kw):
                Path(out_md).write_text(
                    '## Страница 1\n\nReference OCR sample text 12345\n',
                    encoding='utf-8',
                )
                return True

            def worse_pdf_to_md(_pdf, out_md, **_kw):
                Path(out_md).write_text(
                    '## Страница 1\n\nRxfxrxncx XCR sxmplx txkt 99999\n',
                    encoding='utf-8',
                )
                return True

            fake_tess = ('/usr/bin/tesseract', ['eng', 'rus'], None)
            with patch.object(cu, 'detect_tesseract_info', return_value=fake_tess), \
                 patch.object(cu, 'process_pdf_to_md', side_effect=good_pdf_to_md), \
                 patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary_md)}):
                rc = ocr_benchmark.main([
                    '--corpus', str(corpus),
                    '--profiles', 'default,preprocess,clean_md',
                    '--save-json', str(base_json),
                    '--ci-notice',
                ])
            self.assertEqual(rc, 0)
            self.assertTrue(base_json.is_file())
            saved = json.loads(base_json.read_text(encoding='utf-8'))
            self.assertEqual(saved['profiles']['default']['summary']['micro_cer_pct'], 0.0)
            self.assertIn('OCR Benchmark', summary_md.read_text(encoding='utf-8'))

            with patch.object(cu, 'detect_tesseract_info', return_value=fake_tess), \
                 patch.object(cu, 'process_pdf_to_md', side_effect=worse_pdf_to_md):
                rc_bad = ocr_benchmark.main([
                    '--corpus', str(corpus),
                    '--profiles', 'default',
                    '--compare', str(base_json),
                    '--fail-on-regression', '1.0',
                ])
            self.assertEqual(rc_bad, 1)

    def test_pyinstaller_spec_bloat_filter(self):
        spec_src = (ROOT / 'converter_unified.spec').read_text(encoding='utf-8')
        ns = {'os': os, 'Path': Path}
        start = spec_src.index('def _is_bloat_path')
        end = spec_src.index('def _add_collect_all')
        exec(spec_src[start:end], ns)
        is_bloat = ns['_is_bloat_path']

        # Должны отсекаться неиспользуемые ONNX layout-модели, C-заголовки и стабы
        for path in (
            'site-packages/pymupdf/layout/resources/onnx/table_grid_model_v3.onnx',
            r'C:\venv\Lib\site-packages\pymupdf\mupdf-devel\include\fitz.h',
            'site-packages/onnxruntime/transformers/optimizer.py',
            'site-packages/pypdfium2_raw/pdfium.dll',
            'site-packages/networkx/classes/graph.py',
            'site-packages/cv2/__init__.pyi',
            'site-packages/pymupdf/mupdf.lib',
        ):
            self.assertTrue(is_bloat(path), f'Expected bloat path to be skipped: {path}')

        # Критичные рантайм-файлы должны сохраняться
        for path in (
            'site-packages/magika/models/standard_v3_3/model.onnx',
            'site-packages/pymupdf/_mupdf.pyd',
            'site-packages/onnxruntime/capi/onnxruntime_pybind11_state.pyd',
            'site-packages/cv2/cv2.pyd',
            'site-packages/pymupdf4llm/__init__.py',
        ):
            self.assertFalse(is_bloat(path), f'Critical file must be kept: {path}')


if __name__ == '__main__':
    unittest.main()
