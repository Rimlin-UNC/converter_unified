"""Real spawned workers, not a thread timeout pretending to interrupt COM."""
import multiprocessing
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from word_supervisor import supervise_worker


def worker_ok(pipe, marker=None):
    if pipe.recv() == "start":
        if marker:
            Path(marker).write_text(str(os.getpid()), encoding="utf-8")
        pipe.send(("ok", ""))
    pipe.close()


def worker_hang(pipe, marker):
    pipe.recv()
    Path(marker).write_text(str(os.getpid()), encoding="utf-8")
    time.sleep(60)


def worker_error(pipe):
    pipe.recv()
    pipe.send(("error", "synthetic COM error"))
    pipe.close()


def worker_crash(pipe):
    pipe.recv()
    os._exit(13)


def worker_unowned(pipe, pid):
    pipe.recv()
    pipe.send(("claim", pid))
    pipe.recv()


class RecordingJob:
    def __init__(self):
        self.assigned = []
        self.closed = False

    def assign(self, pid):
        self.assigned.append(pid)

    def close(self):
        self.closed = True


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.marker = str(Path(self.temp.name) / "pid.txt")

    def assert_no_worker(self):
        if Path(self.marker).exists():
            pid = int(Path(self.marker).read_text(encoding="utf-8"))
            self.assertNotIn(pid, [p.pid for p in multiprocessing.active_children()])

    def test_success_runs_in_another_process_and_closes_job(self):
        job = RecordingJob()
        supervise_worker(worker_ok, (self.marker,), 10, job_factory=lambda: job)
        self.assertNotEqual(int(Path(self.marker).read_text(encoding="utf-8")), os.getpid())
        self.assertEqual(len(job.assigned), 1)
        self.assertTrue(job.closed)
        self.assert_no_worker()

    def test_timeout_terminates_hung_process(self):
        start = time.monotonic()
        with self.assertRaises(TimeoutError):
            supervise_worker(worker_hang, (self.marker,), 0.8)
        self.assertLess(time.monotonic() - start, 6)
        self.assert_no_worker()

    def test_running_cancel_terminates_process(self):
        cancel = threading.Event()
        timer = threading.Timer(0.8, cancel.set)
        timer.start()
        try:
            with self.assertRaises(InterruptedError):
                supervise_worker(worker_hang, (self.marker,), 10, cancel)
        finally:
            timer.cancel()
            timer.join()
        self.assert_no_worker()

    def test_pre_cancel_never_starts_worker(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(InterruptedError):
            supervise_worker(worker_ok, (self.marker,), 10, cancel)
        self.assertFalse(Path(self.marker).exists())

    def test_child_errors_and_crashes_are_not_success(self):
        with self.assertRaisesRegex(RuntimeError, "synthetic COM error"):
            supervise_worker(worker_error, (), 10)
        with self.assertRaises(RuntimeError):
            supervise_worker(worker_crash, (), 10)

    def test_preexisting_process_is_never_assigned_to_job(self):
        job = RecordingJob()
        with self.assertRaisesRegex(RuntimeError, "не принадлежит"):
            supervise_worker(worker_unowned, (os.getpid(),), 10,
                             job_factory=lambda: job, existing_pids={os.getpid()})
        self.assertNotIn(os.getpid(), job.assigned)
        self.assertTrue(job.closed)

    def test_job_assignment_failure_is_fail_closed(self):
        job = RecordingJob()
        with patch.object(job, "assign", side_effect=OSError("denied")):
            with self.assertRaises(OSError):
                supervise_worker(worker_ok, (self.marker,), 10, job_factory=lambda: job)
        self.assertFalse(Path(self.marker).exists())
        self.assertTrue(job.closed)

    def test_invalid_timeout(self):
        for timeout in (0, -1, float("nan"), 86401):
            with self.assertRaises(ValueError):
                supervise_worker(worker_ok, (), timeout)

    def test_public_conversion_uses_supervisor(self):
        import converter_unified as cu
        with patch("word_supervisor.convert_word_supervised", return_value=True) as run:
            self.assertTrue(cu.convert_word_to_pdf("source.docx", "output.pdf", timeout=23))
        self.assertEqual(run.call_args.args[-2], 23)

    def test_rejected_word_ownership_never_opens_or_quits_user_word(self):
        import converter_unified as cu
        word = MagicMock()
        wc = MagicMock()
        wc.client.DispatchEx.return_value = word
        with patch.object(cu, "_ensure_win32com", return_value=(wc, object())):
            with self.assertRaisesRegex(RuntimeError, "not owned"):
                cu._convert_word_to_pdf_in_process(
                    "input.docx", "output.pdf", retries=1,
                    claim_word=MagicMock(side_effect=RuntimeError("not owned")))
        word.Documents.Open.assert_not_called()
        word.Quit.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows Job Objects integration")
class WindowsJobTests(unittest.TestCase):
    def test_real_job_allows_spawned_worker_and_cleans_up(self):
        from word_supervisor import WindowsJob, windows_process_ids
        self.assertIn(os.getpid(), windows_process_ids())
        supervise_worker(worker_ok, (), 15, job_factory=WindowsJob)

    def test_real_job_timeout(self):
        from word_supervisor import WindowsJob
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(TimeoutError):
                supervise_worker(worker_hang, (str(Path(directory) / "pid"),), 1,
                                 job_factory=WindowsJob)


@unittest.skipUnless(os.name == "nt" and os.environ.get("CONVERTER_TEST_WORD") == "1",
                     "Opt-in integration with installed Microsoft Word")
class RealWordTests(unittest.TestCase):
    def test_rtf_export_in_supervised_process_preserves_source(self):
        from word_supervisor import convert_word_supervised
        from result_validation import validate_output
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "Документ [1] & test.rtf"
            output = Path(directory) / "result.pdf"
            original = b"{\\rtf1\\ansi This is a supervised Word export.}"
            source.write_bytes(original)
            self.assertTrue(convert_word_supervised(source, output, retries=1, timeout=90))
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(validate_output(output, expected_pages=1), [])


if __name__ == "__main__":
    unittest.main()
