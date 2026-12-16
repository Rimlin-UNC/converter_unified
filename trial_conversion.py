"""Disposable real conversions for one sample. Never publishes beside an input."""
from dataclasses import dataclass
from pathlib import Path
import shutil
import sqlite3
import tempfile
import xml.etree.ElementTree as ET
import zipfile


@dataclass
class TrialResult:
    workspace: object
    source_image: object
    output_image: object
    text: str
    note: str
    input_bytes: int
    output_bytes: int

    def cleanup(self):
        self.workspace.cleanup()


def _render(path, destination):
    from PIL import Image, ImageOps
    if path.suffix.lower() == ".pdf":
        import pymupdf
        with pymupdf.open(path) as document:
            page = document[0]
            scale = min(2., 1600 / max(page.rect.width, page.rect.height))
            page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).save(destination)
    else:
        with Image.open(path) as image:
            view = ImageOps.exif_transpose(image)
            view.thumbnail((1600, 1600))
            view.convert("RGB").save(destination)
    return destination


def build_trial(source, params, cancel_event=None):
    import converter_unified as cu
    from result_validation import validate_output
    source = Path(source)
    if not source.is_file() or source.stat().st_size > 30 * 1024 * 1024:
        raise ValueError("Для пробы выберите файл не более 30 МБ")
    mode = params["mode"]
    if mode not in ("word", "pdf", "md", "compress", "pdfdocx", "pdfxlsx", "image-compress", "image-convert"):
        raise ValueError("Проба этого режима не поддерживается")
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Проба отменена")
    workspace = tempfile.TemporaryDirectory(prefix="cu_trial_")
    root = Path(workspace.name)
    try:
        # A stable disposable source copy; even downstream converters only see this copy.
        (root / "input").mkdir()
        (root / "views").mkdir()
        sample = root / "input" / source.name
        shutil.copyfile(source, sample)
        note = "Проба одного файла целиком. Это не результат пакетной обработки."
        if sample.suffix.lower() == ".pdf":
            import pymupdf
            with pymupdf.open(sample) as original:
                if original.needs_pass or not original.page_count:
                    raise ValueError("PDF зашифрован или пуст")
                count = original.page_count
                page = pymupdf.open()
                try:
                    page.insert_pdf(original, from_page=0, to_page=0)
                    (root / "sample").mkdir()
                    first = root / "sample" / source.name
                    page.save(first)
                finally:
                    page.close()
            sample.unlink()
            sample = first
            note = f"Обработана только первая страница из {count}. Не оценка всего PDF; подпись исходника не переносится в пробу."
        source_image = None
        if sample.suffix.lower() in (".png", ".jpg", ".jpeg"):
            from PIL import Image
            with Image.open(sample) as image:
                if image.width * image.height > 40000000:
                    raise ValueError("Для пробы изображений действует предел 40 мегапикселей")
        if sample.suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg"):
            source_image = _render(sample, root / "views" / "before.png")
        output = None
        if mode in ("image-compress", "image-convert"):
            directory = root / "results"
            directory.mkdir()
            result = cu.process_image(sample,
                mode="compress" if mode == "image-compress" else "convert",
                output_format=params.get("image_format", "jpeg"), quality=params.get("image_quality", 85),
                output_dir=directory, cancel_event=cancel_event, resize=params.get("image_resize"),
                watermark=params.get("image_watermark"), name_template=params.get("image_name_template"),
                start_number=params.get("image_start_number", 1), sequence_index=0)
            output = result["output_path"] or sample
            if result["output_path"] is None:
                note += " Экономии нет: отдельная копия не создаётся."
        elif mode in ("pdfdocx", "pdfxlsx"):
            output = cu.pdf_to_office(sample, excel=mode == "pdfxlsx", cancel_event=cancel_event,
                                      ocr_lang=params.get("ocr_lang", "rus+eng"), log_callback=lambda *_: None)
        elif mode == "compress":
            before = set(sample.parent.glob("*.pdf"))
            if cu.compress_batch([sample], log_callback=lambda *_: None, cancel_event=cancel_event):
                raise RuntimeError("Пробное сжатие не выполнено")
            outputs = set(sample.parent.glob("*.pdf")) - before
            output = next(iter(outputs)) if outputs else sample
            if not outputs:
                note += " Экономии нет."
        else:
            if mode == "word":
                task_type, word_mode = "word_pdf", params.get("word_mode", "scan")
            elif mode == "pdf":
                task_type, word_mode = "pdf_scan", None
            else:
                task_type = "pdf_md" if sample.suffix.lower() == ".pdf" else "file_md"
                word_mode = params.get("force_ocr", False) if task_type == "pdf_md" else False
            rotation, artifact = cu.get_params_for_file(source, 0, params.get("rules"), 1)
            details = {}
            corrections = None
            try:
                db_path = cu._resolve_db_path(cu.CORRECTIONS_DB_NAME)
                if task_type in ("pdf_md", "file_md") and Path(db_path).is_file():
                    corrections = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
                ok, _, _, message = cu.process_single_task(
                    (task_type, word_mode, sample, rotation, artifact),
                    params.get("dpi", 200), params.get("quality", 75), params.get("grayscale", False),
                    params.get("ocr_engine", "tesseract"), params.get("clean_regex", True),
                    use_cache=False, rules=params.get("rules"), ocr_lang=params.get("ocr_lang", "rus+eng"),
                    smart_ocr=params.get("smart_ocr", False), corrections_conn=corrections,
                    preprocess_tesseract=params.get("preprocess_tesseract", False), auto_source=False,
                    log_callback=lambda *_: None, cancel_event=cancel_event, result_callback=details.update)
                if not ok:
                    raise RuntimeError("Проба не выполнена: " + message)
                output = Path(details["output_path"])
            finally:
                if corrections is not None:
                    corrections.close()
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Проба отменена")
        output = Path(output)
        review_warnings = validate_output(output)
        if review_warnings:
            note += " Проверка результата: " + " ".join(review_warnings[:10])
        output_image = None
        text = ""
        if output.suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png"):
            output_image = _render(output, root / "views" / "after.png")
        elif output.suffix.lower() in (".docx", ".xlsx"):
            with zipfile.ZipFile(output) as package:
                name = "word/document.xml" if output.suffix.lower() == ".docx" else "xl/worksheets/sheet1.xml"
                tree = ET.fromstring(package.read(name))
                text = " ".join(node.text or "" for node in tree.iter() if node.tag.rsplit("}", 1)[-1] == "t")[:20000]
            note += " Показан извлечённый текст, НЕ вёрстка Word/Excel."
        else:
            with output.open(encoding="utf-8") as stream:
                text = stream.read(20000)
        if mode == "word":
            note += " Показана первая страница PDF; Word экспортирует файл целиком."
        note += " Экранные изображения ограничены 1600 px по длинной стороне."
        note += " Шум может различаться при повторе. Проба не записывается в кэш и не обучает OCR."
        return TrialResult(workspace, source_image, output_image, text, note,
                           sample.stat().st_size, output.stat().st_size)
    except BaseException:
        workspace.cleanup()
        raise
