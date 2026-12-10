#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Статическая валидация нативного C# (.NET Framework 4.8 / строгий C# 5.0 для встроенного csc.exe)."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE_DIR = ROOT / "native"


def _strip_csharp_strings_and_comments(src: str) -> str:
    """Заменяет содержимое комментариев, строковых и символьных литералов на пробелы (сохраняя переносы)."""
    out = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        # Однострочный комментарий //
        if ch == "/" and nxt == "/":
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
            continue
        # Многострочный комментарий /* ... */
        if ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n:
                if src[i] == "*" and i + 1 < n and src[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            continue
        # Запрещённая в C# 5.0 интерполяция $"..." или $@"..." / @$"..."
        if (ch == "$" and nxt == '"') or (ch == "$" and nxt == "@") or (ch == "@" and nxt == "$"):
            out.append(src[i:i + 2])
            i += 2
            continue
        # Verbatim string @"..."
        if ch == "@" and nxt == '"':
            out.append("  ")
            i += 2
            while i < n:
                if src[i] == '"':
                    if i + 1 < n and src[i + 1] == '"':
                        out.append("  ")
                        i += 2
                        continue
                    out.append(" ")
                    i += 1
                    break
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            continue
        # Обычная строка "..."
        if ch == '"':
            out.append(" ")
            i += 1
            while i < n:
                if src[i] == "\\":
                    out.append("  ")
                    i += 2
                    continue
                if src[i] == '"':
                    out.append(" ")
                    i += 1
                    break
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
            continue
        # Символьный литерал '...'
        if ch == "'":
            out.append(" ")
            i += 1
            while i < n:
                if src[i] == "\\":
                    out.append("  ")
                    i += 2
                    continue
                if src[i] == "'":
                    out.append(" ")
                    i += 1
                    break
                out.append(" ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class TestNativeCSharp5Compatibility(unittest.TestCase):
    def test_all_cs_files_registered_in_build_script_and_csproj(self):
        cs_files = sorted(p.name for p in NATIVE_DIR.glob("*.cs"))
        self.assertGreaterEqual(len(cs_files), 10)
        ps1_text = (NATIVE_DIR / "build-native.ps1").read_text(encoding="utf-8-sig")
        csproj_text = (NATIVE_DIR / "ConverterUnified.csproj").read_text(encoding="utf-8")
        for name in cs_files:
            self.assertIn(f'"{name}"', ps1_text, f"{name} missing in native/build-native.ps1")
            self.assertIn(f'Include="{name}"', csproj_text, f"{name} missing in native/ConverterUnified.csproj")

    def test_rounded_controls_and_about_dialog_layout(self):
        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        rounded = (NATIVE_DIR / "RoundedControls.cs").read_text(encoding="utf-8")
        self.assertIn("new RoundedButton()", main)
        self.assertIn("new RoundedProgressBar()", main)
        self.assertIn("new RoundedPanel()", main)
        self.assertIn("new RoundedGroupBox()", main)
        self.assertIn("dlg.MinimumSize", main)
        self.assertIn("body.AutoScroll = true", main)
        self.assertIn("TableLayoutPanel", main)
        self.assertIn("GraphicsPath", rounded)
        self.assertNotIn(".ToRectangle()", rounded, "RectangleF.ToRectangle is unavailable in .NET Framework")
        self.assertIn("GraphicsState previousState = e.Graphics.Save();", rounded)
        self.assertIn("e.Graphics.Restore(previousState);", rounded)
        self.assertNotIn("SetClip(previous)", rounded)
        self.assertNotIn("Apply(form", rounded, "Do not clip native title bars using client-area coordinates")

    def test_rounded_inputs_keep_native_dropdown_arrows_and_no_region_clipping(self):
        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        rounded = (NATIVE_DIR / "RoundedControls.cs").read_text(encoding="utf-8")
        self.assertNotIn(".Region =", main + rounded)
        self.assertNotIn("DrawMode = DrawMode.OwnerDraw", main + rounded)
        self.assertIn("public const int Radius = 10;", rounded)
        self.assertIn("RoundedControls.WrapInput(control, _surfaceAlt, _border);", main)
        self.assertNotIn("CornerRadius = 10;", main)
        self.assertIn("CornerRadius = RoundedControls.Radius;", main)
        self.assertIn("shell.CornerRadius = Radius;", rounded)
        self.assertIn("TextBoxBase textBox = control as TextBoxBase;", rounded)
        self.assertIn("combo.FlatStyle = FlatStyle.Flat;", rounded)
        self.assertNotIn("AddOrUpdate", rounded)
        guide = (NATIVE_DIR / "UserGuide.cs").read_text(encoding="utf-8")
        self.assertIn("new RoundedButton()", guide)
        self.assertIn("RoundedPanel card = new RoundedPanel();", guide)
        self.assertIn("card.CornerRadius = RoundedControls.Radius;", guide)
        self.assertNotIn("RoundedControls.Apply(_listView", main)

    def test_strict_csharp5_syntax_and_balanced_delimiters(self):
        # Конструкции C# 6+, которые НЕ компилируются встроенным Windows csc.exe (.NET 4.8)
        forbidden_patterns = [
            (r'\$"|@\$|\$@', "C# 6 string interpolation ($)"),
            (r'\?\.|\?\[', "C# 6 null-conditional operator (?./?[)"),
            (r'\bnameof\s*\(', "C# 6 nameof()"),
            (r'\bout\s+var\b', "C# 7 out var"),
            (r'\busing\s+var\b', "C# 8 using var"),
            (r'\?\?=', "C# 8 null-coalescing assignment (??=)"),
            (r'\busing\s+static\b', "C# 6 using static"),
            (r'\bcatch\s*\([^)]*\)\s*when\s*\(', "C# 6 exception filter (when)"),
            (r'\b0[bB][01_]+\b', "C# 7 binary literal"),
            (r'\b\d+_\d+\b', "C# 7 digit separator"),
            (r'\}\s*=\s*[^;=]+;', "C# 6 auto-property initializer"),
            (r'\bnew\s*\(\s*\)', "C# 9 target-typed new()"),
            (r'\bpublic\s+record\b|\binternal\s+record\b', "C# 9 record"),
        ]
        pairs = {"{": "}", "(": ")", "[": "]"}
        closing = set(pairs.values())

        for cs_path in sorted(NATIVE_DIR.glob("*.cs")):
            raw = cs_path.read_text(encoding="utf-8")
            stripped = _strip_csharp_strings_and_comments(raw)

            for pattern, desc in forbidden_patterns:
                m = re.search(pattern, stripped)
                if m:
                    line_no = stripped[:m.start()].count("\n") + 1
                    self.fail(f"{cs_path.name}:{line_no}: forbidden {desc}: {m.group(0)!r}")

            # Проверка баланса скобок {, (, [
            stack = []
            for idx, ch in enumerate(stripped):
                if ch in pairs:
                    stack.append((ch, idx))
                elif ch in closing:
                    self.assertTrue(
                        stack,
                        f"{cs_path.name}:{stripped[:idx].count(chr(10)) + 1}: unmatched {ch!r}",
                    )
                    top_ch, top_idx = stack.pop()
                    self.assertEqual(
                        pairs[top_ch], ch,
                        f"{cs_path.name}:{stripped[:idx].count(chr(10)) + 1}: "
                        f"expected {pairs[top_ch]!r} for {top_ch!r} at line "
                        f"{stripped[:top_idx].count(chr(10)) + 1}, got {ch!r}",
                    )
            self.assertFalse(stack, f"{cs_path.name}: unclosed delimiters: {stack[:3]}")

            # Не допускаем C# 6+ expression-bodied => (в нашем коде используются только delegate)
            self.assertNotIn("=>", stripped, f"{cs_path.name}: unexpected '=>' token")

    def test_security_and_behavior_invariants(self):
        pdf_cs = (NATIVE_DIR / "PdfEngine.cs").read_text(encoding="utf-8")
        # Безопасность кириллицы: открываем PDF только через память, не через ANSI FPDF_LoadDocument
        self.assertIn("FPDF_LoadMemDocument", pdf_cs)
        self.assertNotIn("FPDF_LoadDocument(", pdf_cs)
        # Пропуск подписанных (ЭЦП) и зашифрованных PDF при сжатии
        self.assertIn("/ByteRange", pdf_cs)
        self.assertIn("/Encrypt", pdf_cs)

        word_cs = (NATIVE_DIR / "WordInterop.cs").read_text(encoding="utf-8")
        for token in (
            "AutomationSecurity",
            "ReadOnly",
            "ExportAsFixedFormat",
            "ExportFormat",
            "SaveAs2",
            "SaveAs",
            "FinalReleaseComObject",
            "ApartmentState.STA",
        ):
            self.assertIn(token, word_cs, f"Missing Word COM safeguard: {token}")

        guide_cs = (NATIVE_DIR / "UserGuide.cs").read_text(encoding="utf-8")
        self.assertIn("Panel content = new Panel();", guide_cs)
        self.assertIn("content.Controls.Add(card);", guide_cs)
        self.assertIn("scrollHost.AutoScrollMinSize = new Size(content.Width, content.Bottom + 24);", guide_cs)
        self.assertIn("dlg.Shown += delegate", guide_cs)
        self.assertIn("label.GetPreferredSize", guide_cs)
        self.assertIn("label.MaximumSize = new Size", guide_cs)

        updater_cs = (NATIVE_DIR / "Updater.cs").read_text(encoding="utf-8")
        self.assertIn("releases/latest/download/update.json", updater_cs)
        self.assertNotIn("api.github.com", updater_cs)
        self.assertIn("SHA256", updater_cs)
        self.assertIn("[IO.File]::Replace($staged,$target,$backup,$true)", updater_cs)

        models_cs = (NATIVE_DIR / "Models.cs").read_text(encoding="utf-8")
        self.assertIn('DefaultMode = "word"', models_cs)
        self.assertIn('DefaultWordMode = "scan"', models_cs)

        prog_cs = (NATIVE_DIR / "Program.cs").read_text(encoding="utf-8")
        self.assertIn("GUI_SMOKE_OK", prog_cs)
        self.assertIn("AttachConsole", prog_cs)

        batch_cs = (NATIVE_DIR / "BatchProcessor.cs").read_text(encoding="utf-8")
        self.assertIn("Из кэша:", batch_cs)
        self.assertIn("RuntimeProfile.RequireValid()", batch_cs)

        # Версия 4.8.10 + встроенная инструкция + SendToHelper/_btnSendTo + потоковая проверка PDF
        self.assertIn('Version = "4.8.10"', models_cs)
        self.assertIn("WordComSession", word_cs)
        self.assertIn("PdfiumLock", pdf_cs)
        self.assertIn("SplitPdfLossless", pdf_cs)
        self.assertIn("ProbePdfMetrics", pdf_cs)
        self.assertIn("MaxRenderPixels", pdf_cs)
        self.assertNotIn("Encoding.ASCII.GetString(File.ReadAllBytes", pdf_cs)
        writer_cs = (NATIVE_DIR / "PdfWriter.cs").read_text(encoding="utf-8")
        self.assertIn("class StreamingPdfWriter", writer_cs)
        self.assertIn("ReplaceFileUnique", writer_cs)
        self.assertIn("RetryDelaysMs", writer_cs)
        scan_cs = (NATIVE_DIR / "ScanEffects.cs").read_text(encoding="utf-8")
        self.assertIn("GaussLut", scan_cs)
        self.assertIn("CreateSeededRandom", scan_cs)
        self.assertNotIn("new Random()", scan_cs)
        rp_cs = (NATIVE_DIR / "RuntimeProfile.cs").read_text(encoding="utf-8")
        self.assertIn("class SendToHelper", rp_cs)
        self.assertIn("SendToStatus", rp_cs)
        self.assertIn("IconLocation", rp_cs)
        est_cs = (NATIVE_DIR / "SizeEstimator.cs").read_text(encoding="utf-8")
        self.assertIn("EstimateBatch", est_cs)
        self.assertIn("EstimateScanPageKb", est_cs)
        main_cs = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        self.assertIn("brand_logo.png", main_cs)
        self.assertIn("UpdateSizeEstimate", main_cs)
        self.assertIn("_btnSendTo", main_cs)
        self.assertIn("ToggleSendToShortcut", main_cs)
        self.assertIn("UpdateSendToButtonState", main_cs)
        prog_cs = (NATIVE_DIR / "Program.cs").read_text(encoding="utf-8")
        self.assertIn("--install-sendto", prog_cs)
        self.assertIn("--remove-sendto", prog_cs)
        self.assertTrue((ROOT / "assets" / "brand_logo.png").is_file())
        ps1_text = (NATIVE_DIR / "build-native.ps1").read_text(encoding="utf-8-sig")
        csproj_text = (NATIVE_DIR / "ConverterUnified.csproj").read_text(encoding="utf-8")
        self.assertIn("brand_logo.png", ps1_text)
        self.assertIn("brand_logo.png", csproj_text)

        # Проверка распределённой маскировки бренда (без открытых литералов вне AssemblyInfo.cs)
        import hashlib
        for cs_path in sorted(NATIVE_DIR.glob("*.cs")):
            if cs_path.name == "AssemblyInfo.cs":
                asm = cs_path.read_text(encoding="utf-8")
                self.assertIn('ООО \\"Ямастер\\"', asm)
                self.assertIn("https://ymaster.ru/", asm)
                self.assertIn("2026", asm)
                continue
            low = cs_path.read_text(encoding="utf-8").lower()
            self.assertNotIn("ямастер", low, f"Plaintext owner in {cs_path.name}")
            self.assertNotIn("ymaster.ru", low, f"Plaintext URL in {cs_path.name}")

        def _extract(fn, sym):
            src = (NATIVE_DIR / fn).read_text(encoding="utf-8")
            m = re.search(rf'{re.escape(sym)}[^{{]*\{{([^}}]+)\}}', src, re.S)
            self.assertIsNotNone(m, f"Missing {sym} in {fn}")
            return bytes(int(x, 16) for x in re.findall(r'0x[0-9A-Fa-f]{2}', m.group(1)))

        k0 = _extract("Models.cs", "GetProfileVector0")
        k1 = _extract("PdfWriter.cs", "GetProfileVector1")
        k2 = _extract("ScanEffects.cs", "GetProfileVector2")
        s_a = _extract("RuntimeProfile.cs", "SlotA1") + _extract("RuntimeProfile.cs", "SlotA2")
        s_b = _extract("RuntimeProfile.cs", "SlotB")
        s_c = _extract("RuntimeProfile.cs", "SlotC")
        ref = _extract("RuntimeProfile.cs", "RefHi") + _extract("RuntimeProfile.cs", "RefLo")

        def _unmask(data, tag):
            out = bytearray()
            ctr = 0
            pos = 0
            while pos < len(data):
                ks = hashlib.sha256(k0 + tag + k1 + k2 + bytes([ctr & 0xFF])).digest()
                for j in range(min(len(ks), len(data) - pos)):
                    idx = pos + j
                    r = data[idx]
                    unrot = ((r >> 3) | ((r << 5) & 0xFF)) & 0xFF
                    out.append(unrot ^ ks[j] ^ ((idx * 29 + 11) & 0xFF))
                pos += len(ks)
                ctr += 1
            return bytes(out)

        owner = _unmask(s_a, b"v0").decode("utf-8")
        url = _unmask(s_b, b"u1").decode("utf-8")
        year = _unmask(s_c, b"y2").decode("utf-8")
        expected_hash = _unmask(ref, b"d3")
        self.assertEqual(owner, 'ООО "Ямастер"')
        self.assertEqual(url, "https://ymaster.ru/")
        self.assertEqual(year, "2026")
        self.assertEqual(
            hashlib.sha256(
                f"{owner}|{url}|{year}|Converter Unified|{hashlib.sha256((ROOT / 'assets' / 'brand_logo.png').read_bytes()).hexdigest()}".encode("utf-8")
            ).digest(),
            expected_hash,
        )

        # Проверка UTF-8 BOM на всех PowerShell 5.1 скриптах с кириллицей
        for ps1 in (
            ROOT / "run_converter.ps1",
            ROOT / "sendto.ps1",
            ROOT / "scripts" / "build-windows.ps1",
            NATIVE_DIR / "build-native.ps1",
        ):
            head = ps1.read_bytes()[:3]
            self.assertEqual(head, b"\xef\xbb\xbf", f"{ps1.relative_to(ROOT)} must have UTF-8 BOM for PS 5.1")


if __name__ == "__main__":
    unittest.main()
