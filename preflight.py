"""Small, bounded pre-run checks for the Python GUI; no PDF/OCR inference."""
from pathlib import Path
import shutil
import tempfile


def build_preflight(files, mode, output_dir=None, word_mode=None, cancel_event=None):
    """Return errors/warnings and the actual destination policy.

    Write probes are removed immediately. Missing output folders are not created.
    Free space is reported, not presented as an estimate of conversion needs.
    """
    files = [Path(p) for p in files]
    errors, warnings = [], []
    image_mode = mode in ("image-compress", "image-convert")
    if output_dir and not image_mode:
        errors.append("В Python GUI выбранная папка вывода поддерживается только для JPEG/PNG. "
                      "Очистите поле: в этом режиме результат сохраняется рядом с исходником.")
    destinations = {Path(output_dir).resolve()} if output_dir and image_mode else {
        p.resolve().parent for p in files
    }
    for source in files:
        if cancel_event is not None and cancel_event.is_set():
            return {"errors": ["Проверка отменена"]}
        try:
            with source.open("rb") as handle:
                handle.read(1)
        except OSError as exc:
            errors.append(f"Невозможно прочитать {source.name}: {exc}")
    disk_info = []
    for target in sorted(destinations):
        if cancel_event is not None and cancel_event.is_set():
            return {"errors": ["Проверка отменена"]}
        probe = target
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        try:
            if not probe.is_dir():
                raise OSError("Путь назначения не является папкой")
            with tempfile.TemporaryFile(prefix=".cu_probe_", dir=probe) as handle:
                handle.write(b"probe")
                handle.flush()
            free = shutil.disk_usage(probe).free
            disk_info.append((str(target), free))
            if free < 512 * 1024 * 1024:
                warnings.append(f"Мало места: {target} ({free // (1024 * 1024)} МБ).")
        except OSError as exc:
            errors.append(f"Папка назначения недоступна: {target}: {exc}")
    if mode == "pdf" or (mode == "word" and word_mode == "scan"):
        warnings.append("Режим скана растеризует страницы: поиск по тексту, "
                        "редактирование и интерактивные элементы могут быть потеряны.")
    if mode in ("pdfdocx", "pdfxlsx"):
        warnings.append("Извлечение приблизительное: изображения и сложная вёрстка "
                        "могут быть утрачены. Текст, числа и строки таблиц нужно сверить.")
    return {"errors": errors, "warnings": warnings, "destinations": disk_info,
            "count": len(files)}


def format_preflight(plan):
    lines = [f"Файлов к обработке: {plan['count']}", "Оригиналы не перезаписываются."]
    lines += [f"Назначение: {path}\nСвободно: {free // (1024 * 1024)} МБ"
              for path, free in plan["destinations"][:8]]
    if len(plan["destinations"]) > 8:
        lines.append(f"И ещё папок: {len(plan['destinations']) - 8}")
    lines += plan["warnings"]
    lines.append("Свободное место не является оценкой размера результата; нужны также временные файлы.")
    return "\n\n".join(lines)


def build_resume_preflight(data, cancel_event=None):
    """Check recorded tasks, not current GUI fields or one inferred batch mode."""
    tasks = [item["task"] for item in data["items"]]
    plan = build_preflight([task[2] for task in tasks], "md", cancel_event=cancel_event)
    if plan["errors"]:
        return plan
    if any(task[0] == "pdf_scan" or
           (task[0] == "word_pdf" and task[1] == "scan") for task in tasks):
        plan["warnings"].append("Сохранённое задание содержит режим скана: страницы растеризуются; "
                                "поиск, редактирование и интерактивные элементы могут быть потеряны.")
    params = data["params"]
    plan["warnings"].append(
        f"Параметры задания: DPI={params['dpi']}, JPEG={params['quality']}, "
        f"OCR={params['ocr_engine']} ({params['ocr_lang']}).")
    plan["warnings"].append("Журнал не сохраняет копии OCR-моделей и базы исправлений. "
                            "Их изменение может изменить повторный результат.")
    return plan
