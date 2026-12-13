import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class BuildConfigTests(unittest.TestCase):
    def test_test_and_build_requirements_cover_runtime_and_packaging(self):
        test_requirements = (ROOT / "requirements-test.txt").read_text(encoding="utf-8")
        build_requirements = (ROOT / "requirements-build.txt").read_text(encoding="utf-8")
        for package in ("PyMuPDF", "Pillow", "pytesseract"):
            self.assertIn(package, test_requirements)
        self.assertIn('pywin32; sys_platform == "win32"', test_requirements)
        self.assertIn("-r requirements-test.txt", build_requirements)
        self.assertIn("pyinstaller>=6.10", build_requirements)

    def test_windows_ci_installs_declared_requirements_and_runs_build_smokes(self):
        workflow = (ROOT / ".github" / "workflows" / "windows.yml").read_text(encoding="utf-8")
        self.assertIn("pip install -r requirements-test.txt", workflow)
        self.assertIn("pip install -r requirements-build.txt", workflow)
        self.assertIn("Smoke test native ConverterUnified-native.exe", workflow)
        self.assertIn("tests/cli_parity.py", workflow)
        self.assertIn("microsoft/setup-msbuild@v2", workflow)
        smoke = (ROOT / "tests" / "smoke_exe.py").read_text(encoding="utf-8")
        self.assertIn('"--gui-smoke"', smoke)

    def test_local_release_builder_installs_dependencies_and_checks_parity(self):
        script = (ROOT / "scripts" / "build-windows.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("requirements-test.txt", script)
        self.assertIn("requirements-build.txt", script)
        self.assertIn("tests/smoke_exe.py", script)
        self.assertIn("tests/cli_parity.py", script)


if __name__ == "__main__":
    unittest.main()
