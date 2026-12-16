"""Build wiring checks only. SAF/lifecycle behavior requires an Android device."""
from pathlib import Path
import unittest

BASE = Path(__file__).resolve().parents[1] / 'android/app/src/main/java/com/rimlin/converterunified'


class AndroidPreflightContracts(unittest.TestCase):
    def test_confirmation_separates_preflight_from_actual_conversion(self):
        source = (BASE / 'MainActivity.kt').read_text(encoding='utf-8')
        section = source[source.index('private fun startProcessing()'):source.index('private fun beginProcessing(')]
        self.assertIn('AndroidPreflight.inspect', section)
        self.assertIn('.setPositiveButton("Начать")', section)
        self.assertNotIn('ConversionEngine(', section)
        self.assertNotIn('saveGenerated(', section)
        self.assertIn('val outputTree = outputTreeUri', section)

    def test_only_created_probe_uri_is_deleted_even_on_write_failure(self):
        source = (BASE / 'DocumentIO.kt').read_text(encoding='utf-8')
        section = source[source.index('fun probeDestination('):source.index('private fun saveToTree(')]
        self.assertIn('UUID.randomUUID()', section)
        self.assertIn('MediaStore.MediaColumns.IS_PENDING, 1', section)
        self.assertIn('DestinationProbe.verify(name, isCancelled', section)
        self.assertIn('DocumentsContract.deleteDocument(resolver, uri)', section)
        self.assertIn('resolver.delete(uri, null, null)', section)
        policy = (BASE / 'DestinationProbe.kt').read_text(encoding='utf-8')
        self.assertIn('finally', policy)
        self.assertIn('if (!deleted)', policy)

    def test_batch_uses_confirmed_destination_instead_of_live_form(self):
        source = (BASE / 'MainActivity.kt').read_text(encoding='utf-8')
        section = source[source.index('private fun beginProcessing('):source.index('private fun currentSettings()')]
        self.assertNotIn('outputTreeUri', section)
        self.assertIn('saveGenerated(it, outputTree)', section)
