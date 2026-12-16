"""Wiring contracts; filesystem behavior is exercised by the Windows EXE self-test."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class NativePreflightContracts(unittest.TestCase):
    def test_preflight_compiled_by_both_build_paths_and_exercised_at_runtime(self):
        for path in ['native/ConverterUnified.csproj', 'native/build-native.ps1']:
            self.assertIn('BatchPreflight.cs', (ROOT / path).read_text(encoding='utf-8'))
        supervisor = (ROOT / 'native/WordProcessSupervisor.cs').read_text(encoding='utf-8')
        self.assertIn('BatchPreflight.SelfTest(cacheDirectory)', supervisor)

    def test_inspection_uses_exclusive_auto_deleted_probe_without_com_or_directory_creation(self):
        source = (ROOT / 'native/BatchPreflight.cs').read_text(encoding='utf-8')
        source = source[:source.index('internal static void SelfTest')] + source[source.index('private static void CheckCancellation'):]
        self.assertIn('FileMode.CreateNew', source)
        self.assertIn('FileOptions.DeleteOnClose', source)
        self.assertNotIn('Directory.CreateDirectory', source)
        self.assertNotIn('Activator.CreateInstance', source)
        self.assertIn('CheckCancellation(cancelled)', source)

    def test_gui_defers_execution_until_confirmation(self):
        source = (ROOT / 'native/MainForm.cs').read_text(encoding='utf-8')
        start = source.index('private void StartBatch()')
        approved = source.index('private void StartApprovedBatch(')
        section = source[start:approved]
        self.assertIn('BatchPreflight.Inspect', section)
        self.assertIn('DialogResult.Yes', section)
        self.assertNotIn('BatchProcessor.RunBatch', section)
        self.assertIn('StartApprovedBatch(snapshot, opts, compat)', section)
