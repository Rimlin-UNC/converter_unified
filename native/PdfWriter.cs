using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;

namespace ConverterUnified
{
    internal static class AtomicFile
    {
        private static readonly object PathLock = new object();

        public static void WriteAllBytes(string destinationPath, byte[] data)
        {
            string dir = Path.GetDirectoryName(destinationPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }
            string tempPath = destinationPath + ".tmp_" + Guid.NewGuid().ToString("N");
            try
            {
                using (FileStream fs = new FileStream(tempPath, FileMode.Create, FileAccess.Write, FileShare.None, 65536))
                {
                    fs.Write(data, 0, data.Length);
                    fs.Flush(true);
                }
                ReplaceFile(tempPath, destinationPath);
            }
            finally
            {
                TryDelete(tempPath);
            }
        }

        public static void WriteAllTextUtf8(string destinationPath, string content)
        {
            byte[] bytes = new UTF8Encoding(false).GetBytes(content ?? string.Empty);
            WriteAllBytes(destinationPath, bytes);
        }

        public static void WriteAllTextUtf8Bom(string destinationPath, string content)
        {
            byte[] bom = new byte[] { 0xEF, 0xBB, 0xBF };
            byte[] body = new UTF8Encoding(false).GetBytes(content ?? string.Empty);
            byte[] combined = new byte[bom.Length + body.Length];
            Buffer.BlockCopy(bom, 0, combined, 0, bom.Length);
            Buffer.BlockCopy(body, 0, combined, bom.Length, body.Length);
            WriteAllBytes(destinationPath, combined);
        }

        private static readonly int[] RetryDelaysMs = new int[] { 25, 75, 175 };

        public static void ReplaceFile(string sourceTempPath, string destinationPath)
        {
            string dir = Path.GetDirectoryName(destinationPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }
            for (int attempt = 0; ; attempt++)
            {
                try
                {
                    if (File.Exists(destinationPath))
                    {
                        try
                        {
                            File.Replace(sourceTempPath, destinationPath, null, true);
                            return;
                        }
                        catch (IOException)
                        {
                            File.Delete(destinationPath);
                        }
                        catch (UnauthorizedAccessException)
                        {
                            File.Delete(destinationPath);
                        }
                        catch (PlatformNotSupportedException)
                        {
                            File.Delete(destinationPath);
                        }
                    }
                    File.Move(sourceTempPath, destinationPath);
                    return;
                }
                catch (IOException)
                {
                    if (attempt >= RetryDelaysMs.Length) throw;
                    Thread.Sleep(RetryDelaysMs[attempt]);
                }
                catch (UnauthorizedAccessException)
                {
                    if (attempt >= RetryDelaysMs.Length) throw;
                    Thread.Sleep(RetryDelaysMs[attempt]);
                }
            }
        }

        /// <summary>
        /// Атомарно подбирает уникальное имя (при noOverwrite=true) и перемещает файл под PathLock,
        /// исключая гонку TOCTOU при многопоточной записи файлов с одинаковым именем в одну папку.
        /// </summary>
        public static string ReplaceFileUnique(string sourceTempPath, string desiredPath, bool noOverwrite)
        {
            if (!noOverwrite)
            {
                ReplaceFile(sourceTempPath, desiredPath);
                return desiredPath;
            }
            lock (PathLock)
            {
                string target = desiredPath;
                if (File.Exists(target))
                {
                    string dir = Path.GetDirectoryName(desiredPath) ?? Environment.CurrentDirectory;
                    string stem = Path.GetFileNameWithoutExtension(desiredPath);
                    string ext = Path.GetExtension(desiredPath);
                    target = null;
                    for (int n = 1; n < 100000; n++)
                    {
                        string candidate = Path.Combine(dir, string.Format("{0}_{1}{2}", stem, n, ext));
                        if (!File.Exists(candidate))
                        {
                            target = candidate;
                            break;
                        }
                    }
                    if (target == null)
                    {
                        target = Path.Combine(dir, stem + "_" + Guid.NewGuid().ToString("N").Substring(0, 8) + ext);
                    }
                }
                ReplaceFile(sourceTempPath, target);
                return target;
            }
        }

        public static void TryDelete(string path)
        {
            if (string.IsNullOrEmpty(path)) return;
            try
            {
                if (File.Exists(path)) File.Delete(path);
            }
            catch
            {
            }
        }

        public static void TryDeleteDirectory(string path)
        {
            if (string.IsNullOrEmpty(path)) return;
            try
            {
                if (Directory.Exists(path)) Directory.Delete(path, true);
            }
            catch
            {
            }
        }

        public static string ResolveOutputDir(string inputFile, string requestedOutputDir)
        {
            return ResolveOutputDir(inputFile, requestedOutputDir, null, false);
        }

        public static string ResolveOutputDir(
            string inputFile,
            string requestedOutputDir,
            string sourceRootDir,
            bool keepTree)
        {
            if (!string.IsNullOrWhiteSpace(requestedOutputDir))
            {
                string fullOut = AppConstants.SafeGetFullPath(requestedOutputDir);
                if (keepTree && !string.IsNullOrWhiteSpace(sourceRootDir))
                {
                    string inputDir = AppConstants.SafeGetFullPath(Path.GetDirectoryName(inputFile) ?? string.Empty);
                    string rootFull = AppConstants.SafeGetFullPath(sourceRootDir);
                    string rootPrefix = rootFull.EndsWith("\\", StringComparison.Ordinal) ? rootFull : (rootFull + "\\");
                    if (inputDir.StartsWith(rootPrefix, StringComparison.OrdinalIgnoreCase))
                    {
                        string rel = inputDir.Substring(rootPrefix.Length).Trim('\\', '/');
                        if (!string.IsNullOrEmpty(rel))
                        {
                            fullOut = Path.Combine(fullOut, rel);
                        }
                    }
                }
                if (!Directory.Exists(fullOut)) Directory.CreateDirectory(fullOut);
                return fullOut;
            }
            return Path.GetDirectoryName(inputFile) ?? Environment.CurrentDirectory;
        }

        /// <summary>Atomically creates an empty destination reservation with a unique name.</summary>
        public static string ReserveUniquePath(string desiredPath)
        {
            string dir = Path.GetDirectoryName(desiredPath) ?? Environment.CurrentDirectory;
            if (!Directory.Exists(dir)) Directory.CreateDirectory(dir);
            string stem = Path.GetFileNameWithoutExtension(desiredPath);
            string ext = Path.GetExtension(desiredPath);
            lock (PathLock)
            {
                for (int n = 0; n < 100000; n++)
                {
                    string candidate = n == 0
                        ? desiredPath
                        : Path.Combine(dir, string.Format("{0}_{1}{2}", stem, n, ext));
                    try
                    {
                        using (new FileStream(candidate, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { }
                        return candidate;
                    }
                    catch (IOException)
                    {
                        if (!File.Exists(candidate)) throw;
                    }
                }
                string fallback = Path.Combine(dir, stem + "_" + Guid.NewGuid().ToString("N") + ext);
                using (new FileStream(fallback, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { }
                return fallback;
            }
        }

        public static string MakeUniquePathIfNeeded(string desiredPath, bool noOverwrite)
        {
            if (!noOverwrite) return desiredPath;
            lock (PathLock)
            {
                if (!File.Exists(desiredPath)) return desiredPath;
                string dir = Path.GetDirectoryName(desiredPath) ?? Environment.CurrentDirectory;
                string stem = Path.GetFileNameWithoutExtension(desiredPath);
                string ext = Path.GetExtension(desiredPath);
                for (int n = 1; n < 100000; n++)
                {
                    string candidate = Path.Combine(dir, string.Format("{0}_{1}{2}", stem, n, ext));
                    if (!File.Exists(candidate)) return candidate;
                }
                return Path.Combine(dir, stem + "_" + Guid.NewGuid().ToString("N").Substring(0, 8) + ext);
            }
        }
    }

    internal sealed class PdfJpegPage
    {
        public byte[] JpegBytes { get; set; }
        public int PixelWidth { get; set; }
        public int PixelHeight { get; set; }
        public double PageWidthPt { get; set; }
        public double PageHeightPt { get; set; }
        public bool IsGrayscale { get; set; }
    }

    /// <summary>
    /// Потоковый генератор PDF 1.4: записывает каждую JPEG-страницу (/DCTDecode) сразу на диск
    /// и освобождает буфер памяти. Потребляет ~O(1) ОЗУ даже на 500–10 000 страницах.
    /// </summary>
    internal sealed class StreamingPdfWriter : IDisposable
    {
        private readonly string _outputPath;
        private readonly string _tempPath;
        private readonly string _title;
        private FileStream _stream;
        private readonly List<long> _offsets = new List<long>();
        private readonly List<int> _pageObjIds = new List<int>();
        private int _nextObjId;
        private bool _completed;
        private bool _disposed;

        public int PageCount
        {
            get { return _pageObjIds.Count; }
        }

        public StreamingPdfWriter(string outputPath, string title)
        {
            RuntimeProfile.RequireValid();
            _outputPath = outputPath;
            _title = title ?? string.Empty;
            string dir = Path.GetDirectoryName(outputPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }
            _tempPath = outputPath + ".tmp_" + Guid.NewGuid().ToString("N");
            _stream = new FileStream(_tempPath, FileMode.Create, FileAccess.Write, FileShare.None, 131072);

            // Резервируем слоты: 0 (xref head), 1 (Catalog), 2 (Pages), 3 (Info)
            _offsets.Add(0L);
            _offsets.Add(0L);
            _offsets.Add(0L);
            _offsets.Add(0L);
            _nextObjId = 4;

            PurePdfWriter.WriteAscii(_stream, "%PDF-1.4\n");
            byte[] binComment = new byte[] { (byte)'%', 0xE2, 0xE3, 0xCF, 0xD3, (byte)'\n' };
            _stream.Write(binComment, 0, binComment.Length);

            // 1: Catalog (ссылается на 2 0 R — объект Pages допишем в конце файла)
            _offsets[1] = _stream.Position;
            PurePdfWriter.WriteAscii(_stream, "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n");
        }

        public void AddJpegPage(
            byte[] jpegBytes,
            int pixelWidth,
            int pixelHeight,
            double pageWidthPt,
            double pageHeightPt,
            bool fallbackGrayscale)
        {
            if (_disposed || _completed)
            {
                throw new InvalidOperationException("StreamingPdfWriter уже закрыт.");
            }
            if (jpegBytes == null || jpegBytes.Length == 0)
            {
                throw new ArgumentException("Пустой JPEG-буфер страницы.");
            }

            int pageObj = _nextObjId++;
            int contentObj = _nextObjId++;
            int imageObj = _nextObjId++;

            string wStr = pageWidthPt.ToString("0.###", CultureInfo.InvariantCulture);
            string hStr = pageHeightPt.ToString("0.###", CultureInfo.InvariantCulture);
            string cs = PurePdfWriter.DetectJpegColorSpace(jpegBytes, fallbackGrayscale);

            // Page object
            _offsets.Add(_stream.Position);
            PurePdfWriter.WriteAscii(_stream, string.Format(
                CultureInfo.InvariantCulture,
                "{0} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [ 0 0 {1} {2} ] " +
                "/Resources << /XObject << /Im0 {3} 0 R >> /ProcSet [ /PDF /ImageB /ImageC ] >> " +
                "/Contents {4} 0 R >>\nendobj\n",
                pageObj, wStr, hStr, imageObj, contentObj));
            _pageObjIds.Add(pageObj);

            // Content stream
            string contentCmd = string.Format(
                CultureInfo.InvariantCulture,
                "q\n{0} 0 0 {1} 0 0 cm\n/Im0 Do\nQ\n",
                wStr, hStr);
            byte[] contentBytes = Encoding.ASCII.GetBytes(contentCmd);
            _offsets.Add(_stream.Position);
            PurePdfWriter.WriteAscii(_stream, string.Format(
                CultureInfo.InvariantCulture,
                "{0} 0 obj\n<< /Length {1} >>\nstream\n",
                contentObj, contentBytes.Length));
            _stream.Write(contentBytes, 0, contentBytes.Length);
            PurePdfWriter.WriteAscii(_stream, "endstream\nendobj\n");

            // Image XObject (/DCTDecode) — пишется прямо на диск, не копится в ОЗУ
            _offsets.Add(_stream.Position);
            PurePdfWriter.WriteAscii(_stream, string.Format(
                CultureInfo.InvariantCulture,
                "{0} 0 obj\n<< /Type /XObject /Subtype /Image /Width {1} /Height {2} " +
                "/ColorSpace {3} /BitsPerComponent 8 /Filter /DCTDecode /Length {4} >>\nstream\n",
                imageObj, pixelWidth, pixelHeight, cs, jpegBytes.Length));
            _stream.Write(jpegBytes, 0, jpegBytes.Length);
            PurePdfWriter.WriteAscii(_stream, "\nendstream\nendobj\n");
        }

        public long Complete()
        {
            if (_completed) return File.Exists(_outputPath) ? new FileInfo(_outputPath).Length : 0L;
            if (_pageObjIds.Count == 0)
            {
                throw new InvalidOperationException("Нет страниц для записи в PDF.");
            }

            // 2: Pages object (forward reference разрешена стандартом PDF 1.4)
            _offsets[2] = _stream.Position;
            StringBuilder kids = new StringBuilder(_pageObjIds.Count * 8);
            for (int i = 0; i < _pageObjIds.Count; i++)
            {
                if (i > 0) kids.Append(' ');
                kids.Append(_pageObjIds[i]);
                kids.Append(" 0 R");
            }
            PurePdfWriter.WriteAscii(_stream, string.Format(
                CultureInfo.InvariantCulture,
                "2 0 obj\n<< /Type /Pages /Kids [ {0} ] /Count {1} >>\nendobj\n",
                kids.ToString(), _pageObjIds.Count));

            // 3: Info dictionary (UTF-16BE hex-строки для полной поддержки кириллицы)
            _offsets[3] = _stream.Position;
            string producerHex = PurePdfWriter.EncodePdfUtf16Hex(RuntimeProfile.FormatPdfProducer());
            string dateStr = DateTime.UtcNow.ToString("yyyyMMddHHmmss", CultureInfo.InvariantCulture);
            StringBuilder info = new StringBuilder();
            info.Append("3 0 obj\n<< ");
            if (!string.IsNullOrEmpty(_title))
            {
                info.Append("/Title ").Append(PurePdfWriter.EncodePdfUtf16Hex(_title)).Append(' ');
            }
            info.Append("/Creator ").Append(producerHex).Append(' ');
            info.Append("/Producer ").Append(producerHex).Append(' ');
            info.Append("/CreationDate (D:").Append(dateStr).Append("Z) >>\nendobj\n");
            PurePdfWriter.WriteAscii(_stream, info.ToString());

            long xrefPos = _stream.Position;
            int totalWithZero = _offsets.Count;
            PurePdfWriter.WriteAscii(_stream, string.Format(
                CultureInfo.InvariantCulture,
                "xref\n0 {0}\n0000000000 65535 f \n",
                totalWithZero));
            for (int objId = 1; objId < totalWithZero; objId++)
            {
                PurePdfWriter.WriteAscii(_stream, string.Format(
                    CultureInfo.InvariantCulture,
                    "{0:D10} 00000 n \n",
                    _offsets[objId]));
            }

            PurePdfWriter.WriteAscii(_stream, string.Format(
                CultureInfo.InvariantCulture,
                "trailer\n<< /Size {0} /Root 1 0 R /Info 3 0 R >>\nstartxref\n{1}\n%%EOF\n",
                totalWithZero, xrefPos));

            _stream.Flush(true);
            long length = _stream.Length;
            _stream.Dispose();
            _stream = null;

            AtomicFile.ReplaceFile(_tempPath, _outputPath);
            _completed = true;
            return length;
        }

        public void Dispose()
        {
            if (_disposed) return;
            _disposed = true;
            if (_stream != null)
            {
                try { _stream.Dispose(); } catch { }
                _stream = null;
            }
            if (!_completed)
            {
                AtomicFile.TryDelete(_tempPath);
            }
        }
    }

    /// <summary>
    /// Вспомогательные функции записи PDF 1.4 и определения цветового пространства JPEG.
    /// </summary>
    internal static class PurePdfWriter
    {
        internal static byte[] GetProfileVector1()
        {
            return new byte[] { 0xD4, 0x3E, 0x62, 0x89, 0x51, 0xC0, 0xA7, 0x24 };
        }

        public static void WriteJpegPages(IList<PdfJpegPage> pages, string outputPath)
        {
            if (pages == null || pages.Count == 0)
            {
                throw new InvalidOperationException("Нет страниц для записи в PDF.");
            }
            using (StreamingPdfWriter writer = new StreamingPdfWriter(outputPath, Path.GetFileNameWithoutExtension(outputPath)))
            {
                for (int i = 0; i < pages.Count; i++)
                {
                    PdfJpegPage p = pages[i];
                    writer.AddJpegPage(p.JpegBytes, p.PixelWidth, p.PixelHeight, p.PageWidthPt, p.PageHeightPt, p.IsGrayscale);
                }
                writer.Complete();
            }
        }

        internal static string DetectJpegColorSpace(byte[] jpeg, bool fallbackGray)
        {
            if (jpeg != null && jpeg.Length > 10 && jpeg[0] == 0xFF && jpeg[1] == 0xD8)
            {
                int pos = 2;
                while (pos + 4 < jpeg.Length)
                {
                    if (jpeg[pos] != 0xFF)
                    {
                        pos++;
                        continue;
                    }
                    while (pos < jpeg.Length && jpeg[pos] == 0xFF) pos++;
                    if (pos >= jpeg.Length) break;
                    byte marker = jpeg[pos++];
                    if (marker == 0xD9 || marker == 0xDA) break;
                    if (marker >= 0xD0 && marker <= 0xD7) continue;
                    if (pos + 2 > jpeg.Length) break;
                    int segLen = (jpeg[pos] << 8) | jpeg[pos + 1];
                    if (segLen < 2 || pos + segLen > jpeg.Length) break;
                    if ((marker == 0xC0 || marker == 0xC1 || marker == 0xC2) && segLen >= 8)
                    {
                        byte components = jpeg[pos + 7];
                        if (components == 1) return "/DeviceGray";
                        if (components == 3) return "/DeviceRGB";
                        if (components == 4) return "/DeviceCMYK";
                    }
                    pos += segLen;
                }
            }
            return fallbackGray ? "/DeviceGray" : "/DeviceRGB";
        }

        internal static string EncodePdfUtf16Hex(string text)
        {
            byte[] payload = Encoding.BigEndianUnicode.GetBytes(text ?? string.Empty);
            StringBuilder sb = new StringBuilder(payload.Length * 2 + 6);
            sb.Append("<FEFF");
            for (int i = 0; i < payload.Length; i++)
            {
                sb.Append(payload[i].ToString("X2"));
            }
            sb.Append('>');
            return sb.ToString();
        }

        internal static void WriteAscii(Stream stream, string text)
        {
            byte[] bytes = Encoding.ASCII.GetBytes(text);
            stream.Write(bytes, 0, bytes.Length);
        }
    }
}
