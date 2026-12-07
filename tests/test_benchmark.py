"""Tests for OCR benchmark metrics and deterministic anonymized corpus generator."""
import json
import tempfile
import unittest
from pathlib import Path

import pymupdf

from benchmarks.ocr_benchmark import (
    compute_error_rates,
    format_markdown_report,
    levenshtein_distance,
    normalize_for_eval,
)
from benchmarks.ocr_corpus import build_synthetic_corpus, load_custom_corpus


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


if __name__ == '__main__':
    unittest.main()
