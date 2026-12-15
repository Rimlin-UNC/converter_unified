import copy
import tempfile
import unittest
from pathlib import Path
from benchmarks.baseline_gate import compare_reports, corpus_manifest, validate_report
from benchmarks.ocr_corpus import build_synthetic_corpus
from benchmarks import ocr_benchmark
from unittest.mock import patch


def report():
    return {'report_schema': 2, 'engine': 'tesseract', 'lang': 'eng', 'dpi': 300,
            'ignore_case': False, 'doc_count': 1,
            'corpus_manifest': [{'id': 'sample', 'pages': 1, 'pdf_sha256': 'a' * 64, 'text_sha256': 'b' * 64}],
            'profiles': {'preprocess': {'settings': {'preprocess': True},
                'documents': [{'id': 'sample', 'pages': 1, 'ok': True}],
                'summary': {'docs_ok': 1, 'docs_total': 1, 'micro_cer_pct': 2.,
                            'micro_wer_pct': 3., 'ms_per_page': 10.}}}}


class BaselineGateTests(unittest.TestCase):
    def test_all_selected_profiles_not_just_default_are_gated(self):
        baseline = report()
        current = copy.deepcopy(baseline)
        current['profiles']['preprocess']['summary'].update(micro_cer_pct=5., micro_wer_pct=8., ms_per_page=30.)
        failures = compare_reports(current, baseline, cer_limit=1., wer_limit=1., slowdown_limit=10.)
        self.assertEqual(len(failures), 3)
        self.assertTrue(all('preprocess' in failure for failure in failures))

    def test_missing_profile_and_changed_parameters_are_not_silently_skipped(self):
        for changed in ('name', 'settings'):
            baseline = report()
            current = report()
            if changed == 'name':
                current['profiles']['force_ocr'] = current['profiles'].pop('preprocess')
            else:
                current['profiles']['preprocess']['settings']['preprocess'] = False
            with self.assertRaises(ValueError):
                compare_reports(current, baseline, cer_limit=1.)

    def test_incompatible_corpus_and_configuration_are_refused(self):
        for field, value in [('engine', 'rapidocr'), ('lang', 'rus'), ('dpi', 200),
                             ('ignore_case', True), ('corpus_manifest', [])]:
            current = report()
            current[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                compare_reports(current, report())

    def test_failed_conversion_nonfinite_metric_and_old_schema_are_refused(self):
        variants = [report() for _ in range(4)]
        variants[0]['profiles']['preprocess']['documents'][0]['ok'] = False
        variants[1]['profiles']['preprocess']['summary']['micro_cer_pct'] = float('nan')
        variants[2].pop('report_schema')
        variants[3]['profiles']['preprocess']['summary']['docs_ok'] = 0
        for current in variants:
            with self.assertRaises(ValueError):
                validate_report(current)

    def test_synthetic_corpus_has_stable_byte_fingerprints(self):
        with tempfile.TemporaryDirectory() as directory:
            a = build_synthetic_corpus(Path(directory) / 'a', seed=42)
            b = build_synthetic_corpus(Path(directory) / 'b', seed=42)
            self.assertEqual(corpus_manifest(a), corpus_manifest(b))

    def test_empty_reference_is_not_perfect_ocr(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'sample.pdf'
            reference = source.with_suffix('.txt')
            source.write_bytes(b'sample')
            reference.write_text('  ', encoding='utf-8')
            with self.assertRaises(ValueError):
                corpus_manifest([{'id': 'sample', 'pages': 1, 'pdf': source, 'txt': reference}])

    def test_cli_invalid_thresholds_and_empty_profiles_fail_before_engine_use(self):
        for args in [['--profiles', ''], ['--profiles', 'default,default'],
                     ['--compare', 'unused.json', '--fail-on-regression', 'nan'],
                     ['--fail-on-regression', '1'], ['--dpi', '0']]:
            with self.subTest(args=args), self.assertRaises(SystemExit), patch.object(ocr_benchmark.cu, 'resolve_actual_engine') as resolve:
                ocr_benchmark.main(args)
            resolve.assert_not_called()

    def test_zero_baseline_timing_cannot_pass_slowdown_gate(self):
        baseline = report()
        baseline['profiles']['preprocess']['summary']['ms_per_page'] = 0.
        with self.assertRaises(ValueError):
            compare_reports(report(), baseline, slowdown_limit=10.)

    def test_success_without_output_is_not_counted_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'sample.pdf'
            reference = source.with_suffix('.txt')
            reference.write_text('Reference text', encoding='utf-8')
            with patch.object(ocr_benchmark.cu, 'process_pdf_to_md', return_value=True):
                result = ocr_benchmark.evaluate_profile([{'id': 'sample', 'category': 'custom', 'pages': 1,
                    'pdf': source, 'txt': reference}], 'default')
            self.assertEqual(result['summary']['docs_ok'], 0)
            self.assertFalse(result['documents'][0]['ok'])

    def test_direct_comparison_refuses_invalid_threshold(self):
        for threshold in (float('inf'), float('nan'), -1., True):
            with self.assertRaises(ValueError):
                compare_reports(report(), report(), cer_limit=threshold)
