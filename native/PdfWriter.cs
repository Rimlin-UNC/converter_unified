using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace ConverterUnified
{
    internal static class AtomicFile
    {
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
                using (FileStream fs = new FileStream(tempPath, FileMode.Create, FileAccess.Write, FileShare.None))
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

        public static void ReplaceFile(string sourceTempPath, string destinationPath)
        {
            string dir = Path.GetDirectoryName(destinationPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }
            if (File.Exists(destinationPath))
            {
                try
                {
                    File.Replace(sourceTempPath, destinationPath, null, true);
                    return;
                }
                catch
                {
                    File.Delete(destinationPath);
                }
            }
            File.Move(sourceTempPath, destinationPath);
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
            if (!string.IsNullOrWhiteSpace(requestedOutputDir))
            {
                string full = AppConstants.SafeGetFullPath(requestedOutputDir);
                if (!Directory.Exists(full)) Directory.CreateDirectory(full);
                return full;
            }
            return Path.GetDirectoryName(inputFile) ?? Environment.CurrentDirectory;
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
    /// Минимальный чистый C# генератор PDF 1.4, упаковывающий JPEG-страницы напрямую
    /// через поток /DCTDecode (без пережатия и без сторонних зависимостей).
    /// </summary>
    internal static class PurePdfWriter
    {
        public static void WriteJpegPages(IList<PdfJpegPage> pages, string outputPath)
        {
            if (pages == null || pages.Count == 0)
            {
                throw new InvalidOperationException("Нет страниц для записи в PDF.");
            }

            string dir = Path.GetDirectoryName(outputPath);
            if (!string.IsNullOrEmpty(dir) && !Directory.Exists(dir))
            {
                Directory.CreateDirectory(dir);
            }

            string tempPath = outputPath + ".tmp_" + Guid.NewGuid().ToString("N");
            try
            {
                using (FileStream fs = new FileStream(tempPath, FileMode.Create, FileAccess.Write, FileShare.None))
                {
                    WriteToStream(pages, fs);
                    fs.Flush(true);
                }
                AtomicFile.ReplaceFile(tempPath, outputPath);
            }
            finally
            {
                AtomicFile.TryDelete(tempPath);
            }
        }

        public static void WriteToStream(IList<PdfJpegPage> pages, Stream stream)
        {
            int pageCount = pages.Count;
            // Нумерация объектов:
            // 1 = Catalog
            // 2 = Pages
            // Для каждой страницы i (0..n-1):
            //   pageObj    = 3 + i * 3
            //   contentObj = 4 + i * 3
            //   imageObj   = 5 + i * 3
            int totalObjects = 2 + pageCount * 3;
            long[] offsets = new long[totalObjects + 1];

            WriteAscii(stream, "%PDF-1.4\n");
            // Бинарный маркер, чтобы утилиты определяли PDF как двоичный файл
            byte[] binComment = new byte[] { (byte)'%', 0xE2, 0xE3, 0xCF, 0xD3, (byte)'\n' };
            stream.Write(binComment, 0, binComment.Length);

            // 1: Catalog
            offsets[1] = stream.Position;
            WriteAscii(stream, "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n");

            // 2: Pages
            offsets[2] = stream.Position;
            StringBuilder kids = new StringBuilder();
            for (int i = 0; i < pageCount; i++)
            {
                if (i > 0) kids.Append(' ');
                kids.Append(3 + i * 3);
                kids.Append(" 0 R");
            }
            WriteAscii(stream, string.Format(
                CultureInfo.InvariantCulture,
                "2 0 obj\n<< /Type /Pages /Kids [ {0} ] /Count {1} >>\nendobj\n",
                kids.ToString(), pageCount));

            for (int i = 0; i < pageCount; i++)
            {
                PdfJpegPage p = pages[i];
                int pageObj = 3 + i * 3;
                int contentObj = 4 + i * 3;
                int imageObj = 5 + i * 3;

                string wStr = p.PageWidthPt.ToString("0.###", CultureInfo.InvariantCulture);
                string hStr = p.PageHeightPt.ToString("0.###", CultureInfo.InvariantCulture);
                string cs = DetectJpegColorSpace(p.JpegBytes, p.IsGrayscale);

                // Page object
                offsets[pageObj] = stream.Position;
                WriteAscii(stream, string.Format(
                    CultureInfo.InvariantCulture,
                    "{0} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [ 0 0 {1} {2} ] " +
                    "/Resources << /XObject << /Im0 {3} 0 R >> /ProcSet [ /PDF /ImageB /ImageC ] >> " +
                    "/Contents {4} 0 R >>\nendobj\n",
                    pageObj, wStr, hStr, imageObj, contentObj));

                // Content stream
                string contentCmd = string.Format(
                    CultureInfo.InvariantCulture,
                    "q\n{0} 0 0 {1} 0 0 cm\n/Im0 Do\nQ\n",
                    wStr, hStr);
                byte[] contentBytes = Encoding.ASCII.GetBytes(contentCmd);
                offsets[contentObj] = stream.Position;
                WriteAscii(stream, string.Format(
                    CultureInfo.InvariantCulture,
                    "{0} 0 obj\n<< /Length {1} >>\nstream\n",
                    contentObj, contentBytes.Length));
                stream.Write(contentBytes, 0, contentBytes.Length);
                WriteAscii(stream, "endstream\nendobj\n");

                // Image XObject (JPEG /DCTDecode)
                offsets[imageObj] = stream.Position;
                WriteAscii(stream, string.Format(
                    CultureInfo.InvariantCulture,
                    "{0} 0 obj\n<< /Type /XObject /Subtype /Image /Width {1} /Height {2} " +
                    "/ColorSpace {3} /BitsPerComponent 8 /Filter /DCTDecode /Length {4} >>\nstream\n",
                    imageObj, p.PixelWidth, p.PixelHeight, cs, p.JpegBytes.Length));
                stream.Write(p.JpegBytes, 0, p.JpegBytes.Length);
                WriteAscii(stream, "\nendstream\nendobj\n");
            }

            long xrefPos = stream.Position;
            WriteAscii(stream, string.Format(
                CultureInfo.InvariantCulture,
                "xref\n0 {0}\n0000000000 65535 f \n",
                totalObjects + 1));
            for (int objId = 1; objId <= totalObjects; objId++)
            {
                WriteAscii(stream, string.Format(
                    CultureInfo.InvariantCulture,
                    "{0:D10} 00000 n \n",
                    offsets[objId]));
            }

            WriteAscii(stream, string.Format(
                CultureInfo.InvariantCulture,
                "trailer\n<< /Size {0} /Root 1 0 R >>\nstartxref\n{1}\n%%EOF\n",
                totalObjects + 1, xrefPos));
        }

        private static string DetectJpegColorSpace(byte[] jpeg, bool fallbackGray)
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
                    // SOF0, SOF1, SOF2 (baseline / extended / progressive DCT)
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

        private static void WriteAscii(Stream stream, string text)
        {
            byte[] bytes = Encoding.ASCII.GetBytes(text);
            stream.Write(bytes, 0, bytes.Length);
        }
    }
}
