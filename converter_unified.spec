# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec для Converter Unified (Windows x64, GUI + CLI).

Режим сборки выбирается переменной окружения CONVERTER_BUILD_MODE:
  • onefile (по умолчанию) — один автономный dist/ConverterUnified.exe
  • onedir                 — быстрый старт без распаковки dist/ConverterUnified/
"""

import importlib.util
import os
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
LOGO_PATH = ROOT / "assets" / "brand_logo.png"
GUIDE_JSON_PATH = ROOT / "docs" / "user_guide.json"
GUIDE_IMAGES_DIR = ROOT / "assets" / "user_guide"
BUILD_MODE = os.environ.get("CONVERTER_BUILD_MODE", "onefile").strip().lower()
if BUILD_MODE not in ("onefile", "onedir"):
    raise ValueError(f"Unsupported CONVERTER_BUILD_MODE={BUILD_MODE!r}")
INCLUDE_EXTRAS = os.environ.get("CONVERTER_INCLUDE_EXTRAS", "0").strip().lower() in (
    "1", "true", "yes", "on",
)

datas = []
if LOGO_PATH.is_file():
    datas.append((str(LOGO_PATH), "assets"))
if GUIDE_JSON_PATH.is_file():
    datas.append((str(GUIDE_JSON_PATH), "docs"))
if GUIDE_IMAGES_DIR.is_dir():
    for guide_image in sorted(GUIDE_IMAGES_DIR.glob("*.png")):
        datas.append((str(guide_image), "assets/user_guide"))
binaries = []
hiddenimports = [
    "_rt_profile",
    "converter_unified",
    "converter_gui",
    "word_supervisor",
    "excel_export",
    "batch_journal",
    "correction_controls",
    "setting_profiles",
    "trial_conversion",
    "operation_results",
    "ocr_quality",
    "multiprocessing.spawn",
    "multiprocessing.popen_spawn_win32",
    "image_ops",
    "image_job",
    "pdf_job",
    "user_guide",
    "tkinter",
    "tkinter.ttk",
    "tkinter.filedialog",
    "tkinter.messagebox",
    "sqlite3",
    "pytesseract",
    "PIL",
    "PIL.ImageTk",
    "PIL._tkinter_finder",
    "win32com",
    "win32com.client",
    "win32com.client.dynamic",
    "pythoncom",
    "pywintypes",
]
if INCLUDE_EXTRAS:
    hiddenimports.extend([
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
    ])


def _has(pkg):
    try:
        return importlib.util.find_spec(pkg) is not None
    except Exception:
        return False


def _is_bloat_path(path_str):
    """Отсекает неиспользуемые ONNX layout-модели, C-заголовки, стабы и тесты."""
    norm = str(path_str).replace("\\", "/").lower()
    skip_fragments = (
        "pymupdf/layout/",
        "pymupdf/layout",
        "pymupdf_layout",
        "pymupdf/mupdf-devel",
        "mupdf-devel/",
        "onnxruntime/transformers",
        "onnxruntime/quantization",
        "onnxruntime/tools",
        "onnxruntime/datasets",
        "onnxruntime/training",
        "pypdfium2",
        "networkx/",
        "/__pycache__/",
    )
    if any(frag in norm for frag in skip_fragments):
        return True
    skip_exts = (".pyi", ".h", ".hpp", ".c", ".cpp", ".cc", ".lib", ".pdb", ".a")
    if norm.endswith(skip_exts):
        return True
    return False


def _filter_toc(entries):
    kept = []
    for entry in entries:
        # В datas/binaries до Analysis это пары (src, dst); после Analysis — тройки (dst, src, kind)
        if len(entry) == 2:
            src, dst = entry
            if _is_bloat_path(src) or _is_bloat_path(dst):
                continue
        else:
            dst, src = entry[0], entry[1]
            if _is_bloat_path(src) or _is_bloat_path(dst):
                continue
        kept.append(entry)
    return kept


def _add_collect_all(pkg):
    if not _has(pkg):
        return
    d, b, h = collect_all(pkg)
    datas.extend(_filter_toc(d))
    binaries.extend(_filter_toc(b))
    hiddenimports.extend(
        mod for mod in h
        if not mod.startswith(("pymupdf.layout", "pymupdf_layout"))
    )


def _add_data(pkg):
    if _has(pkg):
        try:
            datas.extend(_filter_toc(collect_data_files(pkg)))
        except Exception:
            pass


def _add_binaries(pkg):
    if _has(pkg):
        try:
            binaries.extend(_filter_toc(collect_dynamic_libs(pkg)))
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


# Основной пакет — PyMuPDF (без ONNX layout-моделей, отфильтрованных выше)
_add_collect_all("pymupdf")

# Тяжёлые опциональные пакеты (~95 МБ колёс) включаются только при CONVERTER_INCLUDE_EXTRAS=1.
# По умолчанию используются встроенные stdlib/Pillow-конвертеры и эффекты сканера (v4.0.0).
if INCLUDE_EXTRAS:
    _add_collect_all("magika")
    _add_collect_all("pymupdf4llm")
    _add_binaries("onnxruntime")
    _add_submodules("onnxruntime.capi")
    _add_data("markitdown")
    _add_submodules("markitdown")
    _add_metadata("markitdown")
    _add_metadata("magika")
    _add_data("docx")
    _add_data("pdfminer")
    _add_submodules("pdfminer")
    _add_submodules("pdfplumber")
    _add_submodules("charset_normalizer")

if ICON_PATH.is_file():
    datas.append((str(ICON_PATH), "."))

excludes = [
    # Неиспользуемые тяжёлые зависимости PyMuPDF 2.2 / pdfplumber / onnxruntime
    "pymupdf.layout",
    "pymupdf_layout",
    "networkx",
    "pypdfium2",
    "pypdfium2_raw",
    "onnxruntime.transformers",
    "onnxruntime.quantization",
    "onnxruntime.tools",
    "onnxruntime.datasets",
    "onnxruntime.training",
    "google.protobuf",
    "protobuf",
    "flatbuffers",
    "tabulate",
    "yaml",
    # Неиспользуемые модули pywin32 (нужен только win32com + pythoncom + pywintypes)
    "win32ui",
    "win32uiole",
    "pywin",
    "pythonwin",
    "isapi",
    "adodbapi",
    "win32service",
    "win32serviceutil",
    "win32evtlog",
    "win32net",
    "win32pdh",
    "win32print",
    "win32ras",
    "win32security",
    "win32wnet",
    # Неиспользуемые GUI / ML / научные / dev-пакеты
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
    # Неиспользуемые крупные модули stdlib
]
if not INCLUDE_EXTRAS:
    excludes.extend([
        "cv2",
        "numpy",
        "onnxruntime",
        "magika",
        "markitdown",
        "pymupdf4llm",
        "pdfminer",
        "pdfplumber",
        "cryptography",
        "lxml",
        "bs4",
        "mammoth",
        "markdownify",
        "docx",
        "defusedxml",
        "charset_normalizer",
    ])
excludes.extend([
    "idlelib",
    "turtledemo",
    "tkinter.test",
    "ensurepip",
    "venv",
    "lib2to3",
])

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

# Повторная очистка после PyInstaller hooks (на случай транзитивного захвата)
a.datas = _filter_toc(a.datas)
a.binaries = _filter_toc(a.binaries)

pyz = PYZ(a.pure)

_win_version_info = None
if os.name == "nt":
    try:
        from PyInstaller.utils.win32.versioninfo import (
            VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable,
            StringStruct, VarFileInfo, VarStruct,
        )
        _win_version_info = VSVersionInfo(
            ffi=FixedFileInfo(
                filevers=(17, 15, 39, 0),
                prodvers=(17, 15, 39, 0),
                mask=0x3F,
                flags=0x0,
                OS=0x40004,
                fileType=0x1,
                subtype=0x0,
                date=(0, 0),
            ),
            kids=[
                StringFileInfo([
                    StringTable(
                        "041904B0",
                        [
                            StringStruct("CompanyName", 'ООО "Ямастер"'),
                            StringStruct("FileDescription", "Converter Unified — пакетная обработка документов, PDF и OCR"),
                            StringStruct("FileVersion", "17.15.39.0"),
                            StringStruct("InternalName", "ConverterUnified"),
                            StringStruct("LegalCopyright", '© 2026 ООО "Ямастер" — https://ymaster.ru/'),
                            StringStruct("OriginalFilename", "ConverterUnified.exe"),
                            StringStruct("ProductName", "Converter Unified"),
                            StringStruct("ProductVersion", "17.15.39.0"),
                        ],
                    )
                ]),
                VarFileInfo([VarStruct("Translation", [1049, 1200])]),
            ],
        )
    except Exception:
        _win_version_info = None

# console=True сохраняет полноценный stdout/stderr и exit code для CLI и CI;
# при двойном клике/SendTo run.py автоматически скрывает собственную консоль для GUI.
if BUILD_MODE == "onedir":
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="ConverterUnified",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        version=_win_version_info,
        icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="ConverterUnified",
    )
else:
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
        version=_win_version_info,
        icon=str(ICON_PATH) if ICON_PATH.is_file() else None,
    )
