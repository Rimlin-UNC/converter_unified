"""Shared safe output-path and atomic text-write helpers.

This small module is intentionally independent of the converter engine so path
allocation and output transactions can be tested without importing OCR/PDF code.
"""

import os
import sys
import tempfile
from pathlib import Path


def atomic_write_text(path, text, encoding="utf-8"):
    """Atomically write UTF text using a temporary file on the target volume."""
    target = Path(path)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".cu_tmp_", suffix=".tmp", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(text)
            handle.flush()
        os.replace(str(tmp_path), str(target))
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def reserve_output_path(parent, stem, ext):
    """Atomically reserve a free output name with ``_1``, ``_2``, … suffixes."""
    parent = Path(parent)
    for index in range(sys.maxsize):
        suffix = f"_{index}" if index else ""
        candidate = parent / f"{stem}{suffix}{ext}"
        try:
            candidate.touch(exist_ok=False)
            return candidate
        except FileExistsError:
            continue
    raise FileExistsError(parent / f"{stem}{ext}")


def reserve_markdown_path(source):
    source = Path(source)
    return reserve_output_path(source.parent, source.stem, ".md")
