using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;

namespace ConverterUnified
{
    /// <summary>
    /// Обёртка над Google Chrome PDFium (pdfium.dll) через P/Invoke:
    ///   • поддерживает встроенный сжатый ресурс pdfium.dll.deflate (один ~4 МБ .exe)
    ///     или pdfium.dll рядом с .exe;
    ///   • загружает pdfium.dll ТОЛЬКО из доверенных папок (папка приложения / пользовательский
    ///     кэш извлечённого ресурса) с контролем целостности SHA-256 — защита от DLL Hijacking;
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
        // PDFium не потокобезопасен на уровне одного процесса — защищаем вызовы DLL мьютексом,
        // оставляя GDI+ ScanEffects, Tesseract OCR и дисковый I/O полностью параллельными.
        private static readonly object PdfiumLock = new object();
        private static bool _checked;
        private static bool _available;
        private static string _loadedPath = string.Empty;
        private static string _lastError = string.Empty;
        private static IntPtr _moduleHandle = IntPtr.Zero;
        private static string _expectedSha256; // null — ресурс не читался; "" — ресурса нет (контроль суммы не применяется)
        private static bool _hashMismatch;

        // Флаги безопасного поиска DLL (Windows 7+ с KB2533623 / Windows 8+ / 10 / 11).
        private const uint LoadLibrarySearchDllLoadDir = 0x00000100;
        private const uint LoadLibrarySearchSystem32 = 0x00000400;

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr LoadLibraryW(string lpLibFileName);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr LoadLibraryExW(string lpLibFileName, IntPtr hFile, uint dwFlags);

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
        private static extern uint FPDFText_GetUnicode(IntPtr textPage, int index);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern int FPDFText_GetCharBox(IntPtr textPage, int index, out double left, out double right, out double bottom, out double top);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern IntPtr FPDF_CreateNewDocument();

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl)]
        private static extern int FPDF_ImportPages(IntPtr destDoc, IntPtr srcDoc, IntPtr pageRange, int index);

        [DllImport("pdfium.dll", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Ansi, EntryPoint = "FPDF_ImportPages")]
        private static extern int FPDF_ImportPagesRange(IntPtr destDoc, IntPtr srcDoc, string pageRange, int index);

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

        /// <summary>
        /// Ужесточает поиск DLL процесса: текущий рабочий каталог исключается из стандартного
        /// порядка поиска (подбрасывание pdfium.dll в cwd/Downloads перестаёт работать).
        /// Вызывается ПЕРВЫМ в Main до любых P/Invoke к pdfium.dll.
        /// ВАЖНО: глобальный вызов SetDefaultDllDirectories здесь НЕ применяется — он ломает
        /// загрузку сборок .NET Framework (System.Web.Extensions -> FileLoadException
        /// "A procedure imported by ... could not be loaded", подтверждено Windows CI).
        /// Требование ТЗ закрывается альтернативой: загрузка pdfium.dll строго по полному
        /// пути из доверенной папки через LoadLibraryExW + контроль SHA-256 (см. FindOrExtractPdfium).
        /// </summary>
        public static void HardenDllSearchPath()
        {
            try
            {
                // Пустая строка убирает текущий каталог из порядка поиска DLL (символически:
                // Set Default Dll Directories не нужен — защита обеспечивается полным путём загрузки).
                SetDllDirectoryW(string.Empty);
            }
            catch (EntryPointNotFoundException)
            {
            }
            catch (DllNotFoundException)
            {
            }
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
                        _lastError = _hashMismatch
                            ? "Контрольная сумма pdfium.dll не совпала с эталонной (файл повреждён или подменён)."
                            : "Файл pdfium.dll не найден в папке программы и не встроен в .exe.";
                        _available = false;
                        return;
                    }
                    // Загрузка только по полному пути из доверенной папки (папка приложения или
                    // пользовательский кэш извлечённого ресурса). Поиск по cwd/PATH не выполняется.
                    _moduleHandle = LoadLibraryExW(
                        candidate, IntPtr.Zero, LoadLibrarySearchDllLoadDir | LoadLibrarySearchSystem32);
                    if (_moduleHandle == IntPtr.Zero)
                    {
                        // Резервный путь для нестандартных сред: полный путь гарантирует загрузку именно этого файла.
                        _moduleHandle = LoadLibraryW(candidate);
                    }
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
            // Доверенные источники ТОЛЬКО: папка приложения (Program Files / папка портативной сборки)
            // либо извлечённый встроенный ресурс в пользовательский кэш. Поиск в текущем каталоге,
            // Downloads и переменной PATH запрещён — это векторы DLL Hijacking.
            string exeDir = AppDomain.CurrentDomain.BaseDirectory;
            string besideExe = Path.Combine(exeDir, "pdfium.dll");
            if (IsPlausiblePdfium(besideExe))
            {
                if (VerifyPdfiumCandidate(besideExe)) return besideExe;
            }

            string extracted = TryExtractEmbeddedPdfium();
            if (!string.IsNullOrEmpty(extracted))
            {
                return extracted;
            }

            return null;
        }

        private static bool IsPlausiblePdfium(string path)
        {
            try
            {
                return File.Exists(path) && new FileInfo(path).Length > 100000;
            }
            catch
            {
                return false;
            }
        }

        /// <summary>
        /// Контроль целостности pdfium.dll по эталонному SHA-256 (встраивается сборкой как ресурс
        /// pdfium.dll.sha256). Если ресурс отсутствует (старые сборки) — проверка не применяется.
        /// </summary>
        private static bool VerifyPdfiumCandidate(string path)
        {
            string expected = TryGetExpectedPdfiumSha256();
            if (string.IsNullOrEmpty(expected)) return true;
            try
            {
                string actual = ComputeFileSha256(path);
                if (string.Equals(actual, expected, StringComparison.OrdinalIgnoreCase)) return true;
                _hashMismatch = true;
                return false;
            }
            catch
            {
                _hashMismatch = true;
                return false;
            }
        }

        private static string TryGetExpectedPdfiumSha256()
        {
            if (_expectedSha256 != null)
            {
                return _expectedSha256.Length == 0 ? null : _expectedSha256;
            }
            _expectedSha256 = string.Empty;
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                Stream resStream = asm.GetManifestResourceStream("pdfium.dll.sha256");
                if (resStream != null)
                {
                    using (resStream)
                    using (StreamReader reader = new StreamReader(resStream, Encoding.ASCII))
                    {
                        string text = reader.ReadToEnd();
                        if (text != null) text = text.Trim();
                        if (IsSha256Hex(text))
                        {
                            _expectedSha256 = text.ToLowerInvariant();
                        }
                    }
                }
            }
            catch
            {
            }
            return _expectedSha256.Length == 0 ? null : _expectedSha256;
        }

        private static bool IsSha256Hex(string value)
        {
            if (string.IsNullOrEmpty(value) || value.Length != 64) return false;
            for (int i = 0; i < value.Length; i++)
            {
                char c = value[i];
                bool hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
                if (!hex) return false;
            }
            return true;
        }

        private static string ComputeFileSha256(string path)
        {
            using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(fs);
                StringBuilder sb = new StringBuilder(hash.Length * 2);
                for (int i = 0; i < hash.Length; i++)
                {
                    sb.Append(hash[i].ToString("x2", CultureInfo.InvariantCulture));
                }
                return sb.ToString();
            }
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
                    // Кэш в %LOCALAPPDATA% доступен на запись пользователю — проверяем контрольную сумму.
                    if (VerifyPdfiumCandidate(target)) return target;
                    AtomicFile.TryDelete(target);
                    AtomicFile.TryDelete(marker);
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
                    if (!VerifyPdfiumCandidate(tmp))
                    {
                        AtomicFile.TryDelete(tmp);
                        return null;
                    }
                    AtomicFile.ReplaceFile(tmp, target);
                    File.WriteAllText(marker, AppConstants.Version);
                    return target;
                }
                catch
                {
                    AtomicFile.TryDelete(tmp);
                    if (File.Exists(target) && new FileInfo(target).Length > 1000000 && VerifyPdfiumCandidate(target))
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

        private const long MaxRenderPixels = 40000000L; // ~160 МБ макс. BGRA-буфер (> A4@600 DPI; защита от OOM)
        private static readonly byte[] TokEncrypt = Encoding.ASCII.GetBytes("/Encrypt");
        private static readonly byte[] TokByteRange = Encoding.ASCII.GetBytes("/ByteRange");
        private static readonly byte[] TokPkcs7 = Encoding.ASCII.GetBytes("/adbe.pkcs7");
        private static readonly byte[] TokCades = Encoding.ASCII.GetBytes("/etsi.cades");
        private static readonly byte[] TokSig = Encoding.ASCII.GetBytes("/Sig");

        private static bool ContainsBytes(byte[] haystack, int len, byte[] needle, bool ignoreCase)
        {
            int nLen = needle.Length;
            if (nLen == 0 || len < nLen) return false;
            int limit = len - nLen;
            byte first = needle[0];
            for (int i = 0; i <= limit; i++)
            {
                byte b = haystack[i];
                if (ignoreCase && b >= (byte)'A' && b <= (byte)'Z') b = (byte)(b + 32);
                if (b != first) continue;
                bool match = true;
                for (int j = 1; j < nLen; j++)
                {
                    byte bj = haystack[i + j];
                    if (ignoreCase && bj >= (byte)'A' && bj <= (byte)'Z') bj = (byte)(bj + 32);
                    if (bj != needle[j])
                    {
                        match = false;
                        break;
                    }
                }
                if (match) return true;
            }
            return false;
        }

        /// <summary>
        /// Потоковая проверка PDF на шифрование (/Encrypt) и ЭЦП (/ByteRange + маркер подписи)
        /// с фиксированным буфером 256 КБ (~O(1) ОЗУ даже для файлов > 1 ГБ).
        /// </summary>
        public static PdfSafetyInfo InspectRawPdfSafety(string pdfPath)
        {
            PdfSafetyInfo info = new PdfSafetyInfo();
            const int chunkSize = 262144;
            const int overlap = 64;
            byte[] buf = new byte[chunkSize + overlap];
            bool hasByteRange = false;
            bool hasSigMarker = false;
            int carry = 0;

            using (FileStream fs = new FileStream(pdfPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 65536, FileOptions.SequentialScan))
            {
                while (true)
                {
                    int read = fs.Read(buf, carry, chunkSize);
                    if (read <= 0) break;
                    int total = carry + read;

                    if (!info.IsEncrypted && ContainsBytes(buf, total, TokEncrypt, false))
                    {
                        info.IsEncrypted = true;
                    }
                    if (!hasByteRange && ContainsBytes(buf, total, TokByteRange, false))
                    {
                        hasByteRange = true;
                    }
                    if (!hasSigMarker &&
                        (ContainsBytes(buf, total, TokPkcs7, true) ||
                         ContainsBytes(buf, total, TokCades, true) ||
                         ContainsBytes(buf, total, TokSig, false)))
                    {
                        hasSigMarker = true;
                    }
                    if (info.IsEncrypted && hasByteRange && hasSigMarker)
                    {
                        break;
                    }

                    carry = Math.Min(overlap, total);
                    Buffer.BlockCopy(buf, total - carry, buf, 0, carry);
                }
            }

            info.HasDigitalSignature = hasByteRange && hasSigMarker;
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

        public static List<List<OfficeGlyph>> ExtractOfficeGlyphs(string pdfPath, Func<bool> cancelled)
        {
            if (InspectRawPdfSafety(pdfPath).IsEncrypted)
                throw new UnauthorizedAccessException("Зашифрованный PDF не поддерживается");
            List<List<OfficeGlyph>> result = new List<List<OfficeGlyph>>();
            lock (PdfiumLock)
            using (PinnedPdfDocument doc = new PinnedPdfDocument(pdfPath))
            {
                if (doc.PageCount < 1) throw new InvalidOperationException("PDF не содержит страниц");
                for (int pageIndex = 0; pageIndex < doc.PageCount; pageIndex++)
                {
                    if (cancelled()) throw new OperationCanceledException();
                    IntPtr page = FPDF_LoadPage(doc.Handle, pageIndex);
                    if (page == IntPtr.Zero) throw new InvalidOperationException("Не удалось открыть страницу PDF");
                    try
                    {
                        IntPtr textPage = FPDFText_LoadPage(page);
                        if (textPage == IntPtr.Zero) throw new InvalidOperationException("Не удалось прочитать текст PDF");
                        try
                        {
                            int count = FPDFText_CountChars(textPage);
                            List<OfficeGlyph> glyphs = new List<OfficeGlyph>();
                            for (int i = 0; i < count; i++)
                            {
                                if ((i & 255) == 0 && cancelled()) throw new OperationCanceledException();
                                uint c = FPDFText_GetUnicode(textPage, i);
                                if (c <= 32 || c > 0x10ffff || (c >= 0xd800 && c <= 0xdfff)) continue;
                                double left, right, bottom, top;
                                if (FPDFText_GetCharBox(textPage, i, out left, out right, out bottom, out top) == 0) continue;
                                if (double.IsNaN(left) || double.IsNaN(top) || double.IsInfinity(left) || double.IsInfinity(top)) continue;
                                glyphs.Add(new OfficeGlyph { X = left, Right = right, Y = top, Height = Math.Abs(top - bottom), Text = char.ConvertFromUtf32((int)c) });
                            }
                            result.Add(glyphs);
                        }
                        finally { FPDFText_ClosePage(textPage); }
                    }
                    finally { FPDF_ClosePage(page); }
                }
            }
            return result;
        }

        public static string AssessOfficePdf(string pdfPath)
        {
            if (InspectRawPdfSafety(pdfPath).IsEncrypted) return "Защищённый PDF: анализ недоступен";
            lock (PdfiumLock)
            using (PinnedPdfDocument doc = new PinnedPdfDocument(pdfPath))
            {
                if (doc.PageCount <= 0) return "Пустой PDF";
                SortedSet<int> indices = new SortedSet<int>();
                indices.Add(0); indices.Add((doc.PageCount - 1) / 2); indices.Add(doc.PageCount - 1);
                int text = 0;
                foreach (int index in indices)
                {
                    IntPtr page = FPDF_LoadPage(doc.Handle, index);
                    if (page == IntPtr.Zero) throw new InvalidOperationException("Ошибка чтения страницы");
                    try
                    {
                        IntPtr textPage = FPDFText_LoadPage(page);
                        if (textPage == IntPtr.Zero) throw new InvalidOperationException("Ошибка чтения текста");
                        try { if (FPDFText_CountChars(textPage) > 0) text++; }
                        finally { FPDFText_ClosePage(textPage); }
                    }
                    finally { FPDF_ClosePage(page); }
                }
                string kind = text == indices.Count ? "найден текстовый слой" : text == 0 ? "текст не найден, возможно скан (OCR)" : "есть страницы без текста (OCR)";
                return string.Format("{0}; проверено {1} из {2} стр. Смешанное содержимое возможно; вероятность и качество OCR неизвестны.", kind, indices.Count, doc.PageCount);
            }
        }

        public static List<string> ExtractTextPages(string pdfPath)
        {
            List<string> pages = new List<string>();
            lock (PdfiumLock)
            {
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
            }
            return pages;
        }

        public static int GetPageCount(string pdfPath)
        {
            lock (PdfiumLock)
            {
                using (PinnedPdfDocument doc = new PinnedPdfDocument(pdfPath))
                {
                    return doc.PageCount;
                }
            }
        }

        /// <summary>
        /// Быстрое снятие метрик PDF (число страниц, средняя плотность текста и формат листа
        /// относительно A4 по выборке до 3 страниц: первая, средняя, последняя). Не рендерит растр.
        /// </summary>
        public static bool ProbePdfMetrics(
            string pdfPath,
            out int pageCount,
            out double avgChars,
            out double areaRatio)
        {
            pageCount = 1;
            avgChars = 1600.0;
            areaRatio = 1.0;
            if (!IsAvailable()) return false;
            try
            {
                lock (PdfiumLock)
                {
                    using (PinnedPdfDocument doc = new PinnedPdfDocument(pdfPath))
                    {
                        pageCount = Math.Max(1, doc.PageCount);
                        int[] rawIdxs = new int[] { 0, pageCount / 2, pageCount - 1 };
                        List<int> idxs = new List<int>(3);
                        for (int k = 0; k < rawIdxs.Length; k++)
                        {
                            int ix = rawIdxs[k];
                            if (ix >= 0 && ix < doc.PageCount && !idxs.Contains(ix))
                            {
                                idxs.Add(ix);
                            }
                        }
                        if (idxs.Count == 0) return true;

                        double sumChars = 0.0;
                        double sumArea = 0.0;
                        int sampled = 0;
                        for (int k = 0; k < idxs.Count; k++)
                        {
                            IntPtr page = FPDF_LoadPage(doc.Handle, idxs[k]);
                            if (page == IntPtr.Zero) continue;
                            try
                            {
                                double wPt = FPDF_GetPageWidth(page);
                                double hPt = FPDF_GetPageHeight(page);
                                if (wPt <= 0) wPt = 595.0;
                                if (hPt <= 0) hPt = 842.0;
                                double ratio = (wPt * hPt) / (595.0 * 842.0);
                                if (ratio < 0.15) ratio = 0.15;
                                if (ratio > 8.0) ratio = 8.0;
                                sumArea += ratio;

                                int ch = 0;
                                IntPtr tp = FPDFText_LoadPage(page);
                                if (tp != IntPtr.Zero)
                                {
                                    try
                                    {
                                        int rawCnt = FPDFText_CountChars(tp);
                                        // ~16% символов в текстовом слое PDF — пробелы/переносы
                                        ch = rawCnt > 0 ? (int)Math.Round(rawCnt * 0.84) : 0;
                                    }
                                    finally
                                    {
                                        FPDFText_ClosePage(tp);
                                    }
                                }
                                sumChars += ch;
                                sampled++;
                            }
                            finally
                            {
                                FPDF_ClosePage(page);
                            }
                        }
                        if (sampled > 0)
                        {
                            avgChars = sumChars / sampled;
                            areaRatio = sumArea / sampled;
                        }
                        return true;
                    }
                }
            }
            catch
            {
                return false;
            }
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
            RenderPdfPages(pdfPath, dpi, pageFilter, onPageRendered, MaxRenderPixels);
        }

        public static void RenderPdfPages(
            string pdfPath, int dpi, Func<int, bool> pageFilter,
            Func<int, int, Bitmap, double, double, bool> onPageRendered, long maxPixels)
        {
            int safeDpi = Math.Max(48, Math.Min(600, dpi));
            double scale = safeDpi / 72.0;
            maxPixels = Math.Max(1, Math.Min(MaxRenderPixels, maxPixels));

            PinnedPdfDocument doc = null;
            try
            {
                int pageCount;
                lock (PdfiumLock)
                {
                    doc = new PinnedPdfDocument(pdfPath);
                    pageCount = doc.PageCount;
                }

                for (int i = 0; i < pageCount; i++)
                {
                    if (pageFilter != null && !pageFilter(i)) continue;

                    Bitmap renderedBmp = null;
                    double wPt = 595.0;
                    double hPt = 842.0;
                    lock (PdfiumLock)
                    {
                        IntPtr page = FPDF_LoadPage(doc.Handle, i);
                        if (page == IntPtr.Zero) continue;
                        try
                        {
                            wPt = FPDF_GetPageWidth(page);
                            hPt = FPDF_GetPageHeight(page);
                            if (wPt <= 0) wPt = 595.0;
                            if (hPt <= 0) hPt = 842.0;

                            double pageScale = scale;
                            double estPixels = (wPt * pageScale) * (hPt * pageScale);
                            if (estPixels > maxPixels && estPixels > 0.0)
                            {
                                pageScale *= Math.Sqrt(maxPixels / estPixels);
                            }
                            int pxW = Math.Max(1, (int)Math.Round(wPt * pageScale));
                            int pxH = Math.Max(1, (int)Math.Round(hPt * pageScale));

                            renderedBmp = new Bitmap(pxW, pxH, PixelFormat.Format32bppArgb);
                            try
                            {
                                Rectangle rect = new Rectangle(0, 0, pxW, pxH);
                                BitmapData bd = renderedBmp.LockBits(rect, ImageLockMode.WriteOnly, PixelFormat.Format32bppArgb);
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
                                    renderedBmp.UnlockBits(bd);
                                }
                            }
                            catch
                            {
                                renderedBmp.Dispose();
                                throw;
                            }
                        }
                        finally
                        {
                            FPDF_ClosePage(page);
                        }
                    }

                    // Вне PdfiumLock: GDI+ ScanEffects, Tesseract OCR и запись на диск идут параллельно
                    using (renderedBmp)
                    {
                        bool keepGoing = onPageRendered(i, pageCount, renderedBmp, wPt, hPt);
                        if (!keepGoing) break;
                    }
                }
            }
            finally
            {
                if (doc != null)
                {
                    lock (PdfiumLock)
                    {
                        doc.Dispose();
                    }
                }
            }
        }

        /// <summary>
        /// Потоковая растеризация PDF сразу в StreamingPdfWriter (~O(1) потребления ОЗУ
        /// даже для документов на 500–5000 страниц). Возвращает число записанных страниц.
        /// </summary>
        public static int RasterizePdfIntoWriter(
            string pdfPath,
            StreamingPdfWriter writer,
            int dpi,
            double intensity,
            int quality,
            bool grayscale,
            double maxRotateDeg,
            string pageRangeSpec,
            string stampText,
            Func<bool> isCancelled,
            Action waitIfPaused,
            Action<int, int> onPageProgress)
        {
            int totalPages = GetPageCount(pdfPath);
            HashSet<int> selected = RuntimeProfile.ParsePageRange(pageRangeSpec, totalPages);
            if (selected != null && selected.Count == 0)
            {
                throw new InvalidOperationException(
                    string.Format("Диапазон страниц '{0}' не попадает в документ ({1} стр.).", pageRangeSpec, totalPages));
            }

            Random rng = new Random(Guid.NewGuid().GetHashCode());
            int written = 0;
            Func<int, bool> filter = selected != null
                ? (Func<int, bool>)delegate(int idx) { return selected.Contains(idx); }
                : null;

            RenderPdfPages(pdfPath, dpi, filter, delegate(int index, int total, Bitmap bmp, double wPt, double hPt)
            {
                if (waitIfPaused != null) waitIfPaused();
                if (isCancelled != null && isCancelled()) return false;
                byte[] jpg = ScanEffects.ProcessPageToJpeg(
                    bmp, intensity, quality, grayscale, maxRotateDeg, rng, stampText);
                writer.AddJpegPage(jpg, bmp.Width, bmp.Height, wPt, hPt, grayscale);
                written++;
                if (onPageProgress != null) onPageProgress(written, selected != null ? selected.Count : total);
                return true;
            });

            return written;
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
                byte[] jpg = ScanEffects.ProcessPageToJpeg(bmp, intensity, quality, grayscale, maxRotateDeg, rng, null);
                PdfJpegPage p = new PdfJpegPage();
                p.JpegBytes = jpg;
                p.PixelWidth = bmp.Width;
                p.PixelHeight = bmp.Height;
                p.PageWidthPt = wPt;
                p.PageHeightPt = hPt;
                p.IsGrayscale = grayscale;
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
                using (FileStream fs = new FileStream(tempPath, FileMode.Create, FileAccess.Write, FileShare.None, 131072))
                {
                    byte[] chunk = new byte[65536];
                    WriteBlockCallback cb = delegate(IntPtr pThis, IntPtr pData, uint size)
                    {
                        if (size == 0) return 1;
                        int len = checked((int)size);
                        if (len > chunk.Length)
                        {
                            chunk = new byte[len];
                        }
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

        public static int MergePdfsLossless(
            IList<string> inputPdfs,
            string outputPath,
            Func<bool> isCancelled,
            Action<int, int> onFileProgress)
        {
            RequireAvailable();
            lock (PdfiumLock)
            {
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
                        if (isCancelled != null && isCancelled()) return 0;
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
                        if (onFileProgress != null) onFileProgress(i + 1, inputPdfs.Count);
                    }
                    if (insertAt == 0)
                    {
                        throw new InvalidOperationException("В объединяемых PDF нет страниц.");
                    }
                    SaveDocumentToFile(dest, outputPath);
                    return insertAt;
                }
                finally
                {
                    FPDF_CloseDocument(dest);
                }
            }
        }

        public static bool MergePdfsLossless(IList<string> inputPdfs, string outputPath)
        {
            return MergePdfsLossless(inputPdfs, outputPath, null, null) > 0;
        }

        public static List<string> SplitPdfLossless(
            string inputPdf,
            string outputDir,
            int pagesPerChunk,
            string pageRangeSpec,
            bool noOverwrite,
            Func<bool> isCancelled)
        {
            RequireAvailable();
            int chunk = Math.Max(1, pagesPerChunk);
            string stem = Path.GetFileNameWithoutExtension(inputPdf);
            if (!Directory.Exists(outputDir)) Directory.CreateDirectory(outputDir);
            List<string> outputs = new List<string>();

            lock (PdfiumLock)
            {
                using (PinnedPdfDocument src = new PinnedPdfDocument(inputPdf))
                {
                    int total = src.PageCount;
                    if (total == 0)
                    {
                        throw new InvalidOperationException("PDF не содержит страниц: " + Path.GetFileName(inputPdf));
                    }
                    HashSet<int> selectedSet = RuntimeProfile.ParsePageRange(pageRangeSpec, total);
                    List<int> pages1Based = new List<int>();
                    for (int i = 0; i < total; i++)
                    {
                        if (selectedSet == null || selectedSet.Contains(i))
                        {
                            pages1Based.Add(i + 1);
                        }
                    }
                    if (pages1Based.Count == 0)
                    {
                        throw new InvalidOperationException(
                            string.Format("Диапазон страниц '{0}' пуст для документа ({1} стр.).", pageRangeSpec, total));
                    }

                    int digits = Math.Max(2, total.ToString().Length);
                    string fmt = "D" + digits;

                    for (int pos = 0; pos < pages1Based.Count; pos += chunk)
                    {
                        if (isCancelled != null && isCancelled()) break;
                        int endPos = Math.Min(pages1Based.Count, pos + chunk);
                        StringBuilder rangeSb = new StringBuilder();
                        for (int k = pos; k < endPos; k++)
                        {
                            if (k > pos) rangeSb.Append(',');
                            rangeSb.Append(pages1Based[k]);
                        }
                        int firstPage = pages1Based[pos];
                        int lastPage = pages1Based[endPos - 1];
                        string suffix = firstPage == lastPage
                            ? string.Format("_стр_{0}", firstPage.ToString(fmt))
                            : string.Format("_стр_{0}-{1}", firstPage.ToString(fmt), lastPage.ToString(fmt));
                        string outFile = AtomicFile.MakeUniquePathIfNeeded(
                            Path.Combine(outputDir, stem + suffix + ".pdf"), noOverwrite);

                        IntPtr part = FPDF_CreateNewDocument();
                        if (part == IntPtr.Zero)
                        {
                            throw new InvalidOperationException("PDFium не смог создать выходной PDF.");
                        }
                        try
                        {
                            int ok = FPDF_ImportPagesRange(part, src.Handle, rangeSb.ToString(), 0);
                            if (ok == 0)
                            {
                                throw new InvalidOperationException("Не удалось извлечь страницы " + rangeSb.ToString());
                            }
                            SaveDocumentToFile(part, outFile);
                            outputs.Add(outFile);
                        }
                        finally
                        {
                            FPDF_CloseDocument(part);
                        }
                    }
                }
            }
            return outputs;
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
                lock (PdfiumLock)
                {
                    using (PinnedPdfDocument doc = new PinnedPdfDocument(inputPdf))
                    {
                        SaveDocumentToFile(doc.Handle, tmpOut);
                    }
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
