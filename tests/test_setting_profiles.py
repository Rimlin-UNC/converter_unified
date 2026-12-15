import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock

import converter_gui as gui
from setting_profiles import (BOOL_FIELDS, STRING_FIELDS, RANGES, ENUMS,
                              load_profile, save_profile, validate_settings)


def settings():
    values = {name: False for name in BOOL_FIELDS}
    values.update({name: "" for name in STRING_FIELDS})
    values.update({name: str(max(1, low)) for name, (low, _) in RANGES.items()})
    values.update({"mode": "md", "word_mode": "scan", "ocr_engine": "tesseract", "ocr_lang": "rus+eng",
                   "image_format": "jpeg", "image_resize_mode": "none", "image_watermark_pos": "br",
                   "rotation": "0", "artifact": "0"})
    return values


class ProfileTests(unittest.TestCase):
    def test_named_utf8_roundtrip_without_document_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "профиль.json"
            original = settings()
            original["image_watermark_text"] = "Образец"
            save_profile(path, "Для документов", original)
            name, result = load_profile(path)
            self.assertEqual(name, "Для документов")
            self.assertEqual(result, original)
            self.assertNotIn("output_dir", result)
            self.assertNotIn("files", result)

    def test_unknown_code_fields_versions_and_bad_ranges_are_rejected(self):
        for key, value in (("threads", "1000"), ("rotation", "NaN"), ("ocr_engine", "shell"),
                           ("force_ocr", "false"), ("mode", "execute-command")):
            data = settings()
            data[key] = value
            with self.assertRaises(ValueError, msg=key):
                validate_settings(data)
        data = settings()
        data["command"] = "do not execute"
        with self.assertRaises(ValueError):
            validate_settings(data)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps({"schema": 999, "client": "python-tk", "name": "test", "settings": settings()}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_profile(path)

    def test_resize_requires_valid_size(self):
        data = settings()
        data["image_resize_mode"] = "percent"
        for raw in ("", "-1", "101", "NaN"):
            data["image_resize_value"] = raw
            with self.assertRaises(ValueError):
                validate_settings(data)

    def app(self):
        class Var:
            def __init__(self, value): self.value = value
            def get(self): return self.value
            def set(self, value): self.value = value
        app = object.__new__(gui.ConverterApp)
        for key, value in settings().items():
            if key == "word_mode": value = dict(gui.WORD_MODE_ITEMS)[value]
            setattr(app, key + "_var", Var(value))
        app.status_var = Var("")
        app._parse_params = MagicMock(return_value={})
        app._render_mode_options = MagicMock()
        app._refresh_tree = MagicMock()
        app.model = object()
        return app

    def test_apply_changes_only_settings_and_never_runs_documents(self):
        app = self.app()
        model = app.model
        values = settings()
        values["mode"] = "pdf"
        values["dpi"] = "300"
        app._apply_settings_profile(values)
        self.assertEqual(app.mode_var.get(), "pdf")
        self.assertEqual(app.dpi_var.get(), "300")
        self.assertIs(app.model, model)
        app._parse_params.assert_called_once()

    def test_failed_apply_rolls_back_all_fields(self):
        app = self.app()
        before = {key: getattr(app, key + "_var").get() for key in settings()}
        values = settings()
        values["mode"] = "pdf"
        app._parse_params.side_effect = ValueError("incompatible")
        with self.assertRaises(ValueError):
            app._apply_settings_profile(values)
        self.assertEqual(before, {key: getattr(app, key + "_var").get() for key in settings()})


if __name__ == "__main__":
    unittest.main()
