using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace ConverterUnified
{
    internal sealed class ScanPreset
    {
        public string Id { get; private set; }
        public string Label { get; private set; }
        public int Dpi { get; private set; }
        public int Quality { get; private set; }
        public double Intensity { get; private set; }
        public bool Grayscale { get; private set; }

        public ScanPreset(string id, string label, int dpi, int quality, double intensity, bool grayscale)
        {
            Id = id;
            Label = label;
            Dpi = dpi;
            Quality = quality;
            Intensity = intensity;
            Grayscale = grayscale;
        }

        public override string ToString()
        {
            return Label;
        }
    }

    internal sealed class UserSettings
    {
        public string PresetId { get; set; }
        public int Dpi { get; set; }
        public int Quality { get; set; }
        public int IntensityPct { get; set; }
        public bool Grayscale { get; set; }
        public double RotateDeg { get; set; }
        public string OcrLang { get; set; }
        public int OcrDpi { get; set; }
        public bool ForceOcr { get; set; }
        public int SplitEvery { get; set; }
        public int Threads { get; set; }
        public bool Recursive { get; set; }
        public bool KeepTree { get; set; }
        public bool NoCache { get; set; }
        public string OutputDir { get; set; }
        public string StampText { get; set; }
        public string ImageFormat { get; set; }
        public int ImageQuality { get; set; }
        public string ImageResizeMode { get; set; }
        public int ImageResizeValue { get; set; }
        public string ImageNameTemplate { get; set; }
        public int ImageStartNumber { get; set; }
        public string ImageWatermarkText { get; set; }
        public string ImageWatermarkPos { get; set; }
        public int ImageWatermarkOpacity { get; set; }
        public int WindowWidth { get; set; }
        public int WindowHeight { get; set; }
        public string ThemeMode { get; set; }

        public UserSettings()
        {
            PresetId = "standard";
            Dpi = AppConstants.DefaultDpi;
            Quality = AppConstants.DefaultQuality;
            IntensityPct = (int)Math.Round(AppConstants.DefaultIntensity * 100.0);
            Grayscale = true;
            RotateDeg = 0.0;
            OcrLang = AppConstants.DefaultOcrLang;
            OcrDpi = AppConstants.DefaultOcrDpi;
            ForceOcr = false;
            SplitEvery = 1;
            Threads = Math.Max(1, Math.Min(4, Environment.ProcessorCount));
            Recursive = false;
            KeepTree = false;
            NoCache = false;
            OutputDir = string.Empty;
            StampText = string.Empty;
            ImageFormat = "jpeg";
            ImageQuality = 85;
            ImageResizeMode = "none";
            ImageResizeValue = 0;
            ImageNameTemplate = string.Empty;
            ImageStartNumber = 1;
            ImageWatermarkText = string.Empty;
            ImageWatermarkPos = "br";
            ImageWatermarkOpacity = 60;
            WindowWidth = 1120;
            WindowHeight = 770;
            ThemeMode = "system";
        }

        private static string GetSettingsPath()
        {
            string dir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ConverterUnified");
            return Path.Combine(dir, "settings_native.json");
        }

        public static UserSettings LoadSafe()
        {
            try
            {
                string p = GetSettingsPath();
                if (!File.Exists(p)) return new UserSettings();
                string json = File.ReadAllText(p, Encoding.UTF8);
                if (string.IsNullOrWhiteSpace(json)) return new UserSettings();
                JavaScriptSerializer ser = new JavaScriptSerializer();
                UserSettings loaded = ser.Deserialize<UserSettings>(json);
                return loaded ?? new UserSettings();
            }
            catch
            {
                return new UserSettings();
            }
        }

        public void SaveSafe()
        {
            try
            {
                string p = GetSettingsPath();
                string dir = Path.GetDirectoryName(p);
                if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
                {
                    Directory.CreateDirectory(dir);
                }
                JavaScriptSerializer ser = new JavaScriptSerializer();
                AtomicFile.WriteAllTextUtf8(p, ser.Serialize(this));
            }
            catch
            {
            }
        }
    }

    internal sealed class ProfileIntegrityException : InvalidOperationException
    {
        public ProfileIntegrityException(string message) : base(message)
        {
        }
    }

    /// <summary>
    /// Встроенные параметры профиля сборки, пресеты скана, разбор диапазонов страниц
    /// и проверка целостности метаданных.
    /// </summary>
    internal static class RuntimeProfile
    {
        public const int IntegrityExitCode = 77;

        // Фрагменты маскированного профиля (ключи рассредоточены по модулям ядра)
        private static readonly byte[] SlotA1 = new byte[]
        {
            0xC4, 0xCF, 0x55, 0xD0, 0x29, 0x8C, 0x31, 0x0E, 0xDC, 0xCF, 0x1A
        };

        private static readonly byte[] SlotA2 = new byte[]
        {
            0xF9, 0x68, 0xAC, 0x1F, 0x49, 0x6F, 0xD5, 0xCD, 0xF6, 0x3D, 0x68, 0x56
        };

        private static readonly byte[] SlotB = new byte[]
        {
            0xF5, 0x99, 0xDF, 0x45, 0xF6, 0x74, 0x1A, 0xF8, 0x8F, 0x7A,
            0x40, 0x4E, 0xF0, 0xF5, 0x95, 0xA9, 0x1D, 0xAB, 0x14
        };

        private static readonly byte[] SlotC = new byte[]
        {
            0xC3, 0xF8, 0xE6, 0x03
        };

        private static readonly byte[] RefHi = new byte[]
        {
            0x1B, 0x6B, 0x49, 0xC1, 0x22, 0xD4, 0x44, 0x07,
            0x59, 0x53, 0x20, 0x2F, 0x82, 0x2D, 0x56, 0xF9
        };

        private static readonly byte[] RefLo = new byte[]
        {
            0x8E, 0x57, 0xE2, 0x64, 0x8E, 0xC4, 0xF4, 0xBD,
            0x39, 0xB4, 0x42, 0x5A, 0x89, 0x96, 0x0F, 0x49
        };

        private static readonly object Sync = new object();
        private static bool _resolved;
        private static bool _valid;
        private static string _owner = string.Empty;
        private static string _site = string.Empty;
        private static string _year = string.Empty;
        private static string _tokenHex = string.Empty;

        public static readonly ScanPreset[] Presets = new ScanPreset[]
        {
            new ScanPreset("economy", "Эконом (почта / ЭДО, 120 DPI)", 120, 45, 0.15, true),
            new ScanPreset("standard", "Стандартный скан (150 DPI)", 150, 55, 0.25, true),
            new ScanPreset("high", "Высокое качество (архив, 200 DPI)", 200, 75, 0.15, true),
            new ScanPreset("color", "Цветной скан (печати и подписи)", 150, 65, 0.12, false),
            new ScanPreset("ocr", "Макс. чёткость (300 DPI)", 300, 80, 0.05, true),
            new ScanPreset("custom", "Свои параметры", 150, 55, 0.25, true)
        };

        public static ScanPreset FindPreset(string id)
        {
            if (string.IsNullOrWhiteSpace(id)) return null;
            string norm = id.Trim().ToLowerInvariant();
            for (int i = 0; i < Presets.Length; i++)
            {
                if (Presets[i].Id == norm) return Presets[i];
            }
            return null;
        }

        private static byte[] DeriveStream(byte[] tag, int length)
        {
            byte[] k0 = AppConstants.GetProfileVector0();
            byte[] k1 = PurePdfWriter.GetProfileVector1();
            byte[] k2 = ScanEffects.GetProfileVector2();

            byte[] seedBase = new byte[k0.Length + tag.Length + k1.Length + k2.Length + 1];
            int pos = 0;
            Buffer.BlockCopy(k0, 0, seedBase, pos, k0.Length); pos += k0.Length;
            Buffer.BlockCopy(tag, 0, seedBase, pos, tag.Length); pos += tag.Length;
            Buffer.BlockCopy(k1, 0, seedBase, pos, k1.Length); pos += k1.Length;
            Buffer.BlockCopy(k2, 0, seedBase, pos, k2.Length); pos += k2.Length;

            byte[] result = new byte[length];
            int written = 0;
            int ctr = 0;
            using (SHA256 sha = SHA256.Create())
            {
                while (written < length)
                {
                    seedBase[pos] = (byte)(ctr & 0xFF);
                    byte[] block = sha.ComputeHash(seedBase);
                    int take = Math.Min(block.Length, length - written);
                    Buffer.BlockCopy(block, 0, result, written, take);
                    written += take;
                    ctr++;
                }
            }
            return result;
        }

        private static byte[] Unmask(byte[] encoded, byte[] tag)
        {
            byte[] ks = DeriveStream(tag, encoded.Length);
            byte[] plain = new byte[encoded.Length];
            for (int i = 0; i < encoded.Length; i++)
            {
                int rot = encoded[i];
                int unrot = ((rot >> 3) | (rot << 5)) & 0xFF;
                plain[i] = (byte)((unrot ^ ks[i] ^ ((i * 29 + 11) & 0xFF)) & 0xFF);
            }
            return plain;
        }

        private static bool ConstantTimeEquals(byte[] a, byte[] b)
        {
            if (a == null || b == null || a.Length != b.Length) return false;
            int diff = 0;
            for (int i = 0; i < a.Length; i++)
            {
                diff |= (a[i] ^ b[i]);
            }
            return diff == 0;
        }

        private static string GetEmbeddedLogoDigest()
        {
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                using (Stream logo = asm.GetManifestResourceStream("brand_logo.png"))
                {
                    if (logo == null) return null;
                    using (SHA256 sha = SHA256.Create())
                    {
                        byte[] digest = sha.ComputeHash(logo);
                        StringBuilder hex = new StringBuilder(digest.Length * 2);
                        for (int i = 0; i < digest.Length; i++)
                            hex.Append(digest[i].ToString("x2", CultureInfo.InvariantCulture));
                        return hex.ToString();
                    }
                }
            }
            catch
            {
                return null;
            }
        }

        private static bool VerifyAssemblyMetadata(string owner, string site, string year)
        {
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                object[] compAttrs = asm.GetCustomAttributes(typeof(AssemblyCompanyAttribute), false);
                object[] copyAttrs = asm.GetCustomAttributes(typeof(AssemblyCopyrightAttribute), false);
                if (compAttrs.Length == 0 || copyAttrs.Length == 0) return false;
                AssemblyCompanyAttribute comp = compAttrs[0] as AssemblyCompanyAttribute;
                AssemblyCopyrightAttribute copy = copyAttrs[0] as AssemblyCopyrightAttribute;
                if (comp == null || copy == null) return false;
                if (!string.Equals(comp.Company, owner, StringComparison.Ordinal)) return false;
                string ctext = copy.Copyright ?? string.Empty;
                if (ctext.IndexOf(owner, StringComparison.Ordinal) < 0) return false;
                if (ctext.IndexOf(site, StringComparison.Ordinal) < 0) return false;
                if (ctext.IndexOf(year, StringComparison.Ordinal) < 0) return false;
                return true;
            }
            catch
            {
                return false;
            }
        }

        public static bool EnsureVerified()
        {
            lock (Sync)
            {
                if (_resolved) return _valid;
                _resolved = true;
                try
                {
                    byte[] combinedA = new byte[SlotA1.Length + SlotA2.Length];
                    Buffer.BlockCopy(SlotA1, 0, combinedA, 0, SlotA1.Length);
                    Buffer.BlockCopy(SlotA2, 0, combinedA, SlotA1.Length, SlotA2.Length);

                    byte[] rawOwner = Unmask(combinedA, new byte[] { 0x76, 0x30 });
                    byte[] rawSite = Unmask(SlotB, new byte[] { 0x75, 0x31 });
                    byte[] rawYear = Unmask(SlotC, new byte[] { 0x79, 0x32 });

                    byte[] combinedRef = new byte[RefHi.Length + RefLo.Length];
                    Buffer.BlockCopy(RefHi, 0, combinedRef, 0, RefHi.Length);
                    Buffer.BlockCopy(RefLo, 0, combinedRef, RefHi.Length, RefLo.Length);
                    byte[] expectedDigest = Unmask(combinedRef, new byte[] { 0x64, 0x33 });

                    string owner = Encoding.UTF8.GetString(rawOwner);
                    string site = Encoding.UTF8.GetString(rawSite);
                    string year = Encoding.UTF8.GetString(rawYear);

                    string logoDigest = GetEmbeddedLogoDigest();
                    if (string.IsNullOrEmpty(logoDigest))
                    {
                        _valid = false;
                        return false;
                    }
                    string canonical = owner + "|" + site + "|" + year + "|" + AppConstants.AppName + "|" + logoDigest;
                    byte[] actualDigest;
                    using (SHA256 sha = SHA256.Create())
                    {
                        actualDigest = sha.ComputeHash(Encoding.UTF8.GetBytes(canonical));
                    }

                    if (!ConstantTimeEquals(actualDigest, expectedDigest))
                    {
                        _valid = false;
                        return false;
                    }
                    if (!VerifyAssemblyMetadata(owner, site, year))
                    {
                        _valid = false;
                        return false;
                    }

                    _owner = owner;
                    _site = site;
                    _year = year;
                    StringBuilder hex = new StringBuilder(16);
                    for (int i = 0; i < 8; i++) hex.Append(actualDigest[i].ToString("X2"));
                    _tokenHex = hex.ToString();
                    _valid = true;
                    return true;
                }
                catch
                {
                    _valid = false;
                    return false;
                }
            }
        }

        public static void RequireValid()
        {
            if (!EnsureVerified())
            {
                throw new ProfileIntegrityException(
                    "Ошибка целостности сборки (код E-SIG). Метаданные разработчика изменены или повреждены.");
            }
        }

        public static bool VerifyRenderedLine(string text)
        {
            if (!EnsureVerified() || string.IsNullOrEmpty(text)) return false;
            return text.IndexOf(_owner, StringComparison.Ordinal) >= 0 &&
                   text.IndexOf(_site, StringComparison.Ordinal) >= 0 &&
                   text.IndexOf(_year, StringComparison.Ordinal) >= 0;
        }

        public static string OwnerName
        {
            get { RequireValid(); return _owner; }
        }

        public static string SiteUrl
        {
            get { RequireValid(); return _site; }
        }

        public static string ReleaseYear
        {
            get { RequireValid(); return _year; }
        }

        public static string KeyFingerprint
        {
            get { RequireValid(); return _tokenHex; }
        }

        public static string FormatCreditLine()
        {
            RequireValid();
            return string.Format("© {0} {1} • {2}", _year, _owner, _site);
        }

        public static string FormatPdfProducer()
        {
            RequireValid();
            return string.Format("{0} {1} ({2}, {3}, {4})",
                AppConstants.AppName, AppConstants.Version, _owner, _site, _year);
        }

        /// <summary>
        /// Разбирает диапазон страниц 1-based (например "1-3, 5, 8-") в набор 0-based индексов.
        /// Возвращает null, если ограничение не задано (нужны все страницы).
        /// </summary>
        public static HashSet<int> ParsePageRange(string spec, int totalPages)
        {
            if (string.IsNullOrWhiteSpace(spec) || totalPages <= 0) return null;
            HashSet<int> pages = new HashSet<int>();
            string[] tokens = spec.Split(new char[] { ',', ';', ' ' }, StringSplitOptions.RemoveEmptyEntries);
            for (int i = 0; i < tokens.Length; i++)
            {
                string tok = tokens[i].Trim();
                if (tok.Length == 0) continue;
                int dash = tok.IndexOf('-');
                if (dash < 0)
                {
                    int single;
                    if (!int.TryParse(tok, NumberStyles.Integer, CultureInfo.InvariantCulture, out single) || single < 1)
                    {
                        throw new ArgumentException("Некорректный номер страницы в диапазоне: " + tok);
                    }
                    if (single <= totalPages) pages.Add(single - 1);
                }
                else
                {
                    string left = tok.Substring(0, dash).Trim();
                    string right = tok.Substring(dash + 1).Trim();
                    int start = 1;
                    int end = totalPages;
                    if (left.Length > 0)
                    {
                        if (!int.TryParse(left, NumberStyles.Integer, CultureInfo.InvariantCulture, out start) || start < 1)
                        {
                            throw new ArgumentException("Некорректное начало диапазона страниц: " + tok);
                        }
                    }
                    if (right.Length > 0)
                    {
                        if (!int.TryParse(right, NumberStyles.Integer, CultureInfo.InvariantCulture, out end) || end < 1)
                        {
                            throw new ArgumentException("Некорректный конец диапазона страниц: " + tok);
                        }
                    }
                    if (end < start)
                    {
                        int tmp = start;
                        start = end;
                        end = tmp;
                    }
                    int clampedEnd = Math.Min(totalPages, end);
                    for (int p = start; p <= clampedEnd; p++)
                    {
                        pages.Add(p - 1);
                    }
                }
            }
            return pages;
        }

        public static long GetFreeDiskSpaceBytes(string folderPath)
        {
            try
            {
                string full = AppConstants.SafeGetFullPath(
                    string.IsNullOrWhiteSpace(folderPath) ? Environment.CurrentDirectory : folderPath);
                string root = Path.GetPathRoot(full);
                if (string.IsNullOrEmpty(root)) return -1L;
                DriveInfo di = new DriveInfo(root);
                return di.IsReady ? di.AvailableFreeSpace : -1L;
            }
            catch
            {
                return -1L;
            }
        }

        public static string FormatDuration(double seconds)
        {
            if (seconds < 0 || double.IsNaN(seconds) || double.IsInfinity(seconds)) return "--";
            if (seconds < 60.0) return string.Format(CultureInfo.InvariantCulture, "{0:0} с", Math.Ceiling(seconds));
            int totalSec = (int)Math.Ceiling(seconds);
            int mins = totalSec / 60;
            int secs = totalSec % 60;
            if (mins < 60) return string.Format("{0} мин {1:D2} с", mins, secs);
            int hrs = mins / 60;
            mins = mins % 60;
            return string.Format("{0} ч {1:D2} мин", hrs, mins);
        }
    }

    internal enum SendToStatus
    {
        NotInstalled = 0,
        InstalledCurrent = 1,
        InstalledOtherPath = 2
    }

    /// <summary>
    /// Управление ярлыком в системном меню Windows «Отправить» (SendTo) через WScript.Shell COM.
    /// Не запускает внешние процессы и корректно освобождает COM-объекты.
    /// </summary>
    internal static class SendToHelper
    {
        public const string ShortcutFileName = "Converter Unified (Native).lnk";

        public static string GetSendToDirectory()
        {
            string sendTo = Environment.GetFolderPath(Environment.SpecialFolder.SendTo);
            if (string.IsNullOrWhiteSpace(sendTo))
            {
                string appData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
                if (!string.IsNullOrWhiteSpace(appData))
                {
                    sendTo = Path.Combine(Path.Combine(Path.Combine(appData, "Microsoft"), "Windows"), "SendTo");
                }
            }
            return sendTo ?? string.Empty;
        }

        public static string GetLinkPath()
        {
            string dir = GetSendToDirectory();
            if (string.IsNullOrWhiteSpace(dir)) return string.Empty;
            return Path.Combine(dir, ShortcutFileName);
        }

        public static string ReadShortcutTarget(string linkPath)
        {
            if (string.IsNullOrWhiteSpace(linkPath) || !File.Exists(linkPath)) return string.Empty;
            object shell = null;
            object shortcut = null;
            try
            {
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return string.Empty;
                shell = Activator.CreateInstance(shellType);
                shortcut = shellType.InvokeMember(
                    "CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { linkPath });
                if (shortcut == null) return string.Empty;
                object target = shortcut.GetType().InvokeMember(
                    "TargetPath", BindingFlags.GetProperty, null, shortcut, null);
                return target != null ? Convert.ToString(target, CultureInfo.InvariantCulture) : string.Empty;
            }
            catch
            {
                return string.Empty;
            }
            finally
            {
                if (shortcut != null && Marshal.IsComObject(shortcut)) Marshal.FinalReleaseComObject(shortcut);
                if (shell != null && Marshal.IsComObject(shell)) Marshal.FinalReleaseComObject(shell);
            }
        }

        public static SendToStatus GetStatus(string currentExePath, out string existingTarget)
        {
            existingTarget = string.Empty;
            string linkPath = GetLinkPath();
            if (string.IsNullOrWhiteSpace(linkPath) || !File.Exists(linkPath))
            {
                return SendToStatus.NotInstalled;
            }
            existingTarget = ReadShortcutTarget(linkPath);
            if (string.IsNullOrWhiteSpace(existingTarget) || string.IsNullOrWhiteSpace(currentExePath))
            {
                return SendToStatus.InstalledCurrent;
            }
            string normCur = AppConstants.SafeGetFullPath(currentExePath);
            string normOld = AppConstants.SafeGetFullPath(existingTarget);
            return string.Equals(normCur, normOld, StringComparison.OrdinalIgnoreCase)
                ? SendToStatus.InstalledCurrent
                : SendToStatus.InstalledOtherPath;
        }

        public static string Install(string exePath)
        {
            string dir = GetSendToDirectory();
            if (string.IsNullOrWhiteSpace(dir))
            {
                throw new InvalidOperationException("Не удалось определить папку SendTo текущего пользователя.");
            }
            if (!Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }
            string fullExe = AppConstants.SafeGetFullPath(exePath);
            string workDir = Path.GetDirectoryName(fullExe) ?? AppDomain.CurrentDomain.BaseDirectory;
            string linkPath = Path.Combine(dir, ShortcutFileName);

            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null)
            {
                throw new InvalidOperationException("WScript.Shell недоступен в системе.");
            }
            object shell = null;
            object shortcut = null;
            try
            {
                shell = Activator.CreateInstance(shellType);
                shortcut = shellType.InvokeMember(
                    "CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { linkPath });
                Type scType = shortcut.GetType();
                scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut,
                    new object[] { fullExe });
                scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut,
                    new object[] { workDir });
                scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, shortcut,
                    new object[] { fullExe + ",0" });
                scType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut,
                    new object[] { "Converter Unified (Native) — обработка документов" });
                scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
            }
            finally
            {
                if (shortcut != null && Marshal.IsComObject(shortcut)) Marshal.FinalReleaseComObject(shortcut);
                if (shell != null && Marshal.IsComObject(shell)) Marshal.FinalReleaseComObject(shell);
            }
            return linkPath;
        }

        public static bool Remove(out string linkPath)
        {
            linkPath = GetLinkPath();
            if (string.IsNullOrWhiteSpace(linkPath) || !File.Exists(linkPath))
            {
                return false;
            }
            File.Delete(linkPath);
            return true;
        }
    }
}
