using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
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
    }

    internal static class Updater
    {
        private const string ManifestUrl = "https://github.com/Rimlin-UNC/converter_unified/releases/latest/download/update.json";
        private const string AssetName = "ConverterUnified-native.exe";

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

            return new UpdateInfo { Version = version, DownloadUrl = downloadUrl, Sha256 = sha256 };
        }

        public static void DownloadAndInstall(UpdateInfo update, string executablePath)
        {
            if (update == null) throw new ArgumentNullException("update");
            string fullExe = Path.GetFullPath(executablePath);
            string tempExe = Path.Combine(Path.GetTempPath(), AssetName + "." + Guid.NewGuid().ToString("N") + ".update");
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

                StartInstaller(tempExe, fullExe);
            }
            catch
            {
                try { if (File.Exists(tempExe)) File.Delete(tempExe); } catch { }
                throw;
            }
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
