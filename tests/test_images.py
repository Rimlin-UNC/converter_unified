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
            for name in ("photo_сжатый.jpg", "photo_png.png", "photo_jpg.jpg", "real.jpg"):
                (root / name).write_bytes(b"not decoded during path scan")
            self.assertTrue(cu.is_generated_image(root / "photo_сжатый.jpg"))
            self.assertTrue(cu.is_generated_image(root / "photo_png.png"))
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


if __name__ == "__main__":
    unittest.main()
