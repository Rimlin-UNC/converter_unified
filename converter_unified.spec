# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec для автономного Windows-файла ConverterUnified.exe (GUI + CLI)."""

import importlib.util
from pathlib import Path
from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).resolve()
ICON_PATH = ROOT / "ConverterUnified.ico"

datas = []
binaries = []
hiddenimports = [
    "converter_unified",
    "converter_gui",
    "tkinter",
    "tkinter.ttk",
    "tkinter.filedialog",
    "tkinter.messagebox",
    "sqlite3",
    "pytesseract",
    "PIL",
    "PIL._tkinter_finder",
    "cv2",
    "numpy",
    "docx",
    "bs4",
    "lxml",
    "lxml.etree",
    "lxml._elementpath",
    "mammoth",
    "markdownify",
    "defusedxml",
    "charset_normalizer",
    "win32com",
    "win32com.client",
    "pythoncom",
    "pywintypes",
]


def _has(pkg):
    try:
        return importlib.util.find_spec(pkg) is not None
    except Exception:
        return False


def _add_collect_all(pkg):
    if not _has(pkg):
        return
    d, b, h = collect_all(pkg)
    datas.extend(d)
    binaries.extend(b)
    hiddenimports.extend(h)


def _add_data(pkg):
    if _has(pkg):
        try:
            datas.extend(collect_data_files(pkg))
        except Exception:
            pass


def _add_binaries(pkg):
    if _has(pkg):
        try:
            binaries.extend(collect_dynamic_libs(pkg))
        except Exception:
            pass


def _add_submodules(pkg):
    if _has(pkg):
        try:
            hiddenimports.extend(collect_submodules(pkg))
        except Exception:
            pass


def _add_metadata(dist_name):
    try:
        datas.extend(copy_metadata(dist_name))
    except Exception:
        pass


# Ключевые пакеты с данными, ONNX-моделями и нативными DLL
_add_collect_all("magika")
_add_collect_all("pymupdf")
_add_collect_all("pymupdf4llm")
_add_collect_all("pymupdf_layout")
_add_binaries("onnxruntime")
_add_data("onnxruntime")
_add_submodules("onnxruntime.capi")
_add_data("markitdown")
_add_submodules("markitdown")
_add_metadata("markitdown")
_add_metadata("magika")
_add_data("docx")
_add_data("pdfminer")
_add_submodules("pdfminer")
_add_submodules("pdfplumber")
_add_binaries("pypdfium2")
_add_submodules("charset_normalizer")

if ICON_PATH.is_file():
    datas.append((str(ICON_PATH), "."))

excludes = [
    "PySide6",
    "PyQt5",
    "PyQt6",
    "matplotlib",
    "scipy",
    "pandas",
    "torch",
    "torchvision",
    "torchaudio",
    "easyocr",
    "sklearn",
    "sympy",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "sphinx",
]

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

# console=True сохраняет полноценный stdout/stderr и exit code для CLI и CI;
# при двойном клике/SendTo run.py автоматически скрывает собственную консоль для GUI.
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ConverterUnified",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
)
