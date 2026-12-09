using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Text;
using System.Web.Script.Serialization;

namespace ConverterUnified
{
    internal sealed class UpdateInfo
    {
        public Version Version;
        public string DownloadUrl;
    }

    internal static class Updater
    {
        private const string ReleasesApi = "https://api.github.com/repos/Rimlin-UNC/converter_unified/releases?per_page=30";
        private const string AssetName = "ConverterUnified-native.exe";

        public static UpdateInfo FindLatest()
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            HttpWebRequest request = (HttpWebRequest)WebRequest.Create(ReleasesApi);
            request.UserAgent = "ConverterUnified-Updater";
            request.Accept = "application/vnd.github+json";
            request.Timeout = 15000;
            using (WebResponse response = request.GetResponse())
            using (StreamReader reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
            {
                object[] releases = (object[])new JavaScriptSerializer().DeserializeObject(reader.ReadToEnd());
                UpdateInfo best = null;
                foreach (object raw in releases)
                {
                    Dictionary<string, object> release = raw as Dictionary<string, object>;
                    if (release == null || Convert.ToBoolean(release["draft"], CultureInfo.InvariantCulture)) continue;
                    string tag = Convert.ToString(release["tag_name"], CultureInfo.InvariantCulture);
                    if (string.IsNullOrEmpty(tag) || !tag.StartsWith("v", StringComparison.OrdinalIgnoreCase)) continue;
                    Version version;
                    if (!Version.TryParse(tag.Substring(1), out version)) continue;
                    object[] assets = (object[])release["assets"];
                    foreach (object assetValue in assets)
                    {
                        Dictionary<string, object> asset = assetValue as Dictionary<string, object>;
                        if (asset == null) continue;
                        if (string.Equals(Convert.ToString(asset["name"], CultureInfo.InvariantCulture), AssetName, StringComparison.OrdinalIgnoreCase))
                        {
                            if (best == null || version > best.Version)
                            {
                                best = new UpdateInfo { Version = version, DownloadUrl = Convert.ToString(asset["browser_download_url"], CultureInfo.InvariantCulture) };
                            }
                            break;
                        }
                    }
                }
                return best;
            }
        }

        public static void DownloadAndInstall(string url, string executablePath)
        {
            string fullExe = Path.GetFullPath(executablePath);
            string directory = Path.GetDirectoryName(fullExe);
            string tempExe = Path.Combine(directory, AssetName + ".update");
            string script = Path.Combine(Path.GetTempPath(), "converter-update-" + Guid.NewGuid().ToString("N") + ".cmd");
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            using (WebClient client = new WebClient())
            {
                client.Headers[HttpRequestHeader.UserAgent] = "ConverterUnified-Updater";
                client.DownloadFile(url, tempExe);
            }
            FileInfo downloaded = new FileInfo(tempExe);
            if (!downloaded.Exists || downloaded.Length < 1024 * 1024)
            {
                try { File.Delete(tempExe); } catch { }
                throw new InvalidDataException("Загруженный файл слишком мал или повреждён.");
            }
            StringBuilder batch = new StringBuilder();
            batch.AppendLine("@echo off");
            batch.AppendLine("setlocal");
            batch.AppendLine("set \"target=" + fullExe + "\"");
            batch.AppendLine("set \"source=" + tempExe + "\"");
            batch.AppendLine("set /a tries=0");
            batch.AppendLine(":retry");
            batch.AppendLine("timeout /t 1 /nobreak >nul");
            batch.AppendLine("copy /y \"%source%\" \"%target%\" >nul 2>&1");
            batch.AppendLine("if errorlevel 1 goto failedcopy");
            batch.AppendLine("if exist \"%source%\" del \"%source%\"");
            batch.AppendLine("start \"\" \"%target%\"");
            batch.AppendLine("del \"%~f0\"");
            batch.AppendLine("exit /b");
            batch.AppendLine(":failedcopy");
            batch.AppendLine("set /a tries+=1");
            batch.AppendLine("if %tries% lss 30 goto retry");
            batch.AppendLine("del \"%source%\"");
            batch.AppendLine("del \"%~f0\"");
            File.WriteAllText(script, batch.ToString(), Encoding.Default);
            Process.Start(new ProcessStartInfo { FileName = script, WindowStyle = ProcessWindowStyle.Hidden, CreateNoWindow = true, UseShellExecute = true });
        }
    }
}
