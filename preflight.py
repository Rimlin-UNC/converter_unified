"""Small, bounded pre-run checks for the Python GUI; no PDF/OCR inference."""
from pathlib import Path
import shutil
import tempfile
import time


def build_preflight(files, mode, output_dir=None, word_mode=None, cancel_event=None,
                    metadata_limit=32, metadata_bytes=32 * 1024 * 1024, metadata_seconds=2.0):
    """Return errors/warnings and the actual destination policy.

    Write probes are removed immediately. Missing output folders are not created.
    Free space is reported, not presented as an estimate of conversion needs.
    """
    files = [Path(p) for p in files]
    errors, warnings = [], []
    image_mode = mode in ("image-compress", "image-convert")
    if mode == "word":
        from excel_export import EXCEL_EXTENSIONS
        if any(p.suffix.lower() in EXCEL_EXTENSIONS for p in files):
            warnings.append("Excel требует настольный Microsoft Excel: используются сохранённые области печати, "
                            "скрытые листы не печатаются, внешние ссылки не обновляются. "
                            "Формулы не пересчитываются: перед конвертацией сохраните актуальные значения в Excel. "
                            "Сверьте страницы и числа в PDF.")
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
    # Metadata only: no page rendering, OCR, signature cryptography or file writes.
    # Budget is checked between opens; a blocked filesystem/parser call is not interruptible.
    deadline = time.monotonic() + metadata_seconds
    examined = consumed = 0
    for source in files:
        if source.suffix.lower() != ".pdf" or not source.is_file():
            continue
        if cancel_event is not None and cancel_event.is_set():
            return {"errors": ["Проверка отменена"]}
        try:
            size = source.stat().st_size
            if examined >= metadata_limit or consumed + size > metadata_bytes or time.monotonic() >= deadline:
                warnings.append("Анализ PDF ограничен бюджетом файлов/байт/времени; остальные документы не проверены.")
                break
            examined += 1
            consumed += size
            import pymupdf
            with pymupdf.open(source) as document:
                if document.needs_pass:
                    errors.append(f"{source.name}: PDF требует пароль; этот запуск не сможет его обработать.")
                    continue
                if not document.page_count:
                    errors.append(f"{source.name}: PDF не содержит страниц.")
                if document.get_sigflags() > 0:
                    warnings.append(f"{source.name}: обнаружены поля подписи. Подлинность не проверялась; производная копия не сохраняет действительность подписи.")
                if document.is_repaired:
                    warnings.append(f"{source.name}: структура PDF восстановлена парсером; проверьте результат вручную.")
                if document.is_encrypted:
                    warnings.append(f"{source.name}: PDF зашифрован; ограничения доступа могут препятствовать обработке.")
                if mode == "compress" and (document.get_sigflags() > 0 or document.is_repaired):
                    errors.append(f"{source.name}: сжатие подписанного/восстановленного PDF запрещено.")
            if mode == "compress" and source.with_stem(source.stem + "_сжатый").exists():
                warnings.append(f"{source.name}: сжатая копия уже существует: обычное сжатие её пропустит; с журналом используется новое уникальное имя.")
        except Exception as exc:
            errors.append(f"Не удалось проверить PDF {source.name}: {exc}")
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
    try:
        temporary_free = shutil.disk_usage(tempfile.gettempdir()).free
        warnings.append(f"Системная временная папка: свободно {temporary_free // (1024 * 1024)} МБ. Это не оценка потребности.")
        if temporary_free < 512 * 1024 * 1024:
            warnings.append("Мало места в системной временной папке; обработка может завершиться ошибкой.")
    except OSError as exc:
        warnings.append(f"Свободное место временной папки не проверено: {exc}")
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
    plan = build_preflight([task[2] for task in tasks if task[0] not in ("image", "pdf_split", "pdf_merge")], "md", cancel_event=cancel_event)
    plan["count"] = len(tasks)
    if plan["errors"]:
        return plan
    image_tasks = [task for task in tasks if task[0] == "image"]
    if image_tasks:
        from image_job import validate_spec
        directories = {}
        for index, task in enumerate(image_tasks):
            spec = validate_spec(task[1])
            if index < 8:
                plan['warnings'].append(f"JPEG/PNG: {spec['mode']} → {spec['output_format']}, качество {spec['quality']}, "
                    f"resize={spec['resize']}, watermark={'текст' if spec['watermark'] else 'нет'}, "
                    f"старт={spec['start_number']}, индекс={spec['sequence_index']}.")
            target = spec['output_dir']
            directories.setdefault(target, []).append(task[2])
        for target, sources in directories.items():
            extra = build_preflight(sources, "image-convert", target, cancel_event=cancel_event)
            plan['errors'].extend(extra['errors'])
            if not extra['errors']:
                plan['warnings'].extend(extra['warnings'])
                plan['destinations'].extend(pair for pair in extra['destinations'] if pair not in plan['destinations'])
        plan['warnings'].append("JPEG/PNG: будут использованы сохранённые параметры, папки и номера последовательности, не текущая форма.")
    for task in tasks:
        if task[0] == 'pdf_merge':
            from pdf_job import validate_merge_spec
            spec = validate_merge_spec(task[1])
            extra = build_preflight(spec['inputs'], 'image-convert', str(Path(spec['output_path']).parent),
                                    cancel_event=cancel_event)
            plan['errors'].extend(extra['errors'])
            if not extra['errors']:
                plan['destinations'].extend(pair for pair in extra['destinations'] if pair not in plan['destinations'])
                plan['warnings'].extend(extra['warnings'])
            plan['warnings'].append(f"Merge: {len(spec['inputs'])} входов, используется сохранённый порядок; результат получает уникальное имя.")
        if task[0] == 'pdf_split':
            from pdf_job import validate_split_spec
            spec = validate_split_spec(task[1])
            target = spec['output_dir'] or str(Path(task[2]).parent / (Path(task[2]).stem + '_части'))
            extra = build_preflight([task[2]], 'image-convert', target, cancel_event=cancel_event)
            plan['errors'].extend(extra['errors'])
            if not extra['errors']:
                plan['destinations'].extend(pair for pair in extra['destinations'] if pair not in plan['destinations'])
                plan['warnings'].extend(extra['warnings'])
            plan['warnings'].append('Split: проверяется каждая часть; повтор создаёт уникальные имена, не заменяя прежние файлы.')
    if any(task[0] == "pdf_scan" or
           (task[0] == "word_pdf" and task[1] == "scan") for task in tasks):
        plan["warnings"].append("Сохранённое задание содержит режим скана: страницы растеризуются; "
                                "поиск, редактирование и интерактивные элементы могут быть потеряны.")
    if any(task[0] in ("pdf_docx", "pdf_xlsx") for task in tasks):
        plan["warnings"].append("PDF → Office: извлечение приблизительное; текст, числа и вёрстку нужно сверить с оригиналом.")
    params = data["params"]
    plan["warnings"].append(
        f"Параметры задания: DPI={params['dpi']}, JPEG={params['quality']}, "
        f"OCR={params['ocr_engine']} ({params['ocr_lang']}).")
    plan["warnings"].append("Журнал не сохраняет копии OCR-моделей и базы исправлений. "
                            "Их изменение может изменить повторный результат.")
    return plan
