"""Structural output checks. These do not certify OCR or layout accuracy."""
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET


def validate_output(path, expected_pages=None):
    """Raise ValueError for unusable output; return human-readable warnings.

    Never modifies the result or its source. PDF/image imports remain lazy so
    diagnostics and --help do not require their runtimes.
    """
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Результат отсутствует или пуст")
    warnings = []
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        import pymupdf
        with pymupdf.open(path) as doc:
            if doc.needs_pass or doc.page_count < 1:
                raise ValueError("PDF недоступен для чтения или не содержит страниц")
            if expected_pages is not None and doc.page_count != expected_pages:
                raise ValueError("Количество страниц результата не соответствует исходнику")
            # Load every page, not merely the trailer/header.
            for page in doc:
                if page.rect.is_empty:
                    raise ValueError("PDF содержит страницу без размера")
    elif suffix in (".docx", ".xlsx"):
        main = "word/document.xml" if suffix == ".docx" else "xl/workbook.xml"
        with zipfile.ZipFile(path) as package:
            required = ("[Content_Types].xml", "_rels/.rels", main)
            for name in required:
                ET.fromstring(package.read(name))
            if package.testzip() is not None:
                raise ValueError("Повреждён ZIP-контейнер Office")
            if suffix == ".xlsx" and not any(
                n.startswith("xl/worksheets/") and n.endswith(".xml")
                for n in package.namelist()
            ):
                raise ValueError("XLSX не содержит листов")
        warnings.append("Структура Office проверена; текст, числа и вёрстку сверьте с оригиналом.")
    elif suffix in (".jpg", ".jpeg", ".png"):
        from PIL import Image
        with Image.open(path) as image:
            image.verify()
    elif suffix == ".md":
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            warnings.append("Текст результата пуст; требуется ручная проверка.")
        from ocr_quality import markdown_page_warnings
        warnings.extend(markdown_page_warnings(text))
    return warnings
