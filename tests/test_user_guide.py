"""Contracts for the bundled, versioned in-app user guide."""

import json
import struct
import unittest
from pathlib import Path

import converter_unified as cu
from user_guide import load_guide_data, load_guide_image

ROOT = Path(__file__).resolve().parents[1]


class UserGuideTests(unittest.TestCase):
    def test_guide_version_and_about_copy_limits(self):
        guide = load_guide_data()
        self.assertEqual(guide["app_version"], cu.VERSION)
        self.assertEqual(guide["guide_version"], guide["app_version"])
        self.assertEqual(guide["guide_version"], cu.VERSION)
        self.assertLessEqual(len(guide["release_notes"]), 360)
        self.assertLessEqual(len(guide["next_steps"]), 220)
        self.assertNotIn("\n", guide["release_notes"])
        self.assertNotIn("\n", guide["next_steps"])

    def test_python_gui_uses_v473_widget_and_about_layout(self):
        python_gui = (ROOT / "converter_gui.py").read_text(encoding="utf-8")
        self.assertIn("def _make_card(self, parent):", python_gui)
        self.assertIn("highlightbackground=self.BORDER", python_gui)
        self.assertIn("self.btn_start = tk.Button(", python_gui)
        self.assertIn('win.geometry("620x560")', python_gui)
        self.assertIn("win.resizable(False, False)", python_gui)
        self.assertNotIn("_install_rounded_button_elements", python_gui)
        self.assertNotIn("_make_rounded_surface", python_gui)
        self.assertNotIn("CORNER_RADIUS", python_gui)

    def test_native_python_and_windows_metadata_share_app_version(self):
        guide = load_guide_data()
        models = (ROOT / "native" / "Models.cs").read_text(encoding="utf-8")
        assembly = (ROOT / "native" / "AssemblyInfo.cs").read_text(encoding="utf-8")
        spec = (ROOT / "converter_unified.spec").read_text(encoding="utf-8")
        android = (ROOT / "android" / "app" / "build.gradle.kts").read_text(encoding="utf-8")
        self.assertIn('Version = "' + cu.VERSION + '"', models)
        major, minor, patch = (int(value) for value in cu.VERSION.split("."))
        self.assertIn(
            '[assembly: AssemblyVersion("%d.%d.%d.0")]' % (major, minor, patch), assembly
        )
        self.assertIn("filevers=(%d, %d, %d, 0)" % (major, minor, patch), spec)
        self.assertIn('versionName = "%s"' % cu.VERSION, android)
        self.assertIn("versionCode = %d" % (major * 10000 + minor * 100 + patch), android)
        self.assertEqual(guide["app_version"], cu.VERSION)

    def test_native_guide_illustration_includes_update_action(self):
        source = (ROOT / "scripts" / "make_guide_screenshots.py").read_text(encoding="utf-8")
        self.assertIn('button(d, (458, 37, 584, 72), "Обновиться", small=True)', source)
        self.assertIn("Обновление программы", json.dumps(load_guide_data()["variants"]["native"], ensure_ascii=False))

    def test_each_gui_has_a_compact_annotated_lossless_image(self):
        guide = load_guide_data()
        expected = {
            "native": "guide_native_main.png",
            "python": "guide_python_main.png",
        }
        total = 0
        for variant_name, filename in expected.items():
            variant = guide["variants"][variant_name]
            self.assertEqual(variant["screenshot"], filename)
            self.assertGreaterEqual(len(variant["callouts"]), 5)
            self.assertEqual(
                [item["number"] for item in variant["callouts"]],
                ["1", "2", "3", "4", "5"],
            )
            image_path = load_guide_image(filename)
            raw = image_path.read_bytes()
            self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertLess(len(raw), 180 * 1024)
            width, height = struct.unpack(">II", raw[16:24])
            self.assertEqual((width, height), (1180, 820))
            total += len(raw)
        self.assertLess(total, 300 * 1024)

    def test_guide_covers_workflow_modes_accessibility_and_safety(self):
        guide = load_guide_data()
        self.assertTrue(guide["common_sections"])
        native = guide["variants"]["native"]
        python = guide["variants"]["python"]
        native_text = json.dumps(native, ensure_ascii=False).lower()
        python_text = json.dumps(python, ensure_ascii=False).lower()
        common_text = json.dumps(guide["common_sections"], ensure_ascii=False).lower()
        for term in ("склеить", "разделить", "markdown", "word", "ocr"):
            self.assertIn(term, native_text)
        for term in ("safe-flatten", "safe-asis", "safe-transparent", "markdown", "ocr"):
            self.assertIn(term, python_text)
        for term in ("исходников", "tesseract", "диагностика", "пять шагов"):
            self.assertIn(term, common_text)
        self.assertIn("f1", native_text)
        self.assertIn("f1", python_text)

    def test_native_and_python_builds_embed_guide_resources(self):
        spec = (ROOT / "converter_unified.spec").read_text(encoding="utf-8")
        build = (ROOT / "native" / "build-native.ps1").read_text(encoding="utf-8-sig")
        project = (ROOT / "native" / "ConverterUnified.csproj").read_text(encoding="utf-8")
        csharp = (ROOT / "native" / "UserGuide.cs").read_text(encoding="utf-8")
        for image_name in ("guide_native_main.png", "guide_python_main.png"):
            self.assertTrue((ROOT / "assets" / "user_guide" / image_name).is_file())
            self.assertIn(image_name, build)
            self.assertIn(image_name, project)
        self.assertIn('GUIDE_IMAGES_DIR.glob("*.png")', spec)
        self.assertIn('"user_guide"', spec)
        self.assertIn("user_guide.json", build)
        self.assertIn("user_guide.json", project)
        self.assertIn("JavaScriptSerializer", csharp)
        self.assertIn("ShowDialog(owner)", csharp)

    def test_both_graphical_apps_expose_help_button_and_hotkey(self):
        python_gui = (ROOT / "converter_gui.py").read_text(encoding="utf-8")
        native_gui = (ROOT / "native" / "MainForm.cs").read_text(encoding="utf-8")
        self.assertIn('text="Инструкция"', python_gui)
        self.assertIn('bind_all("<F1>"', python_gui)
        self.assertIn('MakeSmallButton("Инструкция"', native_gui)
        self.assertIn("Keys.F1", native_gui)
        self.assertIn("UserGuideDialog.Show(this)", native_gui)


if __name__ == "__main__":
    unittest.main()
