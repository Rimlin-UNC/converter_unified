"""Ordered per-file results for sequential GUI operations (not a job journal)."""
from pathlib import Path


def file_size(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


class OperationResults:
    def __init__(self, files):
        self.records = [{"file": str(Path(path).resolve()), "status": "Не обработано",
                         "input_bytes": file_size(path), "output_bytes": 0,
                         "output_path": "", "elapsed": 0.0,
                         "message": "Обработка не началась"} for path in files]

    def update(self, index, *, status, message, output_path=None, elapsed=0.0, warnings=()):
        self.records[index].update(status=status, message=message,
            output_path=str(Path(output_path).resolve()) if output_path else "",
            output_bytes=file_size(output_path) if output_path else 0,
            elapsed=elapsed, warnings=list(warnings))

    def finish(self, cancelled=False):
        for record in self.records:
            if record["status"] == "Не обработано":
                record.update(status="Отменено" if cancelled else "Ошибка",
                              message="Не обработано: отмена" if cancelled else "Обработка не выполнена")
        return self.records

    @property
    def success(self):
        return sum(record["status"] in ("Готово", "Проверить", "Пропущено") for record in self.records)
