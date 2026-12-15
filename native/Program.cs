using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

namespace ConverterUnified
{
    internal static class Program
    {
        private const int AttachParentProcess = -1;
        private const int StdOutputHandle = -11;
        private const int StdErrorHandle = -12;
        private const uint FileTypeDisk = 0x0001;
        private const uint FileTypePipe = 0x0003;

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AttachConsole(int dwProcessId);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr GetStdHandle(int nStdHandle);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint GetFileType(IntPtr hFile);

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        private static readonly HashSet<string> CliFlags = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "-h", "--help", "-v", "--version", "--check", "--gui-smoke", "--auto",
            "--mode", "-m", "--word-mode", "--preset", "--dpi", "--quality", "--intensity",
            "--color", "--grayscale", "--rotate", "--pages", "--stamp", "--split-every",
            "--ocr-dpi", "--ocr-lang", "--force-ocr", "--output", "-o", "--keep-tree",
            "--no-overwrite", "--no-cache", "--recursive", "-r", "--merge-name",
            "--threads", "-j", "--report", "--estimate", "--image-format", "--image-quality",
            "--image-max-side", "--image-percent", "--image-width", "--image-height",
            "--image-name-template", "--image-start-number", "--image-dpi",
            "--image-watermark-text", "--image-watermark-file", "--image-watermark-position",
            "--image-watermark-opacity", "--image-watermark-scale",
            "--install-sendto", "--remove-sendto"
        };

        [STAThread]
        public static int Main(string[] args)
        {
            if (args.Length == 1 && args[0] == WordProcessSupervisor.WorkerFlag)
                return WordProcessSupervisor.RunWorker();
            // Первым делом: безопасный поиск DLL, очистка временных файлов, журнал ошибок.
            AppSupport.Init();
            TryEnableDpiAwareness();

            bool forceGui = false;
            bool isCli = DecideIsCli(args, out forceGui);

            if (!RuntimeProfile.EnsureVerified())
            {
                const string errMsg = "Ошибка целостности сборки (код E-SIG). " +
                    "Метаданные разработчика повреждены или изменены. Работа программы остановлена.";
                if (isCli && !forceGui)
                {
                    PrepareConsoleOutput();
                    Console.Error.WriteLine(errMsg);
                }
                else
                {
                    Application.EnableVisualStyles();
                    MessageBox.Show(errMsg, AppConstants.AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                return RuntimeProfile.IntegrityExitCode;
            }

            if (args.Length == 1 && args[0] == "--self-test-word-supervisor")
            {
                PrepareConsoleOutput();
                return WordProcessSupervisor.SelfTest();
            }

            if (!isCli || forceGui)
            {
                List<string> paths = new List<string>();
                for (int i = 0; i < args.Length; i++)
                {
                    if (string.Equals(args[i], "--gui", StringComparison.OrdinalIgnoreCase)) continue;
                    paths.Add(args[i]);
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (MainForm form = new MainForm(paths))
                {
                    Application.Run(form);
                }
                return 0;
            }

            PrepareConsoleOutput();
            return RunCli(args);
        }

        private static bool DecideIsCli(string[] args, out bool forceGui)
        {
            forceGui = false;
            if (args == null || args.Length == 0) return false;
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (string.Equals(a, "--gui", StringComparison.OrdinalIgnoreCase))
                {
                    forceGui = true;
                    return false;
                }
                if (string.Equals(a, "--gui-smoke", StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
                if (a.StartsWith("-", StringComparison.Ordinal))
                {
                    if (File.Exists(a) || Directory.Exists(a)) continue;
                    string key = a;
                    int eq = key.IndexOf('=');
                    if (eq > 0) key = key.Substring(0, eq);
                    if (CliFlags.Contains(key) || a.StartsWith("--", StringComparison.Ordinal))
                    {
                        return true;
                    }
                }
            }
            return false;
        }

        private static void PrepareConsoleOutput()
        {
            try
            {
                IntPtr hOut = GetStdHandle(StdOutputHandle);
                uint outType = hOut != IntPtr.Zero && hOut != new IntPtr(-1) ? GetFileType(hOut) : 0;
                bool redirected = (outType == FileTypePipe || outType == FileTypeDisk);
                if (!redirected)
                {
                    AttachConsole(AttachParentProcess);
                    try
                    {
                        Console.OutputEncoding = new UTF8Encoding(false);
                    }
                    catch
                    {
                    }
                }
                else
                {
                    Stream stdoutStream = Console.OpenStandardOutput();
                    if (stdoutStream != Stream.Null)
                    {
                        StreamWriter sw = new StreamWriter(stdoutStream, new UTF8Encoding(false));
                        sw.AutoFlush = true;
                        Console.SetOut(sw);
                    }
                    IntPtr hErr = GetStdHandle(StdErrorHandle);
                    uint errType = hErr != IntPtr.Zero && hErr != new IntPtr(-1) ? GetFileType(hErr) : 0;
                    if (errType == FileTypePipe || errType == FileTypeDisk)
                    {
                        Stream stderrStream = Console.OpenStandardError();
                        if (stderrStream != Stream.Null)
                        {
                            StreamWriter ew = new StreamWriter(stderrStream, new UTF8Encoding(false));
                            ew.AutoFlush = true;
                            Console.SetError(ew);
                        }
                    }
                }
            }
            catch
            {
            }
        }

        private static int RunCli(string[] rawArgs)
        {
            List<string> expanded = new List<string>();
            for (int k = 0; k < rawArgs.Length; k++)
            {
                string r = rawArgs[k];
                if (r.StartsWith("--", StringComparison.Ordinal) && r.IndexOf('=') > 2)
                {
                    int eq = r.IndexOf('=');
                    expanded.Add(r.Substring(0, eq));
                    expanded.Add(r.Substring(eq + 1));
                }
                else
                {
                    expanded.Add(r);
                }
            }
            string[] args = expanded.ToArray();

            BatchOptions opts = new BatchOptions();
            List<string> inputs = new List<string>();
            bool estimateOnly = false;

            try
            {
                for (int i = 0; i < args.Length; i++)
                {
                    string a = args[i];
                    if (a == "-v" || a == "--version")
                    {
                        Console.WriteLine(string.Format("{0} {1} (native) — {2} ({3}, {4})",
                            AppConstants.AppName, AppConstants.Version,
                            RuntimeProfile.OwnerName, RuntimeProfile.SiteUrl, RuntimeProfile.ReleaseYear));
                        return 0;
                    }
                    if (a == "-h" || a == "--help")
                    {
                        PrintHelp();
                        return 0;
                    }
                    if (a == "--check")
                    {
                        Console.Write(BatchProcessor.BuildEnvironmentReport());
                        return 0;
                    }
                    if (a == "--gui-smoke")
                    {
                        return RunGuiSmoke();
                    }
                    if (a == "--install-sendto")
                    {
                        string linkPath = SendToHelper.Install(Application.ExecutablePath);
                        Console.WriteLine("SENDTO_INSTALLED " + linkPath);
                        return 0;
                    }
                    if (a == "--remove-sendto")
                    {
                        string linkPath;
                        bool removed = SendToHelper.Remove(out linkPath);
                        Console.WriteLine((removed ? "SENDTO_REMOVED " : "SENDTO_ABSENT ") + linkPath);
                        return 0;
                    }
                    if (a == "--auto")
                    {
                        opts.AutoMode = true;
                        continue;
                    }
                    if (a == "--mode" || a == "-m")
                    {
                        opts.Mode = RequireValue(args, ref i, a).ToLowerInvariant();
                        continue;
                    }
                    if (a == "--word-mode")
                    {
                        opts.WordMode = RequireValue(args, ref i, a).ToLowerInvariant();
                        continue;
                    }
                    if (a == "--preset")
                    {
                        string pid = RequireValue(args, ref i, a);
                        ScanPreset preset = RuntimeProfile.FindPreset(pid);
                        if (preset == null)
                        {
                            throw new ArgumentException("Неизвестный пресет: " + pid + " (доступны: economy, standard, high, color, ocr)");
                        }
                        opts.ApplyPreset(preset);
                        continue;
                    }
                    if (a == "--dpi")
                    {
                        opts.Dpi = ParseInt(RequireValue(args, ref i, a), opts.Dpi);
                        continue;
                    }
                    if (a == "--quality")
                    {
                        opts.Quality = ParseInt(RequireValue(args, ref i, a), opts.Quality);
                        continue;
                    }
                    if (a == "--image-format")
                    {
                        opts.ImageFormat = RequireValue(args, ref i, a).ToLowerInvariant();
                        if (opts.ImageFormat == "jpg") opts.ImageFormat = "jpeg";
                        if (opts.ImageFormat != "jpeg" && opts.ImageFormat != "png")
                            throw new ArgumentException("--image-format должен быть jpeg или png");
                        continue;
                    }
                    if (a == "--image-quality")
                    {
                        opts.ImageQuality = ParseInt(RequireValue(args, ref i, a), opts.ImageQuality);
                        if (opts.ImageQuality < 1 || opts.ImageQuality > 100)
                            throw new ArgumentException("--image-quality должен быть от 1 до 100");
                        continue;
                    }
                    if (a == "--image-max-side")
                    {
                        opts.ImageMaxSide = ParseInt(RequireValue(args, ref i, a), 0);
                        if (opts.ImageMaxSide < 1)
                            throw new ArgumentException("--image-max-side должен быть больше нуля");
                        continue;
                    }
                    if (a == "--image-percent")
                    {
                        opts.ImagePercent = ParseInt(RequireValue(args, ref i, a), 0);
                        if (opts.ImagePercent < 1 || opts.ImagePercent > 100)
                            throw new ArgumentException("--image-percent должен быть от 1 до 100");
                        continue;
                    }
                    if (a == "--image-width")
                    {
                        opts.ImageWidth = ParseInt(RequireValue(args, ref i, a), 0);
                        if (opts.ImageWidth < 1)
                            throw new ArgumentException("--image-width должен быть больше нуля");
                        continue;
                    }
                    if (a == "--image-height")
                    {
                        opts.ImageHeight = ParseInt(RequireValue(args, ref i, a), 0);
                        if (opts.ImageHeight < 1)
                            throw new ArgumentException("--image-height должен быть больше нуля");
                        continue;
                    }
                    if (a == "--image-name-template")
                    {
                        string tpl = RequireValue(args, ref i, a);
                        if (tpl.Trim().Length == 0)
                            throw new ArgumentException("--image-name-template не может быть пустым");
                        opts.ImageNameTemplate = tpl;
                        continue;
                    }
                    if (a == "--image-start-number")
                    {
                        opts.ImageStartNumber = ParseInt(RequireValue(args, ref i, a), opts.ImageStartNumber);
                        if (opts.ImageStartNumber < 0)
                            throw new ArgumentException("--image-start-number не может быть отрицательным");
                        continue;
                    }
                    if (a == "--image-dpi")
                    {
                        opts.ImageDpi = ParseInt(RequireValue(args, ref i, a), 0);
                        if (opts.ImageDpi != 0 && (opts.ImageDpi < 24 || opts.ImageDpi > 1200))
                            throw new ArgumentException("--image-dpi должен быть от 24 до 1200");
                        continue;
                    }
                    if (a == "--image-watermark-text")
                    {
                        opts.ImageWatermarkText = RequireValue(args, ref i, a);
                        continue;
                    }
                    if (a == "--image-watermark-file")
                    {
                        string wmFile = RequireValue(args, ref i, a);
                        if (!File.Exists(wmFile))
                            throw new ArgumentException("--image-watermark-file не найден: " + wmFile);
                        opts.ImageWatermarkFile = wmFile;
                        continue;
                    }
                    if (a == "--image-watermark-position")
                    {
                        string pos = RequireValue(args, ref i, a).ToLowerInvariant();
                        if (pos != "tl" && pos != "tc" && pos != "tr" && pos != "ml" && pos != "mc" &&
                            pos != "mr" && pos != "bl" && pos != "bc" && pos != "br")
                            throw new ArgumentException("--image-watermark-position должен быть одним из tl, tc, tr, ml, mc, mr, bl, bc, br");
                        opts.ImageWatermarkPosition = pos;
                        continue;
                    }
                    if (a == "--image-watermark-opacity")
                    {
                        opts.ImageWatermarkOpacity = ParseInt(RequireValue(args, ref i, a), opts.ImageWatermarkOpacity);
                        if (opts.ImageWatermarkOpacity < 0 || opts.ImageWatermarkOpacity > 100)
                            throw new ArgumentException("--image-watermark-opacity должен быть от 0 до 100");
                        continue;
                    }
                    if (a == "--image-watermark-scale")
                    {
                        opts.ImageWatermarkScale = ParseInt(RequireValue(args, ref i, a), 0);
                        if (opts.ImageWatermarkScale < 0 || opts.ImageWatermarkScale > 100)
                            throw new ArgumentException("--image-watermark-scale должен быть от 0 до 100");
                        continue;
                    }
                    if (a == "--intensity")
                    {
                        opts.Intensity = ParseDouble(RequireValue(args, ref i, a), opts.Intensity);
                        continue;
                    }
                    if (a == "--color")
                    {
                        opts.Grayscale = false;
                        continue;
                    }
                    if (a == "--grayscale")
                    {
                        opts.Grayscale = true;
                        continue;
                    }
                    if (a == "--rotate")
                    {
                        opts.MaxRotateDeg = ParseDouble(RequireValue(args, ref i, a), opts.MaxRotateDeg);
                        continue;
                    }
                    if (a == "--pages")
                    {
                        opts.PageRange = RequireValue(args, ref i, a).Trim();
                        continue;
                    }
                    if (a == "--stamp")
                    {
                        opts.StampText = RequireValue(args, ref i, a).Trim();
                        continue;
                    }
                    if (a == "--split-every")
                    {
                        opts.SplitEvery = Math.Max(1, ParseInt(RequireValue(args, ref i, a), 1));
                        continue;
                    }
                    if (a == "--ocr-dpi")
                    {
                        opts.OcrDpi = ParseInt(RequireValue(args, ref i, a), opts.OcrDpi);
                        continue;
                    }
                    if (a == "--ocr-lang")
                    {
                        opts.OcrLang = RequireValue(args, ref i, a);
                        continue;
                    }
                    if (a == "--force-ocr")
                    {
                        opts.ForceOcr = true;
                        continue;
                    }
                    if (a == "--output" || a == "-o")
                    {
                        opts.OutputDir = RequireValue(args, ref i, a);
                        continue;
                    }
                    if (a == "--keep-tree")
                    {
                        opts.KeepTree = true;
                        continue;
                    }
                    if (a == "--no-overwrite")
                    {
                        opts.NoOverwrite = true;
                        continue;
                    }
                    if (a == "--no-cache")
                    {
                        opts.UseCache = false;
                        continue;
                    }
                    if (a == "--recursive" || a == "-r")
                    {
                        opts.Recursive = true;
                        continue;
                    }
                    if (a == "--merge-name")
                    {
                        opts.MergeName = RequireValue(args, ref i, a);
                        continue;
                    }
                    if (a == "--threads" || a == "-j")
                    {
                        opts.Threads = Math.Max(1, Math.Min(8, ParseInt(RequireValue(args, ref i, a), opts.Threads)));
                        continue;
                    }
                    if (a == "--report")
                    {
                        opts.ReportPath = RequireValue(args, ref i, a);
                        continue;
                    }
                    if (a == "--estimate")
                    {
                        estimateOnly = true;
                        continue;
                    }
                    inputs.Add(a);
                }
            }
            catch (ArgumentException ex)
            {
                Console.Error.WriteLine("Ошибка параметров: " + ex.Message);
                return 2;
            }

            int resizeKinds = 0;
            if (opts.ImageMaxSide > 0) resizeKinds++;
            if (opts.ImagePercent > 0) resizeKinds++;
            if (opts.ImageWidth > 0 || opts.ImageHeight > 0) resizeKinds++;
            if (resizeKinds > 1)
            {
                Console.Error.WriteLine("Ошибка параметров: укажите что-то одно из --image-max-side, --image-percent, --image-width/--image-height.");
                return 2;
            }

            if (estimateOnly)
            {
                List<FileItem> estItems = new List<FileItem>();
                if (inputs.Count > 0)
                {
                    int su, sg;
                    estItems = FileScanner.ScanPaths(inputs, opts.Recursive, true, out su, out sg);
                }
                SizeEstimate est = SizeEstimator.EstimateBatch(estItems, opts);
                Console.WriteLine(string.Format(
                    CultureInfo.InvariantCulture,
                    "ESTIMATE expected_bytes={0} min_bytes={1} max_bytes={2} pages={3} files={4} exact={5} | {6} ({7})",
                    est.ExpectedBytes, est.MinBytes, est.MaxBytes, est.TotalPages, est.FileCount,
                    est.ExactPages ? 1 : 0, est.Headline, est.Detail));
                return 0;
            }

            if (inputs.Count == 0)
            {
                Console.Error.WriteLine("Не указаны входные файлы или папки. Используйте --help для справки.");
                return 2;
            }

            int skippedUnsup;
            int skippedGen;
            List<FileItem> items = FileScanner.ScanPaths(
                inputs, opts.Recursive, true, out skippedUnsup, out skippedGen);
            if (items.Count == 0)
            {
                Console.Error.WriteLine("Поддерживаемые файлы не найдены.");
                return 1;
            }

            try
            {
                BatchStats stats = BatchProcessor.RunBatch(
                    items, opts, null, null,
                    delegate(string line) { Console.WriteLine(line); },
                    null, null);
                return stats.Failed > 0 ? 1 : 0;
            }
            catch (ProfileIntegrityException ex)
            {
                Console.Error.WriteLine(ex.Message);
                return RuntimeProfile.IntegrityExitCode;
            }
        }

        private static int RunGuiSmoke()
        {
            try
            {
                RuntimeProfile.RequireValid();
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (MainForm form = new MainForm(null))
                {
                    form.ShowInTaskbar = false;
                    form.WindowState = FormWindowState.Minimized;
                    form.CreateControl();
                    form.PerformLayout();
                    if (!form.VerifyBrandPresence())
                    {
                        Console.Error.WriteLine("GUI_SMOKE_FAIL: brand verification failed");
                        return RuntimeProfile.IntegrityExitCode;
                    }
                    string originalTheme = RoundedUiTheme.Mode;
                    try
                    {
                        string[] themeCycle = { "light", "dark", "light", "dark", "light" };
                        for (int i = 0; i < themeCycle.Length; i++)
                        {
                            RoundedUiTheme.SetMode(themeCycle[i]);
                            if (!form.VerifyThemeColorsForSmokeTest())
                            {
                                throw new InvalidOperationException(string.Format(
                                    "Theme palette was not fully propagated after switching to {0} (cycle {1}).",
                                    themeCycle[i], i + 1));
                            }
                        }
                    }
                    finally
                    {
                        RoundedUiTheme.SetMode(originalTheme);
                    }
                }
                Console.WriteLine("GUI_SMOKE_OK");
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("GUI_SMOKE_FAIL: " + ex);
                return 1;
            }
        }

        private static string RequireValue(string[] args, ref int index, string flag)
        {
            if (index + 1 >= args.Length)
            {
                throw new ArgumentException("Отсутствует значение для параметра " + flag);
            }
            index++;
            return args[index];
        }

        private static int ParseInt(string raw, int fallback)
        {
            int v;
            return int.TryParse(raw, NumberStyles.Integer, CultureInfo.InvariantCulture, out v) ? v : fallback;
        }

        private static double ParseDouble(string raw, double fallback)
        {
            double v;
            string norm = (raw ?? string.Empty).Replace(',', '.');
            return double.TryParse(norm, NumberStyles.Float, CultureInfo.InvariantCulture, out v) ? v : fallback;
        }

        private static void TryEnableDpiAwareness()
        {
            try
            {
                SetProcessDPIAware();
            }
            catch
            {
            }
        }

        private static void PrintHelp()
        {
            Console.WriteLine(string.Format("{0} v{1} (Native .NET Framework 4.8)", AppConstants.AppName, AppConstants.Version));
            Console.WriteLine(string.Format("Разработчик: {0} | {1} | {2}",
                RuntimeProfile.OwnerName, RuntimeProfile.SiteUrl, RuntimeProfile.ReleaseYear));
            Console.WriteLine();
            Console.WriteLine("Использование:");
            Console.WriteLine("  ConverterUnified-native.exe [файлы/папки]              — открыть графическое окно");
            Console.WriteLine("  ConverterUnified-native.exe --auto --mode <режим> ...  — пакетный запуск без GUI");
            Console.WriteLine();
            Console.WriteLine("Режимы (--mode):");
            Console.WriteLine("  word       Word -> PDF (.doc/.docx/.rtf), по умолчанию с эффектом скана");
            Console.WriteLine("  pdf        PDF -> PDF (потоковый эффект скана, ~O(1) ОЗУ)");
            Console.WriteLine("  compress   Сжатие PDF без потерь (пропускает ЭЦП и шифрование)");
            Console.WriteLine("  merge      Объединить несколько PDF в один (без потерь)");
            Console.WriteLine("  split      Разделить PDF на части по N страниц (без потерь)");
            Console.WriteLine("  md         Документы -> Markdown (+ выборочный Tesseract OCR)");
            Console.WriteLine("  pdfdocx    Текстовый PDF -> редактируемый DOCX");
            Console.WriteLine("  pdfxlsx    Текстовый PDF -> XLSX (приблизительное восстановление столбцов)");
            Console.WriteLine("  image-compress JPEG/PNG -> уменьшенная копия (если файл стал меньше)");
            Console.WriteLine("  image-convert  Конвертация JPEG/PNG в JPEG или PNG");
            Console.WriteLine();
            Console.WriteLine("Основные параметры:");
            Console.WriteLine("  --word-mode scan|simple|merge|merge_scan  Подрежим Word (по умолч.: scan)");
            Console.WriteLine("  --preset economy|standard|high|color|ocr  Готовый пресет качества скана");
            Console.WriteLine("  --dpi <число>                             DPI растра (по умолч.: 150)");
            Console.WriteLine("  --quality <15..95>                        Качество JPEG PDF (по умолч.: 55)");
            Console.WriteLine("  --image-format jpeg|png                    Формат результата image-convert");
            Console.WriteLine("  --image-quality <1..100>                   Качество JPEG изображений (по умолч.: 85)");
            Console.WriteLine("  --image-max-side <px>                      Уменьшить изображение до длинной стороны");
            Console.WriteLine("  --image-percent <1..100>                   Масштабировать изображение в процентах");
            Console.WriteLine("  --image-width / --image-height <px>        Сторона результата (пропорции сохраняются)");
            Console.WriteLine("  --image-name-template <шаблон>             * имя, $P папка, $Y $M $D $H $N $S дата, # номер");
            Console.WriteLine("  --image-start-number <N>                   Начальный номер для # (по умолч.: 1)");
            Console.WriteLine("  --image-dpi <24..1200>                     DPI результата для JPEG/PNG");
            Console.WriteLine("  --image-watermark-text <текст>             Текст водяного знака");
            Console.WriteLine("  --image-watermark-file <logo.png>          PNG-логотип водяного знака");
            Console.WriteLine("  --image-watermark-position <tl..br>        Позиция водяного знака (по умолч.: br)");
            Console.WriteLine("  --image-watermark-opacity <0..100>         Прозрачность водяного знака (по умолч.: 60)");
            Console.WriteLine("  --image-watermark-scale <0..100>           Размер водяного знака в % (0 — авто)");
            Console.WriteLine("  --intensity <0..1>                        Сила эффекта скана (по умолч.: 0.25)");
            Console.WriteLine("  --color / --grayscale                     Цветной или ч/б скан");
            Console.WriteLine("  --rotate <градусы>                        Случайный поворот ±° (по умолч.: 0)");
            Console.WriteLine("  --pages <диапазон>                        Страницы, напр. \"1-5,8,12-\"");
            Console.WriteLine("  --stamp <текст>                           Штамп (\"КОПИЯ ВЕРНА\" или \"/ЧЕРНОВИК\" по диагонали)");
            Console.WriteLine("  --split-every <N>                         Страниц на файл в режиме split (по умолч.: 1)");
            Console.WriteLine("  --ocr-lang <языки>                        Языки Tesseract (по умолч.: rus+eng)");
            Console.WriteLine("  --ocr-dpi <число>                         DPI для OCR (по умолч.: 300)");
            Console.WriteLine("  --force-ocr                               OCR даже для текстовых PDF");
            Console.WriteLine("  -o, --output <папка>                      Папка сохранения результатов");
            Console.WriteLine("  --keep-tree                               Сохранять структуру подпапок при -o");
            Console.WriteLine("  --no-overwrite                            Добавлять _1, _2 при совпадении имён");
            Console.WriteLine("  -j, --threads <1..8>                      Число потоков для PDF/MD/OCR");
            Console.WriteLine("  -r, --recursive                           Рекурсивный обход подпапок");
            Console.WriteLine("  --no-cache                                Не использовать кэш");
            Console.WriteLine("  --merge-name <имя>                        Имя объединённого PDF");
            Console.WriteLine("  --report <файл.csv>                       Сохранить Excel CSV-отчёт (UTF-8 BOM)");
            Console.WriteLine("  --estimate                                Рассчитать прогноз итогового размера без конвертации");
            Console.WriteLine("  --install-sendto / --remove-sendto        Добавить или убрать ярлык в меню Windows «Отправить»");
            Console.WriteLine("  --check                                   Диагностика среды");
            Console.WriteLine("  --gui / --gui-smoke                       Запуск GUI / smoke-проверка окна");
            Console.WriteLine("  -v, --version / -h, --help                Версия / справка");
        }
    }
}
