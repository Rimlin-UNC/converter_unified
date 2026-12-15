"""Process boundary for Python Word COM. No shell and no global WINWORD kill.

The parent alone owns a Windows kill-on-close job. The worker is assigned before
COM activation and must register its fresh Word PID before opening any document.
"""
import ctypes
from ctypes import wintypes
import multiprocessing
import os
from pathlib import Path
import tempfile
import time

DEFAULT_WORD_TIMEOUT = 180.0


class WindowsJob:
    """Own exactly the processes assigned to this job, retaining their handles."""
    def __init__(self):
        if os.name != "nt":
            raise OSError("Windows Job Objects require Windows")
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        self.api.CreateJobObjectW.restype = wintypes.HANDLE
        self.api.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                    ctypes.c_void_p, wintypes.DWORD]
        self.api.SetInformationJobObject.restype = wintypes.BOOL
        self.api.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.api.AssignProcessToJobObject.restype = wintypes.BOOL
        self.api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.api.OpenProcess.restype = wintypes.HANDLE
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.CloseHandle.restype = wintypes.BOOL
        self.handle = self.api.CreateJobObjectW(None, None)  # Not inheritable.
        self.processes = []
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())

        class Basic(ctypes.Structure):
            _fields_ = [("ProcessTime", ctypes.c_int64), ("JobTime", ctypes.c_int64),
                        ("Flags", wintypes.DWORD), ("MinWorkingSet", ctypes.c_size_t),
                        ("MaxWorkingSet", ctypes.c_size_t), ("ActiveLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("Priority", wintypes.DWORD),
                        ("Scheduling", wintypes.DWORD)]

        class Io(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in (
                "ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", Io), ("ProcessMemory", ctypes.c_size_t),
                        ("JobMemory", ctypes.c_size_t), ("PeakProcess", ctypes.c_size_t),
                        ("PeakJob", ctypes.c_size_t)]

        limits = Extended()
        limits.Basic.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def assign(self, pid):
        handle = self.api.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if not self.api.AssignProcessToJobObject(self.handle, handle):
            error = ctypes.WinError(ctypes.get_last_error())
            self.api.CloseHandle(handle)
            raise error
        self.processes.append(handle)  # Keep the process identity, not just its PID.

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None
        for handle in self.processes:
            self.api.CloseHandle(handle)
        self.processes.clear()


def windows_process_ids():
    api = ctypes.WinDLL("psapi", use_last_error=True)
    api.EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD,
                                 ctypes.POINTER(wintypes.DWORD)]
    api.EnumProcesses.restype = wintypes.BOOL
    count = 1024
    while True:
        pids = (wintypes.DWORD * count)()
        used = wintypes.DWORD()
        if not api.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(used)):
            raise ctypes.WinError(ctypes.get_last_error())
        if used.value < ctypes.sizeof(pids):
            return set(pids[:used.value // ctypes.sizeof(wintypes.DWORD)])
        count *= 2


def _word_worker(connection, source, output, retries, use_export, operation="pdf"):
    """Only invoked in a spawned process, including frozen Python executables."""
    try:
        if connection.recv() != "start":
            return
        import converter_unified as cu
        _, pythoncom = cu._ensure_win32com()
        if pythoncom is None:
            raise RuntimeError("Нужны Windows, pywin32 и Microsoft Word")
        pythoncom.CoInitialize()
        try:
            def claim(word):
                user32 = ctypes.WinDLL("user32", use_last_error=True)
                user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
                user32.GetWindowThreadProcessId.restype = wintypes.DWORD
                pid = wintypes.DWORD()
                if not user32.GetWindowThreadProcessId(int(word.Hwnd), ctypes.byref(pid)) or not pid.value:
                    raise RuntimeError("Не удалось определить владельца экземпляра Word")
                connection.send(("claim", pid.value))
                if connection.recv() != "owned":
                    raise RuntimeError("Безопасное владение экземпляром Word не подтверждено")
            if operation == "text":
                Path(output).write_text(_extract_word_text_in_process(cu, source, claim), encoding="utf-8")
            else:
                from excel_export import EXCEL_EXTENSIONS, export_excel_pdf
                if Path(source).suffix.lower() in EXCEL_EXTENSIONS:
                    wc, _ = cu._ensure_win32com()
                    export_excel_pdf(wc.client, source, output, claim)
                else:
                    cu._convert_word_to_pdf_in_process(source, output, retries, use_export, claim_word=claim)
        finally:
            pythoncom.CoUninitialize()
        connection.send(("ok", ""))
    except BaseException as exc:
        try:
            connection.send(("error", str(exc)))
        except (OSError, EOFError):
            pass
    finally:
        connection.close()



def _extract_word_text_in_process(cu, source, claim):
    wc, _ = cu._ensure_win32com()
    word = doc = None
    try:
        word = wc.client.DispatchEx(cu.WORD_COM_APP_EX)
        try:
            claim(word)
        except BaseException:
            word = None  # Never Quit an unconfirmed instance.
            raise
        word.Visible = False
        word.DisplayAlerts = 0
        word.AutomationSecurity = cu.WORD_AUTOMATION_SECURITY
        doc = word.Documents.Open(str(Path(source).resolve()), ReadOnly=True,
                                  AddToRecentFiles=False, Visible=False)
        if doc is None:
            raise RuntimeError("Word не открыл документ")
        return str(doc.Content.Text)
    finally:
        if doc is not None:
            try:
                doc.Close(False)
            except Exception:
                pass
        if word is not None:
            word.Quit()


def extract_word_text_supervised(source, timeout=DEFAULT_WORD_TIMEOUT, cancel_event=None):
    if os.name != "nt":
        raise RuntimeError("Извлечение текста Word требует Windows и Microsoft Word")
    source = Path(source).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    with tempfile.TemporaryDirectory(prefix=".cu_word_text_") as directory:
        output = Path(directory) / "result.txt"
        supervise_worker(_word_worker, (str(source), str(output), 1, False, "text"),
                         timeout, cancel_event, WindowsJob, windows_process_ids())
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Извлечение текста Word отменено")
        return output.read_text(encoding="utf-8")

def supervise_worker(target, args, timeout, cancel_event=None, job_factory=None,
                     existing_pids=()):
    """Bound worker lifetime. Generic target permits real subprocess tests on Linux.

    A production Word call always supplies WindowsJob. A rejected ownership claim
    never triggers a process-name kill or termination of an unowned Word process.
    """
    if not 0 < timeout <= 86400:
        raise ValueError("Тайм-аут Word должен быть от 0 до 86400 секунд (не включая 0)")
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Обработка Word отменена")
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=target, args=(child, *args), daemon=True)
    job = None
    started = False
    deadline = time.monotonic() + timeout
    result = None
    claimed = set()
    pipe_closed = False
    try:
        if job_factory is not None:
            job = job_factory()
        process.start()
        started = True
        child.close()
        if job is not None:
            job.assign(process.pid)
        parent.send("start")
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Обработка Word отменена")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Word превысил тайм-аут {timeout:g} с")
            try:
                ready = not pipe_closed and parent.poll(min(0.05, remaining))
            except (OSError, EOFError):
                # Windows PeekNamedPipe may raise ERROR_BROKEN_PIPE after a
                # successful final message, unlike the POSIX EOF-ready behavior.
                pipe_closed = True
                ready = False
            if ready:
                try:
                    kind, payload = parent.recv()
                except (OSError, EOFError):
                    pipe_closed = True
                    if result is None:
                        result = ("error", "Рабочий процесс Word завершился без результата")
                else:
                    if kind == "claim":
                        if (job is None or not isinstance(payload, int) or payload <= 0
                                or payload in existing_pids or payload in claimed):
                            raise RuntimeError("Отказ: экземпляр Word не принадлежит этому заданию")
                        job.assign(payload)
                        claimed.add(payload)
                        parent.send("owned")
                    elif kind in ("ok", "error"):
                        result = (kind, payload)
                    else:
                        raise RuntimeError("Некорректный ответ процесса Word")
            if pipe_closed and process.is_alive():
                time.sleep(min(0.01, remaining))
            if not process.is_alive():
                # Drain its final message on the next iteration if still buffered.
                if result is None and not pipe_closed:
                    try:
                        if parent.poll():
                            continue
                    except (OSError, EOFError):
                        pipe_closed = True
                break
        process.join(timeout=0.1)
        if result is None or result[0] != "ok" or process.exitcode != 0:
            raise RuntimeError(result[1] if result else "Рабочий процесс Word аварийно завершён")
    finally:
        # Closing the parent's only job handle also kills an owned Word if COM cleanup hangs.
        if job is not None:
            job.close()
        if started:
            if process.is_alive():
                process.terminate()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
            if not process.is_alive():
                process.close()
        child.close()
        parent.close()


def convert_word_supervised(source, output, retries=3, use_export=False,
                            timeout=DEFAULT_WORD_TIMEOUT, cancel_event=None):
    if os.name != "nt":
        raise RuntimeError("Экспорт Word → PDF требует Windows и Microsoft Word")
    source, output = Path(source).resolve(), Path(output).resolve()
    if source == output:
        raise ValueError("Нельзя записывать PDF поверх исходника")
    if not source.is_file():
        raise FileNotFoundError(source)
    from result_validation import validate_output
    # Only the parent publishes the validated result, on the destination volume.
    with tempfile.TemporaryDirectory(prefix=".cu_word_", dir=output.parent) as directory:
        staging = Path(directory) / "result.pdf"
        supervise_worker(_word_worker, (str(source), str(staging), retries, use_export),
                         timeout, cancel_event, WindowsJob, windows_process_ids())
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Обработка Word отменена")
        validate_output(staging)
        os.replace(staging, output)
    return True
