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
import xml.etree.ElementTree as ET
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
        assert "17.15.39" in ver.stdout, ver.stdout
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
        if is_native:
            supervised = run_exe(exe, root, "--self-test-word-supervisor", timeout=45)
            assert "SUPERVISOR_OK" in supervised.stdout, supervised.stdout + supervised.stderr
            print("  [OK] native process/job timeout and cancellation (no Word required)")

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

        office_pdf = root / "Office sample.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((40, 50), "Name")
            page.insert_text((200, 50), "Value")
            page.insert_text((40, 80), "Alpha")
            page.insert_text((200, 80), "42")
            doc.save(office_pdf)
        original = office_pdf.read_bytes()
        for mode, ext, part in (("pdfdocx", ".docx", "word/document.xml"),
                                 ("pdfxlsx", ".xlsx", "xl/worksheets/sheet1.xml")):
            run_exe(exe, root, "--auto", "--no-cache", "--mode", mode, office_pdf)
            result = office_pdf.with_suffix(ext)
            with zipfile.ZipFile(result) as archive:
                for name in archive.namelist():
                    if name.endswith((".xml", ".rels")):
                        ET.fromstring(archive.read(name))
                contents = archive.read(part).decode("utf-8")
                assert "Alpha" in contents and "42" in contents, contents
                if ext == ".xlsx":
                    assert 'r="B1"' in contents and 't="inlineStr"' in contents, contents
            run_exe(exe, root, "--auto", "--no-cache", "--mode", mode, office_pdf)
            assert (root / (office_pdf.stem + "_1" + ext)).is_file()
        assert office_pdf.read_bytes() == original
        print("  [OK] PDF -> DOCX/XLSX with unique names")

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

        # Reusing an output name and deliberately matching an input stem must never
        # overwrite either the previous output or the source PDF.
        prior_merge = merged_pdf.read_bytes()
        source_m1 = mp1.read_bytes()
        run_exe(exe, root, "--auto", "--mode", "merge", "--merge-name", "Склейка", mp1, mp2)
        merged_pdf_1 = root / "Склейка_1.pdf"
        assert merged_pdf.read_bytes() == prior_merge
        assert merged_pdf_1.is_file()
        run_exe(exe, root, "--auto", "--mode", "merge", "--merge-name", "m1", mp1, mp2)
        merged_m1 = root / "m1_1.pdf"
        assert mp1.read_bytes() == source_m1
        assert merged_m1.is_file()
        with pymupdf.open(merged_m1) as mdoc:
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
            # Office export uses direct text for digital pages and Tesseract word boxes for scans.
            for mode, ext, part in (("pdfdocx", ".docx", "word/document.xml"),
                                    ("pdfxlsx", ".xlsx", "xl/worksheets/sheet1.xml")):
                run_exe(exe, root, "--auto", "--no-cache", "--mode", mode, scan_pdf)
                with zipfile.ZipFile(scan_pdf.with_suffix(ext)) as z:
                    text = z.read(part).decode("utf-8").lower()
                    assert "invoice" in text, text
                before = len(list(root.glob("*" + ext)))
                bad_office = run_exe(exe, root, "--auto", "--no-cache", "--mode", mode,
                                     "--ocr-lang", "missing_model", scan_pdf, expect_code=None)
                assert bad_office.returncode != 0
                assert len(list(root.glob("*" + ext))) == before
            print("  [OK] scanned PDF -> DOCX/XLSX + missing model failure")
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
            for mode, ext, part in (("pdfdocx", ".docx", "word/document.xml"),
                                    ("pdfxlsx", ".xlsx", "xl/worksheets/sheet4.xml")):
                run_exe(exe, root, "--auto", "--no-cache", "--mode", mode, mixed_pdf)
                with zipfile.ZipFile(mixed_pdf.with_suffix(ext)) as z:
                    assert "invoice" in z.read(part).decode("utf-8").lower()
                    native_part = "word/document.xml" if ext == ".docx" else "xl/worksheets/sheet1.xml"
                    assert "2026" in z.read(native_part).decode("utf-8")
            print("  [OK] mixed PDF -> Office")

        # 8. Real Windows SendTo shortcut round-trip (--install-sendto / COM inspect / --remove-sendto)
        if os.name == "nt":
            expected_lnk_name = "Converter Unified (Native).lnk" if is_native else "Converter Unified.lnk"
            sendto_dir = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "SendTo"
            lnk_path = sendto_dir / expected_lnk_name
            try:
                inst = run_exe(exe, root, "--install-sendto")
                assert "SENDTO_INSTALLED" in inst.stdout, inst.stdout
                assert lnk_path.is_file(), f"SendTo link not created: {lnk_path}"
                ps_check = (
                    "$ErrorActionPreference='Stop';"
                    "$sc=(New-Object -ComObject WScript.Shell).CreateShortcut($env:CU_LNK);"
                    "Write-Output ($sc.TargetPath + '|' + $sc.WorkingDirectory + '|' + $sc.IconLocation);"
                )
                cenv = os.environ.copy()
                cenv["CU_LNK"] = str(lnk_path)
                insp = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command", ps_check],
                    env=cenv, capture_output=True, text=True, encoding="utf-8", timeout=20,
                )
                assert insp.returncode == 0, insp.stderr
                tgt, wdir, icon_loc = (insp.stdout.strip().split("|") + ["", "", ""])[:3]
                assert Path(tgt).resolve() == exe.resolve(), f"TargetPath mismatch: {tgt} != {exe}"
                assert Path(wdir).resolve() == exe.parent.resolve(), f"WorkingDir mismatch: {wdir} != {exe.parent}"
                assert str(exe.name).lower() in icon_loc.lower(), f"IconLocation missing exe: {icon_loc}"
                print(f"  [OK] SendTo install + COM verify: {lnk_path.name} -> {tgt}")
            finally:
                rem = run_exe(exe, root, "--remove-sendto")
                assert "SENDTO_REMOVED" in rem.stdout or "SENDTO_ABSENT" in rem.stdout, rem.stdout
                assert not lnk_path.exists(), f"SendTo link still exists after remove: {lnk_path}"
            print("  [OK] SendTo remove verified")

        # 9. Harsh stress, speed & concurrency reliability battery
        stress_info = ""
        stress_dir = root / "stress"
        stress_dir.mkdir()

        # 9a. 30-page streaming scan throughput benchmark (150 DPI, standard preset)
        big_pdf = stress_dir / "Договор_30стр.pdf"
        with pymupdf.open() as bdoc:
            for pno in range(30):
                bp = bdoc.new_page(width=595, height=842)
                for li in range(28):
                    bp.insert_text(
                        (42, 46 + li * 25),
                        f"Page {pno + 1}/30 Line {li + 1}: High-volume streaming stress contract 2026-{li:02d}.",
                        fontsize=10,
                    )
            bdoc.save(big_pdf)
        t_big = time.perf_counter()
        run_exe(exe, stress_dir, "--auto", "--no-cache", "--mode", "pdf", "--preset", "standard", big_pdf, timeout=180)
        big_sec = time.perf_counter() - t_big
        big_ms_per_page = (big_sec / 30.0) * 1000.0
        big_outs = [q for q in stress_dir.glob("Договор_30стр_скан_*.pdf")]
        assert len(big_outs) == 1, list(stress_dir.iterdir())
        with pymupdf.open(big_outs[0]) as check_big:
            assert len(check_big) == 30, len(check_big)
        # Ensure no leftover temp artifacts
        leftovers = [q.name for q in stress_dir.iterdir() if ".tmp_" in q.name or q.name.startswith(".cu_")]
        assert not leftovers, f"Leftover temp files: {leftovers}"
        print(f"  [OK] 30-page scan benchmark: {big_sec:.2f}s ({big_ms_per_page:.0f} ms/page)")

        # 9b. Lossless merge (20 PDFs = 40 pages) + split (--split-every 6 -> 7 parts = 40 pages)
        ms_dir = stress_dir / "merge_split"
        ms_dir.mkdir()
        merge_inputs = []
        for idx in range(20):
            mp = ms_dir / f"part_{idx:02d} [x].pdf"
            with pymupdf.open() as md:
                md.new_page().insert_text((40, 50), f"DOC-{idx:02d}-P1")
                md.new_page().insert_text((40, 50), f"DOC-{idx:02d}-P2")
                md.save(mp)
            merge_inputs.append(mp)
        run_exe(exe, ms_dir, "--auto", "--mode", "merge", "--merge-name", "BigMerged", "-o", ms_dir, *merge_inputs)
        merged_40 = ms_dir / "BigMerged.pdf"
        assert merged_40.is_file()
        with pymupdf.open(merged_40) as mdoc:
            assert len(mdoc) == 40, len(mdoc)
        split_out = ms_dir / "split_out"
        run_exe(exe, ms_dir, "--auto", "--mode", "split", "--split-every", "6", "-o", split_out, merged_40)
        parts = sorted(split_out.rglob("*.pdf"))
        assert len(parts) == 7, f"Expected 7 split parts, got {[str(p) for p in parts]}"
        total_split_pages = 0
        for sp in parts:
            with pymupdf.open(sp) as sdoc:
                total_split_pages += len(sdoc)
        assert total_split_pages == 40, total_split_pages
        print("  [OK] lossless merge (20 PDFs = 40p) + split (7 parts = 40p)")

        if is_native:
            # 9c. Native 8-thread TOCTOU collision torture: 16 identical filenames across subdirs -> 1 output dir
            race_in = stress_dir / "race_in"
            race_out = stress_dir / "race_out"
            race_in.mkdir()
            race_out.mkdir()
            for idx in range(16):
                sd = race_in / f"sub_{idx:02d}"
                sd.mkdir()
                fp = sd / "Акт.pdf"
                with pymupdf.open() as rd:
                    rd.new_page(width=595, height=842).insert_text((40, 60), f"Act number {idx:02d} identical stem")
                    rd.save(fp)
            # Mix in 3 hostile corrupt PDFs inside the same recursive batch!
            (race_in / "empty_zero.pdf").write_bytes(b"")
            (race_in / "truncated.pdf").write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog")
            (race_in / "garbage.pdf").write_bytes(os.urandom(2048))
            race_csv = stress_dir / "race_report.csv"
            t_race = time.perf_counter()
            race_proc = run_exe(
                exe, stress_dir, "--auto", "--no-cache", "-r", "-j", "8",
                "--mode", "pdf", "--preset", "economy", "--dpi", "100",
                "--no-overwrite", "-o", race_out, "--report", race_csv, race_in,
                expect_code=None, timeout=180,
            )
            race_sec = time.perf_counter() - t_race
            # Must exit non-zero due to 3 corrupt files, yet produce ALL 16 unique valid output PDFs!
            race_pdfs = sorted(race_out.glob("*.pdf"))
            assert len(race_pdfs) == 16, (
                f"Expected 16 unique outputs (TOCTOU check), got {len(race_pdfs)}: "
                f"{[p.name for p in race_pdfs]} | rc={race_proc.returncode}"
            )
            for rp in race_pdfs:
                with pymupdf.open(rp) as rdoc:
                    assert len(rdoc) == 1, rp.name
            tmp_left = [q.name for q in race_out.iterdir() if ".tmp_" in q.name or q.name.startswith(".cu_")]
            assert not tmp_left, f"Leftover temp files in race_out: {tmp_left}"
            assert race_csv.is_file() and race_csv.read_bytes().startswith(b"\xef\xbb\xbf")
            print(f"  [OK] native 8-thread race + 3 hostile PDFs: 16/16 unique valid PDFs in {race_sec:.2f}s")

            # 9d. Extreme page-box PDF (14000x14000 pt -> would be 3.4GB BGRA unguarded at 150 DPI!)
            huge_pdf = stress_dir / "huge_pagebox.pdf"
            with pymupdf.open() as hdoc:
                hp = hdoc.new_page(width=14000, height=14000)
                hp.insert_text((200, 200), "Oversized sheet survival check", fontsize=48)
                hdoc.save(huge_pdf)
            huge_out = stress_dir / "huge_out"
            huge_out.mkdir()
            run_exe(
                exe, stress_dir, "--auto", "--no-cache", "--mode", "pdf",
                "--dpi", "150", "--quality", "40", "--intensity", "0.1",
                "-o", huge_out, huge_pdf, timeout=120,
            )
            huge_outs = list(huge_out.glob("*.pdf"))
            assert len(huge_outs) == 1, huge_outs
            with pymupdf.open(huge_outs[0]) as hcheck:
                assert len(hcheck) == 1
            print("  [OK] native 14000x14000pt extreme page-box OOM guard")

            # 9e. Digital signature & password-protected PDF must be untouched in compress mode
            sig_pdf = stress_dir / "signed_fake.pdf"
            with pymupdf.open() as sdoc:
                sdoc.new_page().insert_text((40, 60), "Signed contract")
                raw_bytes = sdoc.tobytes()
            raw_sig = raw_bytes + b"\n% /ByteRange [0 10 20 30] /adbe.pkcs7.detached /Sig\n"
            sig_pdf.write_bytes(raw_sig)
            run_exe(exe, stress_dir, "--auto", "--no-cache", "--mode", "compress", sig_pdf, expect_code=None)
            assert sig_pdf.read_bytes() == raw_sig, "Signed PDF was modified!"
            assert not sig_pdf.with_name("signed_fake_сжатый.pdf").exists(), "Signed PDF must be skipped!"

            enc_pdf = stress_dir / "encrypted.pdf"
            with pymupdf.open() as edoc:
                edoc.new_page().insert_text((40, 60), "Top secret")
                edoc.save(enc_pdf, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pass", owner_pw="own")
            enc_before = enc_pdf.read_bytes()
            run_exe(exe, stress_dir, "--auto", "--no-cache", "--mode", "compress", enc_pdf, expect_code=None)
            assert enc_pdf.read_bytes() == enc_before, "Encrypted PDF was modified!"
            assert not enc_pdf.with_name("encrypted_сжатый.pdf").exists(), "Encrypted PDF must be skipped!"
            print("  [OK] native signed & encrypted PDF untouched (streaming O(1) safety scan)")

            # 9f. Multi-thread cache hit check
            cache_dir = stress_dir / "cache_test"
            cache_dir.mkdir()
            cpdf = cache_dir / "cached_doc.pdf"
            with pymupdf.open() as cd:
                for pno in range(5):
                    cd.new_page().insert_text((40, 60), f"Cache test page {pno}")
                cd.save(cpdf)
            t_c1 = time.perf_counter()
            run_exe(exe, cache_dir, "--auto", "--mode", "pdf", "--preset", "economy", cpdf)
            c1 = time.perf_counter() - t_c1
            t_c2 = time.perf_counter()
            r_c2 = run_exe(exe, cache_dir, "--auto", "--mode", "pdf", "--preset", "economy", cpdf)
            c2 = time.perf_counter() - t_c2
            assert c2 <= c1 + 0.5, f"Cache rerun unexpectedly slow: {c2:.2f}s vs {c1:.2f}s"
            print(f"  [OK] native cache rerun: {c1:.2f}s -> {c2:.2f}s")

            # Native speed gate: LUT optimization should keep 30p @ 150 DPI standard well under 900 ms/p even on 2-vCPU CI
            assert big_ms_per_page < 1500.0, f"Native scan too slow: {big_ms_per_page:.0f} ms/page"
            stress_info = f" | 30p={big_sec:.2f}s({big_ms_per_page:.0f}ms/p) | race16_8t={race_sec:.2f}s"
        else:
            stress_info = f" | 30p={big_sec:.2f}s({big_ms_per_page:.0f}ms/p)"

    if ci_notice:
        print(
            f"::notice title=EXE Smoke ({bundle_kind})::"
            f"kind={bundle_kind} | exe={exe_mb:.1f}MB | total={total_mb:.1f}MB | "
            f"start_cold={cold_ms:.0f}ms | start_warm={warm_ms:.0f}ms{stress_info} | {est_ratio_info}",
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
        tail = raw.encode("ascii", "backslashreplace").decode("ascii")[-2500:]
        print(f"::error title=Failure output tail::{tail}", flush=True)
        raise
