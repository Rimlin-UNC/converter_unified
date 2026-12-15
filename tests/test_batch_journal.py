import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import converter_unified as cu
from batch_journal import BatchJournal, fingerprint

SCRIPT = Path(cu.__file__).resolve()


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "исходник [1].txt"
        self.source.write_text("Original input", encoding="utf-8")
        self.path = self.root / "batch.cujob"
        self.task = ("file_md", False, self.source, 0., 0.)

    def run_batch(self, tasks=None, **kwargs):
        return cu.run_batch_tasks([self.task] if tasks is None else tasks,
                                  journal_path=self.path, use_cache=False,
                                  log_callback=lambda *_: None, **kwargs)

    def test_finished_job_is_reused_without_creating_duplicate_outputs(self):
        stats = self.run_batch()
        self.assertEqual(stats["success"], 1)
        self.assertTrue(stats["records"][0]["output_path"])
        self.assertGreater(stats["records"][0]["output_bytes"], 0)
        before = set(self.root.glob("*.md"))
        stats = self.run_batch([], resume=True)
        self.assertEqual(stats["journal_reused"], 1)
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["failed"], 0)
        self.assertEqual(set(self.root.glob("*.md")), before)
        self.assertEqual(stats["records"][0]["status"], "Из журнала")

    def test_changed_source_is_refused_without_touching_user_files(self):
        self.run_batch()
        self.source.write_text("Modified input", encoding="utf-8")
        before = set(self.root.iterdir())
        with self.assertRaisesRegex(ValueError, "Исходник изменён"):
            self.run_batch([], resume=True)
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(self.source.read_text(encoding="utf-8"), "Modified input")

    def test_modified_output_is_not_overwritten_and_task_is_repeated(self):
        stats = self.run_batch()
        output = Path(stats["records"][0]["output_path"])
        output.write_text("user edited output", encoding="utf-8")
        stats = self.run_batch([], resume=True)
        self.assertEqual(stats["journal_reused"], 0)
        self.assertEqual(stats["success"], 1)
        self.assertEqual(output.read_text(encoding="utf-8"), "user edited output")
        self.assertNotEqual(stats["records"][0]["output_path"], str(output))

    def test_deleted_output_is_repeated(self):
        stats = self.run_batch()
        Path(stats["records"][0]["output_path"]).unlink()
        stats = self.run_batch([], resume=True)
        self.assertEqual(stats["journal_reused"], 0)
        self.assertEqual(stats["success"], 1)

    def test_process_crash_preserves_checkpoint_and_releases_writer_lock(self):
        second = self.root / "second.txt"
        second.write_text("second input", encoding="utf-8")
        code = """
import os, sys
from pathlib import Path
import converter_unified as cu
from batch_journal import BatchJournal
original = BatchJournal.record
def crash_after_checkpoint(self, index, result, ok):
    original(self, index, result, ok)
    os._exit(17)
BatchJournal.record = crash_after_checkpoint
tasks = [('file_md', False, Path(p), 0., 0.) for p in sys.argv[2:]]
cu.run_batch_tasks(tasks, journal_path=sys.argv[1], threads=1,
                   use_cache=False, log_callback=lambda *_: None)
"""
        run = subprocess.run([sys.executable, "-c", code, str(self.path),
                              str(self.source), str(second)], cwd=SCRIPT.parent,
                             capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(run.returncode, 17, run.stdout + run.stderr)
        stats = self.run_batch([], resume=True)
        self.assertEqual(stats["success"], 2)
        self.assertEqual(stats["journal_reused"], 1)
        self.assertTrue(json.loads(self.path.read_text(encoding="utf-8"))["finished"])

    def test_existing_journal_is_never_overwritten_by_new_job(self):
        self.path.write_text("private data", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.run_batch()
        self.assertEqual(self.path.read_text(encoding="utf-8"), "private data")

    def test_writer_lock_prevents_two_runs(self):
        with BatchJournal(self.path):
            with self.assertRaises(RuntimeError):
                with BatchJournal(self.path):
                    self.fail("Second writer acquired a lock")
        with BatchJournal(self.path):
            pass  # The lock file remains, but OS lock has been released.

    def test_pending_job_after_interruption_can_resume(self):
        event = threading.Event()
        event.set()
        stats = self.run_batch(cancel_event=event)
        self.assertTrue(stats["cancelled"])
        self.assertEqual(stats["success"], 0)
        stats = self.run_batch([], resume=True)
        self.assertEqual(stats["success"], 1)
        self.assertTrue(json.loads(self.path.read_text(encoding="utf-8"))["finished"])

    def test_corrupt_or_wrong_version_journal_is_refused(self):
        self.path.write_text("not JSON", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_batch([], resume=True)
        self.path.unlink()
        self.run_batch()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["app_version"] = "0.0.0"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Версия"):
            self.run_batch([], resume=True)

    def test_initial_write_failure_prevents_conversion(self):
        with patch.object(BatchJournal, "_write", side_effect=OSError("disk full")), \
             patch.object(cu, "process_single_task") as process:
            with self.assertRaises(OSError):
                self.run_batch()
        process.assert_not_called()

    def test_checkpoint_write_failure_is_not_silently_successful(self):
        original = BatchJournal._write
        calls = []
        def fail_second(journal):
            calls.append(1)
            if len(calls) > 1:
                raise OSError("disk full")
            return original(journal)
        with patch.object(BatchJournal, "_write", fail_second):
            with self.assertRaises(OSError):
                self.run_batch()
        self.assertFalse(json.loads(self.path.read_text(encoding="utf-8"))["finished"])

    def test_journal_extension_cannot_be_confused_with_document_output(self):
        with self.assertRaises(ValueError):
            BatchJournal(self.source)
        self.assertEqual(self.source.read_text(encoding="utf-8"), "Original input")

    def test_report_cannot_replace_journal_or_source(self):
        for path in (self.path, self.source):
            with self.assertRaises(ValueError):
                self.run_batch(report_path=path)
            if self.path.exists():
                self.path.unlink()
        self.assertEqual(self.source.read_text(encoding="utf-8"), "Original input")

    def test_resume_report_cannot_replace_reused_output(self):
        stats = self.run_batch()
        output = Path(stats["records"][0]["output_path"])
        before = output.read_bytes()
        with self.assertRaises(ValueError):
            self.run_batch([], resume=True, report_path=output)
        self.assertEqual(output.read_bytes(), before)

    def test_malformed_saved_parameters_are_rejected(self):
        self.run_batch()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data["params"]["threads"] = "run arbitrary code"
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_batch([], resume=True)

    def test_cli_journal_and_resume(self):
        run = subprocess.run([sys.executable, str(SCRIPT), "--auto", "--mode", "md",
                              "--no-cache", "--journal", str(self.path), str(self.source)],
                             cwd=self.root, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        run = subprocess.run([sys.executable, str(SCRIPT), "--resume-job", str(self.path)],
                             cwd=self.root, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("[ЖУРНАЛ]", run.stdout)
        self.assertEqual(len(list(self.root.glob("*.md"))), 1)

    def test_cli_rejects_unsupported_mode_or_missing_journal(self):
        for args in (("--auto", "--mode", "compress", "--journal", str(self.path), str(self.source)),
                     ("--resume-job", str(self.path))):
            run = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root,
                                 capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertNotEqual(run.returncode, 0)


if __name__ == "__main__":
    unittest.main()


class OfficeJournalTests(unittest.TestCase):
    def test_real_office_output_resume_and_same_size_edit(self):
        import pymupdf
        for task_type in ('pdf_docx', 'pdf_xlsx'):
            with self.subTest(task_type=task_type), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                source, journal = root / 'input.pdf', root / 'job.cujob'
                with pymupdf.open() as doc:
                    doc.new_page().insert_text((30, 30), 'Invoice 123 amount 42.50 EUR')
                    doc.save(source)
                original = source.read_bytes()
                stats = cu.run_batch_tasks([(task_type, None, source, 0., 0.)], journal_path=journal,
                    use_cache=False, log_callback=lambda *_: None)
                self.assertEqual(stats['success'], 1)
                output = Path(stats['records'][0]['output_path'])
                reused = cu.run_batch_tasks([], journal_path=journal, resume=True, log_callback=lambda *_: None)
                self.assertEqual(reused['journal_reused'], 1)
                edited = bytearray(output.read_bytes())
                edited[-1] ^= 1
                output.write_bytes(edited)
                repeated = cu.run_batch_tasks([], journal_path=journal, resume=True, log_callback=lambda *_: None)
                self.assertEqual(repeated['journal_reused'], 0)
                self.assertEqual(repeated['success'], 1)
                self.assertNotEqual(repeated['records'][0]['output_path'], str(output.resolve()))
                self.assertEqual(output.read_bytes(), edited)
                self.assertEqual(source.read_bytes(), original)
