#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end smoke test for the built standalone ConverterUnified.exe."""

import io
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

from PIL import Image, ImageDraw, ImageFont
import pymupdf


def _make_minimal_docx(path, paragraph_text):
    """Создаёт минимальный валидный .docx через stdlib zipfile (без python-docx)."""
    escaped = _xml_escape(paragraph_text)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>',
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            '</Relationships>',
        )
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body><w:p><w:r><w:t>{escaped}</w:t></w:r></w:p></w:body>'
            '</w:document>',
        )


def run_exe(exe, cwd, *args, expect_code=0, timeout=120):
    proc = subprocess.run(
        [str(exe), *map(str, args)],
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if expect_code is not None and proc.returncode != expect_code:
        raise AssertionError(
            f"Command {args} exited with {proc.returncode}, expected {expect_code}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def main():
    args = [a for a in sys.argv[1:] if a != "--ci-notice"]
    ci_notice = "--ci-notice" in sys.argv[1:]
    if not args:
        raise SystemExit(
            "Usage: python tests/smoke_exe.py [--ci-notice] <path-to-ConverterUnified.exe>"
        )
    exe = Path(args[0]).resolve()
    if not exe.is_file():
        raise SystemExit(f"Executable not found: {exe}")

    exe_mb = exe.stat().st_size / (1024 * 1024)
    internal_dir = exe.parent / "_internal"
    bundle_kind = "onedir" if internal_dir.is_dir() else "onefile"
    if internal_dir.is_dir():
        total_mb = sum(
            p.stat().st_size for p in exe.parent.rglob("*") if p.is_file()
        ) / (1024 * 1024)
        print(f"Smoke testing ({bundle_kind}): {exe} (exe {exe_mb:.1f} MB, dir {total_mb:.1f} MB)")
    else:
        total_mb = exe_mb
        print(f"Smoke testing ({bundle_kind}): {exe} ({exe_mb:.1f} MB)")

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        # 1. --version (cold + warm startup latency), --help, --check
        t0 = time.perf_counter()
        ver = run_exe(exe, root, "--version")
        cold_ms = (time.perf_counter() - t0) * 1000.0
        assert "Converter Unified" in ver.stdout, ver.stdout
        assert "4.2.0" in ver.stdout, ver.stdout
        assert "https://ymaster.ru/" in ver.stdout, ver.stdout
        assert "2026" in ver.stdout, ver.stdout
        is_native = "(native)" in ver.stdout.lower()
        if is_native:
            bundle_kind = "native"
        t1 = time.perf_counter()
        run_exe(exe, root, "--version")
        warm_ms = (time.perf_counter() - t1) * 1000.0
        print(
            f"  [OK] --version: {ver.stdout.strip()} "
            f"(cold {cold_ms:.0f} ms, warm {warm_ms:.0f} ms)"
        )

        hlp = run_exe(exe, root, "--help")
        assert "--mode" in hlp.stdout and "compress" in hlp.stdout, hlp.stdout
        print("  [OK] --help")

        chk = run_exe(exe, root, "--check")
        assert ("PyMuPDF" in chk.stdout) or ("PDFium" in chk.stdout), chk.stdout
        print("  [OK] --check")

        # 2. GUI smoke test (verifies tkinter + ttk + widget creation inside .exe)
        gui = run_exe(exe, root, "--gui-smoke")
        assert "GUI_SMOKE_OK" in gui.stdout, gui.stdout
        print("  [OK] --gui-smoke")

        # 3. TXT + HTML + DOCX + Cyrillic + [1] -> MD + cache hit
        txt = root / "Отчёт [1].txt"
        txt.write_text("Проверка TXT 00017", encoding="utf-8")
        html = root / "Страница & Тест.html"
        html.write_text("<h1>Заголовок</h1><p>HTML body</p>", encoding="utf-8")
        docx_path = root / "Документ [2].docx"
        _make_minimal_docx(docx_path, "Проверка DOCX встроенным конвертером")

        run_exe(exe, root, "--auto", "--mode", "md", txt, html, docx_path)
        assert "Проверка TXT 00017" in txt.with_suffix(".md").read_text(encoding="utf-8")
        assert "HTML body" in html.with_suffix(".md").read_text(encoding="utf-8")
        assert "Проверка DOCX" in docx_path.with_suffix(".md").read_text(encoding="utf-8")

        rerun = run_exe(exe, root, "--auto", "--mode", "md", txt, html, docx_path)
        assert "Из кэша: 3" in rerun.stdout, rerun.stdout
        print("  [OK] TXT/HTML/DOCX -> MD + cache hit")

        # 4. Text PDF -> MD, compress, raster PDF
        pdf = root / "Договор [3].pdf"
        with pymupdf.open() as doc:
            page = doc.new_page()
            for i in range(60):
                page.insert_text((30, 20 + 12 * i), "Contract sample line 12345")
            doc.save(pdf)

        run_exe(exe, root, "--auto", "--mode", "compress", pdf)
        compressed = pdf.with_stem(pdf.stem + "_сжатый")
        assert compressed.is_file() and compressed.stat().st_size > 0
        if is_native:
            assert compressed.stat().st_size <= pdf.stat().st_size
        else:
            assert compressed.stat().st_size < pdf.stat().st_size
        with pymupdf.open(compressed) as cdoc:
            assert len(cdoc) == 1
        print("  [OK] --mode compress")

        # 4a. --estimate calibration & live sensitivity check vs actual output
        import re as _re
        est_lo = run_exe(exe, root, "--estimate", "--mode", "pdf", "--dpi", "100", "--quality", "40", pdf)
        est_hi = run_exe(exe, root, "--estimate", "--mode", "pdf", "--dpi", "300", "--quality", "85", pdf)
        m_lo = _re.search(r"expected_bytes=(\d+)", est_lo.stdout)
        m_hi = _re.search(r"expected_bytes=(\d+)", est_hi.stdout)
        assert m_lo and m_hi, (est_lo.stdout, est_hi.stdout)
        assert int(m_hi.group(1)) > int(m_lo.group(1)) * 3, (est_lo.stdout, est_hi.stdout)

        est_std = run_exe(
            exe, root, "--estimate", "--mode", "pdf", "--preset", "economy",
            "--dpi", "120", "--stamp", "КОПИЯ ВЕРНА", pdf,
        )
        m_std = _re.search(r"expected_bytes=(\d+)", est_std.stdout)
        assert m_std, est_std.stdout
        est_pred_b = int(m_std.group(1))

        run_exe(
            exe, root, "--auto", "--mode", "pdf", "--preset", "economy",
            "--dpi", "120", "--stamp", "КОПИЯ ВЕРНА", "--report", root / "rep.csv", pdf,
        )
        scans = [
            p for p in root.iterdir()
            if p.name.startswith("Договор [3]_скан_") and p.name.endswith("KB.pdf")
        ]
        assert len(scans) == 1, list(root.iterdir())
        actual_scan_b = scans[0].stat().st_size
        est_err_pct = abs(est_pred_b - actual_scan_b) / max(1, actual_scan_b) * 100.0
        # 4b. Multi-preset real Windows estimator calibration check on realistic 2-page A4 contract
        calib_pdf = root / "calib_2p.pdf"
        with pymupdf.open() as cdoc:
            for pno in range(2):
                cp = cdoc.new_page(width=595, height=842)
                for li in range(44):
                    cp.insert_text(
                        (42, 44 + li * 17.2),
                        f"Clause {pno + 1}.{li + 1}: Construction contract delivery schedule ref 2026-{li:03d} - 125,000 RUB.",
                        fontsize=9.2,
                    )
            cdoc.save(calib_pdf)
        preset_errs = []
        preset_parts = []
        for pr in ("economy", "standard", "high", "color"):
            p_out_dir = root / f"cal_{pr}"
            p_out_dir.mkdir(exist_ok=True)
            p_in = p_out_dir / f"calib_{pr}.pdf"
            p_in.write_bytes(calib_pdf.read_bytes())
            pe = run_exe(exe, p_out_dir, "--estimate", "--mode", "pdf", "--preset", pr, p_in)
            mp = _re.search(r"expected_bytes=(\d+)", pe.stdout)
            assert mp, pe.stdout
            pred_b = int(mp.group(1))
            run_exe(exe, p_out_dir, "--auto", "--no-cache", "--mode", "pdf", "--preset", pr, p_in)
            outs = [q for q in p_out_dir.glob("*.pdf") if q.name != p_in.name]
            assert len(outs) == 1, list(p_out_dir.iterdir())
            act_b = outs[0].stat().st_size
            err_p = (pred_b - act_b) / max(1, act_b) * 100.0
            preset_errs.append(abs(err_p))
            preset_parts.append(f"{pr}:{pred_b//1024}/{act_b//1024}KB({err_p:+.0f}%)")
        calib_mape = sum(preset_errs) / len(preset_errs)
        est_ratio_info = f"MAPE={calib_mape:.1f}% [{' '.join(preset_parts)}] smoke={est_pred_b//1024}/{actual_scan_b//1024}KB({est_err_pct:.0f}%)"
        print(f"::notice title=Estimator Calib ({bundle_kind})::{est_ratio_info}", flush=True)
        assert calib_mape < 35.0, f"Estimator MAPE too high on Windows: {est_ratio_info}"
        rep_raw = (root / "rep.csv").read_bytes()
        assert rep_raw.startswith(b"\xef\xbb\xbf") and ";" in rep_raw.decode("utf-8-sig")
        with pymupdf.open(scans[0]) as sdoc:
            assert len(sdoc) == 1
            meta = sdoc.metadata or {}
            assert "ymaster.ru" in (meta.get("producer", "") + meta.get("creator", "")), meta
        print(f"  [OK] --mode pdf (preset + stamp + metadata + CSV + estimate {est_ratio_info}):", scans[0].name)

        # 4b. --mode merge & --mode split
        mp1 = root / "m1.pdf"
        mp2 = root / "m2.pdf"
        for mp, tag in ((mp1, "M1"), (mp2, "M2")):
            with pymupdf.open() as d:
                d.new_page().insert_text((30, 40), f"{tag}-P1")
                d.new_page().insert_text((30, 40), f"{tag}-P2")
                d.save(mp)
        run_exe(exe, root, "--auto", "--mode", "merge", "--merge-name", "Склейка", mp1, mp2)
        merged_pdf = root / "Склейка.pdf"
        assert merged_pdf.is_file()
        with pymupdf.open(merged_pdf) as mdoc:
            assert len(mdoc) == 4, len(mdoc)
        split_out = root / "split_out"
        run_exe(exe, root, "--auto", "--mode", "split", "--split-every", "2", "-o", split_out, merged_pdf)
        split_parts = sorted(split_out.rglob("*.pdf"))
        assert len(split_parts) == 2, split_parts
        print("  [OK] --mode merge & --mode split")

        # 4c. Live tamper-resistance check on a temporary copy of native .exe
        if is_native:
            orig_bytes = exe.read_bytes()
            needle = 'ООО "Ямастер"'.encode("utf-8")
            idx = orig_bytes.find(needle)
            if idx >= 0:
                patched = bytearray(orig_bytes)
                patched[idx + len(needle) - 2] ^= 0x01
                tampered_exe = root / "tampered.exe"
                tampered_exe.write_bytes(bytes(patched))
                run_exe(tampered_exe, root, "--version", expect_code=77)
                print("  [OK] tamper-detection check (exit code 77)")

        run_exe(exe, root, "--auto", "--mode", "md", pdf)
        assert "Contract sample line 12345" in pdf.with_suffix(".md").read_text(encoding="utf-8")
        print("  [OK] text PDF -> MD")

        # 5. Corrupt PDF isolates failure and exits with 1
        bad = root / "broken.pdf"
        bad.write_bytes(b"not a pdf")
        run_exe(exe, root, "--auto", "--mode", "md", bad, expect_code=1)
        assert not bad.with_suffix(".md").exists()
        print("  [OK] corrupt PDF isolation + exit code 1")

        # 6. OCR on scanned PDF + mixed PDF when CONVERTER_TEST_OCR=1
        if os.environ.get("CONVERTER_TEST_OCR") == "1":
            scan_pdf = root / "Скан [4].pdf"
            img = Image.new("RGB", (1400, 300), "white")
            font = ImageFont.truetype("arial.ttf" if os.name == "nt" else "DejaVuSans.ttf", 65)
            ImageDraw.Draw(img).text((60, 80), "Проверка документа Invoice", font=font, fill="black")
            buf = io.BytesIO()
            img.save(buf, "PNG")
            with pymupdf.open() as doc:
                p = doc.new_page(width=560, height=120)
                p.insert_image(p.rect, stream=buf.getvalue())
                doc.save(scan_pdf)
            run_exe(exe, root, "--auto", "--no-cache", "--mode", "md", scan_pdf)
            ocr_text = scan_pdf.with_suffix(".md").read_text(encoding="utf-8").lower()
            for word in ("проверка", "документа", "invoice"):
                assert word in ocr_text, ocr_text
            # Missing OCR language must fail without leaving an extra .md
            md_before = len(list(root.glob("*.md")))
            bad_ocr = run_exe(
                exe, root, "--auto", "--no-cache", "--mode", "md",
                "--ocr-lang", "missing_model", scan_pdf, expect_code=None,
            )
            assert bad_ocr.returncode != 0
            assert len(list(root.glob("*.md"))) == md_before
            print("  [OK] OCR PDF -> MD + missing model failure")

            # Mixed PDF (native text + scanned page)
            mixed_pdf = root / "Смешанный [5].pdf"
            exact = "Ref: 0O1Il-2026 / 000173"
            with pymupdf.open() as doc:
                for _ in range(3):
                    doc.new_page().insert_text((40, 60), exact, fontsize=14)
                p = doc.new_page(width=560, height=120)
                p.insert_image(p.rect, stream=buf.getvalue())
                doc.save(mixed_pdf)
            run_exe(exe, root, "--auto", "--no-cache", "--mode", "md", mixed_pdf)
            mixed_text = mixed_pdf.with_suffix(".md").read_text(encoding="utf-8")
            assert mixed_text.count(exact) == 3, mixed_text
            assert "invoice" in mixed_text.split("## Страница 4")[1].lower(), mixed_text
            print("  [OK] mixed PDF -> MD (native + selective OCR)")

    if ci_notice:
        print(
            f"::notice title=EXE Smoke ({bundle_kind})::"
            f"kind={bundle_kind} | exe={exe_mb:.1f}MB | total={total_mb:.1f}MB | "
            f"start_cold={cold_ms:.0f}ms | start_warm={warm_ms:.0f}ms | {est_ratio_info}",
            flush=True,
        )
    print("ALL EXE SMOKE TESTS PASSED!")


if __name__ == "__main__":
    try:
        main()
    except BaseException as exc:
        raw = f"{type(exc).__name__}: {exc}".replace("\r", " ").replace("\n", " | ")
        safe = raw.encode("ascii", "backslashreplace").decode("ascii")[:900]
        print(f"::error::{safe}", flush=True)
        raise
