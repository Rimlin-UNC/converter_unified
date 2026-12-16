"""Build wiring checks. Actual process/job behavior runs in reliability.yml."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NativeSupervisorContracts(unittest.TestCase):
    def test_worker_dispatch_precedes_gui_and_normal_initialization(self):
        source = (ROOT / "native/Program.cs").read_text(encoding="utf-8-sig")
        self.assertLess(source.index("WordProcessSupervisor.RunWorker()"), source.index("AppSupport.Init()"))

    def test_both_build_paths_include_supervisor(self):
        for name in ("native/build-native.ps1", "native/ConverterUnified.csproj"):
            self.assertIn("WordProcessSupervisor.cs", (ROOT / name).read_text(encoding="utf-8-sig"))

    def test_parent_owns_job_and_worker_is_gated_before_com(self):
        supervisor = (ROOT / "native/WordProcessSupervisor.cs").read_text(encoding="utf-8")
        interop = (ROOT / "native/WordInterop.cs").read_text(encoding="utf-8")
        self.assertIn("UseShellExecute = false", supervisor)
        self.assertIn("info.Basic.Flags = 0x2000", supervisor)
        self.assertIn("baseline.Contains(pid)", supervisor)
        self.assertLess(supervisor.index("job.Assign(child.Id)"), supervisor.index("child.StandardInput.WriteLine(operation"))
        self.assertLess(interop.index("_claimWord(_word)"), interop.index('SetProp(_word, "Visible"'))
        self.assertIn("WordProcessSupervisor.ExtractPlainText(inputFile, null)", interop)
        self.assertNotIn('GetProcessesByName("WINWORD")', supervisor)
        self.assertNotIn("taskkill", supervisor.lower())

    def test_real_executable_smoke_includes_supervision(self):
        smoke = (ROOT / "tests/smoke_exe.py").read_text(encoding="utf-8")
        self.assertIn("--self-test-word-supervisor", smoke)
        workflow = (ROOT / ".github/workflows/reliability.yml").read_text(encoding="utf-8")
        self.assertIn("windows-latest", workflow)
        self.assertIn("--self-test-word-supervisor", workflow)


if __name__ == "__main__":
    unittest.main()
