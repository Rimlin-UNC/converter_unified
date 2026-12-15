from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import pymupdf
from PIL import Image

import converter_unified as cu
from trial_conversion import build_trial


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def pdf(self, name="source.pdf"):
        path = self.root / name
        with pymupdf.open() as document:
            for i in range(2):
                document.new_page().insert_text((72, 72), f"Trial text page {i + 1} 2026")
            document.save(path)
        return path

    def test_real_pdf_trial_uses_first_page_preserves_original_and_cleans_up(self):
        source = self.pdf("first_page.pdf")
        original = source.read_bytes()
        before = set(self.root.iterdir())
        with patch.object(cu, "save_to_cache", side_effect=AssertionError("trial must not cache")):
            trial = build_trial(source, {"mode": "pdf", "dpi": 72, "quality": 60})
        directory = Path(trial.workspace.name)
        self.assertIn("первая страница из 2", trial.note)
        self.assertTrue(trial.source_image.is_file())
        self.assertTrue(trial.output_image.is_file())
        self.assertGreater(trial.output_bytes, 0)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(set(self.root.iterdir()), before)
        trial.cleanup()
        self.assertFalse(directory.exists())

    def test_markdown_trial_excludes_second_page_and_never_trains(self):
        source = self.pdf()
        with patch.object(cu, "auto_learn_from_source", side_effect=AssertionError("trial must not train")):
            trial = build_trial(source, {"mode": "md", "clean_regex": False})
        self.addCleanup(trial.cleanup)
        self.assertIn("page 1", trial.text)
        self.assertNotIn("page 2", trial.text)
        self.assertFalse(source.with_suffix(".md").exists())

    def test_office_trial_displays_text_not_layout(self):
        for mode in ("pdfdocx", "pdfxlsx"):
            trial = build_trial(self.pdf() if mode == "pdfdocx" else self.root / "source.pdf", {"mode": mode})
            self.addCleanup(trial.cleanup)
            self.assertIn("2026", trial.text)
            self.assertIn("НЕ вёрстка", trial.note)

    def test_image_trial_handles_before_filename_without_overwriting_sample(self):
        source = self.root / "before.png"
        with Image.new("RGB", (100, 80), "white") as image:
            image.save(source)
        original = source.read_bytes()
        trial = build_trial(source, {"mode": "image-convert", "image_format": "jpeg", "image_quality": 80,
                                     "image_resize": {"percent": 50}})
        self.addCleanup(trial.cleanup)
        self.assertEqual(source.read_bytes(), original)
        with Image.open(trial.output_image) as image:
            self.assertEqual(image.size, (50, 40))
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_cancel_before_conversion_and_corrupt_input(self):
        event = threading.Event()
        event.set()
        with self.assertRaises(InterruptedError):
            build_trial(self.pdf(), {"mode": "pdf"}, event)
        bad = self.root / "bad.pdf"
        bad.write_bytes(b"not pdf")
        with self.assertRaises(Exception):
            build_trial(bad, {"mode": "pdf"})
        self.assertEqual(bad.read_bytes(), b"not pdf")

    def test_pdf_compression_trial_leaves_no_outputs_near_source(self):
        source = self.pdf()
        trial = build_trial(source, {"mode": "compress"})
        self.addCleanup(trial.cleanup)
        self.assertEqual(list(self.root.iterdir()), [source])
        self.assertGreater(trial.output_bytes, 0)


if __name__ == "__main__":
    unittest.main()
