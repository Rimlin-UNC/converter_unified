#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
converter_gui.py — лёгкий графический интерфейс Converter Unified (tkinter/ttk).

Использует общую логику converter_unified.py без дублирования обработки.
"""

import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import converter_unified as cu

WORD_MODE_ITEMS = [
    ("normal", "normal — обычный PDF"),
    ("scan", "scan — PDF с эффектами сканера"),
    ("safe-flatten", "safe-flatten — сплющить страницы в растр"),
    ("safe-asis", "safe-asis — экспорт как есть (без метаданных)"),
    ("safe-transparent", "safe-transparent — прозрачные заглушки вместо фото"),
]

SUPPORTED_DIALOG_TYPES = [
    (
        "Поддерживаемые документы",
        "*.pdf *.docx *.doc *.rtf *.txt *.html *.htm *.csv *.json *.xml *.epub",
    ),
    ("PDF", "*.pdf"),
    ("Word / RTF", "*.docx *.doc *.rtf"),
    ("Текст и веб", "*.txt *.html *.htm *.csv *.json *.xml *.epub"),
    ("Все файлы", "*.*"),
]


def _enable_windows_hidpi():
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _find_icon_path():
    base = cu._app_base_dir()
    candidates = [base / "ConverterUnified.ico"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.insert(0, Path(meipass) / "ConverterUnified.ico")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _open_in_file_manager(path):
    target = Path(path)
    folder = target if target.is_dir() else target.parent
    if not folder.exists():
        return
    try:
        if sys.platform == "win32":
            os.startfile(str(folder))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        pass


def _sendto_shortcut_path():
    if sys.platform != "win32":
        return None
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "SendTo"
        / "Converter Unified.lnk"
    )


def _manage_sendto_shortcut(remove=False):
    if sys.platform != "win32":
        return False, "Меню «Отправить» доступно только в Windows."
    link = _sendto_shortcut_path()
    if link is None:
        return False, "Не удалось определить папку SendTo текущего пользователя."
    if remove:
        try:
            if link.exists():
                link.unlink()
            return True, "Пункт «Converter Unified» удалён из меню «Отправить»."
        except OSError as exc:
            return False, f"Не удалось удалить ярлык: {exc}"

    if getattr(sys, "frozen", False):
        target = str(Path(sys.executable).resolve())
        arguments = ""
        workdir = str(Path(sys.executable).resolve().parent)
    else:
        target = str(Path(sys.executable).resolve())
        script = str((Path(__file__).resolve().parent / "run.py").resolve())
        arguments = f'"{script}"'
        workdir = str(Path(__file__).resolve().parent)

    ps_script = (
        "$ErrorActionPreference='Stop';"
        "$sendTo=[Environment]::GetFolderPath('SendTo','DoNotVerify');"
        "[IO.Directory]::CreateDirectory($sendTo)|Out-Null;"
        "$link=Join-Path $sendTo 'Converter Unified.lnk';"
        "$sc=(New-Object -ComObject WScript.Shell).CreateShortcut($link);"
        "$sc.TargetPath=$env:CU_ST_TARGET;"
        "$sc.Arguments=$env:CU_ST_ARGS;"
        "$sc.WorkingDirectory=$env:CU_ST_DIR;"
        "$sc.Description='Обработать выбранные файлы и папки';"
        "$sc.Save();"
    )
    env = os.environ.copy()
    env["CU_ST_TARGET"] = target
    env["CU_ST_ARGS"] = arguments
    env["CU_ST_DIR"] = workdir
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps_script],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            return False, f"Не удалось создать ярлык: {err or proc.returncode}"
        return True, (
            "Ярлык добавлен.\n\n"
            "Выделите файлы или папки в Проводнике → ПКМ → "
            "Отправить → Converter Unified."
        )
    except Exception as exc:
        return False, f"Ошибка PowerShell: {exc}"


def _format_scan_summary(scan_result):
    total = sum(len(v) for v in scan_result.values())
    if total == 0:
        return "Поддерживаемых файлов не найдено"
    parts = [f"Всего: {total}"]
    labels = [
        ("pdf", "PDF"),
        ("word", "Word/RTF"),
        ("text", "TXT"),
        ("html", "HTML"),
        ("data", "Данные"),
        ("epub", "EPUB"),
    ]
    for key, label in labels:
        cnt = len(scan_result.get(key, ()))
        if cnt:
            parts.append(f"{label}: {cnt}")
    return "  •  ".join(parts)


class ConverterApp:
    BG = "#f1f5f9"
    CARD = "#ffffff"
    BORDER = "#cbd5e1"
    TEXT = "#0f172a"
    MUTED = "#475569"
    ACCENT = "#1d4ed8"
    ACCENT_HOVER = "#1e40af"
    DANGER = "#b91c1c"
    OK = "#15803d"
    WARN = "#b45309"

    def __init__(self, root, initial_paths=None):
        import tkinter as tk
        from tkinter import ttk

        self.tk = tk
        self.ttk = ttk
        self.root = root
        self.root.title(f"Converter Unified v{cu.VERSION}")
        self.root.geometry("920x700")
        self.root.minsize(780, 580)
        self.root.configure(bg=self.BG)

        icon_path = _find_icon_path()
        if icon_path is not None and sys.platform == "win32":
            try:
                self.root.iconbitmap(default=str(icon_path))
            except Exception:
                pass

        self.paths = []
        self._path_keys = set()
        self._scan_token = 0
        self._ui_queue = queue.Queue()
        self._running = False
        self._cancel_event = threading.Event()
        self._worker = None
        self._env_info = None
        self._run_started = 0.0
        self._run_errors = 0
        self._run_cache = 0

        self.font_family = "Segoe UI" if sys.platform == "win32" else "TkDefaultFont"
        self.mono_family = "Consolas" if sys.platform == "win32" else "TkFixedFont"

        # Переменные формы
        self.mode_var = tk.StringVar(value="md")
        self.word_mode_var = tk.StringVar(value=WORD_MODE_ITEMS[0][1])
        self.ocr_engine_var = tk.StringVar(value="tesseract")
        self.ocr_lang_var = tk.StringVar(value=cu.OCR_LANG_DEFAULT)
        self.force_ocr_var = tk.BooleanVar(value=False)
        self.smart_ocr_var = tk.BooleanVar(value=False)
        self.clean_md_var = tk.BooleanVar(value=True)
        self.preprocess_tess_var = tk.BooleanVar(value=False)
        self.auto_source_var = tk.BooleanVar(value=False)
        self.use_cache_var = tk.BooleanVar(value=True)
        self.grayscale_var = tk.BooleanVar(value=False)

        self.dpi_var = tk.StringVar(value="100")
        self.quality_var = tk.StringVar(value="50")
        self.rotation_var = tk.StringVar(value="0")
        self.artifact_var = tk.StringVar(value="0")
        self.rules_var = tk.StringVar(value="")
        cpu_default = str(max(1, min(8, os.cpu_count() or 4)))
        self.threads_var = tk.StringVar(value=cpu_default)

        self.summary_var = tk.StringVar(value="Файлы не выбраны")
        self.status_var = tk.StringVar(value="Готов к работе")
        self.env_badge_var = tk.StringVar(value="Проверка окружения…")
        self.progress_var = tk.DoubleVar(value=0.0)

        self._setup_styles()
        self._build_layout()
        self._render_mode_options()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(60, self._poll_queue)

        if initial_paths:
            self.add_paths(initial_paths)

        threading.Thread(target=self._check_env_async, daemon=True).start()

    def _setup_styles(self):
        style = self.ttk.Style(self.root)
        for theme in ("vista", "winnative", "clam", "default"):
            if theme in style.theme_names():
                try:
                    style.theme_use(theme)
                    break
                except Exception:
                    continue
        style.configure("App.TFrame", background=self.BG)
        style.configure("Card.TFrame", background=self.CARD)
        style.configure(
            "Header.TLabel",
            background=self.BG,
            foreground=self.TEXT,
            font=(self.font_family, 15, "bold"),
        )
        style.configure(
            "Sub.TLabel",
            background=self.BG,
            foreground=self.MUTED,
            font=(self.font_family, 9),
        )
        style.configure(
            "CardTitle.TLabel",
            background=self.CARD,
            foreground=self.TEXT,
            font=(self.font_family, 10, "bold"),
        )
        style.configure(
            "Card.TLabel",
            background=self.CARD,
            foreground=self.TEXT,
            font=(self.font_family, 9),
        )
        style.configure(
            "CardMuted.TLabel",
            background=self.CARD,
            foreground=self.MUTED,
            font=(self.font_family, 8),
        )
        style.configure(
            "Card.TRadiobutton",
            background=self.CARD,
            foreground=self.TEXT,
            font=(self.font_family, 9, "bold"),
        )
        style.configure(
            "Card.TCheckbutton",
            background=self.CARD,
            foreground=self.TEXT,
            font=(self.font_family, 9),
        )
        style.configure("TButton", font=(self.font_family, 9), padding=(10, 5))
        style.configure("TProgressbar", thickness=14)

    def _make_card(self, parent):
        outer = self.tk.Frame(
            parent, bg=self.CARD,
            highlightbackground=self.BORDER, highlightthickness=1,
            bd=0, padx=14, pady=10,
        )
        return outer

    def _build_layout(self):
        tk, ttk = self.tk, self.ttk
        container = ttk.Frame(self.root, style="App.TFrame", padding=14)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.rowconfigure(1, weight=2)
        container.rowconfigure(4, weight=3)

        # ---- 0. Шапка ----
        header = ttk.Frame(container, style="App.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        header.columnconfigure(0, weight=1)

        title_box = ttk.Frame(header, style="App.TFrame")
        title_box.grid(row=0, column=0, sticky="w")
        ttk.Label(
            title_box,
            text=f"Converter Unified  v{cu.VERSION}",
            style="Header.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            title_box,
            text="Пакетная конвертация, сжатие PDF и OCR-распознавание документов",
            style="Sub.TLabel",
        ).pack(anchor="w")

        env_box = ttk.Frame(header, style="App.TFrame")
        env_box.grid(row=0, column=1, sticky="e")
        self.env_label = ttk.Label(
            env_box, textvariable=self.env_badge_var, style="Sub.TLabel"
        )
        self.env_label.pack(side="left", padx=(0, 10))
        ttk.Button(
            env_box, text="Диагностика", command=self._show_diagnostics
        ).pack(side="left")

        # ---- 1. Файлы и папки ----
        files_card = self._make_card(container)
        files_card.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        files_card.columnconfigure(0, weight=1)
        files_card.rowconfigure(1, weight=1)

        top_bar = ttk.Frame(files_card, style="Card.TFrame")
        top_bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(
            top_bar, text="Документы и папки", style="CardTitle.TLabel"
        ).pack(side="left")
        ttk.Label(
            top_bar, textvariable=self.summary_var, style="CardMuted.TLabel"
        ).pack(side="left", padx=(12, 0))

        btn_bar = ttk.Frame(top_bar, style="Card.TFrame")
        btn_bar.pack(side="right")
        self.btn_add_files = ttk.Button(
            btn_bar, text="+ Файлы", command=self._pick_files
        )
        self.btn_add_files.pack(side="left", padx=(0, 6))
        self.btn_add_dir = ttk.Button(
            btn_bar, text="+ Папка", command=self._pick_folder
        )
        self.btn_add_dir.pack(side="left", padx=(0, 6))
        self.btn_remove = ttk.Button(
            btn_bar, text="Убрать", command=self._remove_selected
        )
        self.btn_remove.pack(side="left", padx=(0, 6))
        self.btn_clear = ttk.Button(
            btn_bar, text="Очистить", command=self._clear_paths
        )
        self.btn_clear.pack(side="left")

        list_wrap = tk.Frame(
            files_card, bg="#f8fafc",
            highlightbackground="#e2e8f0", highlightthickness=1,
        )
        list_wrap.grid(row=1, column=0, sticky="nsew")
        list_wrap.columnconfigure(0, weight=1)
        list_wrap.rowconfigure(0, weight=1)

        self.listbox = tk.Listbox(
            list_wrap,
            selectmode="extended",
            activestyle="none",
            borderwidth=0,
            highlightthickness=0,
            bg="#f8fafc",
            fg=self.TEXT,
            selectbackground="#dbeafe",
            selectforeground=self.TEXT,
            font=(self.font_family, 9),
            height=5,
        )
        self.listbox.grid(row=0, column=0, sticky="nsew", padx=6, pady=4)
        self.listbox.bind("<Delete>", lambda _e: self._remove_selected())
        self.listbox.bind("<Double-Button-1>", self._open_selected_folder)

        sb_files = ttk.Scrollbar(
            list_wrap, orient="vertical", command=self.listbox.yview
        )
        sb_files.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=sb_files.set)

        ttk.Label(
            files_card,
            text=(
                "Совет: папки сканируются рекурсивно, дубликаты пропускаются, "
                "результат сохраняется рядом с исходником (оригиналы не изменяются). "
                "Можно перетаскивать файлы прямо на ConverterUnified.exe."
            ),
            style="CardMuted.TLabel",
        ).grid(row=2, column=0, sticky="w", pady=(6, 0))

        # ---- 2. Режим и параметры ----
        opts_card = self._make_card(container)
        opts_card.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        opts_card.columnconfigure(0, weight=0, minsize=290)
        opts_card.columnconfigure(1, weight=1)

        modes_col = ttk.Frame(opts_card, style="Card.TFrame")
        modes_col.grid(row=0, column=0, sticky="nw", padx=(0, 18))
        ttk.Label(
            modes_col, text="Режим обработки", style="CardTitle.TLabel"
        ).pack(anchor="w", pady=(0, 6))

        modes = [
            ("md", "Конвертировать в Markdown",
             "Word, PDF (текст + OCR сканов), HTML, TXT, EPUB"),
            ("compress", "Сжать PDF без потерь",
             "Оптимизация структуры (*_сжатый.pdf), текст сохранён"),
            ("pdf", "PDF → PDF с эффектами скана",
             "Растеризация, DPI, JPEG, поворот, артефакты"),
            ("word", "Word / RTF → PDF",
             "Экспорт через настольный Microsoft Word (Windows)"),
        ]
        for value, title, desc in modes:
            rb = ttk.Radiobutton(
                modes_col,
                text=title,
                value=value,
                variable=self.mode_var,
                style="Card.TRadiobutton",
                command=self._on_mode_change,
            )
            rb.pack(anchor="w", pady=(2, 0))
            ttk.Label(
                modes_col, text=desc, style="CardMuted.TLabel"
            ).pack(anchor="w", padx=(22, 0), pady=(0, 4))

        sep = tk.Frame(opts_card, bg="#e2e8f0", width=1)
        sep.grid(row=0, column=0, sticky="nse", padx=(0, 8))

        self.params_col = ttk.Frame(opts_card, style="Card.TFrame")
        self.params_col.grid(row=0, column=1, sticky="nsew")
        self.params_col.columnconfigure(1, weight=1)
        self.params_col.columnconfigure(3, weight=1)

        # ---- 3. Панель действий ----
        actions = ttk.Frame(container, style="App.TFrame")
        actions.grid(row=3, column=0, sticky="ew", pady=(0, 10))

        self.btn_start = tk.Button(
            actions,
            text="▶  Запустить обработку",
            command=self._start,
            bg=self.ACCENT,
            fg="#ffffff",
            activebackground=self.ACCENT_HOVER,
            activeforeground="#ffffff",
            disabledforeground="#e2e8f0",
            relief="flat",
            bd=0,
            padx=18,
            pady=7,
            cursor="hand2",
            font=(self.font_family, 10, "bold"),
        )
        self.btn_start.pack(side="left", padx=(0, 8))

        self.btn_stop = ttk.Button(
            actions, text="⏹ Остановить", command=self._stop, state="disabled"
        )
        self.btn_stop.pack(side="left", padx=(0, 12))

        if sys.platform == "win32":
            self.btn_sendto = ttk.Button(
                actions, text="Меню «Отправить»", command=self._toggle_sendto
            )
            self.btn_sendto.pack(side="right", padx=(6, 0))
        self.btn_clear_cache = ttk.Button(
            actions, text="Очистить кэш", command=self._clear_cache_action
        )
        self.btn_clear_cache.pack(side="right", padx=(6, 0))
        self.btn_corrections = ttk.Button(
            actions, text="База OCR", command=self._show_corrections
        )
        self.btn_corrections.pack(side="right")

        # ---- 4. Прогресс и журнал ----
        log_card = self._make_card(container)
        log_card.grid(row=4, column=0, sticky="nsew")
        log_card.columnconfigure(0, weight=1)
        log_card.rowconfigure(2, weight=1)

        prog_top = ttk.Frame(log_card, style="Card.TFrame")
        prog_top.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        ttk.Label(
            prog_top, textvariable=self.status_var, style="CardTitle.TLabel"
        ).pack(side="left")
        ttk.Button(
            prog_top, text="Очистить лог", command=self._clear_log
        ).pack(side="right", padx=(6, 0))
        ttk.Button(
            prog_top, text="Копировать", command=self._copy_log
        ).pack(side="right")

        self.progress = ttk.Progressbar(
            log_card,
            orient="horizontal",
            mode="determinate",
            maximum=100.0,
            variable=self.progress_var,
        )
        self.progress.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        log_wrap = tk.Frame(
            log_card, bg="#0f172a",
            highlightbackground="#334155", highlightthickness=1,
        )
        log_wrap.grid(row=2, column=0, sticky="nsew")
        log_wrap.columnconfigure(0, weight=1)
        log_wrap.rowconfigure(0, weight=1)

        self.log_text = tk.Text(
            log_wrap,
            state="disabled",
            wrap="word",
            borderwidth=0,
            highlightthickness=0,
            bg="#0f172a",
            fg="#e2e8f0",
            font=(self.mono_family, 9),
            height=9,
            padx=8,
            pady=6,
        )
        self.log_text.grid(row=0, column=0, sticky="nsew")
        self.log_text.tag_configure("ok", foreground="#4ade80")
        self.log_text.tag_configure("err", foreground="#f87171")
        self.log_text.tag_configure("warn", foreground="#fbbf24")
        self.log_text.tag_configure("cache", foreground="#94a3b8")
        self.log_text.tag_configure("info", foreground="#93c5fd")

        sb_log = ttk.Scrollbar(
            log_wrap, orient="vertical", command=self.log_text.yview
        )
        sb_log.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=sb_log.set)

    def _selected_word_mode_key(self):
        label = self.word_mode_var.get()
        for key, text in WORD_MODE_ITEMS:
            if label == text or label == key:
                return key
        return "normal"

    def _on_mode_change(self):
        mode = self.mode_var.get()
        if mode == "pdf":
            self.dpi_var.set("100")
            self.quality_var.set("50")
        elif mode == "word":
            wm = self._selected_word_mode_key()
            if wm == "safe-flatten":
                self.dpi_var.set("200")
                self.quality_var.set("75")
            elif wm == "scan":
                self.dpi_var.set("100")
                self.quality_var.set("50")
        self._render_mode_options()
        self._schedule_scan()

    def _render_mode_options(self):
        ttk = self.ttk
        for child in self.params_col.winfo_children():
            child.destroy()

        mode = self.mode_var.get()
        ttk.Label(
            self.params_col, text="Параметры режима", style="CardTitle.TLabel"
        ).grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))

        if mode == "md":
            ttk.Label(self.params_col, text="OCR-движок:", style="Card.TLabel").grid(
                row=1, column=0, sticky="w", padx=(0, 8), pady=3
            )
            ttk.Combobox(
                self.params_col,
                textvariable=self.ocr_engine_var,
                values=("tesseract", "rapidocr", "easyocr"),
                state="readonly",
                width=14,
            ).grid(row=1, column=1, sticky="w", pady=3)

            ttk.Label(self.params_col, text="Языки OCR:", style="Card.TLabel").grid(
                row=1, column=2, sticky="w", padx=(16, 8), pady=3
            )
            ttk.Entry(
                self.params_col, textvariable=self.ocr_lang_var, width=14
            ).grid(row=1, column=3, sticky="w", pady=3)

            ttk.Label(self.params_col, text="Потоков:", style="Card.TLabel").grid(
                row=2, column=0, sticky="w", padx=(0, 8), pady=3
            )
            ttk.Spinbox(
                self.params_col, from_=1, to=32, textvariable=self.threads_var, width=7
            ).grid(row=2, column=1, sticky="w", pady=3)

            ttk.Checkbutton(
                self.params_col, text="Использовать кэш",
                variable=self.use_cache_var, style="Card.TCheckbutton",
            ).grid(row=2, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=3)

            ttk.Checkbutton(
                self.params_col, text="Принудительный OCR для всех страниц PDF",
                variable=self.force_ocr_var, style="Card.TCheckbutton",
            ).grid(row=3, column=0, columnspan=4, sticky="w", pady=(6, 2))
            ttk.Checkbutton(
                self.params_col, text="Smart OCR (резервный движок при низком качестве)",
                variable=self.smart_ocr_var, style="Card.TCheckbutton",
            ).grid(row=4, column=0, columnspan=4, sticky="w", pady=2)
            ttk.Checkbutton(
                self.params_col, text="Автоочистка Markdown (regex-исправления OCR)",
                variable=self.clean_md_var, style="Card.TCheckbutton",
            ).grid(row=5, column=0, columnspan=2, sticky="w", pady=2)
            ttk.Checkbutton(
                self.params_col, text="Препроцессинг для Tesseract",
                variable=self.preprocess_tess_var, style="Card.TCheckbutton",
            ).grid(row=5, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=2)
            ttk.Checkbutton(
                self.params_col, text="Автообучение OCR по парному исходнику (.docx/.doc/.rtf)",
                variable=self.auto_source_var, style="Card.TCheckbutton",
            ).grid(row=6, column=0, columnspan=4, sticky="w", pady=2)

        elif mode == "compress":
            info_text = (
                "Режим структурной оптимизации PDF без пересжатия страниц:\n\n"
                "• Сохраняет исходные цвета, векторный текст, поиск и закладки.\n"
                "• Создаёт копию «*_сжатый.pdf» рядом с оригиналом только если она меньше.\n"
                "• Уже существующую копию не перезаписывает.\n"
                "• Защищённые паролем, подписанные и повреждённые PDF пропускает без изменений.\n"
                "• OCR, DPI и качество JPEG в этом режиме не используются."
            )
            ttk.Label(
                self.params_col,
                text=info_text,
                style="Card.TLabel",
                justify="left",
                wraplength=520,
            ).grid(row=1, column=0, columnspan=4, sticky="nw", pady=(4, 0))

        elif mode == "pdf":
            ttk.Label(self.params_col, text="DPI (10–1200):", style="Card.TLabel").grid(
                row=1, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=10, to=1200, increment=10,
                textvariable=self.dpi_var, width=9,
            ).grid(row=1, column=1, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Качество JPEG (0–100):", style="Card.TLabel").grid(
                row=1, column=2, sticky="w", padx=(16, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=0, to=100, increment=5,
                textvariable=self.quality_var, width=9,
            ).grid(row=1, column=3, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Поворот (°):", style="Card.TLabel").grid(
                row=2, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Entry(
                self.params_col, textvariable=self.rotation_var, width=10
            ).grid(row=2, column=1, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Артефакты (0–100):", style="Card.TLabel").grid(
                row=2, column=2, sticky="w", padx=(16, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=0, to=100, increment=5,
                textvariable=self.artifact_var, width=9,
            ).grid(row=2, column=3, sticky="w", pady=4)

            ttk.Label(self.params_col, text="Потоков:", style="Card.TLabel").grid(
                row=3, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Spinbox(
                self.params_col, from_=1, to=32, textvariable=self.threads_var, width=9
            ).grid(row=3, column=1, sticky="w", pady=4)

            ttk.Checkbutton(
                self.params_col, text="Использовать кэш",
                variable=self.use_cache_var, style="Card.TCheckbutton",
            ).grid(row=3, column=2, columnspan=2, sticky="w", padx=(16, 0), pady=4)

            ttk.Label(self.params_col, text="Правила (опц.):", style="Card.TLabel").grid(
                row=4, column=0, sticky="w", padx=(0, 8), pady=4
            )
            ttk.Entry(
                self.params_col, textvariable=self.rules_var
            ).grid(row=4, column=1, columnspan=3, sticky="ew", pady=4)
            ttk.Label(
                self.params_col,
                text="Пример: even:rot=0.8;odd:rot=-0.6,art=0.15;range:1-5:rot=1",
                style="CardMuted.TLabel",
            ).grid(row=5, column=1, columnspan=3, sticky="w")

        elif mode == "word":
            ttk.Label(self.params_col, text="Подрежим:", style="Card.TLabel").grid(
                row=1, column=0, sticky="w", padx=(0, 8), pady=4
            )
            cb = ttk.Combobox(
                self.params_col,
                textvariable=self.word_mode_var,
                values=[text for _, text in WORD_MODE_ITEMS],
                state="readonly",
                width=44,
            )
            cb.grid(row=1, column=1, columnspan=3, sticky="ew", pady=4)
            cb.bind("<<ComboboxSelected>>", lambda _e: self._on_mode_change())

            wm = self._selected_word_mode_key()
            row = 2
            if wm in ("scan", "safe-flatten"):
                ttk.Label(self.params_col, text="DPI (10–1200):", style="Card.TLabel").grid(
                    row=row, column=0, sticky="w", padx=(0, 8), pady=4
                )
                ttk.Spinbox(
                    self.params_col, from_=10, to=1200, increment=10,
                    textvariable=self.dpi_var, width=9,
                ).grid(row=row, column=1, sticky="w", pady=4)
                ttk.Label(self.params_col, text="JPEG (0–100):", style="Card.TLabel").grid(
                    row=row, column=2, sticky="w", padx=(16, 8), pady=4
                )
                ttk.Spinbox(
                    self.params_col, from_=0, to=100, increment=5,
                    textvariable=self.quality_var, width=9,
                ).grid(row=row, column=3, sticky="w", pady=4)
                row += 1
            if wm == "scan":
                ttk.Label(self.params_col, text="Поворот (°):", style="Card.TLabel").grid(
                    row=row, column=0, sticky="w", padx=(0, 8), pady=4
                )
                ttk.Entry(
                    self.params_col, textvariable=self.rotation_var, width=10
                ).grid(row=row, column=1, sticky="w", pady=4)
                ttk.Label(self.params_col, text="Артефакты (0–100):", style="Card.TLabel").grid(
                    row=row, column=2, sticky="w", padx=(16, 8), pady=4
                )
                ttk.Spinbox(
                    self.params_col, from_=0, to=100, increment=5,
                    textvariable=self.artifact_var, width=9,
                ).grid(row=row, column=3, sticky="w", pady=4)
                row += 1
            if wm == "safe-flatten":
                ttk.Checkbutton(
                    self.params_col, text="Чёрно-белый (grayscale)",
                    variable=self.grayscale_var, style="Card.TCheckbutton",
                ).grid(row=row, column=0, columnspan=2, sticky="w", pady=4)
                row += 1

            ttk.Checkbutton(
                self.params_col, text="Использовать кэш",
                variable=self.use_cache_var, style="Card.TCheckbutton",
            ).grid(row=row, column=0, columnspan=4, sticky="w", pady=4)
            ttk.Label(
                self.params_col,
                text="Файлы открываются в Word строго ReadOnly (без макросов и сохранения).",
                style="CardMuted.TLabel",
            ).grid(row=row + 1, column=0, columnspan=4, sticky="w", pady=(4, 0))

    # ---- Управление списком путей ----
    def add_paths(self, new_paths):
        added = 0
        for raw in new_paths:
            p = Path(str(raw).strip().strip('"').strip("'"))
            if not str(p) or not p.exists():
                self._append_log(f"⚠️  Путь не найден: {p}")
                continue
            key = os.path.normcase(str(p.resolve()))
            if key in self._path_keys:
                continue
            self._path_keys.add(key)
            self.paths.append(p)
            prefix = "📁 " if p.is_dir() else "📄 "
            self.listbox.insert("end", f"{prefix}{p}")
            added += 1
        if added:
            self._schedule_scan()

    def _pick_files(self):
        from tkinter import filedialog
        chosen = filedialog.askopenfilenames(
            title="Выберите документы", filetypes=SUPPORTED_DIALOG_TYPES
        )
        if chosen:
            self.add_paths(chosen)

    def _pick_folder(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(title="Выберите папку с документами")
        if folder:
            self.add_paths([folder])

    def _remove_selected(self):
        if self._running:
            return
        indices = list(self.listbox.curselection())
        for idx in reversed(indices):
            removed = self.paths.pop(idx)
            self._path_keys.discard(os.path.normcase(str(removed.resolve())))
            self.listbox.delete(idx)
        self._schedule_scan()

    def _clear_paths(self):
        if self._running:
            return
        self.paths.clear()
        self._path_keys.clear()
        self.listbox.delete(0, "end")
        self.summary_var.set("Файлы не выбраны")

    def _open_selected_folder(self, _event=None):
        sel = self.listbox.curselection()
        if not sel:
            return
        _open_in_file_manager(self.paths[sel[0]])

    def _schedule_scan(self):
        self._scan_token += 1
        token = self._scan_token
        if not self.paths:
            self.summary_var.set("Файлы не выбраны")
            return
        snapshot = list(self.paths)
        compress = self.mode_var.get() == "compress"
        self.summary_var.set("Подсчёт файлов…")

        def worker():
            res = cu.scan_paths(snapshot, compress=compress)
            self._ui_queue.put(("scan_done", (token, _format_scan_summary(res))))

        threading.Thread(target=worker, daemon=True).start()

    # ---- Окружение и утилиты ----
    def _check_env_async(self):
        info = cu.check_environment()
        self._ui_queue.put(("env_done", info))

    def _show_diagnostics(self):
        from tkinter import messagebox
        lines = []
        info = cu.check_environment()
        self._env_info = info
        self._update_env_badge(info)
        cu.print_environment_report(info, log_callback=lines.append)
        messagebox.showinfo("Диагностика окружения", "\n".join(lines), parent=self.root)

    def _update_env_badge(self, info):
        texe = info["tesseract_exe"]
        langs = info["tesseract_langs"]
        if texe:
            ocr_txt = f"OCR: OK ({','.join(langs[:4]) or 'нет языков'})"
        else:
            ocr_txt = "OCR: нет Tesseract"
        if sys.platform == "win32":
            word_txt = "Word COM: OK" if info["modules"]["pywin32"] else "Word COM: нет"
            self.env_badge_var.set(f"{ocr_txt}  |  {word_txt}")
        else:
            self.env_badge_var.set(ocr_txt)

    def _clear_cache_action(self):
        from tkinter import messagebox
        if self._running:
            return
        if not messagebox.askyesno(
            "Очистка кэша",
            "Удалить кэш обработанных файлов (.converter_cache.db)?",
            parent=self.root,
        ):
            return
        ok = cu.clear_cache()
        self._append_log(
            "✅ Кэш очищен." if ok else "⚠️  Не удалось полностью очистить кэш."
        )

    def _toggle_sendto(self):
        from tkinter import messagebox
        link = _sendto_shortcut_path()
        exists = link is not None and link.exists()
        if exists:
            if not messagebox.askyesno(
                "Меню «Отправить»",
                "Ярлык «Converter Unified» уже установлен в меню «Отправить».\n"
                "Удалить его?",
                parent=self.root,
            ):
                return
            ok, msg = _manage_sendto_shortcut(remove=True)
        else:
            ok, msg = _manage_sendto_shortcut(remove=False)
        if ok:
            messagebox.showinfo("Меню «Отправить»", msg, parent=self.root)
            self._append_log(f"✅ {msg.splitlines()[0]}")
        else:
            messagebox.showerror("Меню «Отправить»", msg, parent=self.root)
            self._append_log(f"❌ {msg}")

    def _show_corrections(self):
        from tkinter import filedialog, messagebox
        tk, ttk = self.tk, self.ttk
        win = tk.Toplevel(self.root)
        win.title("База исправлений OCR")
        win.geometry("640x400")
        win.transient(self.root)

        frame = ttk.Frame(win, padding=10)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)

        cols = ("err", "corr", "eng", "freq")
        tree = ttk.Treeview(frame, columns=cols, show="headings")
        tree.heading("err", text="Ошибка OCR")
        tree.heading("corr", text="Исправление")
        tree.heading("eng", text="Движок")
        tree.heading("freq", text="Частота")
        tree.column("err", width=210)
        tree.column("corr", width=210)
        tree.column("eng", width=100, anchor="center")
        tree.column("freq", width=70, anchor="center")
        tree.grid(row=0, column=0, sticky="nsew")

        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=sb.set)

        def reload_rows():
            for item in tree.get_children():
                tree.delete(item)
            try:
                rows = cu.load_corrections()
                for err, corr, eng, freq in rows:
                    tree.insert("", "end", values=(err, corr, eng or "любой", freq))
            except Exception as exc:
                messagebox.showerror("Ошибка", str(exc), parent=win)

        def export_rows():
            dest = filedialog.asksaveasfilename(
                parent=win,
                title="Экспорт базы исправлений",
                defaultextension=".tsv",
                filetypes=[("TSV", "*.tsv"), ("Все файлы", "*.*")],
            )
            if not dest:
                return
            rows = cu.load_corrections()
            lines = ["# error_text\tcorrect_text\tengine\tfrequency"]
            for err, corr, eng, freq in rows:
                lines.append(f"{err}\t{corr}\t{eng or ''}\t{freq}")
            cu.atomic_write_text(dest, "\n".join(lines) + "\n")
            messagebox.showinfo(
                "Готово", f"Экспортировано записей: {len(rows)}", parent=win
            )

        def clear_rows():
            if not messagebox.askyesno(
                "Очистить базу", "Удалить все сохранённые исправления OCR?", parent=win
            ):
                return
            cu.clear_corrections(log_callback=lambda m: self._ui_queue.put(("log", m)))
            reload_rows()

        bar = ttk.Frame(frame)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(bar, text="Экспорт TSV", command=export_rows).pack(side="left")
        ttk.Button(bar, text="Очистить базу", command=clear_rows).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(bar, text="Закрыть", command=win.destroy).pack(side="right")
        reload_rows()

    # ---- Запуск / остановка ----
    def _parse_params(self):
        mode = self.mode_var.get()
        try:
            threads = max(1, min(32, int(self.threads_var.get().strip() or "4")))
        except ValueError as exc:
            raise ValueError("Поле «Потоков» должно быть целым числом (1–32).") from exc
        try:
            dpi = int(self.dpi_var.get().strip() or "100")
            if not (10 <= dpi <= 1200):
                raise ValueError
        except ValueError as exc:
            raise ValueError("DPI должен быть целым числом от 10 до 1200.") from exc
        try:
            quality = int(self.quality_var.get().strip() or "50")
            if not (0 <= quality <= 100):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Качество JPEG должно быть от 0 до 100.") from exc
        try:
            rotation = float(
                (self.rotation_var.get().strip() or "0").replace(",", ".")
            )
            if not (-360.0 <= rotation <= 360.0):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Угол поворота должен быть от -360 до 360.") from exc
        try:
            art_pct = int(self.artifact_var.get().strip() or "0")
            if not (0 <= art_pct <= 100):
                raise ValueError
        except ValueError as exc:
            raise ValueError("Артефакты должны быть целым числом от 0 до 100.") from exc

        rules_raw = self.rules_var.get().strip()
        rules = (
            cu.parse_rules(rules_raw)
            if (mode == "pdf" and rules_raw)
            else [("all", rotation, art_pct / 100.0)]
        )
        return {
            "mode": mode,
            "word_mode": self._selected_word_mode_key(),
            "dpi": dpi,
            "quality": quality,
            "grayscale": self.grayscale_var.get(),
            "ocr_engine": self.ocr_engine_var.get(),
            "ocr_lang": self.ocr_lang_var.get().strip() or cu.OCR_LANG_DEFAULT,
            "force_ocr": self.force_ocr_var.get(),
            "smart_ocr": self.smart_ocr_var.get(),
            "clean_regex": self.clean_md_var.get(),
            "preprocess_tesseract": self.preprocess_tess_var.get(),
            "auto_source": self.auto_source_var.get(),
            "use_cache": self.use_cache_var.get(),
            "threads": threads,
            "rules": rules,
        }

    def _set_running(self, active):
        self._running = active
        state = "disabled" if active else "normal"
        self.btn_start.configure(
            state=state, bg="#64748b" if active else self.ACCENT
        )
        self.btn_stop.configure(state="normal" if active else "disabled")
        for btn in (
            self.btn_add_files, self.btn_add_dir, self.btn_remove,
            self.btn_clear, self.btn_clear_cache, self.btn_corrections,
        ):
            btn.configure(state=state)

    def _start(self):
        from tkinter import messagebox
        if self._running:
            return
        if not self.paths:
            messagebox.showwarning(
                "Нет файлов",
                "Добавьте хотя бы один файл или папку для обработки.",
                parent=self.root,
            )
            return
        try:
            params = self._parse_params()
        except ValueError as exc:
            messagebox.showerror("Неверные параметры", str(exc), parent=self.root)
            return

        if params["mode"] == "word" and sys.platform != "win32":
            messagebox.showerror(
                "Недоступно",
                "Экспорт Word → PDF требует Windows и настольный Microsoft Word.",
                parent=self.root,
            )
            return

        self._cancel_event.clear()
        self._run_started = time.monotonic()
        self._run_errors = 0
        self._run_cache = 0
        self.progress_var.set(0.0)
        self.status_var.set("Сканирование выбранных путей…")
        self._set_running(True)

        snapshot = list(self.paths)
        self._worker = threading.Thread(
            target=self._run_worker, args=(snapshot, params), daemon=True
        )
        self._worker.start()

    def _stop(self):
        if not self._running:
            return
        self._cancel_event.set()
        self.btn_stop.configure(state="disabled")
        self.status_var.set("Остановка… завершаем текущие файлы")
        self._append_log("⏹️  Запрошена остановка обработки…")

    def _run_worker(self, paths, params):
        def log(msg):
            self._ui_queue.put(("log", str(msg)))

        def on_progress(done, total, ok, fname, message, from_cache):
            self._ui_queue.put(
                ("progress", (done, total, ok, fname, message, from_cache))
            )

        mode = params["mode"]
        log("=" * 58)
        log(f"▶ Запуск режима: {mode.upper()}")
        try:
            scan = cu.scan_paths(paths, compress=(mode == "compress"))
            if mode == "compress":
                pdfs = scan["pdf"]
                if not pdfs:
                    log("⚠️  PDF-файлы для сжатия не найдены.")
                    self._ui_queue.put(("done", (0, 0, 0, False, 0.0)))
                    return
                started = time.monotonic()
                rc = cu.compress_batch(
                    pdfs,
                    log_callback=log,
                    progress_callback=on_progress,
                    cancel_event=self._cancel_event,
                )
                elapsed = time.monotonic() - started
                self._ui_queue.put(
                    ("done", (len(pdfs), len(pdfs) if rc == 0 else -1,
                              0, self._cancel_event.is_set(), elapsed))
                )
                return

            tasks = []
            if mode == "word":
                files = scan["word"]
                wm = params["word_mode"]
                for idx, f in enumerate(files):
                    rot, art = (
                        cu.get_params_for_file(f, idx, params["rules"], len(files))
                        if wm == "scan"
                        else (0.0, 0.0)
                    )
                    tasks.append(("word_pdf", wm, f, rot, art))
            elif mode == "pdf":
                files = scan["pdf"]
                for idx, f in enumerate(files):
                    rot, art = cu.get_params_for_file(
                        f, idx, params["rules"], len(files)
                    )
                    tasks.append(("pdf_scan", None, f, rot, art))
            elif mode == "md":
                files = (
                    scan["pdf"] + scan["word"] + scan["html"]
                    + scan["text"] + scan["data"] + scan["epub"]
                )
                for f in files:
                    if f.suffix.lower() == ".pdf":
                        tasks.append(("pdf_md", params["force_ocr"], f, 0.0, 0.0))
                    else:
                        tasks.append(("file_md", False, f, 0.0, 0.0))

            if not tasks:
                log("⚠️  Нет подходящих файлов для выбранного режима.")
                self._ui_queue.put(("done", (0, 0, 0, False, 0.0)))
                return

            stats = cu.run_batch_tasks(
                tasks,
                dpi=params["dpi"],
                quality=params["quality"],
                grayscale=params["grayscale"],
                ocr_engine=params["ocr_engine"],
                clean_regex=params["clean_regex"],
                use_cache=params["use_cache"],
                rules=params["rules"],
                ocr_lang=params["ocr_lang"],
                smart_ocr=params["smart_ocr"],
                preprocess_tesseract=params["preprocess_tesseract"],
                auto_source=params["auto_source"],
                threads=params["threads"],
                log_callback=log,
                progress_callback=on_progress,
                cancel_event=self._cancel_event,
            )
            log(
                f"✅ Готово: {stats['success']} из {stats['total']} "
                f"(кэш: {stats['cache_hits']}, время: {stats['elapsed']:.1f} с)"
            )
            self._ui_queue.put(
                ("done", (stats["total"], stats["success"], stats["cache_hits"],
                          stats["cancelled"], stats["elapsed"]))
            )
        except Exception as exc:
            log(f"❌ Критическая ошибка: {exc}")
            self._ui_queue.put(
                ("done", (1, 0, 0, False, time.monotonic() - self._run_started))
            )

    # ---- Очередь UI и журнал ----
    def _append_log(self, msg):
        tag = None
        if "❌" in msg or "[ОШИБКА]" in msg or "Ошибка" in msg:
            tag = "err"
        elif "⚠️" in msg or "ПРЕДУПРЕЖДЕНИЕ" in msg:
            tag = "warn"
        elif "⏩" in msg or "[КЭШ]" in msg:
            tag = "cache"
        elif "✅" in msg:
            tag = "ok"
        elif "[ИНФО]" in msg or msg.startswith("▶"):
            tag = "info"
        self.log_text.configure(state="normal")
        if tag:
            self.log_text.insert("end", msg + "\n", tag)
        else:
            self.log_text.insert("end", msg + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _copy_log(self):
        text = self.log_text.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status_var.set("Журнал скопирован в буфер обмена")

    def _poll_queue(self):
        try:
            for _ in range(100):
                kind, payload = self._ui_queue.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "env_done":
                    self._env_info = payload
                    self._update_env_badge(payload)
                elif kind == "scan_done":
                    token, text = payload
                    if token == self._scan_token:
                        self.summary_var.set(text)
                elif kind == "progress":
                    done, total, ok, _fname, _msg, from_cache = payload
                    if not ok:
                        self._run_errors += 1
                    if from_cache:
                        self._run_cache += 1
                    pct = (done / total * 100.0) if total else 0.0
                    self.progress_var.set(pct)
                    elapsed = time.monotonic() - self._run_started
                    self.status_var.set(
                        f"Обработано {done} / {total}  •  "
                        f"Кэш: {self._run_cache}  •  "
                        f"Ошибок: {self._run_errors}  •  {elapsed:.1f} с"
                    )
                elif kind == "done":
                    total, success, cache_hits, cancelled, elapsed = payload
                    self._set_running(False)
                    if total == 0:
                        self.progress_var.set(0.0)
                        self.status_var.set("Нет подходящих файлов для режима")
                    else:
                        if success < 0:
                            success = max(0, total - self._run_errors)
                        self.progress_var.set(100.0 if not cancelled else self.progress_var.get())
                        prefix = "Остановлено" if cancelled else "Готово"
                        self.status_var.set(
                            f"{prefix}: {success} / {total}  •  "
                            f"Кэш: {max(cache_hits, self._run_cache)}  •  "
                            f"Ошибок: {total - success}  •  {elapsed:.1f} с"
                        )
        except queue.Empty:
            pass
        self.root.after(60, self._poll_queue)

    def _on_close(self):
        from tkinter import messagebox
        if self._running:
            if not messagebox.askyesno(
                "Выход",
                "Обработка ещё выполняется. Остановить и закрыть окно?",
                parent=self.root,
            ):
                return
            self._cancel_event.set()
        self.root.destroy()


def launch_gui(initial_paths=None, smoke_test=False):
    """Запускает окно tkinter. Возвращает 0 при успехе, 2 если GUI недоступен."""
    try:
        import tkinter as tk
    except ImportError as exc:
        print(f"❌ tkinter недоступен: {exc}")
        return 2

    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        print("❌ GUI недоступен: не задан DISPLAY/WAYLAND_DISPLAY. Используйте --cli.")
        return 2

    _enable_windows_hidpi()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"❌ Не удалось инициализировать окно GUI: {exc}")
        return 2

    if smoke_test:
        root.withdraw()

    app = ConverterApp(root, initial_paths=initial_paths)
    if smoke_test:
        for mode in ("md", "compress", "pdf", "word"):
            app.mode_var.set(mode)
            app._on_mode_change()
            if mode == "word":
                for _, label in WORD_MODE_ITEMS:
                    app.word_mode_var.set(label)
                    app._on_mode_change()
            app._parse_params()
        root.update_idletasks()
        root.destroy()
        print("GUI_SMOKE_OK")
        return 0

    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(launch_gui(initial_paths=sys.argv[1:]))
