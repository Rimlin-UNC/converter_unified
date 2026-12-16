#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Статическая валидация нативного C# (.NET Framework 4.8 / строгий C# 5.0 для встроенного csc.exe)."""

import re
import unittest
import xml.etree.ElementTree as ET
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
    def test_image_modes_are_wired_through_native_ui_and_batch_engine(self):
        models = (NATIVE_DIR / "Models.cs").read_text(encoding="utf-8")
        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        batch = (NATIVE_DIR / "BatchProcessor.cs").read_text(encoding="utf-8")
        processor = (NATIVE_DIR / "ImageProcessor.cs").read_text(encoding="utf-8")
        cli = (NATIVE_DIR / "Program.cs").read_text(encoding="utf-8")
        self.assertIn('".jpg", ".jpeg", ".png"', models)
        self.assertNotIn('AddModeButton(modeFlow, "image-compress"', main)
        self.assertIn('AddModeButton(modeFlow, "image-convert"', main)
        self.assertIn("Math.Min(1360, Math.Max(minWidth, workWidthDip - 12))", main)
        self.assertIn("modeFlow.AutoScroll = true;", main)
        self.assertIn('ImageProcessor.Process(item.FullPath', batch)
        self.assertIn('"--image-format"', cli)
        self.assertIn('"--image-quality"', cli)
        self.assertIn("ApplyExifOrientation(source)", processor)
        self.assertIn("MaxPixels = 40000000L", processor)

    def test_image_resize_template_watermark_and_cli_parity_contracts(self):
        models = (NATIVE_DIR / "Models.cs").read_text(encoding="utf-8")
        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        batch = (NATIVE_DIR / "BatchProcessor.cs").read_text(encoding="utf-8")
        processor = (NATIVE_DIR / "ImageProcessor.cs").read_text(encoding="utf-8")
        cli = (NATIVE_DIR / "Program.cs").read_text(encoding="utf-8")
        estimator = (NATIVE_DIR / "SizeEstimator.cs").read_text(encoding="utf-8")
        settings = (NATIVE_DIR / "RuntimeProfile.cs").read_text(encoding="utf-8")

        # BatchOptions + params hash + persisted user settings
        for prop in (
            "ImageMaxSide", "ImagePercent", "ImageWidth", "ImageHeight",
            "ImageNameTemplate", "ImageStartNumber", "ImageDpi",
            "ImageWatermarkText", "ImageWatermarkFile", "ImageWatermarkPosition",
            "ImageWatermarkOpacity", "ImageWatermarkScale",
        ):
            self.assertIn(prop, models, prop)
        self.assertIn("imgTpl={21}|imgStart={22}|imgDpi={23}|imgWmT={24}", models)
        for prop in (
            "ImageFormat", "ImageQuality", "ImageResizeMode", "ImageResizeValue",
            "ImageNameTemplate", "ImageStartNumber", "ImageWatermarkText",
            "ImageWatermarkPos", "ImageWatermarkOpacity",
        ):
            self.assertIn("public int " + prop + " { get; set; }" if prop in (
                "ImageQuality", "ImageResizeValue", "ImageStartNumber", "ImageWatermarkOpacity"
            ) else prop, settings, prop)

        # Processor: resize without upscaling, template tokens, watermark, DPI
        self.assertIn("ComputeResizeSize(", processor)
        self.assertIn("RenderNameTemplate(", processor)
        self.assertIn("SanitizeStem(", processor)
        self.assertIn("DrawWatermark(", processor)
        self.assertIn("ImageWatermarkOpacity", processor)
        self.assertIn("SetResolutionSafe(", processor)
        self.assertIn("case 'P': replacement = parentName;", processor)
        self.assertIn("_сжатый", processor)
        self.assertIn("ExifOrientationId", processor)
        self.assertNotIn("=>", processor)

        # UI + settings persistence + resize mode mapping
        for token in (
            "_cbImageResizeMode", "_numImageResizeValue", "_txtImageNameTemplate",
            "_numImageStartNumber", "_txtImageWatermark", "_cbImageWatermarkPos",
            "_numImageWatermarkOpacity", "GetImageResizeMode()",
        ):
            self.assertIn(token, main, token)
        self.assertIn("s.ImageResizeMode = GetImageResizeMode();", main)
        self.assertIn("o.ImageWatermarkOpacity", main)
        # Group stays within fixed width: no control right edge beyond 286-12
        self.assertIn('MakeGroup("Изображения JPEG / PNG", grpW, 312)', main)

        # Batch engine: numbering order passed into processor, unique target always on
        self.assertIn("imageSequence", batch)
        self.assertIn("ImageProcessor.Process(item.FullPath, opts, outDir, true,", batch)

        # CLI parity with Python (12 new flags)
        for flag in (
            "--image-max-side", "--image-percent", "--image-width", "--image-height",
            "--image-name-template", "--image-start-number", "--image-dpi",
            "--image-watermark-text", "--image-watermark-file", "--image-watermark-position",
            "--image-watermark-opacity", "--image-watermark-scale",
        ):
            self.assertIn('"' + flag + '"', cli, flag)
        self.assertIn("resizeKinds", cli)

        # Size estimator covers image modes
        self.assertIn("EstimateImages(", estimator)
        self.assertIn("ImgQKnots", estimator)
        self.assertIn("TryReadImageSize(", estimator)

    def test_android_image_features_are_static_contracts(self):
        root = ROOT / "android" / "app" / "src"
        processor = (root / "main" / "java" / "com" / "rimlin" / "converterunified" / "ImageProcessor.kt").read_text(encoding="utf-8")
        activity = (root / "main" / "java" / "com" / "rimlin" / "converterunified" / "MainActivity.kt").read_text(encoding="utf-8")
        domain = (root / "main" / "java" / "com" / "rimlin" / "converterunified" / "Domain.kt").read_text(encoding="utf-8")
        engine = (root / "main" / "java" / "com" / "rimlin" / "converterunified" / "ConversionEngine.kt").read_text(encoding="utf-8")
        test = (root / "test" / "java" / "com" / "rimlin" / "converterunified" / "FileSupportTest.kt").read_text(encoding="utf-8")
        for prop in (
            "imageResizeMode", "imageResizeValue", "imageNameTemplate",
            "imageStartNumber", "imageWatermarkText", "imageWatermarkPosition",
            "imageWatermarkOpacity",
        ):
            self.assertIn(prop, domain, prop)
            self.assertIn(prop, activity, prop)
        self.assertIn("imageResizeMode, imageResizeValue, imageNameTemplate", domain)
        self.assertIn("fun renderNameTemplate(", processor)
        self.assertIn("private fun resize(", processor)
        self.assertIn("private fun applyWatermark(", processor)
        self.assertIn("Bitmap.createScaledBitmap", processor)
        self.assertIn("fun sanitizeStem(", processor)
        self.assertIn("sequenceIndex: Int = 0", engine)
        self.assertIn("renderNameTemplate", test)
        # Kotlin string templates must escape literal FastStone tokens (compile safety)
        self.assertIn("\\$Y", activity)
        self.assertIn("\\$Y", test)

    def test_all_cs_files_registered_in_build_script_and_csproj(self):
        cs_files = sorted(p.name for p in NATIVE_DIR.glob("*.cs"))
        self.assertGreaterEqual(len(cs_files), 10)
        ps1_text = (NATIVE_DIR / "build-native.ps1").read_text(encoding="utf-8-sig")
        csproj_text = (NATIVE_DIR / "ConverterUnified.csproj").read_text(encoding="utf-8")
        for name in cs_files:
            self.assertIn(f'"{name}"', ps1_text, f"{name} missing in native/build-native.ps1")
            self.assertIn(f'Include="{name}"', csproj_text, f"{name} missing in native/ConverterUnified.csproj")

    def test_rounded_ui_is_additive_to_v473_layout_and_registered_in_builds(self):
        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        guide = (NATIVE_DIR / "UserGuide.cs").read_text(encoding="utf-8")
        project = (NATIVE_DIR / "ConverterUnified.csproj").read_text(encoding="utf-8")
        build = (NATIVE_DIR / "build-native.ps1").read_text(encoding="utf-8-sig")
        rounded = (NATIVE_DIR / "RoundedControls.cs").read_text(encoding="utf-8")
        readme = (NATIVE_DIR / "README.md").read_text(encoding="utf-8")
        checklist = (NATIVE_DIR / "ROUNDED_UI_TEST_CHECKLIST.md").read_text(encoding="utf-8")

        self.assertIn('Compile Include="RoundedControls.cs"', project)
        self.assertIn('"RoundedControls.cs"', build)
        self.assertIn('ApplicationManifest>app.manifest', project)
        self.assertIn('/win32manifest:$manifestPath', build)
        self.assertIn("RoundedPanel modeBar = new RoundedPanel();", main)
        self.assertIn("RoundedPanel actionRow = new RoundedPanel();", main)
        self.assertIn("_btnRun = new RoundedButton();", main)
        self.assertIn("_progress = new RoundedProgressBar();", main)
        self.assertIn("GroupBox g = new RoundedGroupBox();", main)
        self.assertIn("_chkKeepTree = new RoundedCheckBox", main)
        self.assertIn("RoundedUiTheme.Attach(this);", main)
        self.assertIn("VerifyThemeColorsForSmokeTest", main)
        self.assertIn('string[] themeCycle = { "light", "dark", "light", "dark", "light" };', (NATIVE_DIR / "Program.cs").read_text(encoding="utf-8"))
        self.assertIn("RoundedWindowHelper.Attach(this);", main)
        self.assertIn("RoundedInputInstaller.Apply(this);", main)
        self.assertIn("aboutTip.Dispose();", main)
        self.assertIn("aboutFonts[i].Dispose();", main)
        self.assertIn("dlg.FormBorderStyle = FormBorderStyle.FixedDialog;", main)
        self.assertIn("dlg.ClientSize = new Size(560, 520);", main)
        self.assertIn("RoundedPanel header = new RoundedPanel();", guide)
        self.assertIn("RoundedPanel footer = new RoundedPanel();", guide)
        self.assertIn("RoundedCard card = new RoundedCard();", guide)
        self.assertIn("RoundedWindowHelper.Attach(dlg);", guide)
        self.assertIn("MessageBox.Show", main)
        self.assertIn("MessageBox.Show(owner", guide)
        self.assertIn("v4.7.3", readme)
        self.assertIn("CONVERTER_UNIFIED_ROUNDED_UI", readme)
        self.assertIn("MessageBox", readme)
        self.assertIn("ContextMenuStrip", readme)
        self.assertIn("GetGuiResources", checklist)
        self.assertIn("High Contrast", checklist)

        self.assertIn("WindowDip = 8", rounded)
        self.assertIn("ContainerDip = 6", rounded)
        self.assertIn("ControlDip = 4", rounded)
        self.assertIn("EnabledAtStartup = ReadEnabled()", rounded)
        self.assertIn("internal static TextFormatFlags AlignmentFlags", rounded)
        self.assertIn("RoundedButton.AlignmentFlags(TextAlign)", rounded)
        self.assertIn("DeviceDpi", rounded)
        self.assertIn("DwmwaWindowCornerPreference = 33", rounded)
        self.assertIn("!enabled || square", rounded)
        self.assertIn("SetWindowRgn", rounded)
        self.assertIn("FormWindowState.Maximized", rounded)
        self.assertIn("CornerRadiusTokens.ToDip", main)
        self.assertIn("CornerRadiusTokens.ToDip", guide)

    def test_checkbox_paints_caption_once_and_theme_switch_persists(self):
        rounded = (NATIVE_DIR / "RoundedControls.cs").read_text(encoding="utf-8")
        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        settings = (NATIVE_DIR / "RuntimeProfile.cs").read_text(encoding="utf-8")
        checkbox = rounded.split("internal sealed class RoundedCheckBox", 1)[1].split(
            "internal sealed class RoundedInputPanel", 1
        )[0]

        self.assertIn("base.OnPaint(e);\n                return;", checkbox)
        self.assertEqual(checkbox.count("base.OnPaint(e);"), 1)
        self.assertIn("Color textColor = Enabled ? palette.TextPrimary : palette.DisabledText;", checkbox)
        self.assertIn("TextRenderer.DrawText(graphics, Text, Font, textBounds, textColor, flags);", checkbox)
        self.assertIn('Text = "Тёмная тема"', main)
        self.assertIn("CheckedChanged += OnDarkThemeCheckedChanged;", main)
        self.assertIn("RoundedUiTheme.SetMode(savedSettings.ThemeMode);", main)
        self.assertIn("s.ThemeMode = RoundedUiTheme.Mode;", main)
        self.assertIn('ThemeMode = "system";', settings)
        self.assertIn("if (IsHighContrast) return CreateHighContrastPalette();", rounded)
        self.assertIn('if (_mode == "dark") return CreateDarkPalette();', rounded)
        self.assertIn('if (_mode == "light") return CreateLightPalette();', rounded)
        apply_colors = rounded.split("private static void ApplyColors", 1)[1].split(
            "private sealed class ThemeSubscription", 1
        )[0]
        self.assertIn("Color back = oldPalette.MapBackground(control.BackColor, newPalette);", apply_colors)
        self.assertIn("Color fore = oldPalette.MapForeground(control.ForeColor, newPalette);", apply_colors)
        self.assertIn("Coalesce delayed cross-thread notifications against the latest", rounded)
        self.assertIn("_form.Refresh();", rounded)
        self.assertIn("RefreshThemeDependentUi();", main)
        self.assertIn("UpdateModeButtonColors();", main)
        self.assertIn("Same(value, SystemColors.ControlText)", rounded)
        self.assertIn("Same(value, SystemColors.WindowText)", rounded)
        self.assertIn("return target.TextPrimary;", rounded)
        self.assertIn("Same(value, SystemColors.GrayText)", rounded)
        self.assertIn("return target.DisabledText;", rounded)
        self.assertIn("Color.White, Color.FromArgb(174, 176, 184)", rounded)
        self.assertIn("Color.Black, Color.FromArgb(110, 110, 115)", rounded)

    def test_settings_checkbox_captions_use_full_group_width(self):
        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        rounded = (NATIVE_DIR / "RoundedControls.cs").read_text(encoding="utf-8")
        checkbox = rounded.split("internal sealed class RoundedCheckBox", 1)[1].split(
            "internal sealed class RoundedInputPanel", 1
        )[0]

        self.assertEqual(main.count("AutoSize = false, Size = new Size(grpW - 24, 20)"), 6)
        self.assertIn("TextFormatFlags flags = TextFormatFlags.SingleLine | TextFormatFlags.VerticalCenter;", checkbox)
        self.assertNotIn("TextFormatFlags.EndEllipsis", checkbox)
        self.assertNotIn("TextFormatFlags.WordBreak", checkbox)

    def test_custom_checkbox_clears_opaque_background_between_paints(self):
        rounded = (NATIVE_DIR / "RoundedControls.cs").read_text(encoding="utf-8")
        checkbox = rounded.split("internal sealed class RoundedCheckBox", 1)[1].split(
            "internal sealed class RoundedInputPanel", 1
        )[0]
        constructor = checkbox.split("public RoundedCheckBox()", 1)[1].split(
            "protected override void OnKeyDown", 1
        )[0]
        background = checkbox.split("protected override void OnPaintBackground(PaintEventArgs e)", 1)[1].split(
            "protected override void OnPaint(PaintEventArgs e)", 1
        )[0]

        # CheckBox/ButtonBase defaults to Opaque, which prevents OnPaintBackground
        # from clearing previous glyphs when this control performs custom painting.
        self.assertIn("SetStyle(ControlStyles.Opaque, false);", constructor)
        self.assertRegex(
            background,
            r"if \(BackColor\.A < 255\)\s*\{\s*base\.OnPaintBackground\(e\);\s*return;\s*\}",
        )

    def test_ci_runs_native_gui_theme_and_packaged_cli_parity_checks(self):
        workflow = (ROOT / ".github" / "workflows" / "windows.yml").read_text(encoding="utf-8")
        smoke = (ROOT / "tests" / "smoke_exe.py").read_text(encoding="utf-8")
        program = (NATIVE_DIR / "Program.cs").read_text(encoding="utf-8")
        form = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        parity = (ROOT / "tests" / "cli_parity.py").read_text(encoding="utf-8")
        models = (NATIVE_DIR / "Models.cs").read_text(encoding="utf-8")
        pdf_writer = (NATIVE_DIR / "PdfWriter.cs").read_text(encoding="utf-8")
        batch = (NATIVE_DIR / "BatchProcessor.cs").read_text(encoding="utf-8")

        self.assertIn("microsoft/setup-msbuild@v2", workflow)
        self.assertIn("Compile native project with MSBuild", workflow)
        self.assertIn("Smoke test native ConverterUnified-native.exe", workflow)
        self.assertIn("tests/cli_parity.py dist_onefile/ConverterUnified.exe dist_native/ConverterUnified-native.exe", workflow)
        self.assertIn('"--gui-smoke"', smoke)
        self.assertIn('string[] themeCycle = { "light", "dark", "light", "dark", "light" };', program)
        self.assertIn("RoundedUiTheme.SetMode(themeCycle[i]);", program)
        self.assertIn("VerifyThemeColorsForSmokeTest", program)
        self.assertIn("internal bool VerifyThemeColorsForSmokeTest()", form)
        self.assertIn("verify_pdf_office", parity)
        self.assertIn('"pdfdocx", ".docx"', parity)
        self.assertIn('"pdfxlsx", ".xlsx"', parity)
        self.assertIn("Source file was modified", parity)
        self.assertIn("CacheAlgorithmRevision = 1", models)
        self.assertIn("AppConstants.Version, AppConstants.CacheAlgorithmRevision", models)
        self.assertIn("public static string ReserveUniquePath", pdf_writer)
        self.assertIn("AtomicFile.ReserveUniquePath", batch)

    def test_dpi_manifest_and_rounded_control_accessibility_contracts(self):
        manifest_path = NATIVE_DIR / "app.manifest"
        self.assertTrue(manifest_path.is_file())
        manifest = ET.parse(str(manifest_path)).getroot()
        manifest_text = " ".join(manifest.itertext())
        manifest_raw = manifest_path.read_text(encoding="utf-8")
        self.assertIn("PerMonitorV2,PerMonitor", manifest_text)
        self.assertIn("true/pm", manifest_text)
        self.assertIn("{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}", manifest_raw)

        rounded = (NATIVE_DIR / "RoundedControls.cs").read_text(encoding="utf-8")
        self.assertIn("RoundedButton : Button", rounded)
        self.assertIn("RoundedCheckBox : CheckBox", rounded)
        self.assertIn("RoundedProgressBar : ProgressBar", rounded)
        self.assertIn("RoundedInputPanel : Panel", rounded)
        self.assertIn("TextBoxBase || control is ComboBox || control is NumericUpDown", rounded)
        self.assertIn("control is DateTimePicker", rounded)
        self.assertIn("TabStop = false", rounded)
        self.assertIn("control.TabIndex = 0", rounded)
        self.assertIn("control.Dock = DockStyle.Fill", rounded)
        self.assertIn("IsHostedMultilineOutput", rounded)
        self.assertIn("bool syncingVisibility = false", rounded)
        self.assertIn("if (!shell.Visible) shell.Visible = true;", rounded)
        self.assertIn("shell.Visible = control.Visible;", rounded)
        self.assertIn("owner.VisibleChanged += syncVisibility", rounded)
        self.assertIn("bool syncingEnabled = false", rounded)
        self.assertIn("shell.Enabled = control.Enabled;", rounded)
        self.assertIn("HasVisibleInput()", rounded)
        input_panel = rounded.split("internal sealed class RoundedInputPanel", 1)[1].split(
            "internal static class RoundedInputInstaller", 1
        )[0]
        self.assertNotIn("SetControlRegion", input_panel)
        self.assertIn("UseMnemonic", rounded)
        self.assertIn("Keys.Space", rounded)
        self.assertIn("SystemEvents.UserPreferenceChanged -= OnUserPreferenceChanged", rounded)
        self.assertIn("_path.Dispose()", rounded)
        self.assertIn("DeleteObject(region)", rounded)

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
        self.assertIn("RoundedPanel content = new RoundedPanel();", guide_cs)
        self.assertIn("content.Controls.Add(overview);", guide_cs)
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

        # Версия 17.15.39 + встроенная инструкция + SendToHelper/_btnSendTo + потоковая проверка PDF
        self.assertIn('Version = "17.15.39"', models_cs)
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
