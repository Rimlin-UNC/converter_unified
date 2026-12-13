#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Статическая валидация установочной версии: безопасная загрузка pdfium.dll,
манифест, проект MSI (WiX v4/v5), скрипты сборки/подписи и документация ТЗ."""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE_DIR = ROOT / "native"
INSTALLER_DIR = ROOT / "installer"

# Стабильные идентификаторы MSI: UpgradeCode НИКОГДА не менять; GUID компонентов —
# фиксированы, чтобы Windows Installer корректно отслеживал компоненты между версиями.
EXPECTED_UPGRADE_CODE = "{E1A4A761-3F25-44A9-844F-DC6287E28B21}"
EXPECTED_COMPONENT_GUIDS = {
    "CompExe": "{824EF235-39EF-479A-ADD6-4867AA06E006}",
    "CompPdfium": "{DBFE1A42-244F-4899-A5F5-1A2BB1DCFA89}",
    "CompLicense": "{A8E20101-98FE-41CF-A067-9A2BD65B4571}",
    "CompStartMenu": "{C467FF5C-39C2-4582-A1E1-896B6C4358CD}",
    "CompDesktop": "{BF1E0678-9237-4959-95AB-2D2A466B00D1}",
    "CompContextMenu": "{DEE915F1-FD03-416B-AD7C-66EEA911FCF5}",
    "CompUserData": "{81F52559-EFC5-44C2-8E32-56E5BBC291EF}",
}


def _local(tag: str) -> str:
    """XML-тег без пространства имён."""
    return tag.split("}", 1)[-1]


class TestSecurePdfiumLoading(unittest.TestCase):
    def test_pdfium_loaded_only_from_trusted_locations(self):
        pdf = (NATIVE_DIR / "PdfEngine.cs").read_text(encoding="utf-8")

        # Векторы DLL Hijacking удалены: никакого поиска в cwd и PATH
        self.assertNotIn("Environment.CurrentDirectory", pdf)
        self.assertNotIn('GetEnvironmentVariable("PATH")', pdf)

        # Загрузка по полному пути с безопасными флагами поиска (альернатива ТЗ: LoadLibraryEx)
        self.assertIn("LoadLibraryExW", pdf)
        self.assertIn("LoadLibrarySearchDllLoadDir", pdf)
        self.assertIn("LoadLibrarySearchSystem32", pdf)
        # Текущий каталог исключён из порядка поиска DLL
        self.assertIn("SetDllDirectoryW(string.Empty)", pdf)
        self.assertIn("public static void HardenDllSearchPath()", pdf)
        # Глобальный SetDefaultDllDirectories НЕ используется: он ломает загрузку сборок
        # .NET Framework (System.Web.Extensions -> FileLoadException, подтверждено Windows CI)
        self.assertNotIn("extern bool SetDefaultDllDirectories", pdf)
        self.assertNotRegex(pdf, r"SetDefaultDllDirectories\s*\(")

        # Доверенные источники: папка приложения и извлечённый встроенный ресурс
        self.assertIn("AppDomain.CurrentDomain.BaseDirectory", pdf)
        self.assertIn("TryExtractEmbeddedPdfium", pdf)

    def test_pdfium_integrity_by_embedded_sha256(self):
        pdf = (NATIVE_DIR / "PdfEngine.cs").read_text(encoding="utf-8")
        self.assertIn('GetManifestResourceStream("pdfium.dll.sha256")', pdf)
        self.assertIn("VerifyPdfiumCandidate", pdf)
        self.assertIn("ComputeFileSha256", pdf)

        build = (NATIVE_DIR / "build-native.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("pdfium.dll.sha256", build)
        self.assertIn("Get-FileHash -Algorithm SHA256", build)

        csproj = (NATIVE_DIR / "ConverterUnified.csproj").read_text(encoding="utf-8")
        self.assertIn("pdfium.dll.sha256", csproj)

    def test_manifest_as_invoker_and_long_paths(self):
        manifest_raw = (NATIVE_DIR / "app.manifest").read_text(encoding="utf-8")
        self.assertIn('level="asInvoker"', manifest_raw)
        self.assertIn("longPathAware", manifest_raw)
        # DPI-поведение сохранено (ТЗ: не ломать UI)
        self.assertIn("PerMonitorV2,PerMonitor", manifest_raw)
        # Никаких запросов прав от приложения
        self.assertNotIn("requireAdministrator", manifest_raw)
        self.assertNotIn("highestAvailable", manifest_raw)

    def test_program_initializes_hardening_first(self):
        prog = (NATIVE_DIR / "Program.cs").read_text(encoding="utf-8")
        self.assertIn("AppSupport.Init();", prog)
        main_idx = prog.index("public static int Main")
        init_idx = prog.index("AppSupport.Init();", main_idx)
        dpi_idx = prog.index("TryEnableDpiAwareness();", main_idx)
        self.assertLess(init_idx, dpi_idx, "AppSupport.Init() должен вызываться до любых P/Invoke")

    def test_temp_workspace_and_logs_in_user_directories(self):
        support = (NATIVE_DIR / "AppSupport.cs").read_text(encoding="utf-8")
        self.assertIn("class TempWorkspace", support)
        self.assertIn("class AppLog", support)
        self.assertIn('Path.GetTempPath()', support)
        self.assertIn('"ConverterUnified"', support)
        self.assertIn("SpecialFolder.LocalApplicationData", support)
        self.assertIn('"Logs"', support)
        self.assertIn("CleanupStale", support)

        # Все временные файлы идут через TempWorkspace
        for name in ("BatchProcessor.cs", "MarkdownConverters.cs"):
            src = (NATIVE_DIR / name).read_text(encoding="utf-8")
            self.assertIn("TempWorkspace.", src, f"{name} должен использовать TempWorkspace")
            self.assertNotIn('Path.GetTempPath(), "cu_', src, f"{name} не должен создавать файлы вне %TEMP%\\ConverterUnified")

    def test_settings_path_is_explicit_and_shared(self):
        rp = (NATIVE_DIR / "RuntimeProfile.cs").read_text(encoding="utf-8")
        self.assertIn("SpecialFolder.LocalApplicationData", rp)
        self.assertIn("settings_native.json", rp)

    def test_installed_mode_updates_unsigned_msi_with_hash_and_windows_installer(self):
        updater = (NATIVE_DIR / "Updater.cs").read_text(encoding="utf-8")
        self.assertIn("SupportsSelfUpdate", updater)
        self.assertIn("IsProgramFilesInstallation", updater)
        self.assertIn("OpenDownloadPage", updater)
        self.assertIn("ReleasesPageUrl", updater)
        self.assertIn("DownloadAndInstallMsi", updater)
        self.assertIn("InstallerSha256", updater)
        self.assertIn("Контрольная сумма MSI не совпала", updater)
        self.assertIn("StartMsiInstaller", updater)
        self.assertIn("msiexec.exe", updater)
        self.assertIn('start.Verb = "runas"', updater)

        # MSI-апдейтер ждёт завершения старого процесса, но «процесс уже вышел» —
        # нормальная гонка (UAC/старт PowerShell), а не ошибка установки.
        msi_script = updater.split("private static void StartMsiInstaller")[1].split("private static void StartInstaller")[0]
        self.assertIn("Wait-Process -Id", msi_script)
        self.assertIn("ErrorAction SilentlyContinue", msi_script)
        self.assertIn("Get-Process -Id", msi_script)
        self.assertIn("Приложение всё ещё запущено", msi_script)
        self.assertNotIn("-Timeout 120 -ErrorAction Stop", msi_script)

        main = (NATIVE_DIR / "MainForm.cs").read_text(encoding="utf-8")
        self.assertIn("Updater.SupportsSelfUpdate(Application.ExecutablePath)", main)
        self.assertIn("Updater.DownloadAndInstallMsi(update)", main)
        self.assertIn("Неизвестный издатель", main)
        self.assertIn("Updater.OpenDownloadPage(update)", main)


class TestWixInstallerProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wxs_path = INSTALLER_DIR / "ConverterUnified.wxs"
        cls.wxs_raw = cls.wxs_path.read_text(encoding="utf-8")
        cls.wxs = ET.parse(str(cls.wxs_path)).getroot()
        cls.package = None
        for node in cls.wxs.iter():
            if _local(node.tag) == "Package":
                cls.package = node
                break

    def test_wix_project_files_exist(self):
        self.assertTrue(self.wxs_path.is_file())
        for culture in ("ru-RU", "en-US"):
            self.assertTrue((INSTALLER_DIR / "loc" / f"{culture}.wxl").is_file())
        self.assertTrue((INSTALLER_DIR / "build-installer.ps1").is_file())
        self.assertTrue((INSTALLER_DIR / "verify-install.ps1").is_file())
        self.assertTrue((INSTALLER_DIR / "README.md").is_file())
        self.assertTrue((INSTALLER_DIR / "TESTPLAN.md").is_file())

    def test_per_machine_and_stable_upgrade_code(self):
        self.assertIsNotNone(self.package, "Элемент Package не найден")
        self.assertEqual(self.package.get("UpgradeCode"), EXPECTED_UPGRADE_CODE)
        self.assertEqual(self.package.get("Scope"), "perMachine")
        # ProductCode генерируется заново на каждую сборку (Id не фиксируется)
        self.assertIsNone(self.package.get("Id"))

        major = None
        for node in self.package:
            if _local(node.tag) == "MajorUpgrade":
                major = node
        self.assertIsNotNone(major, "MajorUpgrade обязателен (установка поверх + repair)")
        self.assertEqual(major.get("AllowSameVersionUpgrades"), "yes")
        self.assertIn("DowngradeErrorMessage", major.attrib)

    def test_component_guids_are_stable(self):
        found = {}
        for node in self.wxs.iter():
            if _local(node.tag) == "Component":
                found[node.get("Id")] = node.get("Guid")
        for comp_id, guid in EXPECTED_COMPONENT_GUIDS.items():
            self.assertIn(comp_id, found, f"Компонент {comp_id} отсутствует")
            self.assertEqual(found[comp_id], guid, f"GUID компонента {comp_id} изменён — это сломает upgrade/repair")

    def test_shortcuts_and_features(self):
        self.assertIn('Directory="AppStartMenuFolder"', self.wxs_raw)
        self.assertIn('Id="DesktopShortcut"', self.wxs_raw)
        # Опциональные компоненты вынесены в отдельные фичи
        self.assertIn('Id="DesktopShortcutFeature"', self.wxs_raw)
        self.assertIn('Id="ContextMenuFeature"', self.wxs_raw)

    def test_context_menu_off_by_default_and_not_default_handler(self):
        # Фича контекстного меню: Level=1000 — НЕ выбирается по умолчанию
        feature = None
        for node in self.wxs.iter():
            if _local(node.tag) == "Feature" and node.get("Id") == "ContextMenuFeature":
                feature = node
        self.assertIsNotNone(feature)
        self.assertEqual(feature.get("Level"), "1000")

        # Только SystemFileAssociations verb; никаких ProgId/DefaultIcon/OpenWithProgids
        self.assertIn("SystemFileAssociations\\.pdf\\shell\\ConverterUnified", self.wxs_raw)
        self.assertNotIn("OpenWithProgids", self.wxs_raw)
        self.assertNotIn("FriendlyTypeName", self.wxs_raw)
        self.assertNotIn('Key="Software\\Classes\\.pdf"', self.wxs_raw)

    def test_user_data_preserved_unless_explicitly_removed(self):
        self.assertIn("REMOVEUSERDATA", self.wxs_raw)
        self.assertIn("RemoveFolderEx", self.wxs_raw)
        self.assertIn("CONVERTER_USERDATA_DIR", self.wxs_raw)
        # Локализация: метка контекстного меню на обоих языках
        for culture, marker in (("ru-RU", "Конвертировать с ConverterUnified"), ("en-US", "Convert with ConverterUnified")):
            wxl = (INSTALLER_DIR / "loc" / f"{culture}.wxl").read_text(encoding="utf-8")
            self.assertIn('Id="ContextMenuLabel"', wxl)
            self.assertIn(marker, wxl)

    def test_wxl_strings_fit_ansi_codepages(self):
        # MSI summary information требует ANSI-кодировку: строки локализации не должны
        # содержать символов вне CP1251 (ru-RU) / CP1252 (en-US) — иначе WIX0311/WIX0349.
        for culture, codepage in (("ru-RU", "cp1251"), ("en-US", "cp1252")):
            wxl = (INSTALLER_DIR / "loc" / f"{culture}.wxl").read_text(encoding="utf-8")
            try:
                wxl.encode(codepage)
            except UnicodeEncodeError as exc:
                self.fail(f"{culture}.wxl содержит символ {exc.object[exc.start:exc.end]!r}, "
                          f"не представимый в {codepage.upper()} (сломает сборку MSI: WIX0311)")
        self.assertNotIn("Codepage=\"65001\"", self.wxs_raw,
                         "65001 недопустим для summary information (WIX0349)")

    def test_ui_license_and_per_machine_files(self):
        self.assertIn('ui:WixUI Id="WixUI_FeatureTree"', self.wxs_raw)
        self.assertIn("WixUILicenseRtf", self.wxs_raw)
        self.assertIn("ProgramFiles64Folder", self.wxs_raw)
        self.assertIn("pdfium.dll", self.wxs_raw)
        # pdfium.dll не должна попадать в System32/GAC (проверяем без комментариев)
        wxs_no_comments = re.sub(r"<!--.*?-->", "", self.wxs_raw, flags=re.S)
        self.assertNotIn("System32", wxs_no_comments)
        self.assertNotIn("GAC", wxs_no_comments)


class TestBuildAndSignScripts(unittest.TestCase):
    def test_build_installer_pipeline(self):
        build = (INSTALLER_DIR / "build-installer.ps1").read_text(encoding="utf-8-sig")
        # UTF-8 BOM для PowerShell 5.1 (кириллица в скрипте)
        self.assertEqual(
            (INSTALLER_DIR / "build-installer.ps1").read_bytes()[:3],
            b"\xef\xbb\xbf",
            "build-installer.ps1 must have UTF-8 BOM for PS 5.1",
        )
        # Сборка портативной пары exe+dll и упаковка MSI через wix build
        self.assertIn("build-native.ps1", build)
        self.assertIn("-NoEmbed", build)
        self.assertIn("wix", build)
        self.assertIn('"build"', build)
        self.assertIn("ConverterUnified-Setup-", build)
        # Порядок подписи: pdfium.dll -> (кэш + пересборка exe с эталонным SHA-256) -> подпись exe -> MSI
        dll_pos = build.index("PDFium for Converter Unified")
        rebuild_pos = build.index("native\\.build-cache\\pdfium.dll")
        exe_pos = build.index('-Description "Converter Unified"')
        msi_pos = build.index("Converter Unified Installer")
        self.assertLess(dll_pos, rebuild_pos)
        self.assertLess(rebuild_pos, exe_pos)
        self.assertLess(exe_pos, msi_pos)
        # Портативная сборка сохраняется отдельным артефактом
        self.assertIn("ConverterUnified-native-portable-", build)
        self.assertIn("SHA256SUMS.txt", build)
        self.assertIn("license.rtf", build)

    def test_sign_script_uses_environment_credentials_only(self):
        sign = (ROOT / "scripts" / "sign.ps1").read_text(encoding="utf-8-sig")
        self.assertEqual(
            (ROOT / "scripts" / "sign.ps1").read_bytes()[:3],
            b"\xef\xbb\xbf",
            "sign.ps1 must have UTF-8 BOM for PS 5.1",
        )
        self.assertIn("CONVERTER_SIGN_THUMBPRINT", sign)
        self.assertIn("CONVERTER_SIGN_PFX", sign)
        self.assertIn("signtool", sign)
        self.assertIn("SHA256", sign)
        self.assertIn("/pa", sign)
        # Пароли и сертификаты не должны попадать в репозиторий
        self.assertNotIn(".pfx", sign.replace("PfxPath", "").replace("cert.pfx", ""))

    def test_verify_install_covers_acceptance_checks(self):
        verify = (INSTALLER_DIR / "verify-install.ps1").read_text(encoding="utf-8-sig")
        for token in (
            "HijackTest",
            "AclTest",
            "SignTest",
            "SettingsTest",
            "ContextMenuTest",
            "UninstallTest",
            "REMOVEUSERDATA",
            "--check",
            "signtool",
        ):
            self.assertIn(token, verify)

    def test_ci_builds_installer(self):
        windows_yml = (ROOT / ".github" / "workflows" / "windows.yml").read_text(encoding="utf-8")
        self.assertIn("build-installer.ps1", windows_yml)
        self.assertIn("WixToolset.UI.wixext", windows_yml)

        release_yml = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("build-installer.ps1", release_yml)
        self.assertNotIn("-RequireSign", release_yml)
        self.assertIn("$manifest.installer =", release_yml)
        self.assertIn("$manifest.installerSha256 =", release_yml)
        self.assertIn("installerSha256", release_yml)
        # Портативная сборка остаётся отдельным артефактом релиза
        self.assertIn("ConverterUnified-native.exe", release_yml)
        self.assertIn("ConverterUnified-portable-windows-x64.zip", release_yml)


class TestDocumentation(unittest.TestCase):
    def test_deliverable_docs_exist(self):
        self.assertTrue((ROOT / "docs" / "installer" / "AUDIT.md").is_file())
        self.assertTrue((ROOT / "docs" / "THIRD-PARTY-LICENSES.md").is_file())
        third = (ROOT / "docs" / "THIRD-PARTY-LICENSES.md").read_text(encoding="utf-8")
        self.assertIn("BSD-3-Clause", third)
        self.assertIn("pdfium.dll.sha256", third)
        audit = (ROOT / "docs" / "installer" / "AUDIT.md").read_text(encoding="utf-8")
        self.assertIn("x64", audit)
        self.assertIn("C++/CLI", audit)
        readme = (INSTALLER_DIR / "README.md").read_text(encoding="utf-8")
        self.assertIn("REMOVEUSERDATA", readme)
        self.assertIn("CONVERTER_SIGN_", readme)
        plan = (INSTALLER_DIR / "TESTPLAN.md").read_text(encoding="utf-8")
        self.assertIn("DLL Hijacking", plan)
        self.assertIn("ProcMon", plan)


if __name__ == "__main__":
    unittest.main()
