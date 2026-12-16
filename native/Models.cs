using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace ConverterUnified
{
    internal static class AppConstants
    {
        public const string AppName = "Converter Unified";
        public const string Version = "17.15.39";
        public const string DefaultMode = "word";
        public const string DefaultWordMode = "scan";
        public const int DefaultDpi = 150;
        public const int DefaultQuality = 55;
        public const double DefaultIntensity = 0.25;
        public const int DefaultOcrDpi = 300;
        public const string DefaultOcrLang = "rus+eng";
        public const string CacheFileName = ".converter_native_cache.json";
        public const long MaxZipEntryBytes = 50L * 1024L * 1024L;
        public const int WordSessionRecycleEvery = 50;
        public const int CacheCheckpointEvery = 25;
        public const int CacheAlgorithmRevision = 1;
        public const long LowDiskWarningBytes = 250L * 1024L * 1024L;

        internal static byte[] GetProfileVector0()
        {
            return new byte[] { 0x47, 0x91, 0x2C, 0xE5, 0x18, 0x73, 0xBA, 0x0F };
        }

        public static readonly HashSet<string> WordExts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".doc", ".docx", ".rtf"
        };

        public static readonly HashSet<string> PdfExts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".pdf"
        };

        public static readonly HashSet<string> HtmlExts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".html", ".htm"
        };

        public static readonly HashSet<string> TextExts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".txt"
        };

        public static readonly HashSet<string> DataExts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".csv", ".json", ".xml"
        };

        public static readonly HashSet<string> EpubExts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".epub"
        };

        public static readonly HashSet<string> ImageExts = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            ".jpg", ".jpeg", ".png"
        };

        public static readonly Regex GeneratedPdfRegex = new Regex(
            @"(_сжатый|_скан_\d+KB|_объединённый(_скан)?|_merged(_scan)?|_стр_\d+(-\d+)?)\.pdf$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);
        public static readonly Regex GeneratedImageRegex = new Regex(
            @"_(сжатый|jpg|png)(_\d+)?\.(jpg|jpeg|png)$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        public static bool IsExcel(string path)
        {
            string ext = Path.GetExtension(path).ToLowerInvariant();
            return ext == ".xls" || ext == ".xlsx" || ext == ".xlsm" || ext == ".xlsb";
        }

        public static string ClassifyExtension(string path)
        {
            string ext = Path.GetExtension(path);
            if (string.IsNullOrEmpty(ext)) return "other";
            if (IsExcel(path)) return "excel";
            if (WordExts.Contains(ext)) return "word";
            if (PdfExts.Contains(ext)) return "pdf";
            if (ImageExts.Contains(ext)) return "image";
            if (HtmlExts.Contains(ext)) return "html";
            if (TextExts.Contains(ext)) return "text";
            if (DataExts.Contains(ext)) return "data";
            if (EpubExts.Contains(ext)) return "epub";
            return "other";
        }

        public static string CategoryLabel(string category)
        {
            if (category == "excel") return "Excel";
            if (category == "word") return "Word";
            if (category == "pdf") return "PDF";
            if (category == "html") return "HTML";
            if (category == "text") return "Текст";
            if (category == "data") return "Данные";
            if (category == "epub") return "EPUB";
            if (category == "image") return "JPEG/PNG";
            return "Другое";
        }

        public static bool IsCategorySupportedInMode(string category, string mode)
        {
            if (mode == "word") return category == "word" || category == "excel";
            if (mode == "image-compress" || mode == "image-convert") return category == "image";
            if (mode == "pdf" || mode == "compress" || mode == "merge" || mode == "split" || mode == "pdfdocx" || mode == "pdfxlsx")
            {
                return category == "pdf";
            }
            if (mode == "md")
            {
                return category == "word" || category == "pdf" || category == "html"
                    || category == "text" || category == "data" || category == "epub";
            }
            return false;
        }

        public static bool IsKnownMode(string mode)
        {
            return mode == "word" || mode == "pdf" || mode == "compress" ||
                   mode == "merge" || mode == "split" || mode == "md" || mode == "pdfdocx" || mode == "pdfxlsx" ||
                   mode == "image-compress" || mode == "image-convert";
        }

        public static string ModeDisplayName(string mode)
        {
            if (mode == "word") return "Word / Excel -> PDF";
            if (mode == "pdf") return "PDF -> PDF (эффект скана)";
            if (mode == "compress") return "Сжатие PDF (без потерь)";
            if (mode == "merge") return "Объединить PDF (без потерь)";
            if (mode == "split") return "Разделить PDF на части";
            if (mode == "pdfdocx") return "PDF -> Word (текст)";
            if (mode == "pdfxlsx") return "PDF -> Excel (текст)";
            if (mode == "image-compress") return "Сжать JPEG/PNG";
            if (mode == "image-convert") return "Изменить формат изображения";
            if (mode == "md") return "Документы -> Markdown";
            return mode;
        }

        public static string SuggestModeForCategories(IList<FileItem> items)
        {
            int wordCount = 0;
            int pdfCount = 0;
            int mdOnlyCount = 0;
            int imageCount = 0;
            for (int i = 0; i < items.Count; i++)
            {
                string cat = items[i].Category;
                if (cat == "word") wordCount++;
                else if (cat == "pdf") pdfCount++;
                else if (cat == "html" || cat == "text" || cat == "data" || cat == "epub") mdOnlyCount++;
                else if (cat == "image") imageCount++;
            }
            if (imageCount > 0 && wordCount == 0 && pdfCount == 0 && mdOnlyCount == 0) return "image-compress";
            if (wordCount > 0 && pdfCount == 0 && mdOnlyCount == 0 && imageCount == 0) return "word";
            if (pdfCount > 0 && wordCount == 0 && mdOnlyCount == 0) return "pdf";
            if (mdOnlyCount > 0 || (wordCount > 0 && pdfCount > 0)) return "md";
            return null;
        }

        public static bool IsGeneratedArtifact(string path)
        {
            string name = Path.GetFileName(path);
            if (string.IsNullOrEmpty(name)) return false;
            if (name.StartsWith("~$", StringComparison.Ordinal)) return true;
            return GeneratedPdfRegex.IsMatch(name) || GeneratedImageRegex.IsMatch(name);
        }

        public static string FormatSize(long bytes)
        {
            if (bytes < 1024L) return string.Format("{0} Б", bytes);
            if (bytes < 1024L * 1024L) return string.Format("{0:0.0} КБ", bytes / 1024.0);
            if (bytes < 1024L * 1024L * 1024L) return string.Format("{0:0.00} МБ", bytes / (1024.0 * 1024.0));
            return string.Format("{0:0.00} ГБ", bytes / (1024.0 * 1024.0 * 1024.0));
        }

        public static string SafeGetFullPath(string path)
        {
            try
            {
                return Path.GetFullPath(path);
            }
            catch
            {
                return path;
            }
        }

        public static string FindCommonBaseDirectory(IList<FileItem> items)
        {
            if (items == null || items.Count == 0) return string.Empty;
            string common = items[0].DirectoryName ?? string.Empty;
            for (int i = 1; i < items.Count; i++)
            {
                string other = items[i].DirectoryName ?? string.Empty;
                while (!string.IsNullOrEmpty(common))
                {
                    if (string.Equals(common, other, StringComparison.OrdinalIgnoreCase)) break;
                    string prefix = common.EndsWith("\\", StringComparison.Ordinal) ? common : (common + "\\");
                    if (other.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) break;
                    common = Path.GetDirectoryName(common) ?? string.Empty;
                }
                if (string.IsNullOrEmpty(common)) break;
            }
            return common;
        }
    }

    internal sealed class FileItem
    {
        public string FullPath { get; set; }
        public string Name { get; set; }
        public string DirectoryName { get; set; }
        public string SourceRoot { get; set; }
        public string Category { get; set; }
        public long SizeBytes { get; set; }
        public bool Checked { get; set; }
        public string Status { get; set; }
        public string LastError { get; set; }
        public string PdfAssessment { get; set; }
        public bool MetaProbed { get; set; }
        public int PageCount { get; set; }
        public bool PageCountExact { get; set; }
        public double AvgCharsPerPage { get; set; }
        public double PageAreaRatio { get; set; }
        public long EmbeddedMediaBytes { get; set; }
        public int ImageWidth { get; set; }
        public int ImageHeight { get; set; }
        public bool ImageIsPng { get; set; }
        public bool ImageIsGraphic { get; set; }

        public FileItem()
        {
            FullPath = string.Empty;
            Name = string.Empty;
            DirectoryName = string.Empty;
            SourceRoot = string.Empty;
            Category = "other";
            Status = "Готов";
            LastError = string.Empty;
            Checked = true;
            PageCount = 1;
            AvgCharsPerPage = 1600.0;
            PageAreaRatio = 1.0;
            ImageWidth = 0;
            ImageHeight = 0;
            ImageIsPng = false;
            ImageIsGraphic = false;
        }
    }

    internal sealed class BatchOptions
    {
        public string Mode { get; set; }
        public string WordMode { get; set; }
        public int Dpi { get; set; }
        public int Quality { get; set; }
        public double Intensity { get; set; }
        public bool Grayscale { get; set; }
        public double MaxRotateDeg { get; set; }
        public string PageRange { get; set; }
        public string StampText { get; set; }
        public int SplitEvery { get; set; }
        public int OcrDpi { get; set; }
        public string OcrLang { get; set; }
        public bool ForceOcr { get; set; }
        public string OutputDir { get; set; }
        public bool KeepTree { get; set; }
        public bool NoOverwrite { get; set; }
        public bool UseCache { get; set; }
        public bool Recursive { get; set; }
        public bool AutoMode { get; set; }
        public string MergeName { get; set; }
        public int Threads { get; set; }
        public string ReportPath { get; set; }
        public string ImageFormat { get; set; }
        public int ImageQuality { get; set; }
        public int ImageMaxSide { get; set; }
        public int ImagePercent { get; set; }
        public int ImageWidth { get; set; }
        public int ImageHeight { get; set; }
        public string ImageNameTemplate { get; set; }
        public int ImageStartNumber { get; set; }
        public int ImageDpi { get; set; }
        public string ImageWatermarkText { get; set; }
        public string ImageWatermarkFile { get; set; }
        public string ImageWatermarkPosition { get; set; }
        public int ImageWatermarkOpacity { get; set; }
        public int ImageWatermarkScale { get; set; }

        public BatchOptions()
        {
            Mode = AppConstants.DefaultMode;
            WordMode = AppConstants.DefaultWordMode;
            Dpi = AppConstants.DefaultDpi;
            Quality = AppConstants.DefaultQuality;
            Intensity = AppConstants.DefaultIntensity;
            Grayscale = true;
            MaxRotateDeg = 0.0;
            PageRange = string.Empty;
            StampText = string.Empty;
            SplitEvery = 1;
            OcrDpi = AppConstants.DefaultOcrDpi;
            OcrLang = AppConstants.DefaultOcrLang;
            ForceOcr = false;
            OutputDir = string.Empty;
            KeepTree = false;
            NoOverwrite = false;
            UseCache = true;
            Recursive = false;
            AutoMode = false;
            MergeName = string.Empty;
            Threads = Math.Max(1, Math.Min(4, Environment.ProcessorCount));
            ReportPath = string.Empty;
            ImageFormat = "jpeg";
            ImageQuality = 85;
            ImageMaxSide = 0;
            ImagePercent = 0;
            ImageWidth = 0;
            ImageHeight = 0;
            ImageNameTemplate = string.Empty;
            ImageStartNumber = 1;
            ImageDpi = 0;
            ImageWatermarkText = string.Empty;
            ImageWatermarkFile = string.Empty;
            ImageWatermarkPosition = "br";
            ImageWatermarkOpacity = 60;
            ImageWatermarkScale = 0;
        }

        public void ApplyPreset(ScanPreset preset)
        {
            if (preset == null || preset.Id == "custom") return;
            Dpi = preset.Dpi;
            Quality = preset.Quality;
            Intensity = preset.Intensity;
            Grayscale = preset.Grayscale;
        }

        public string ComputeParamsHash()
        {
            string payload = string.Format(
                System.Globalization.CultureInfo.InvariantCulture,
                "m={0}|wm={1}|dpi={2}|q={3}|int={4:0.###}|gray={5}|rot={6:0.###}|pg={7}|st={8}|sp={9}|odpi={10}|ol={11}|focr={12}|out={13}|kt={14}|imgFmt={15}|imgQ={16}|imgSide={17}|imgPct={18}|imgW={19}|imgH={20}|imgTpl={21}|imgStart={22}|imgDpi={23}|imgWmT={24}|imgWmF={25}|imgWmP={26}|imgWmO={27}|imgWmS={28}|app={29}|cacheRev={30}",
                Mode, WordMode, Dpi, Quality, Intensity, Grayscale, MaxRotateDeg,
                PageRange ?? string.Empty, StampText ?? string.Empty, SplitEvery,
                OcrDpi, OcrLang, ForceOcr, OutputDir ?? string.Empty, KeepTree,
                ImageFormat ?? "jpeg", ImageQuality,
                ImageMaxSide, ImagePercent, ImageWidth, ImageHeight,
                ImageNameTemplate ?? string.Empty, ImageStartNumber, ImageDpi,
                ImageWatermarkText ?? string.Empty, ImageWatermarkFile ?? string.Empty,
                ImageWatermarkPosition ?? "br", ImageWatermarkOpacity, ImageWatermarkScale,
                AppConstants.Version, AppConstants.CacheAlgorithmRevision);
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(Encoding.UTF8.GetBytes(payload));
                StringBuilder sb = new StringBuilder(16);
                for (int i = 0; i < 8; i++)
                {
                    sb.Append(hash[i].ToString("x2"));
                }
                return sb.ToString();
            }
        }
    }

    internal sealed class BatchRecord
    {
        public string InputPath { get; set; }
        public string OutputPath { get; set; }
        public string Status { get; set; }
        public long InputBytes { get; set; }
        public long OutputBytes { get; set; }
        public int PageCount { get; set; }
        public double ElapsedSeconds { get; set; }
        public string Error { get; set; }
    }

    internal sealed class BatchStats
    {
        public int Total { get; set; }
        public int Succeeded { get; set; }
        public int FromCache { get; set; }
        public int Skipped { get; set; }
        public int Failed { get; set; }
        public long TotalInputBytes { get; set; }
        public long TotalOutputBytes { get; set; }
        public int TotalPagesProcessed { get; set; }
        public double ElapsedSeconds { get; set; }
        public bool Cancelled { get; set; }
        public List<string> OutputFiles { get; private set; }
        public List<string> FailedInputPaths { get; private set; }
        public List<BatchRecord> Records { get; private set; }

        public BatchStats()
        {
            OutputFiles = new List<string>();
            FailedInputPaths = new List<string>();
            Records = new List<BatchRecord>();
        }
    }

    internal static class FileScanner
    {
        public static List<FileItem> ScanPaths(
            IEnumerable<string> rawPaths,
            bool recursive,
            bool skipGeneratedForFolders,
            out int skippedUnsupported,
            out int skippedGenerated)
        {
            skippedUnsupported = 0;
            skippedGenerated = 0;
            List<FileItem> result = new List<FileItem>();
            HashSet<string> seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            foreach (string raw in rawPaths)
            {
                if (string.IsNullOrEmpty(raw)) continue;
                string cleaned = raw.Trim().Trim('"');
                if (string.IsNullOrEmpty(cleaned)) continue;
                string full = AppConstants.SafeGetFullPath(cleaned);

                if (File.Exists(full))
                {
                    string parent = Path.GetDirectoryName(full) ?? string.Empty;
                    TryAddFile(full, parent, false, seen, result, ref skippedUnsupported, ref skippedGenerated);
                }
                else if (Directory.Exists(full))
                {
                    ScanDirectory(full, full, recursive, skipGeneratedForFolders, seen, result,
                        ref skippedUnsupported, ref skippedGenerated);
                }
            }

            result.Sort(CompareFileItems);
            return result;
        }

        private static int CompareFileItems(FileItem a, FileItem b)
        {
            int c = string.Compare(a.DirectoryName, b.DirectoryName, StringComparison.OrdinalIgnoreCase);
            if (c != 0) return c;
            return string.Compare(a.Name, b.Name, StringComparison.OrdinalIgnoreCase);
        }

        private static void ScanDirectory(
            string rootDir,
            string dir,
            bool recursive,
            bool skipGenerated,
            HashSet<string> seen,
            List<FileItem> result,
            ref int skippedUnsupported,
            ref int skippedGenerated)
        {
            string[] files;
            try
            {
                files = Directory.GetFiles(dir);
            }
            catch
            {
                return;
            }
            for (int i = 0; i < files.Length; i++)
            {
                TryAddFile(files[i], rootDir, skipGenerated, seen, result, ref skippedUnsupported, ref skippedGenerated);
            }
            if (!recursive) return;
            string[] subDirs;
            try
            {
                subDirs = Directory.GetDirectories(dir);
            }
            catch
            {
                return;
            }
            for (int i = 0; i < subDirs.Length; i++)
            {
                string subName = Path.GetFileName(subDirs[i]);
                if (string.IsNullOrEmpty(subName)) continue;
                if (subName.StartsWith(".", StringComparison.Ordinal)) continue;
                ScanDirectory(rootDir, subDirs[i], true, skipGenerated, seen, result,
                    ref skippedUnsupported, ref skippedGenerated);
            }
        }

        private static void TryAddFile(
            string fullPath,
            string sourceRoot,
            bool skipGenerated,
            HashSet<string> seen,
            List<FileItem> result,
            ref int skippedUnsupported,
            ref int skippedGenerated)
        {
            string norm = AppConstants.SafeGetFullPath(fullPath);
            if (!seen.Add(norm)) return;

            string name = Path.GetFileName(norm);
            if (string.IsNullOrEmpty(name)) return;
            if (name.StartsWith("~$", StringComparison.Ordinal))
            {
                skippedGenerated++;
                return;
            }
            if (skipGenerated && AppConstants.IsGeneratedArtifact(norm))
            {
                skippedGenerated++;
                return;
            }

            string cat = AppConstants.ClassifyExtension(norm);
            if (cat == "other")
            {
                skippedUnsupported++;
                return;
            }

            long size = 0L;
            try
            {
                FileInfo fi = new FileInfo(norm);
                size = fi.Length;
            }
            catch
            {
                size = 0L;
            }

            FileItem item = new FileItem();
            item.FullPath = norm;
            item.Name = name;
            item.DirectoryName = Path.GetDirectoryName(norm) ?? string.Empty;
            item.SourceRoot = sourceRoot ?? item.DirectoryName;
            item.Category = cat;
            item.SizeBytes = size;
            item.Checked = true;
            item.Status = "Готов";
            result.Add(item);
        }
    }

    internal sealed class CacheEntry
    {
        public string OutputPath { get; set; }
        public string OutputHash { get; set; }
        public long FileSize { get; set; }
        public string UpdatedAt { get; set; }
    }

    internal sealed class ConversionCache
    {
        private readonly string _cachePath;
        private readonly Dictionary<string, CacheEntry> _entries;
        private readonly object _sync = new object();
        private int _pendingWrites;

        public ConversionCache(string baseDir)
        {
            _entries = new Dictionary<string, CacheEntry>(StringComparer.OrdinalIgnoreCase);
            _cachePath = ResolveCachePath(baseDir);
            Load();
        }

        private static string ResolveCachePath(string baseDir)
        {
            string candidate = Path.Combine(
                string.IsNullOrEmpty(baseDir) ? Environment.CurrentDirectory : baseDir,
                AppConstants.CacheFileName);
            try
            {
                string dir = Path.GetDirectoryName(candidate);
                if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir))
                {
                    string probe = Path.Combine(dir, ".cu_probe_" + Guid.NewGuid().ToString("N") + ".tmp");
                    File.WriteAllText(probe, "1");
                    File.Delete(probe);
                    return candidate;
                }
            }
            catch
            {
            }
            string fallbackDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ConverterUnified");
            try
            {
                Directory.CreateDirectory(fallbackDir);
            }
            catch
            {
            }
            return Path.Combine(fallbackDir, AppConstants.CacheFileName);
        }

        private void Load()
        {
            try
            {
                if (!File.Exists(_cachePath)) return;
                string json = File.ReadAllText(_cachePath, Encoding.UTF8);
                if (string.IsNullOrWhiteSpace(json)) return;
                JavaScriptSerializer ser = new JavaScriptSerializer();
                ser.MaxJsonLength = 32 * 1024 * 1024;
                Dictionary<string, CacheEntry> loaded = ser.Deserialize<Dictionary<string, CacheEntry>>(json);
                if (loaded != null)
                {
                    foreach (KeyValuePair<string, CacheEntry> kv in loaded)
                    {
                        if (kv.Value != null)
                        {
                            _entries[kv.Key] = kv.Value;
                        }
                    }
                }
            }
            catch
            {
            }
        }

        public static string ComputeFileHash(string path)
        {
            using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 131072))
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(fs);
                StringBuilder sb = new StringBuilder(hash.Length * 2);
                for (int i = 0; i < hash.Length; i++)
                {
                    sb.Append(hash[i].ToString("x2"));
                }
                return sb.ToString();
            }
        }

        public bool TryGetHit(string fileHash, string paramsHash, out string outputPath)
        {
            outputPath = null;
            string key = fileHash + ":" + paramsHash;
            lock (_sync)
            {
                CacheEntry entry;
                if (_entries.TryGetValue(key, out entry) && entry != null)
                {
                    if (!string.IsNullOrEmpty(entry.OutputPath) && File.Exists(entry.OutputPath))
                    {
                        FileInfo fi = new FileInfo(entry.OutputPath);
                        try
                        {
                            if (fi.Length > 0 && fi.Length == entry.FileSize &&
                                !string.IsNullOrEmpty(entry.OutputHash) &&
                                string.Equals(ComputeFileHash(entry.OutputPath), entry.OutputHash, StringComparison.OrdinalIgnoreCase))
                            {
                                outputPath = entry.OutputPath;
                                return true;
                            }
                        }
                        catch (IOException) { }
                        catch (UnauthorizedAccessException) { }
                    }
                }
            }
            return false;
        }

        public void Put(string fileHash, string paramsHash, string outputPath, long fileSize)
        {
            string outputHash;
            try
            {
                outputPath = Path.GetFullPath(outputPath);
                fileSize = new FileInfo(outputPath).Length;
                if (fileSize <= 0) return;
                outputHash = ComputeFileHash(outputPath);
            }
            catch (IOException) { return; }
            catch (UnauthorizedAccessException) { return; }
            string key = fileHash + ":" + paramsHash;
            bool shouldCheckpoint = false;
            lock (_sync)
            {
                CacheEntry entry = new CacheEntry();
                entry.OutputPath = outputPath;
                entry.OutputHash = outputHash;
                entry.FileSize = fileSize;
                entry.UpdatedAt = DateTime.UtcNow.ToString("o");
                _entries[key] = entry;
                _pendingWrites++;
                if (_pendingWrites >= AppConstants.CacheCheckpointEvery)
                {
                    shouldCheckpoint = true;
                }
            }
            if (shouldCheckpoint) Save();
        }

        public void Save()
        {
            lock (_sync)
            {
                if (_pendingWrites <= 0) return;
                try
                {
                    JavaScriptSerializer ser = new JavaScriptSerializer();
                    ser.MaxJsonLength = 32 * 1024 * 1024;
                    string json = ser.Serialize(_entries);
                    AtomicFile.WriteAllTextUtf8(_cachePath, json);
                    _pendingWrites = 0;
                }
                catch
                {
                }
            }
        }
    }
}
