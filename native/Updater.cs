using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace ConverterUnified
{
    internal sealed class UpdateInfo
    {
        public Version Version;
        public string DownloadUrl;
        public string Sha256;
        // Опциональные URL и SHA-256 MSI для установленной в Program Files версии.
        public string InstallerUrl;
        public string InstallerSha256;
    }

    internal static class Updater
    {
        private const string ManifestUrl = "https://github.com/Rimlin-UNC/converter_unified/releases/latest/download/update.json";
        private const string AssetName = "ConverterUnified-native.exe";
        public const string ReleasesPageUrl = "https://github.com/Rimlin-UNC/converter_unified/releases/latest";

        public static UpdateInfo FindLatest()
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            string json;
            using (TimeoutWebClient client = new TimeoutWebClient())
            {
                client.Headers[HttpRequestHeader.UserAgent] = "ConverterUnified-Updater";
                client.Headers[HttpRequestHeader.Accept] = "application/json";
                json = client.DownloadString(ManifestUrl);
            }

            Dictionary<string, object> manifest = new JavaScriptSerializer()
                .Deserialize<Dictionary<string, object>>(json);
            if (manifest == null) throw new InvalidDataException("Файл сведений об обновлении пуст или повреждён.");

            string versionText = GetString(manifest, "version");
            string fileName = GetString(manifest, "file");
            string downloadUrl = GetString(manifest, "url");
            string sha256 = GetString(manifest, "sha256");
            Version version;
            Uri uri;
            if (!Version.TryParse(versionText, out version) || version.Build < 0
                || !string.Equals(fileName, AssetName, StringComparison.OrdinalIgnoreCase)
                || !Uri.TryCreate(downloadUrl, UriKind.Absolute, out uri)
                || !string.Equals(uri.Scheme, Uri.UriSchemeHttps, StringComparison.OrdinalIgnoreCase)
                || !string.Equals(uri.Host, "github.com", StringComparison.OrdinalIgnoreCase)
                || !uri.AbsolutePath.StartsWith("/Rimlin-UNC/converter_unified/releases/download/", StringComparison.OrdinalIgnoreCase)
                || !IsSha256(sha256))
            {
                throw new InvalidDataException("Файл сведений об обновлении содержит некорректные данные.");
            }

            UpdateInfo info = new UpdateInfo();
            info.Version = version;
            info.DownloadUrl = downloadUrl;
            info.Sha256 = sha256;

            // Опциональные поля установщика MSI: используются установленной (Program Files) версией.
            string installerUrl = GetString(manifest, "installer");
            string installerSha256 = GetString(manifest, "installerSha256");
            if (!string.IsNullOrEmpty(installerUrl))
            {
                Uri installerUri;
                if (Uri.TryCreate(installerUrl, UriKind.Absolute, out installerUri)
                    && string.Equals(installerUri.Scheme, Uri.UriSchemeHttps, StringComparison.OrdinalIgnoreCase)
                    && string.Equals(installerUri.Host, "github.com", StringComparison.OrdinalIgnoreCase)
                    && installerUri.AbsolutePath.StartsWith("/Rimlin-UNC/converter_unified/releases/download/", StringComparison.OrdinalIgnoreCase)
                    && installerUri.AbsolutePath.EndsWith(".msi", StringComparison.OrdinalIgnoreCase)
                    && IsSha256(installerSha256))
                {
                    info.InstallerUrl = installerUrl;
                    info.InstallerSha256 = installerSha256;
                }
            }
            return info;
        }

        /// <summary>
        /// Самозамена .exe поддерживается только для портативной сборки.
        /// Установленная в %ProgramFiles% версия обновляется через MSI и Windows Installer,
        /// чтобы сохранить регистрацию продукта и штатное major upgrade.
        /// </summary>
        public static bool SupportsSelfUpdate(string executablePath)
        {
            return !IsProgramFilesInstallation(executablePath);
        }

        /// <summary>
        /// Download an MSI, verify its SHA-256 from the HTTPS release manifest and launch Windows Installer.
        /// This supports unsigned releases; Windows may show an unknown-publisher warning.
        /// </summary>
        public static void DownloadAndInstallMsi(UpdateInfo update)
        {
            if (update == null) throw new ArgumentNullException("update");
            Uri installerUri;
            if (string.IsNullOrEmpty(update.InstallerUrl) || !IsSha256(update.InstallerSha256)
                || !Uri.TryCreate(update.InstallerUrl, UriKind.Absolute, out installerUri)
                || !string.Equals(installerUri.Scheme, Uri.UriSchemeHttps, StringComparison.OrdinalIgnoreCase)
                || !string.Equals(installerUri.Host, "github.com", StringComparison.OrdinalIgnoreCase)
                || !installerUri.AbsolutePath.StartsWith("/Rimlin-UNC/converter_unified/releases/download/", StringComparison.OrdinalIgnoreCase)
                || !installerUri.AbsolutePath.EndsWith(".msi", StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidDataException("В манифесте нет проверенной ссылки на MSI-установщик.");
            }

            string tempMsi = Path.Combine(Path.GetTempPath(), "ConverterUnified-" + Guid.NewGuid().ToString("N") + ".msi");
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            try
            {
                using (TimeoutWebClient client = new TimeoutWebClient())
                {
                    client.Headers[HttpRequestHeader.UserAgent] = "ConverterUnified-Updater";
                    client.DownloadFile(installerUri, tempMsi);
                }

                FileInfo downloaded = new FileInfo(tempMsi);
                if (!downloaded.Exists || downloaded.Length < 1024 * 1024)
                    throw new InvalidDataException("Загруженный установщик слишком мал или повреждён.");

                string actualHash;
                using (FileStream stream = File.OpenRead(tempMsi))
                using (SHA256 sha = SHA256.Create())
                {
                    actualHash = ToHex(sha.ComputeHash(stream));
                }
                if (!string.Equals(actualHash, update.InstallerSha256, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Контрольная сумма MSI не совпала. Установщик не запущен.");

                // Целостность MSI проверяется по SHA-256 из HTTPS-манифеста.
                // Подпись Authenticode необязательна; Windows может показать «Неизвестный издатель».
                StartMsiInstaller(tempMsi);
            }
            catch
            {
                try { if (File.Exists(tempMsi)) File.Delete(tempMsi); } catch { }
                throw;
            }
        }

        /// <summary>Открывает страницу релизов, если безопасный MSI-установщик отсутствует.</summary>
        public static void OpenDownloadPage(UpdateInfo update)
        {
            Process.Start(ReleasesPageUrl);
        }

        public static void DownloadAndInstall(UpdateInfo update, string executablePath)
        {
            if (update == null) throw new ArgumentNullException("update");
            string fullExe = Path.GetFullPath(executablePath);
            Directory.CreateDirectory(TempWorkspace.RootDir);
            // Файл обновления НЕ входит в CleanupOwned(): он используется внешним скриптом после завершения процесса.
            string tempExe = Path.Combine(TempWorkspace.RootDir, AssetName + "." + Guid.NewGuid().ToString("N") + ".update");
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;

            try
            {
                using (TimeoutWebClient client = new TimeoutWebClient())
                {
                    client.Headers[HttpRequestHeader.UserAgent] = "ConverterUnified-Updater";
                    client.DownloadFile(update.DownloadUrl, tempExe);
                }

                FileInfo downloaded = new FileInfo(tempExe);
                if (!downloaded.Exists || downloaded.Length < 1024 * 1024)
                    throw new InvalidDataException("Загруженный файл слишком мал или повреждён.");

                string actualHash;
                using (FileStream stream = File.OpenRead(tempExe))
                using (SHA256 sha = SHA256.Create())
                {
                    actualHash = ToHex(sha.ComputeHash(stream));
                }
                if (!string.Equals(actualHash, update.Sha256, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Контрольная сумма обновления не совпала. Файл не установлен.");

                // Обновление устанавливается только после подтверждения подписи Authenticode
                // (автообновление без подписи не допускается).
                string trustError;
                if (!VerifyAuthenticode(tempExe, out trustError))
                {
                    throw new InvalidDataException(
                        "Подпись Authenticode файла обновления не подтверждена (" + trustError + "). Файл не установлен.");
                }

                StartInstaller(tempExe, fullExe);
            }
            catch
            {
                try { if (File.Exists(tempExe)) File.Delete(tempExe); } catch { }
                throw;
            }
        }

        // ---- Проверка подписи Authenticode через WinVerifyTrust (без UI, без отзыва) ----

        private static readonly Guid WinTrustActionGenericVerifyV2 =
            new Guid("00AAC56B-CD44-11d0-8CC2-00C04FC295EE");

        private const uint WtdUiNone = 2;
        private const uint WtdRevokeNone = 0;
        private const uint WtdChoiceFile = 1;
        private const uint WtdStateActionVerify = 1;
        private const uint WtdStateActionClose = 2;

        [StructLayout(LayoutKind.Sequential)]
        private struct WinTrustFileInfo
        {
            public uint StructSize;
            public IntPtr FilePath;
            public IntPtr FileHandle;
            public IntPtr KnownSubject;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct WinTrustData
        {
            public uint StructSize;
            public IntPtr PolicyCallbackData;
            public IntPtr SIPClientData;
            public uint UIChoice;
            public uint RevocationChecks;
            public uint UnionChoice;
            public IntPtr FileInfo;
            public uint StateAction;
            public IntPtr StateData;
            public IntPtr URLReference;
            public uint ProvFlags;
            public uint UIContext;
        }

        [DllImport("wintrust.dll", ExactSpelling = true, SetLastError = false)]
        private static extern uint WinVerifyTrust(IntPtr hwnd, ref Guid pgActionID, ref WinTrustData pWVTData);

        private static bool VerifyAuthenticode(string filePath, out string error)
        {
            error = string.Empty;
            IntPtr filePathPtr = Marshal.StringToHGlobalUni(filePath);
            try
            {
                WinTrustFileInfo fileInfo = new WinTrustFileInfo();
                fileInfo.StructSize = (uint)Marshal.SizeOf(typeof(WinTrustFileInfo));
                fileInfo.FilePath = filePathPtr;
                IntPtr fileInfoPtr = Marshal.AllocHGlobal((int)fileInfo.StructSize);
                try
                {
                    Marshal.StructureToPtr(fileInfo, fileInfoPtr, false);
                    WinTrustData trustData = new WinTrustData();
                    trustData.StructSize = (uint)Marshal.SizeOf(typeof(WinTrustData));
                    trustData.UIChoice = WtdUiNone;
                    trustData.RevocationChecks = WtdRevokeNone;
                    trustData.UnionChoice = WtdChoiceFile;
                    trustData.FileInfo = fileInfoPtr;
                    trustData.StateAction = WtdStateActionVerify;
                    Guid action = WinTrustActionGenericVerifyV2;
                    uint result = WinVerifyTrust(IntPtr.Zero, ref action, ref trustData);
                    trustData.StateAction = WtdStateActionClose;
                    WinVerifyTrust(IntPtr.Zero, ref action, ref trustData);
                    if (result == 0)
                    {
                        return true;
                    }
                    error = string.Format(CultureInfo.InvariantCulture, "WinVerifyTrust код 0x{0:X8}", result);
                    return false;
                }
                finally
                {
                    Marshal.FreeHGlobal(fileInfoPtr);
                }
            }
            finally
            {
                Marshal.FreeHGlobal(filePathPtr);
            }
        }

        private static void StartMsiInstaller(string msiPath)
        {
            string msi64 = Convert.ToBase64String(Encoding.Unicode.GetBytes(msiPath));
            int currentPid = Process.GetCurrentProcess().Id;
            // Ждём выхода текущего процесса: приложение может закрыться до того, как PowerShell
            // дойдёт до Wait-Process (гонка после UAC/старта скрипта), поэтому «процесс не найден»
            // — это нормальное состояние, а не ошибка обновления.
            string script =
                "$msi=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('" + msi64 + "'));" +
                "try{" +
                "Wait-Process -Id " + currentPid.ToString(CultureInfo.InvariantCulture) + " -Timeout 120 -ErrorAction SilentlyContinue;" +
                "if(Get-Process -Id " + currentPid.ToString(CultureInfo.InvariantCulture) + " -ErrorAction SilentlyContinue){" +
                "throw 'Приложение всё ещё запущено. Закройте его и повторите обновление.'};" +
                "$msiArgs='/i \"'+$msi+'\" /norestart';" +
                "$result=Start-Process -FilePath 'msiexec.exe' -ArgumentList $msiArgs -Wait -PassThru;" +
                "if($result.ExitCode -ne 0 -and $result.ExitCode -ne 3010){throw ('Windows Installer завершился с кодом '+$result.ExitCode)};" +
                "if(Test-Path -LiteralPath $msi){Remove-Item -LiteralPath $msi -Force -ErrorAction SilentlyContinue};" +
                "if($result.ExitCode -eq 3010){$text='Обновление установлено. Для завершения требуется перезагрузка Windows.'}" +
                "else{$text='Обновление успешно установлено.'};" +
                "Add-Type -AssemblyName System.Windows.Forms;[Windows.Forms.MessageBox]::Show($text,'Converter Unified','OK','Information')|Out-Null" +
                "}catch{$failure=$_.Exception.Message;Add-Type -AssemblyName System.Windows.Forms;" +
                "[Windows.Forms.MessageBox]::Show(('Не удалось установить обновление. Текущая версия сохранена. '+$failure),'Converter Unified','OK','Error')|Out-Null;" +
                "if(Test-Path -LiteralPath $msi){Remove-Item -LiteralPath $msi -Force -ErrorAction SilentlyContinue}}";
            string encodedScript = Convert.ToBase64String(Encoding.Unicode.GetBytes(script));
            ProcessStartInfo start = new ProcessStartInfo();
            start.FileName = "powershell.exe";
            start.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -EncodedCommand " + encodedScript;
            start.WindowStyle = ProcessWindowStyle.Hidden;
            start.CreateNoWindow = true;
            start.UseShellExecute = true;
            start.Verb = "runas";
            Process.Start(start);
        }

        private static void StartInstaller(string tempExe, string targetExe)
        {
            string temp64 = Convert.ToBase64String(Encoding.Unicode.GetBytes(tempExe));
            string target64 = Convert.ToBase64String(Encoding.Unicode.GetBytes(targetExe));
            int currentPid = Process.GetCurrentProcess().Id;
            string script =
                "$source=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('" + temp64 + "'));" +
                "$target=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('" + target64 + "'));" +
                "$staged=$target+'.update.'+[guid]::NewGuid().ToString('N');" +
                "$backup=$target+'.previous.'+[guid]::NewGuid().ToString('N');$lastError='';" +
                "try{Wait-Process -Id " + currentPid.ToString(CultureInfo.InvariantCulture) + " -Timeout 60 -ErrorAction SilentlyContinue}catch{};" +
                "for($i=0;$i -lt 30;$i++){try{" +
                "[IO.File]::Copy($source,$staged,$true);" +
                "if(Test-Path -LiteralPath $target){[IO.File]::Replace($staged,$target,$backup,$true)}else{[IO.File]::Move($staged,$target)};" +
                "if(Test-Path -LiteralPath $backup){Remove-Item -LiteralPath $backup -Force -ErrorAction SilentlyContinue};" +
                "if(Test-Path -LiteralPath $source){Remove-Item -LiteralPath $source -Force -ErrorAction SilentlyContinue};" +
                "Start-Process -FilePath $target -ErrorAction Stop;exit 0" +
                "}catch{$lastError=$_.Exception.Message;if(Test-Path -LiteralPath $staged){Remove-Item -LiteralPath $staged -Force -ErrorAction SilentlyContinue};" +
                "if((Test-Path -LiteralPath $backup)-and !(Test-Path -LiteralPath $target)){Move-Item -LiteralPath $backup -Destination $target -Force};Start-Sleep -Seconds 1}};" +
                "Add-Type -AssemblyName System.Windows.Forms;" +
                "[Windows.Forms.MessageBox]::Show(('Не удалось установить обновление. Исходная программа сохранена. '+$lastError),'Converter Unified','OK','Error')|Out-Null;" +
                "if(Test-Path -LiteralPath $source){Remove-Item -LiteralPath $source -Force -ErrorAction SilentlyContinue}";
            string encodedScript = Convert.ToBase64String(Encoding.Unicode.GetBytes(script));
            ProcessStartInfo start = new ProcessStartInfo();
            start.FileName = "powershell.exe";
            start.Arguments = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -EncodedCommand " + encodedScript;
            start.WindowStyle = ProcessWindowStyle.Hidden;
            start.CreateNoWindow = true;
            start.UseShellExecute = true;
            if (IsProgramFilesInstallation(targetExe)) start.Verb = "runas";
            Process.Start(start);
        }

        private static bool IsProgramFilesInstallation(string executablePath)
        {
            string[] roots = new string[]
            {
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86)
            };
            for (int i = 0; i < roots.Length; i++)
            {
                if (string.IsNullOrWhiteSpace(roots[i])) continue;
                string root = Path.GetFullPath(roots[i]).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                if (executablePath.StartsWith(root, StringComparison.OrdinalIgnoreCase)) return true;
            }
            return false;
        }

        private static string GetString(Dictionary<string, object> values, string key)
        {
            object value;
            return values.TryGetValue(key, out value) ? Convert.ToString(value, CultureInfo.InvariantCulture) : null;
        }

        private static bool IsSha256(string value)
        {
            if (string.IsNullOrEmpty(value) || value.Length != 64) return false;
            for (int i = 0; i < value.Length; i++)
            {
                char c = value[i];
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) return false;
            }
            return true;
        }

        private static string ToHex(byte[] bytes)
        {
            StringBuilder text = new StringBuilder(bytes.Length * 2);
            for (int i = 0; i < bytes.Length; i++) text.Append(bytes[i].ToString("x2", CultureInfo.InvariantCulture));
            return text.ToString();
        }

        private sealed class TimeoutWebClient : WebClient
        {
            protected override WebRequest GetWebRequest(Uri address)
            {
                WebRequest request = base.GetWebRequest(address);
                request.Timeout = 30000;
                HttpWebRequest http = request as HttpWebRequest;
                if (http != null) http.ReadWriteTimeout = 30000;
                return request;
            }
        }
    }
}
