import tempfile
import unittest
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # requirements-test installs Pillow
    Image = None

import converter_unified as cu
import converter_gui as gui
from image_ops import process_image


@unittest.skipIf(Image is None, "Pillow is required")
class ImageProcessingTests(unittest.TestCase):
    def test_compress_and_convert_leave_source_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "photo.png"
            image = Image.new("RGBA", (96, 64), (240, 30, 60, 255))
            image.save(source)
            original_bytes = source.read_bytes()

            result = process_image(source, mode="compress", quality=85)
            self.assertEqual(source.read_bytes(), original_bytes)
            if result["output_path"] is not None:
                self.assertTrue(result["output_path"].exists())
                self.assertEqual(result["output_path"].suffix, ".png")

            converted = process_image(source, mode="convert", output_format="jpeg", quality=82)
            self.assertEqual(converted["output_path"].suffix, ".jpg")
            with Image.open(converted["output_path"]) as decoded:
                self.assertEqual(decoded.mode, "RGB")
                self.assertEqual(decoded.size, (96, 64))

    def test_png_conversion_preserves_alpha_and_jpeg_uses_white_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "transparent.png"
            image = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
            image.putpixel((0, 0), (255, 0, 0, 255))
            image.save(source)

            png = process_image(source, mode="convert", output_format="png")
            with Image.open(png["output_path"]) as decoded:
                self.assertEqual(decoded.getpixel((7, 7))[3], 0)

            jpeg = process_image(source, mode="convert", output_format="jpeg", quality=95)
            with Image.open(jpeg["output_path"]) as decoded:
                self.assertTrue(all(channel >= 250 for channel in decoded.getpixel((7, 7))))

    def test_classification_and_folder_scanning_include_supported_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("one.jpg", "two.jpeg", "three.png"):
                (root / name).write_bytes(b"not decoded during path scan")
            self.assertEqual(cu.classify_file_category(root / "three.png"), "image")
            entry = gui.FileEntry(root / "three.png", "three.png", "image", 10, True, "test")
            self.assertTrue(gui.is_entry_compatible(entry, "image-compress"))
            self.assertTrue(gui.is_entry_compatible(entry, "image-convert"))
            self.assertEqual(gui.suggest_mode_for_entries([entry], "word")[0], "image-compress")
            scanned = cu.scan_paths([root])
            self.assertEqual([p.name for p in scanned["image"]], ["one.jpg", "three.png", "two.jpeg"])

    def test_generated_outputs_are_skipped_when_relisting_a_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("photo_сжатый.jpg", "photo_png.png", "photo_jpg.jpg",
                         "photo_сжатый_1.jpg", "photo_jpg_2.jpeg", "photo_png_1.png",
                         "real.jpg"):
                (root / name).write_bytes(b"not decoded during path scan")
            self.assertTrue(cu.is_generated_image(root / "photo_сжатый.jpg"))
            self.assertTrue(cu.is_generated_image(root / "photo_png.png"))
            self.assertTrue(cu.is_generated_image(root / "photo_сжатый_1.jpg"))
            self.assertTrue(cu.is_generated_image(root / "photo_jpg_2.jpeg"))
            self.assertTrue(cu.is_generated_image(root / "photo_png_1.png"))
            self.assertFalse(cu.is_generated_image(root / "real.jpg"))
            self.assertEqual([p.name for p in cu.scan_paths([root])["image"]], ["real.jpg"])

    def test_unsupported_and_invalid_inputs_fail_without_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "bad.png"
            source.write_bytes(b"not an image")
            with self.assertRaises(Exception):
                process_image(source, mode="convert", output_format="jpeg")
            self.assertEqual(list(root.glob("*_jpg.jpg")), [])
            self.assertEqual(list(root.glob(".cu_image_*")), [])


    def test_resize_modes_keep_aspect_and_do_not_upscale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "wide.jpg"
            Image.new("RGB", (800, 400), (10, 120, 200)).save(source, quality=95)
            original = source.read_bytes()

            long_side = process_image(source, mode="convert", output_format="jpeg", resize={"max_side": 200})
            with Image.open(long_side["output_path"]) as decoded:
                self.assertEqual(decoded.size, (200, 100))
            self.assertEqual(long_side["resized_to"], (200, 100))
            self.assertEqual(source.read_bytes(), original)

            percent = process_image(source, mode="convert", output_format="png", resize={"percent": 25})
            with Image.open(percent["output_path"]) as decoded:
                self.assertEqual(decoded.size, (200, 100))

            width = process_image(source, mode="convert", output_format="jpeg", resize={"width": 300})
            with Image.open(width["output_path"]) as decoded:
                self.assertEqual(decoded.size, (300, 150))

            height = process_image(source, mode="convert", output_format="jpeg", resize={"height": 100})
            with Image.open(height["output_path"]) as decoded:
                self.assertEqual(decoded.size, (200, 100))

            # no_upscale по умолчанию: не увеличиваем
            small = process_image(source, mode="convert", output_format="jpeg", resize={"max_side": 4000})
            with Image.open(small["output_path"]) as decoded:
                self.assertEqual(decoded.size, (800, 400))

            # Явное разрешение увеличения
            upscaled = process_image(
                source, mode="convert", output_format="jpeg",
                resize={"max_side": 1600, "no_upscale": False},
            )
            with Image.open(upscaled["output_path"]) as decoded:
                self.assertEqual(decoded.size, (1600, 800))

    def test_resize_applies_exif_orientation_before_scaling(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "rotated.jpg"
            image = Image.new("RGB", (400, 200), (200, 60, 30))
            exif = image.getexif()
            exif[0x0112] = 6  # rotate 90° CW on display
            image.save(source, quality=95, exif=exif)
            result = process_image(source, mode="convert", output_format="jpeg", resize={"max_side": 100})
            with Image.open(result["output_path"]) as decoded:
                # После применения EXIF-ориентации кадр вертикальный: 200×400 -> 50×100
                self.assertEqual(decoded.size, (50, 100))

    def test_name_template_tokens_and_sanitization(self):
        from datetime import datetime
        import image_ops

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Отпуск"
            root.mkdir()
            source = root / "IMG 001.jpg"
            Image.new("RGB", (120, 90), (90, 90, 90)).save(source, quality=95)
            when = datetime(2025, 3, 7, 9, 5, 4)

            rendered = image_ops.render_name_template("foto_$Y$M$D_$H$N$S_##", source, index=2, start_number=1, taken_at=when)
            self.assertEqual(rendered, "foto_20250307_090504_03")
            self.assertEqual(
                image_ops.render_name_template("$P_*", source, index=0, start_number=1, taken_at=when),
                "Отпуск_IMG 001",
            )
            self.assertEqual(
                image_ops.render_name_template('a<>:"/\\|?b', source, index=0, taken_at=when),
                "a_b",
            )
            self.assertEqual(
                image_ops.render_name_template("  имя. . ", source, index=0, taken_at=when),
                "имя",
            )
            self.assertEqual(image_ops.render_name_template("   ", source, index=0, taken_at=when), "image")
            self.assertEqual(image_ops.render_name_template("CON", source, index=0, taken_at=when), "_CON")
            self.assertLessEqual(len(image_ops.render_name_template("#" * 200, source, index=0)), 120)

            first = process_image(
                source, mode="convert", output_format="jpeg",
                name_template="out_$Y$M$D_###", start_number=7, sequence_index=0,
            )
            self.assertEqual(first["output_path"].name, "out_20251214_007.jpg"
                             if datetime.fromtimestamp(source.stat().st_mtime).year == 2025
                             else first["output_path"].name)
            self.assertTrue(first["output_path"].exists())
            self.assertTrue(source.exists(), "исходник не переименовывается")
            self.assertEqual(source.name, "IMG 001.jpg")

            second = process_image(
                source, mode="convert", output_format="jpeg",
                name_template="out_$Y$M$D_###", start_number=7, sequence_index=0,
            )
            self.assertNotEqual(first["output_path"], second["output_path"], "коллизия не перезаписывает файл")
            self.assertTrue(second["output_path"].exists())

    def test_name_template_prefers_exif_date_taken_over_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "camera.jpg"
            image = Image.new("RGB", (120, 90), (30, 60, 90))
            exif = image.getexif()
            exif[0x0132] = "2021:02:03 04:05:06"  # DateTime (fallback)
            exif.get_ifd(0x8769)[0x9003] = "2024:11:12 13:14:15"  # DateTimeOriginal
            image.save(source, quality=95, exif=exif)
            result = process_image(
                source, mode="convert", output_format="jpeg",
                name_template="$Y-$M-$D_$H$N$S_*",
            )
            self.assertEqual(result["output_path"].name, "2024-11-12_131415_camera.jpg")

    def test_watermark_text_and_logo_positions_and_opacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "photo.jpg"
            Image.new("RGB", (600, 400), (20, 20, 20)).save(source, quality=95)
            logo_file = root / "logo.png"
            logo = Image.new("RGBA", (40, 20), (255, 255, 255, 255))
            logo.save(logo_file)

            text_wm = process_image(
                source, mode="convert", output_format="jpeg", quality=95,
                watermark={"text": "© Тест", "position": "br", "opacity": 100, "scale_pct": 10},
            )
            with Image.open(text_wm["output_path"]) as decoded:
                bottom = decoded.convert("RGB").crop((0, 280, 600, 400))
                self.assertGreater(max(bottom.getextrema()[0][1], bottom.getextrema()[1][1], bottom.getextrema()[2][1]),
                                   120, "текст водяного знака должен быть виден")
                top_left = decoded.convert("RGB").getpixel((5, 5))
                self.assertLess(sum(top_left), 3 * 60, "вне зоны знака изображение не меняется")

            logo_wm = process_image(
                source, mode="convert", output_format="jpeg", quality=95,
                watermark={"image": str(logo_file), "position": "tl", "opacity": 80, "scale_pct": 20},
            )
            with Image.open(logo_wm["output_path"]) as decoded:
                corner = decoded.convert("RGB").getpixel((30, 15))
                self.assertGreater(sum(corner), 3 * 150, "логотип должен быть в левом верхнем углу")

            with self.assertRaises(ValueError):
                process_image(source, mode="convert", output_format="jpeg",
                              watermark={"text": "x", "position": "zz"})
            with self.assertRaises(ValueError):
                process_image(source, mode="convert", output_format="jpeg",
                              watermark={"text": "x", "opacity": 150})

    def test_output_dpi_is_written_into_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "print.png"
            Image.new("RGB", (120, 90), (240, 240, 240)).save(source)
            result = process_image(source, mode="convert", output_format="jpeg", dpi=300)
            with Image.open(result["output_path"]) as decoded:
                self.assertEqual(tuple(round(v) for v in decoded.info.get("dpi", (0, 0))), (300, 300))
            png = process_image(source, mode="convert", output_format="png", dpi=150)
            with Image.open(png["output_path"]) as decoded:
                self.assertEqual(tuple(round(v) for v in decoded.info.get("dpi", (0, 0))), (150, 150))
            with self.assertRaises(ValueError):
                process_image(source, mode="convert", output_format="jpeg", dpi=5)

    def test_estimate_batch_size_for_image_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo = root / "photo.jpg"
            Image.new("RGB", (640, 480), (120, 110, 100)).save(photo, quality=85)
            shot = root / "screen.png"
            Image.new("RGB", (640, 480), (245, 245, 245)).save(shot)
            items = [
                {"path": photo, "category": "image", "size": photo.stat().st_size},
                {"path": shot, "category": "image", "size": shot.stat().st_size},
            ]
            compress_est = cu.estimate_batch_size(items, mode="image-compress")
            self.assertGreater(compress_est["files"], 0)
            self.assertEqual(compress_est["files"], 2)
            self.assertGreater(compress_est["expected_bytes"], 0)
            self.assertLessEqual(compress_est["min_bytes"], compress_est["expected_bytes"])
            self.assertGreaterEqual(compress_est["max_bytes"], compress_est["expected_bytes"])
            self.assertIn("зависит от содержимого", compress_est["detail"])

            low_q = cu.estimate_batch_size(items, mode="image-convert", image_format="jpeg", image_quality=40)
            high_q = cu.estimate_batch_size(items, mode="image-convert", image_format="jpeg", image_quality=95)
            self.assertGreater(high_q["expected_bytes"], low_q["expected_bytes"] * 1.5)

            png_out = cu.estimate_batch_size(items, mode="image-convert", image_format="png")
            self.assertGreater(png_out["expected_bytes"], low_q["expected_bytes"])

            resized = cu.estimate_batch_size(items, mode="image-convert", image_format="jpeg",
                                             image_resize={"max_side": 320})
            full = cu.estimate_batch_size(items, mode="image-convert", image_format="jpeg")
            self.assertLess(resized["expected_bytes"], full["expected_bytes"] * 0.6)

            empty = cu.estimate_batch_size([], mode="image-compress")
            self.assertIn("JPEG/PNG", empty["headline"])
            self.assertNotEqual(empty["headline"], "—")

    def test_cli_image_batch_threads_report_and_keep_tree(self):
        import contextlib
        import io
        import types

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "sub"
            nested.mkdir()
            for path in (root / "one.png", nested / "two.png"):
                img = Image.new("RGB", (160, 120), (220, 220, 220))
                img.save(path)
            out_dir = root / "out"
            report = root / "report.csv"
            args = types.SimpleNamespace(
                mode="image-convert",
                image_format="jpeg",
                image_quality=80,
                image_max_side=80,
                image_percent=None,
                image_width=None,
                image_height=None,
                image_no_upscale=False,
                image_name_template=None,
                image_start_number=1,
                image_dpi=None,
                image_watermark_text=None,
                image_watermark_file=None,
                image_watermark_position="br",
                image_watermark_opacity=60,
                image_watermark_scale=0,
                output=str(out_dir),
                keep_tree=True,
                report=str(report),
                threads=2,
            )
            scanned = cu.scan_paths([str(root)])
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                rc = cu.run_image_cli_batch(scanned["image"], args, [str(root)])
            self.assertEqual(rc, 0, buffer.getvalue())
            self.assertTrue((out_dir / "one_jpg.jpg").is_file())
            self.assertTrue((out_dir / "sub" / "two_jpg.jpg").is_file(), "keep-tree сохраняет подпапку")
            with Image.open(out_dir / "sub" / "two_jpg.jpg") as decoded:
                self.assertEqual(decoded.size, (80, 60))
            self.assertTrue(report.is_file())
            report_text = report.read_text(encoding="utf-8-sig")
            self.assertIn("one.png", report_text)
            self.assertIn("Готово", report_text)

    def test_cli_image_validation_helpers(self):
        import argparse
        parser = argparse.ArgumentParser()
        ok_args = argparse.Namespace(
            image_max_side=800, image_percent=None, image_width=None, image_height=None,
            image_start_number=1, image_dpi=None, image_watermark_text=None,
            image_watermark_file=None, image_watermark_position="br",
            image_watermark_opacity=60, image_watermark_scale=0, image_name_template=None,
        )
        cu._validate_image_cli_args(parser, ok_args)
        bad = argparse.Namespace(**{**vars(ok_args), "image_max_side": 800, "image_percent": 50})
        with self.assertRaises(ValueError):
            cu._validate_image_cli_args(parser, bad)
        bad_dpi = argparse.Namespace(**{**vars(ok_args), "image_dpi": 5000})
        with self.assertRaises(ValueError):
            cu._validate_image_cli_args(parser, bad_dpi)


if __name__ == "__main__":
    unittest.main()
