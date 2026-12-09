# -*- coding: utf-8 -*-
"""Shared guide data loader and the lightweight Tk help window."""

from __future__ import annotations

import json
import sys
from pathlib import Path


GUIDE_RELATIVE_PATH = Path("docs") / "user_guide.json"
GUIDE_IMAGE_DIR = Path("assets") / "user_guide"


def _resource_roots():
    roots = []
    module_dir = Path(__file__).resolve().parent
    roots.append(module_dir)
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        roots.append(Path(bundle_dir).resolve())
    # Keep lookup deterministic while allowing the one-file PyInstaller layout.
    result = []
    for root in roots:
        if root not in result:
            result.append(root)
    return result


def _find_resource(relative_path: Path) -> Path:
    for root in _resource_roots():
        candidate = root / relative_path
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Не найден встроенный ресурс: " + str(relative_path))


def load_guide_data() -> dict:
    """Load and minimally validate the versioned offline guide JSON."""
    guide_path = _find_resource(GUIDE_RELATIVE_PATH)
    with guide_path.open("r", encoding="utf-8") as source:
        data = json.load(source)
    if not isinstance(data, dict):
        raise ValueError("Неверный формат встроенной инструкции.")
    required = ("guide_version", "app_version", "release_notes", "next_steps", "common_sections", "variants")
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError("В инструкции отсутствуют поля: " + ", ".join(missing))
    if not isinstance(data.get("common_sections"), list) or not isinstance(data.get("variants"), dict):
        raise ValueError("Неверная структура разделов инструкции.")
    import converter_unified as cu
    if str(data.get("app_version")) != cu.VERSION:
        raise ValueError(
            "Инструкция относится к версии " + str(data.get("app_version"))
            + ", а установлена версия " + cu.VERSION + ". Обновите файл инструкции."
        )
    if str(data.get("guide_version")) != cu.VERSION:
        raise ValueError("Номер версии инструкции должен совпадать с версией программы.")
    return data


def load_guide_image(image_name: str) -> Path:
    """Resolve only a file name from the bundled guide image directory."""
    name = Path(str(image_name)).name
    if not name.lower().endswith(".png"):
        raise ValueError("Иллюстрация инструкции должна быть PNG.")
    return _find_resource(GUIDE_IMAGE_DIR / name)


def show_tk_guide(parent, font_family="Segoe UI", mono_family="Consolas"):
    """Open the scrollable, modal guide for the Python GUI."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    try:
        existing = getattr(parent, "_cu_guide_window", None)
        if existing is not None and existing.winfo_exists():
            existing.deiconify()
            existing.lift()
            existing.focus_force()
            return existing
    except Exception:
        pass

    try:
        guide = load_guide_data()
        variant = guide["variants"]["python"]
    except Exception as exc:
        messagebox.showerror(
            "Инструкция — Converter Unified",
            "Не удалось открыть встроенную инструкцию.\n\n" + str(exc),
            parent=parent,
        )
        return None

    window = tk.Toplevel(parent)
    parent._cu_guide_window = window
    window.title("Инструкция — Converter Unified")
    window.configure(bg="#f5f5f7")
    window.transient(parent)
    window.resizable(True, True)
    window.minsize(760, 600)

    screen_w = max(800, window.winfo_screenwidth() - 80)
    screen_h = max(620, window.winfo_screenheight() - 80)
    width = min(1100, screen_w)
    height = min(860, screen_h)
    left = max(0, (window.winfo_screenwidth() - width) // 2)
    top = max(0, (window.winfo_screenheight() - height) // 2)
    window.geometry(f"{width}x{height}+{left}+{top}")

    bg = "#f5f5f7"
    card = "#ffffff"
    text = "#1d1d1f"
    muted = "#6e6e73"
    accent = "#b6530b"
    accent_tint = "#fff2e8"
    border = "#e2e2e7"
    wrap_labels = []
    photos = []

    header = tk.Frame(window, bg=card, padx=24, pady=16, highlightthickness=1,
                      highlightbackground=border)
    header.pack(fill="x", padx=16, pady=(14, 8))
    tk.Label(header, text="Converter Unified", bg=card, fg=text,
             font=(font_family, 19, "bold")).pack(anchor="w")
    tk.Label(header, text=variant.get("heading", "Инструкция"), bg=card, fg=accent,
             font=(font_family, 11, "bold")).pack(anchor="w", pady=(3, 0))
    tk.Label(
        header,
        text=f"Инструкция v{guide['guide_version']}  ·  Программа v{guide['app_version']}  ·  {guide.get('updated', '')}",
        bg=card,
        fg=muted,
        font=(font_family, 9),
    ).pack(anchor="w", pady=(4, 0))
    tk.Label(header, text=guide.get("intro", ""), bg=card, fg=muted,
             justify="left", font=(font_family, 9), wraplength=max(520, width - 100)).pack(anchor="w", pady=(8, 0))

    content_host = tk.Frame(window, bg=bg)
    content_host.pack(fill="both", expand=True, padx=16)
    canvas = tk.Canvas(content_host, bg=bg, highlightthickness=0, bd=0)
    scrollbar = ttk.Scrollbar(content_host, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)

    content = tk.Frame(canvas, bg=bg)
    content_id = canvas.create_window((0, 0), window=content, anchor="nw")

    def _resize_content(event=None):
        if event is not None:
            canvas.itemconfigure(content_id, width=max(1, event.width))
            wrap = max(380, event.width - 84)
            for item in wrap_labels:
                try:
                    item.configure(wraplength=wrap)
                except tk.TclError:
                    pass
        canvas.configure(scrollregion=canvas.bbox("all"))

    content.bind("<Configure>", _resize_content)
    canvas.bind("<Configure>", _resize_content)

    def add_label(parent_widget, value, *, size=10, color=text, bold=False,
                  background=card, mono=False, top=0, bottom=0, wrap=True):
        value = str(value)
        widget = tk.Label(
            parent_widget,
            text=value,
            bg=background,
            fg=color,
            justify="left",
            anchor="w",
            font=(mono_family if mono else font_family, size, "bold" if bold else "normal"),
            wraplength=max(380, width - 84) if wrap else 0,
        )
        widget.pack(fill="x", anchor="w", pady=(top, bottom))
        if wrap:
            wrap_labels.append(widget)
        return widget

    def add_card(title, intro_text=None, bullets=None, steps=None, items=None,
                 commands=None, note=None, image_name=None, image_caption=None,
                 callouts=None):
        box = tk.Frame(content, bg=card, padx=20, pady=16, highlightthickness=1,
                       highlightbackground=border, bd=0)
        box.pack(fill="x", padx=8, pady=(0, 12), anchor="n")
        add_label(box, title, size=13, color=text, bold=True, bottom=6)
        if intro_text:
            add_label(box, intro_text, size=9, color=muted, bottom=8)

        if image_name:
            try:
                image_path = load_guide_image(image_name)
                target_width = max(560, min(1040, width - 96))
                try:
                    from PIL import Image, ImageTk
                    with Image.open(image_path) as source:
                        resampling = getattr(Image, "Resampling", Image)
                        source.thumbnail((target_width, 1200), resampling.LANCZOS)
                        photo = ImageTk.PhotoImage(source.copy(), master=window)
                except ImportError:
                    photo = tk.PhotoImage(file=str(image_path), master=window)
                photos.append(photo)
                image_label = tk.Label(box, image=photo, bg=card, bd=0, anchor="w")
                image_label.pack(anchor="w", pady=(3, 6))
                if image_caption:
                    add_label(box, image_caption, size=8, color=muted, bottom=8)
            except Exception as exc:
                add_label(box, "Иллюстрация недоступна: " + str(exc), size=8, color=muted, bottom=8)

        if callouts:
            for callout in callouts:
                row = tk.Frame(box, bg=card)
                row.pack(fill="x", anchor="w", pady=3)
                tk.Label(row, text=str(callout.get("number", "•")), bg=accent, fg="#ffffff",
                         width=2, font=(font_family, 9, "bold"), padx=4, pady=2).pack(side="left", anchor="n", padx=(0, 9))
                details = tk.Frame(row, bg=card)
                details.pack(side="left", fill="x", expand=True)
                add_label(details, callout.get("title", ""), size=9, color=text, bold=True)
                add_label(details, callout.get("text", ""), size=9, color=muted, bottom=2)

        for index, step in enumerate(steps or [], 1):
            add_label(box, f"{index}.  {step}", size=9, color=text, top=2, bottom=2)
        for bullet in bullets or []:
            add_label(box, "•  " + str(bullet), size=9, color=text, top=2, bottom=2)
        for item in items or []:
            if isinstance(item, dict):
                title_text = str(item.get("title", ""))
                body_text = str(item.get("text", ""))
                add_label(box, f"•  {title_text}: {body_text}", size=9, color=text, top=2, bottom=2)
            else:
                add_label(box, "•  " + str(item), size=9, color=text, top=2, bottom=2)
        if commands:
            command_box = tk.Frame(box, bg="#fafafc", padx=12, pady=8,
                                   highlightthickness=1, highlightbackground=border)
            command_box.pack(fill="x", pady=(7, 4))
            for command in commands:
                add_label(command_box, command, size=8, color=text, mono=True, top=2, bottom=2)
        if note:
            note_box = tk.Frame(box, bg=accent_tint, padx=12, pady=9,
                                highlightthickness=1, highlightbackground="#e6b995")
            note_box.pack(fill="x", pady=(9, 0))
            add_label(note_box, "ПОДСКАЗКА", size=8, color=accent, bold=True, background=accent_tint, bottom=3)
            add_label(note_box, note, size=9, color=text, background=accent_tint)
        return box

    add_card(
        variant.get("heading", "Инструкция"),
        intro_text=variant.get("tagline", ""),
        image_name=variant.get("screenshot"),
        image_caption=variant.get("caption"),
        callouts=variant.get("callouts", []),
    )
    for section in variant.get("sections", []):
        add_card(
            section.get("title", ""),
            intro_text=section.get("intro"),
            bullets=section.get("bullets"),
            steps=section.get("steps"),
            items=section.get("items"),
            commands=section.get("commands"),
            note=section.get("note"),
        )
    for section in guide.get("common_sections", []):
        add_card(
            section.get("title", ""),
            intro_text=section.get("intro"),
            bullets=section.get("bullets"),
            steps=section.get("steps"),
            items=section.get("items"),
            commands=section.get("commands"),
            note=section.get("note"),
        )

    footer = tk.Frame(window, bg=bg, padx=16, pady=10)
    footer.pack(fill="x")
    tk.Label(footer, text="F1 — открыть справку  ·  Esc — закрыть окно",
             bg=bg, fg=muted, font=(font_family, 8)).pack(side="left")
    close_button = ttk.Button(footer, text="Закрыть", command=window.destroy)
    close_button.pack(side="right")
    window.bind("<Escape>", lambda _event: window.destroy())
    window.protocol("WM_DELETE_WINDOW", window.destroy)
    window.grab_set()
    window.focus_set()
    return window
