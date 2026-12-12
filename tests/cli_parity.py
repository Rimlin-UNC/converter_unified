#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Semantic CLI parity checks for the packaged Python and native Windows builds."""

from collections import Counter
import re
import subprocess
import sys
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pymupdf


TOKEN = "ParityMarker-RELEASE-2026"


def semantic_tokens(text):
    return Counter(re.findall(r"[0-9A-Za-zА-Яа-яЁё]+", text.lower()))


def run(command, cwd, *args):
    result = subprocess.run(
        [str(command), *map(str, args)],
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if result.returncode != 0:
        raise AssertionError(
            "Command failed: {}\nexit={}\nstdout:\n{}\nstderr:\n{}".format(
                args, result.returncode, result.stdout, result.stderr
            )
        )
    return result


def verify_md(command, root):
    case = root / "markdown"
    case.mkdir()
    source = case / "Отчёт [1] O'Brien.txt"
    original = ("Начало документа\n{}\nКонец документа\n".format(TOKEN)).encode("utf-8")
    source.write_bytes(original)
    run(command, case, "--auto", "--no-cache", "--mode", "md", source)
    output = source.with_suffix(".md")
    if not output.is_file():
        raise AssertionError("Markdown output missing for {}".format(command))
    text = output.read_text(encoding="utf-8")
    tokens = semantic_tokens(text)
    for token in semantic_tokens(TOKEN):
        if token not in tokens:
            raise AssertionError("Markdown output lost the parity marker for {}".format(command))
    if source.read_bytes() != original:
        raise AssertionError("Source file was modified by {}".format(command))
    return tokens


def _office_text_tokens(archive, extension):
    texts = []
    if extension == ".docx":
        root = ET.fromstring(archive.read("word/document.xml"))
        texts.extend(
            node.text or "" for node in root.iter()
            if node.tag.endswith("}t") and node.text
        )
    else:
        for name in archive.namelist():
            if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"):
                root = ET.fromstring(archive.read(name))
                texts.extend(
                    node.text or "" for node in root.iter()
                    if node.tag.endswith("}t") and node.text
                )
            elif name == "xl/sharedStrings.xml":
                root = ET.fromstring(archive.read(name))
                texts.extend(
                    node.text or "" for node in root.iter()
                    if node.tag.endswith("}t") and node.text
                )
    return semantic_tokens(" ".join(texts))


def verify_pdf_office(command, root, mode, extension):
    case = root / mode
    case.mkdir()
    source = case / "Office [Parity].pdf"
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((40, 50), "Header")
        page.insert_text((40, 80), TOKEN)
        document.save(source)
    original = source.read_bytes()
    run(command, case, "--auto", "--no-cache", "--mode", mode, source)
    output = source.with_suffix(extension)
    if not output.is_file():
        raise AssertionError("{} output missing for {}".format(extension, command))
    with zipfile.ZipFile(output) as archive:
        tokens = _office_text_tokens(archive, extension)
    required = semantic_tokens("Header " + TOKEN)
    missing = required - tokens
    if missing:
        raise AssertionError("{} output lost {} for {}".format(extension, sorted(missing), command))
    if source.read_bytes() != original:
        raise AssertionError("PDF source was modified by {}".format(command))
    return tokens


def main(argv):
    if len(argv) != 2:
        raise SystemExit("Usage: python tests/cli_parity.py <python-build.exe> <native-build.exe>")
    python_build, native_build = (Path(arg).resolve() for arg in argv)
    for executable in (python_build, native_build):
        if not executable.is_file():
            raise SystemExit("Build not found: {}".format(executable))

    results = {}
    with tempfile.TemporaryDirectory(prefix="converter-parity-") as temp:
        root = Path(temp)
        for name, executable in (("python", python_build), ("native", native_build)):
            output_root = root / name
            output_root.mkdir()
            results[name] = {
                "md": verify_md(executable, output_root),
                "docx": verify_pdf_office(executable, output_root, "pdfdocx", ".docx"),
                "xlsx": verify_pdf_office(executable, output_root, "pdfxlsx", ".xlsx"),
            }
            print("[OK] {}: TXT→MD, PDF→DOCX, PDF→XLSX".format(name))

    for mode in ("md", "docx", "xlsx"):
        if results["python"][mode] != results["native"][mode]:
            raise AssertionError("Python/native semantic content differs for {}".format(mode))

    print("CLI_PARITY_OK: normalized output content matches and sources are unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
