"""Versioned JSON job journal. No pickle, commands, or automatic source deletion."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile

SCHEMA_VERSION = 1


def fingerprint(path):
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_parameters(params):
    for key in ("grayscale", "clean_regex", "use_cache", "no_preprocess", "smart_ocr",
                "learn_mode", "preprocess_tesseract", "auto_source"):
        if type(params.get(key)) is not bool:
            raise ValueError("Некорректный флаг задания: " + key)
    for key, low, high in (("dpi", 1, 9600), ("quality", 0, 100), ("threads", 1, 128)):
        if type(params.get(key)) is not int or not low <= params[key] <= high:
            raise ValueError("Некорректный числовой параметр: " + key)
    if params.get("ocr_engine") not in ("tesseract", "easyocr", "rapidocr"):
        raise ValueError("Некорректный OCR-движок")
    if not isinstance(params.get("ocr_lang"), str) or len(params["ocr_lang"]) > 100:
        raise ValueError("Некорректный язык OCR")
    if params.get("source_file") is not None and (
            not isinstance(params["source_file"], str) or not Path(params["source_file"]).is_absolute()):
        raise ValueError("Некорректный путь исходника обучения")
    if params.get("rules") is not None and not isinstance(params["rules"], (list, tuple)):
        raise ValueError("Некорректные правила обработки")


class BatchJournal:
    """One writer per journal, OS lock released even after a process crash.

    Pending tasks never receive inferred success; only matching input and output
    fingerprints permit reuse. A changed input is refused, not silently rerun.
    """
    def __init__(self, path):
        self.path = Path(path).resolve()
        if self.path.suffix.lower() != ".cujob":
            raise ValueError("Журнал задания должен иметь расширение .cujob")
        self.lock = None
        self.data = None

    def __enter__(self):
        self.lock = open(str(self.path) + ".lock", "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.lock.seek(0, os.SEEK_END)
                if not self.lock.tell():
                    self.lock.write(b"\0")
                    self.lock.flush()
                self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, BlockingIOError) as exc:
            self.lock.close()
            self.lock = None
            raise RuntimeError("Журнал уже используется или недоступен") from exc
        return self

    def __exit__(self, *_):
        if self.lock:
            self.lock.close()
            self.lock = None

    def _write(self):
        if self.lock is None:
            raise RuntimeError("Журнал не заблокирован")
        fd, name = tempfile.mkstemp(prefix=".cu_job_", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(self.data, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)

    def create(self, tasks, params, version):
        validate_parameters(params)
        if self.path.exists():
            raise FileExistsError("Журнал уже существует; используйте --resume-job")
        if any(Path(task[2]).resolve() in (self.path, Path(str(self.path) + ".lock")) for task in tasks):
            raise ValueError("Журнал не должен совпадать с исходником")
        items = []
        for task in tasks:
            if task[0] == "image":
                from image_job import validate_spec
                validate_spec(task[1])
            stored = list(task)
            stored[2] = str(Path(task[2]).resolve())
            items.append({"task": stored, "source_hash": fingerprint(stored[2]),
                          "state": "pending", "result": None})
        self.data = {"schema": SCHEMA_VERSION, "app_version": version,
                     "params": params, "items": items, "finished": False}
        self._write()  # Must succeed before any conversion is scheduled.

    def load(self, version):
        if self.path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Журнал слишком велик")
        with self.path.open(encoding="utf-8") as stream:
            data = json.load(stream)
        if not isinstance(data, dict) or data.get("schema") != SCHEMA_VERSION:
            raise ValueError("Неизвестная схема журнала")
        if data.get("app_version") != version:
            raise ValueError("Версия задания отличается от версии приложения; создайте новое задание")
        if not isinstance(data.get("params"), dict) or not isinstance(data.get("items"), list):
            raise ValueError("Повреждён журнал задания")
        validate_parameters(data["params"])
        for item in data["items"]:
            task = item.get("task") if isinstance(item, dict) else None
            if (not isinstance(task, list) or len(task) != 5 or task[0] not in
                    ("word_pdf", "pdf_scan", "pdf_md", "file_md", "pdf_docx", "pdf_xlsx", "pdf_compress", "image") or not isinstance(task[2], str)
                    or not Path(task[2]).is_absolute()):
                raise ValueError("Некорректная задача в журнале")
            if (any(type(v) not in (int, float) or not math.isfinite(v) for v in task[3:])
                    or (task[0] == "word_pdf" and task[1] not in
                        ("normal", "scan", "safe-flatten", "safe-asis", "safe-transparent"))
                    or (task[0] == "pdf_md" and type(task[1]) is not bool)
                    or (task[0] in ("pdf_docx", "pdf_xlsx", "pdf_compress") and
                        (task[1] is not None or task[3:] != [0, 0]))):
                raise ValueError("Некорректные параметры задачи в журнале")
            if task[0] == "image":
                from image_job import validate_spec
                validate_spec(task[1])
                if task[3:] != [0, 0]:
                    raise ValueError("Некорректные параметры изображения")
            if fingerprint(task[2]) != item.get("source_hash"):
                raise ValueError(f"Исходник изменён: {task[2]}; создайте новое задание")
        self.data = data
        return data

    def reusable(self, index):
        item = self.data["items"][index]
        result = item.get("result")
        if (item.get("state") == "no_output" and isinstance(result, dict)
                and item["task"][0] in ("pdf_compress", "image") and result.get("completion_reason") == "no_savings"
                and not result.get("output_path")):
            return True
        if item.get("state") != "success" or not isinstance(result, dict):
            return False
        try:
            return bool(result.get("output_hash") and
                        fingerprint(result["output_path"]) == result["output_hash"])
        except (OSError, KeyError, TypeError):
            return False

    def record(self, index, result, ok):
        item = self.data["items"][index]
        if fingerprint(item["task"][2]) != item["source_hash"]:
            raise ValueError("Исходник изменился во время выполнения; результат нельзя считать завершённым")
        result = dict(result)
        if ok and result.get("output_path"):
            result["output_hash"] = fingerprint(result["output_path"])
        state = "success" if ok and result.get("output_hash") else "failed"
        if (ok and item["task"][0] in ("pdf_compress", "image") and not result.get("output_path")
                and result.get("completion_reason") == "no_savings"):
            state = "no_output"
        item.update(state=state, result=result)
        self.data["finished"] = False
        self._write()

    def finish(self):
        self.data["finished"] = all(item["state"] in ("success", "no_output") for item in self.data["items"])
        self._write()
