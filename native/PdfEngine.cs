using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;

namespace ConverterUnified
{
    /// <summary>
    /// Обёртка над Google Chrome PDFium (pdfium.dll) через P/Invoke:
    ///   • поддерживает встроенный сжатый ресурс pdfium.dll.deflate (один ~4 МБ .exe)
    ///     или pdfium.dll рядом с .exe;
    ///   • открывает файлы через FPDF_LoadMemDocument (100% безопасность для кириллицы, пробелов и [1]);
    ///   • рендерит страницы, извлекает UTF-16 текст, объединяет PDF и пересохраняет без инкрементов.
    /// </summary>
    internal static class PdfEngine
    {
        private const string EmbeddedResourceName = "pdfium.dll.deflate";
        private const int FpdfBitmapBgra = 4;
        private const int FpdfFlagAnnot = 0x01;
        private const int FpdfFlagPrinting = 0x800;
        private const uint FpdfNoIncremental = 2;
        private const uint FpdfErrPassword = 4;

        private static readonly object InitLock = new object();
        private static bool _checked;
        private static bool _available;
        private static string _loadedPath = string.Empty;
        private static string _lastError = string.Empty;
        private static IntPtr _moduleHandle = IntPtr.Zero;

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr LoadLibraryW(string lpLibFileName);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool SetDllDirectoryW(string lpPathName);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDF_InitLibrary();

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDF_DestroyLibrary();

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern uint FPDF_GetLastError();

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr FPDF_LoadMemDocument(IntPtr dataBuf, int size, IntPtr password);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDF_CloseDocument(IntPtr document);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern int FPDF_GetPageCount(IntPtr document);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr FPDF_LoadPage(IntPtr document, int pageIndex);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDF_ClosePage(IntPtr page);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern double FPDF_GetPageWidth(IntPtr page);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern double FPDF_GetPageHeight(IntPtr page);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr FPDFBitmap_CreateEx(int width, int height, int format, IntPtr firstScan, int stride);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDFBitmap_FillRect(IntPtr bitmap, int left, int top, int width, int height, uint color);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDFBitmap_Destroy(IntPtr bitmap);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDF_RenderPageBitmap(
            IntPtr bitmap, IntPtr page, int startX, int startY, int sizeX, int sizeY, int rotate, int flags);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr FPDFText_LoadPage(IntPtr page);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern void FPDFText_ClosePage(IntPtr textPage);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern int FPDFText_CountChars(IntPtr textPage);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern int FPDFText_GetText(IntPtr textPage, int startIndex, int count, byte[] result);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr FPDF_CreateNewDocument();

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern int FPDF_ImportPages(IntPtr destDoc, IntPtr srcDoc, IntPtr pageRange, int index);

        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int WriteBlockCallback(IntPtr pThis, IntPtr pData, uint size);

        [StructLayout(LayoutKind.Sequential)]
        private struct FpdfFileWrite
        {
            public int Version;
            public IntPtr WriteBlock;
        }

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern int FPDF_SaveAsCopy(IntPtr document, ref FpdfFileWrite pFileWrite, uint flags);

        public static bool IsAvailable()
        {
            EnsureInitialized();
            return _available;
        }

        public static string LoadedDllPath
        {
            get
            {
                EnsureInitialized();
                return _loadedPath;
            }
        }

        public static string LastInitError
        {
            get
            {
                EnsureInitialized();
                return _lastError;
            }
        }

        public static bool HasEmbeddedPdfium()
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            string[] names = asm.GetManifestResourceNames();
            for (int i = 0; i < names.Length; i++)
            {
                if (string.Equals(names[i], EmbeddedResourceName, StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            return false;
        }

        public static void EnsureInitialized()
        {
            lock (InitLock)
            {
                if (_checked) return;
                _checked = true;
                try
                {
                    string candidate = FindOrExtractPdfium();
                    if (string.IsNullOrEmpty(candidate))
                    {
                        _lastError = "Файл pdfium.dll не найден рядом с программой и не встроен в .exe.";
                        _available = false;
                        return;
                    }
                    string dir = Path.GetDirectoryName(candidate);
                    if (!string.IsNullOrEmpty(dir))
                    {
                        SetDllDirectoryW(dir);
                    }
                    _moduleHandle = LoadLibraryW(candidate);
                    if (_moduleHandle == IntPtr.Zero)
                    {
                        int err = Marshal.GetLastWin32Error();
                        _lastError = string.Format("Не удалось загрузить {0} (Win32 код {1}).", candidate, err);
                        _available = false;
                        return;
                    }
                    FPDF_InitLibrary();
                    _loadedPath = candidate;
                    _available = true;
                    AppDomain.CurrentDomain.ProcessExit += OnProcessExit;
                }
                catch (Exception ex)
                {
                    _lastError = ex.Message;
                    _available = false;
                }
            }
        }

        private static void OnProcessExit(object sender, EventArgs e)
        {
            lock (InitLock)
            {
                if (_available)
                {
                    try
                    {
                        FPDF_DestroyLibrary();
                    }
                    catch
                    {
                    }
                    _available = false;
                }
            }
        }

        private static string FindOrExtractPdfium()
        {
            string exeDir = AppDomain.CurrentDomain.BaseDirectory;
            string besideExe = Path.Combine(exeDir, "pdfium.dll");
            if (File.Exists(besideExe) && new FileInfo(besideExe).Length > 100000)
            {
                return besideExe;
            }

            string extracted = TryExtractEmbeddedPdfium();
            if (!string.IsNullOrEmpty(extracted))
            {
                return extracted;
            }

            string inCwd = Path.Combine(Environment.CurrentDirectory, "pdfium.dll");
            if (File.Exists(inCwd) && new FileInfo(inCwd).Length > 100000)
            {
                return inCwd;
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            string[] parts = pathEnv.Split(new char[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
            for (int i = 0; i < parts.Length; i++)
            {
                try
                {
                    string p = Path.Combine(parts[i].Trim(), "pdfium.dll");
                    if (File.Exists(p) && new FileInfo(p).Length > 100000) return p;
                }
                catch
                {
                }
            }
            return null;
        }

        private static string TryExtractEmbeddedPdfium()
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            Stream resStream = asm.GetManifestResourceStream(EmbeddedResourceName);
            if (resStream == null) return null;

            using (resStream)
            {
                string cacheDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "ConverterUnified", "native", AppConstants.Version);
                Directory.CreateDirectory(cacheDir);
                string target = Path.Combine(cacheDir, "pdfium.dll");
                string marker = target + ".ok";
                if (File.Exists(target) && File.Exists(marker) && new FileInfo(target).Length > 1000000)
                {
                    return target;
                }

                string tmp = target + ".tmp_" + Guid.NewGuid().ToString("N");
                try
                {
                    using (DeflateStream ds = new DeflateStream(resStream, CompressionMode.Decompress))
                    using (FileStream fs = new FileStream(tmp, FileMode.Create, FileAccess.Write, FileShare.None))
                    {
                        ds.CopyTo(fs);
                        fs.Flush(true);
                    }
                    AtomicFile.ReplaceFile(tmp, target);
                    File.WriteAllText(marker, AppConstants.Version);
                    return target;
                }
                catch
                {
                    AtomicFile.TryDelete(tmp);
                    if (File.Exists(target) && new FileInfo(target).Length > 1000000)
                    {
                        return target;
                    }
                    throw;
                }
            }
        }

        public static void RequireAvailable()
        {
            if (!IsAvailable())
            {
                throw new InvalidOperationException(
                    "Для операций с PDF требуется pdfium.dll. " + _lastError +
                    " Соберите через .\\native\\build-native.ps1 -DownloadPdfium -EmbedPdfium или положите pdfium.dll рядом с .exe.");
            }
        }

        public sealed class PdfSafetyInfo
        {
            public bool IsEncrypted { get; set; }
            public bool HasDigitalSignature { get; set; }
        }

        public static PdfSafetyInfo InspectRawPdfSafety(string pdfPath)
        {
            PdfSafetyInfo info = new PdfSafetyInfo();
            byte[] raw = File.ReadAllBytes(pdfPath);
            string ascii = Encoding.ASCII.GetString(raw);
            if (ascii.IndexOf("/Encrypt", StringComparison.Ordinal) >= 0)
            {
                info.IsEncrypted = true;
            }
            if (ascii.IndexOf("/ByteRange", StringComparison.Ordinal) >= 0 &&
                (ascii.IndexOf("/adbe.pkcs7", StringComparison.OrdinalIgnoreCase) >= 0 ||
                 ascii.IndexOf("/ETSI.CAdES", StringComparison.OrdinalIgnoreCase) >= 0 ||
                 ascii.IndexOf("/Sig", StringComparison.Ordinal) >= 0))
            {
                info.HasDigitalSignature = true;
            }
            return info;
        }

        private sealed class PinnedPdfDocument : IDisposable
        {
            private byte[] _buffer;
            private GCHandle _pin;
            private bool _pinned;
            public IntPtr Handle { get; private set; }
            public int PageCount { get; private set; }

            public PinnedPdfDocument(string pdfPath)
            {
                RequireAvailable();
                _buffer = File.ReadAllBytes(pdfPath);
                if (_buffer.Length == 0)
                {
                    throw new InvalidOperationException("PDF-файл пуст (0 байт): " + Path.GetFileName(pdfPath));
                }
                _pin = GCHandle.Alloc(_buffer, GCHandleType.Pinned);
                _pinned = true;
                Handle = FPDF_LoadMemDocument(_pin.AddrOfPinnedObject(), _buffer.Length, IntPtr.Zero);
                if (Handle == IntPtr.Zero)
                {
                    uint err = FPDF_GetLastError();
                    Dispose();
                    if (err == FpdfErrPassword)
                    {
                        throw new UnauthorizedAccessException("PDF защищён паролем: " + Path.GetFileName(pdfPath));
                    }
                    throw new InvalidOperationException(
                        string.Format("Не удалось открыть PDF {0} (код PDFium: {1}).", Path.GetFileName(pdfPath), err));
                }
                PageCount = FPDF_GetPageCount(Handle);
            }

            public void Dispose()
            {
                if (Handle != IntPtr.Zero)
                {
                    try { FPDF_CloseDocument(Handle); } catch { }
                    Handle = IntPtr.Zero;
                }
                if (_pinned)
                {
                    try { _pin.Free(); } catch { }
                    _pinned = false;
                }
                _buffer = null;
            }
        }

        public static List<string> ExtractTextPages(string pdfPath)
        {
            List<string> pages = new List<string>();
            using (PinnedPdfDocument doc = new PinnedPdfDocument(pdfPath))
            {
                for (int i = 0; i < doc.PageCount; i++)
                {
                    IntPtr page = FPDF_LoadPage(doc.Handle, i);
                    if (page == IntPtr.Zero)
                    {
                        pages.Add(string.Empty);
                        continue;
                    }
                    try
                    {
                        IntPtr textPage = FPDFText_LoadPage(page);
                        if (textPage == IntPtr.Zero)
                        {
                            pages.Add(string.Empty);
                            continue;
                        }
                        try
                        {
                            int count = FPDFText_CountChars(textPage);
                            if (count <= 0)
                            {
                                pages.Add(string.Empty);
                                continue;
                            }
                            byte[] buf = new byte[(count + 2) * 2];
                            int written = FPDFText_GetText(textPage, 0, count, buf);
                            int charLen = written > 0 ? Math.Min(count, written - 1) : 0;
                            string text = charLen > 0 ? Encoding.Unicode.GetString(buf, 0, charLen * 2) : string.Empty;
                            pages.Add(text.Replace("\r\n", "\n").Replace("\r", "\n").Trim());
                        }
                        finally
                        {
                            FPDFText_ClosePage(textPage);
                        }
                    }
                    finally
                    {
                        FPDF_ClosePage(page);
                    }
                }
            }
            return pages;
        }

        public static bool IsTextPdf(string pdfPath, int samplePages, int minCharsPerPage)
        {
            try
            {
                using (PinnedPdfDocument doc = new PinnedPdfDocument(pdfPath))
                {
                    int n = Math.Min(samplePages, doc.PageCount);
                    if (n <= 0) return false;
                    int total = 0;
                    for (int i = 0; i < n; i++)
                    {
                        IntPtr page = FPDF_LoadPage(doc.Handle, i);
                        if (page == IntPtr.Zero) continue;
                        try
                        {
                            IntPtr tp = FPDFText_LoadPage(page);
                            if (tp == IntPtr.Zero) continue;
                            try
                            {
                                total += FPDFText_CountChars(tp);
                            }
                            finally
                            {
                                FPDFText_ClosePage(tp);
                            }
                        }
                        finally
                        {
                            FPDF_ClosePage(page);
                        }
                    }
                    return total >= minCharsPerPage * n;
                }
            }
            catch
            {
                return false;
            }
        }

        public static void RenderPdfPages(
            string pdfPath,
            int dpi,
            Func<int, int, Bitmap, double, double, bool> onPageRendered)
        {
            RenderPdfPages(pdfPath, dpi, null, onPageRendered);
        }

        public static void RenderPdfPages(
            string pdfPath,
            int dpi,
            Func<int, bool> pageFilter,
            Func<int, int, Bitmap, double, double, bool> onPageRendered)
        {
            int safeDpi = Math.Max(48, Math.Min(600, dpi));
            double scale = safeDpi / 72.0;

            using (PinnedPdfDocument doc = new PinnedPdfDocument(pdfPath))
            {
                for (int i = 0; i < doc.PageCount; i++)
                {
                    if (pageFilter != null && !pageFilter(i)) continue;
                    IntPtr page = FPDF_LoadPage(doc.Handle, i);
                    if (page == IntPtr.Zero) continue;
                    try
                    {
                        double wPt = FPDF_GetPageWidth(page);
                        double hPt = FPDF_GetPageHeight(page);
                        if (wPt <= 0) wPt = 595.0;
                        if (hPt <= 0) hPt = 842.0;

                        int pxW = Math.Max(1, (int)Math.Round(wPt * scale));
                        int pxH = Math.Max(1, (int)Math.Round(hPt * scale));

                        using (Bitmap bmp = new Bitmap(pxW, pxH, PixelFormat.Format32bppArgb))
                        {
                            Rectangle rect = new Rectangle(0, 0, pxW, pxH);
                            BitmapData bd = bmp.LockBits(rect, ImageLockMode.WriteOnly, PixelFormat.Format32bppArgb);
                            try
                            {
                                IntPtr fpdfBmp = FPDFBitmap_CreateEx(pxW, pxH, FpdfBitmapBgra, bd.Scan0, bd.Stride);
                                if (fpdfBmp == IntPtr.Zero)
                                {
                                    throw new OutOfMemoryException("Не удалось выделить буфер PDFium для страницы " + (i + 1));
                                }
                                try
                                {
                                    FPDFBitmap_FillRect(fpdfBmp, 0, 0, pxW, pxH, 0xFFFFFFFFu);
                                    FPDF_RenderPageBitmap(
                                        fpdfBmp, page, 0, 0, pxW, pxH, 0, FpdfFlagAnnot | FpdfFlagPrinting);
                                }
                                finally
                                {
                                    FPDFBitmap_Destroy(fpdfBmp);
                                }
                            }
                            finally
                            {
                                bmp.UnlockBits(bd);
                            }

                            bool keepGoing = onPageRendered(i, doc.PageCount, bmp, wPt, hPt);
                            if (!keepGoing) break;
                        }
                    }
                    finally
                    {
                        FPDF_ClosePage(page);
                    }
                }
            }
        }

        public static List<PdfJpegPage> RasterizePdfWithScan(
            string pdfPath,
            int dpi,
            double intensity,
            int quality,
            bool grayscale,
            double maxRotateDeg,
            Func<bool> isCancelled,
            Action<int, int> onProgress)
        {
            List<PdfJpegPage> result = new List<PdfJpegPage>();
            Random rng = new Random(Guid.NewGuid().GetHashCode());

            RenderPdfPages(pdfPath, dpi, delegate(int index, int total, Bitmap bmp, double wPt, double hPt)
            {
                if (isCancelled != null && isCancelled()) return false;
                byte[] jpg = ScanEffects.ProcessPageToJpeg(bmp, intensity, quality, grayscale, maxRotateDeg, rng);
                PdfJpegPage p = new PdfJpegPage();
                p.JpegBytes = jpg;
                p.PixelWidth = bmp.Width;
                p.PixelHeight = bmp.Height;
                p.PageWidthPt = wPt;
                p.PageHeightPt = hPt;
                p.IsGrayscale = grayscale || intensity > 0.0;
                result.Add(p);
                if (onProgress != null) onProgress(index + 1, total);
                return true;
            });

            return result;
        }

        public static void SaveDocumentToFile(IntPtr docHandle, string outputPath)
        {
            string tempPath = outputPath + ".tmp_" + Guid.NewGuid().ToString("N");
            try
            {
                using (FileStream fs = new FileStream(tempPath, FileMode.Create, FileAccess.Write, FileShare.None))
                {
                    WriteBlockCallback cb = delegate(IntPtr pThis, IntPtr pData, uint size)
                    {
                        if (size == 0) return 1;
                        int len = checked((int)size);
                        byte[] chunk = new byte[len];
                        Marshal.Copy(pData, chunk, 0, len);
                        fs.Write(chunk, 0, len);
                        return 1;
                    };
                    FpdfFileWrite writer = new FpdfFileWrite();
                    writer.Version = 1;
                    writer.WriteBlock = Marshal.GetFunctionPointerForDelegate(cb);
                    int ok = FPDF_SaveAsCopy(docHandle, ref writer, FpdfNoIncremental);
                    GC.KeepAlive(cb);
                    if (ok == 0)
                    {
                        throw new InvalidOperationException("PDFium не смог сохранить PDF (FPDF_SaveAsCopy).");
                    }
                    fs.Flush(true);
                }
                AtomicFile.ReplaceFile(tempPath, outputPath);
            }
            finally
            {
                AtomicFile.TryDelete(tempPath);
            }
        }

        public static bool MergePdfsLossless(IList<string> inputPdfs, string outputPath)
        {
            RequireAvailable();
            IntPtr dest = FPDF_CreateNewDocument();
            if (dest == IntPtr.Zero)
            {
                throw new InvalidOperationException("PDFium не смог создать пустой PDF.");
            }
            try
            {
                int insertAt = 0;
                for (int i = 0; i < inputPdfs.Count; i++)
                {
                    using (PinnedPdfDocument src = new PinnedPdfDocument(inputPdfs[i]))
                    {
                        int ok = FPDF_ImportPages(dest, src.Handle, IntPtr.Zero, insertAt);
                        if (ok == 0)
                        {
                            throw new InvalidOperationException(
                                "Не удалось импортировать страницы из " + Path.GetFileName(inputPdfs[i]));
                        }
                        insertAt += src.PageCount;
                    }
                }
                SaveDocumentToFile(dest, outputPath);
                return true;
            }
            finally
            {
                FPDF_CloseDocument(dest);
            }
        }

        public static long CompressPdfLossless(string inputPdf, string outputPdf, Action<string> log)
        {
            PdfSafetyInfo safety = InspectRawPdfSafety(inputPdf);
            if (safety.HasDigitalSignature)
            {
                if (log != null) log("   [ПРОПУСК] PDF содержит электронную подпись (ЭЦП) — файл не изменяется.");
                return -1L;
            }
            if (safety.IsEncrypted)
            {
                if (log != null) log("   [ПРОПУСК] PDF зашифрован/защищён — файл не изменяется.");
                return -2L;
            }

            long origSize = new FileInfo(inputPdf).Length;
            string tmpOut = outputPdf + ".cmp_" + Guid.NewGuid().ToString("N");
            try
            {
                using (PinnedPdfDocument doc = new PinnedPdfDocument(inputPdf))
                {
                    SaveDocumentToFile(doc.Handle, tmpOut);
                }
                long newSize = new FileInfo(tmpOut).Length;
                if (newSize > 0 && newSize < origSize)
                {
                    AtomicFile.ReplaceFile(tmpOut, outputPdf);
                    return newSize;
                }
                AtomicFile.TryDelete(tmpOut);
                File.Copy(inputPdf, outputPdf, true);
                return origSize;
            }
            finally
            {
                AtomicFile.TryDelete(tmpOut);
            }
        }
    }
}
