#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Бенчмарк качества OCR (CER / WER) и скорости обработки на страницу.

Запуск:
  python benchmarks/ocr_benchmark.py
  python benchmarks/ocr_benchmark.py --profiles default,preprocess,force_ocr,clean_md
  python benchmarks/ocr_benchmark.py --corpus D:\\anonymized_scans --save-json before.json
  python benchmarks/ocr_benchmark.py --compare benchmarks/baseline-windows.json
"""

import argparse
import datetime
import json
import math
import importlib.metadata
import os
import re
import sys
import tempfile
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import converter_unified as cu
from benchmarks.ocr_corpus import build_synthetic_corpus, load_custom_corpus
from benchmarks.baseline_gate import corpus_manifest, compare_reports, validate_report

PROFILES = {
    "default": {
        "label": "default (авто, без препроцессинга Tesseract)",
        "force_ocr": False,
        "preprocess": True,
        "preprocess_tesseract": False,
        "clean_md": False,
    },
    "preprocess": {
        "label": "preprocess (авто + препроцессинг Tesseract)",
        "force_ocr": False,
        "preprocess": True,
        "preprocess_tesseract": True,
        "clean_md": False,
    },
    "force_ocr": {
        "label": "force_ocr (OCR всех страниц, включая текстовые)",
        "force_ocr": True,
        "preprocess": True,
        "preprocess_tesseract": False,
        "clean_md": False,
    },
    "clean_md": {
        "label": "clean_md (default + smart_clean_markdown)",
        "force_ocr": False,
        "preprocess": True,
        "preprocess_tesseract": False,
        "clean_md": True,
    },
}


def levenshtein_distance(seq_a, seq_b):
    """Точное расстояние Левенштейна за O(min(len(a), len(b))) памяти."""
    if seq_a == seq_b:
        return 0
    if len(seq_a) < len(seq_b):
        seq_a, seq_b = seq_b, seq_a
    if not seq_b:
        return len(seq_a)
    prev = list(range(len(seq_b) + 1))
    for i, item_a in enumerate(seq_a, 1):
        curr = [i]
        for j, item_b in enumerate(seq_b, 1):
            cost = 0 if item_a == item_b else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def normalize_for_eval(text, ignore_case=False):
    """Убирает служебные заголовки страниц `## Страница N` и схлопывает пробелы."""
    cleaned = re.sub(r"(?m)^\s*##\s+Страница\s+\d+\s*$", " ", text)
    cleaned = cleaned.replace("\u00a0", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if ignore_case:
        cleaned = cleaned.lower()
    return cleaned


def compute_error_rates(reference, hypothesis, ignore_case=False):
    """Возвращает метрики CER и WER (в долях 0..1+ и абсолютных ошибках)."""
    ref = normalize_for_eval(reference, ignore_case=ignore_case)
    hyp = normalize_for_eval(hypothesis, ignore_case=ignore_case)

    char_err = levenshtein_distance(ref, hyp)
    ref_chars = len(ref)
    cer = char_err / ref_chars if ref_chars else (0.0 if not hyp else 1.0)

    ref_words = ref.split() if ref else []
    hyp_words = hyp.split() if hyp else []
    word_err = levenshtein_distance(ref_words, hyp_words)
    ref_word_count = len(ref_words)
    wer = word_err / ref_word_count if ref_word_count else (0.0 if not hyp_words else 1.0)

    return {
        "cer": cer,
        "wer": wer,
        "char_errors": char_err,
        "ref_chars": ref_chars,
        "word_errors": word_err,
        "ref_words": ref_word_count,
    }


def evaluate_profile(docs, profile_name, *, dpi=300, lang="rus+eng",
                     engine="tesseract", ignore_case=False):
    cfg = PROFILES[profile_name]
    results = []
    total_char_err = 0
    total_ref_chars = 0
    total_word_err = 0
    total_ref_words = 0
    total_pages = 0
    total_sec = 0.0
    ok_count = 0

    with tempfile.TemporaryDirectory(prefix=f"ocr_bench_{profile_name}_") as tmp:
        tmp_dir = Path(tmp)
        for item in docs:
            pdf_path = Path(item["pdf"])
            ref_text = Path(item["txt"]).read_text(encoding="utf-8")
            out_md = tmp_dir / f"{item['id']}.md"

            started = time.perf_counter()
            ok = cu.process_pdf_to_md(
                pdf_path,
                out_md,
                force_ocr=cfg["force_ocr"],
                dpi=dpi,
                lang=lang,
                preprocess=cfg["preprocess"],
                ocr_engine=engine,
                preprocess_tesseract=cfg["preprocess_tesseract"],
                log_callback=lambda _m: None,
            )
            hyp_text = ""
            ok = bool(ok and out_md.is_file())
            if ok:
                hyp_text = out_md.read_text(encoding="utf-8")
                if cfg["clean_md"]:
                    hyp_text = cu.smart_clean_markdown(hyp_text, log_callback=lambda _m: None)
                ok_count += 1
            elapsed = time.perf_counter() - started

            rates = compute_error_rates(ref_text, hyp_text, ignore_case=ignore_case)
            pages = max(1, int(item["pages"]))
            ms_per_page = (elapsed * 1000.0) / pages

            total_char_err += rates["char_errors"]
            total_ref_chars += rates["ref_chars"]
            total_word_err += rates["word_errors"]
            total_ref_words += rates["ref_words"]
            total_pages += pages
            total_sec += elapsed

            results.append({
                "id": item["id"],
                "category": item["category"],
                "pages": pages,
                "ok": bool(ok),
                "seconds": round(elapsed, 4),
                "ms_per_page": round(ms_per_page, 1),
                "cer_pct": round(rates["cer"] * 100.0, 2),
                "wer_pct": round(rates["wer"] * 100.0, 2),
                "char_errors": rates["char_errors"],
                "ref_chars": rates["ref_chars"],
                "word_errors": rates["word_errors"],
                "ref_words": rates["ref_words"],
            })

    micro_cer = (total_char_err / total_ref_chars * 100.0) if total_ref_chars else 0.0
    micro_wer = (total_word_err / total_ref_words * 100.0) if total_ref_words else 0.0
    macro_cer = sum(r["cer_pct"] for r in results) / len(results) if results else 0.0
    macro_wer = sum(r["wer_pct"] for r in results) / len(results) if results else 0.0
    return {
        "profile": profile_name,
        "settings": dict(cfg),
        "label": cfg["label"],
        "documents": results,
        "summary": {
            "docs_ok": ok_count,
            "docs_total": len(results),
            "pages": total_pages,
            "micro_cer_pct": round(micro_cer, 2),
            "micro_wer_pct": round(micro_wer, 2),
            "macro_cer_pct": round(macro_cer, 2),
            "macro_wer_pct": round(macro_wer, 2),
            "total_seconds": round(total_sec, 3),
            "ms_per_page": round((total_sec * 1000.0) / max(1, total_pages), 1),
            "char_errors": total_char_err,
            "ref_chars": total_ref_chars,
            "word_errors": total_word_err,
            "ref_words": total_ref_words,
        },
    }


def format_markdown_report(report, baseline=None):
    lines = [
        f"## OCR Benchmark (`Converter Unified v{report['version']}`)",
        "",
        f"- **Платформа:** `{report['platform']}` | **Движок:** `{report['engine']}` | "
        f"**Языки:** `{report['lang']}` | **DPI:** `{report['dpi']}`",
        f"- **Корпус:** `{report['corpus']}` ({report['doc_count']} документов)",
        "",
        "### Сводка по профилям (micro-average)",
        "",
        "| Профиль | OK | Стр. | CER % | WER % | Ошибок симв. | Время (с) | мс/стр |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for pname, pdata in report["profiles"].items():
        s = pdata["summary"]
        lines.append(
            f"| `{pname}` | {s['docs_ok']}/{s['docs_total']} | {s['pages']} | "
            f"{s['micro_cer_pct']:.2f}% | {s['micro_wer_pct']:.2f}% | "
            f"{s['char_errors']}/{s['ref_chars']} | {s['total_seconds']:.2f} | "
            f"{s['ms_per_page']:.0f} |"
        )

    lines.extend(["", "### Детализация по документам (CER % / время)", ""])
    pnames = list(report["profiles"].keys())
    header = "| Документ | Стр. | " + " | ".join(f"`{p}`" for p in pnames) + " |"
    sep = "| --- | ---: | " + " | ".join("---:" for _ in pnames) + " |"
    lines.extend([header, sep])

    first_docs = report["profiles"][pnames[0]]["documents"]
    for idx, d in enumerate(first_docs):
        cells = []
        for p in pnames:
            row = report["profiles"][p]["documents"][idx]
            mark = "" if row["ok"] else " FAIL"
            cells.append(f"{row['cer_pct']:.2f}% ({row['seconds']:.2f}s){mark}")
        lines.append(f"| `{d['id']}` | {d['pages']} | " + " | ".join(cells) + " |")

    if baseline is not None:
        lines.extend(["", "### Сравнение с baseline (до → после)", ""])
        lines.append("| Профиль | ΔCER (п.п.) | ΔWER (п.п.) | ΔВремя (%) |")
        lines.append("| --- | ---: | ---: | ---: |")
        for pname, pdata in report["profiles"].items():
            base_p = baseline.get("profiles", {}).get(pname)
            if not base_p:
                continue
            cur_s = pdata["summary"]
            old_s = base_p["summary"]
            d_cer = cur_s["micro_cer_pct"] - old_s["micro_cer_pct"]
            d_wer = cur_s["micro_wer_pct"] - old_s["micro_wer_pct"]
            d_t = (
                (cur_s["total_seconds"] - old_s["total_seconds"])
                / old_s["total_seconds"] * 100.0
                if old_s["total_seconds"] > 0 else 0.0
            )
            lines.append(
                f"| `{pname}` | {d_cer:+.2f} | {d_wer:+.2f} | {d_t:+.1f}% |"
            )

    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Бенчмарк качества и скорости OCR")
    parser.add_argument("--corpus", type=str, default=None,
                        help="Папка с парами <name>.pdf + <name>.txt "
                             "(по умолчанию — встроенный синтетический корпус)")
    parser.add_argument("--profiles", type=str,
                        default="default,preprocess,force_ocr,clean_md",
                        help="Список профилей через запятую: "
                             + ",".join(PROFILES.keys()))
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--lang", type=str, default=cu.OCR_LANG_DEFAULT)
    parser.add_argument("--engine", type=str, default="tesseract",
                        choices=["tesseract", "rapidocr", "easyocr"])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--ignore-case", action="store_true")
    parser.add_argument("--save-json", type=str, default=None,
                        help="Сохранить полный JSON-отчёт по пути")
    parser.add_argument("--compare", type=str, default=None,
                        help="Сравнить с сохранённым baseline JSON")
    parser.add_argument("--fail-on-regression", type=float, default=None,
                        help="Вернуть код 1, если CER любого выбранного профиля вырос "
                             "больше чем на N п.п. относительно --compare")
    parser.add_argument('--fail-on-wer-regression', type=float, default=None,
                        help='Порог роста WER любого выбранного профиля в процентных пунктах')
    parser.add_argument('--fail-on-slowdown', type=float, default=None,
                        help='Порог роста времени на страницу в процентах; требует сопоставимой машины')
    parser.add_argument("--ci-notice", action="store_true",
                        help="Вывести краткий ASCII ::notice:: для GitHub Actions "
                             "и дописать таблицу в GITHUB_STEP_SUMMARY")
    args = parser.parse_args(argv)

    selected_profiles = [p.strip() for p in args.profiles.split(",") if p.strip()]
    if not selected_profiles or len(set(selected_profiles)) != len(selected_profiles):
        parser.error('Нужен непустой список уникальных профилей')
    if not 24 <= args.dpi <= 1200:
        parser.error('--dpi должен быть от 24 до 1200')
    for threshold in (args.fail_on_regression, args.fail_on_wer_regression, args.fail_on_slowdown):
        if threshold is not None and (not math.isfinite(threshold) or threshold < 0):
            parser.error('Пороги должны быть конечными неотрицательными числами')
        if threshold is not None and not args.compare:
            parser.error('Порог регрессии требует --compare')
    for p in selected_profiles:
        if p not in PROFILES:
            parser.error(f"Неизвестный профиль '{p}'. Доступны: {', '.join(PROFILES)}")

    if cu.resolve_actual_engine(args.engine) != args.engine:
        print('Запрошенный OCR-движок недоступен; бенчмарк не подменяет его другим движком.')
        return 1
    if args.engine == "tesseract":
        texe, tlangs, _ = cu.detect_tesseract_info()
        if not texe:
            print("❌ Tesseract не найден. Установите его (setup-ocr.ps1) перед запуском.")
            return 1
        needed = [part.strip() for part in args.lang.split("+") if part.strip()]
        missing = [l for l in needed if tlangs and l not in tlangs]
        if missing:
            print(f"❌ Отсутствуют языки Tesseract: {', '.join(missing)} "
                  f"(доступны: {', '.join(tlangs)})")
            return 1

    baseline = None
    if args.compare:
        try:
            baseline = json.loads(Path(args.compare).read_text(encoding="utf-8"))
            validate_report(baseline)
        except (OSError, ValueError) as exc:
            print(f'Ошибка baseline: {exc}')
            return 2

    temp_ctx = None
    try:
        if args.corpus:
            docs = load_custom_corpus(args.corpus)
            corpus_label = str(Path(args.corpus).name)
        else:
            temp_ctx = tempfile.TemporaryDirectory(prefix="cu_ocr_corpus_")
            docs = build_synthetic_corpus(temp_ctx.name, seed=args.seed)
            corpus_label = f"synthetic(seed={args.seed})"

        manifest = corpus_manifest(docs)
        profile_reports = {}
        for pname in selected_profiles:
            profile_reports[pname] = evaluate_profile(
                docs, pname, dpi=args.dpi, lang=args.lang,
                engine=args.engine, ignore_case=args.ignore_case,
            )

        report = {
            "report_schema": 2,
            "corpus_manifest": manifest,
            "ignore_case": args.ignore_case,
            "runtime_packages": {name: importlib.metadata.version(name) for name in ('PyMuPDF', 'Pillow')},
            "version": cu.VERSION,
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "engine": args.engine,
            "lang": args.lang,
            "dpi": args.dpi,
            "corpus": corpus_label,
            "doc_count": len(docs),
            "profiles": profile_reports,
        }
    except (OSError, ValueError) as exc:
        print(f'Бенчмарк не выполнен: {exc}')
        return 2
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()

    failures = []
    comparison_error = None
    try:
        validate_report(report)
        if baseline is not None:
            failures = compare_reports(report, baseline, cer_limit=args.fail_on_regression,
                wer_limit=args.fail_on_wer_regression, slowdown_limit=args.fail_on_slowdown)
    except ValueError as exc:
        comparison_error = str(exc)
    md = format_markdown_report(report, baseline=baseline if comparison_error is None else None)
    print(md)

    if args.save_json:
        dest = Path(args.save_json)
        dest.parent.mkdir(parents=True, exist_ok=True)
        cu.atomic_write_text(
            dest, json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
        print(f"Saved JSON report: {dest}")

    if args.ci_notice:
        parts = []
        for pname, pdata in report["profiles"].items():
            s = pdata["summary"]
            parts.append(
                f"{pname}:CER={s['micro_cer_pct']:.2f}%,WER={s['micro_wer_pct']:.2f}%,"
                f"t={s['total_seconds']:.2f}s({s['ms_per_page']:.0f}ms/p)"
            )
        print("::notice title=OCR Benchmark Summary::" + " | ".join(parts))
        doc_parts = []
        for idx, d in enumerate(report["profiles"][selected_profiles[0]]["documents"]):
            per_p = "/".join(
                f"{p}={report['profiles'][p]['documents'][idx]['cer_pct']:.2f}%"
                for p in selected_profiles
            )
            doc_parts.append(f"{d['id']}[{per_p}]")
        print("::notice title=OCR Benchmark Per-Doc::" + " ; ".join(doc_parts))
        summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_file:
            with open(summary_file, "a", encoding="utf-8") as fh:
                fh.write("\n" + md + "\n")

    if comparison_error is not None:
        print('OCR-проверка не принята: ' + comparison_error)
        if args.ci_notice:
            escaped = comparison_error.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
            print('::error title=OCR acceptance::' + escaped)
        return 2
    if failures:
        print('Регрессия OCR:\n' + '\n'.join(failures))
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
