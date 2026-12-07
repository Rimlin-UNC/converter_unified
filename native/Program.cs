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
            "--mode", "-m", "--word-mode", "--dpi", "--quality", "--intensity",
            "--color", "--grayscale", "--rotate", "--ocr-dpi", "--ocr-lang",
            "--force-ocr", "--output", "-o", "--no-cache", "--recursive", "-r", "--merge-name"
        };

        [STAThread]
        public static int Main(string[] args)
        {
            TryEnableDpiAwareness();

            bool forceGui = false;
            bool isCli = DecideIsCli(args, out forceGui);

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
                    // Если это реально существующий файл/папка, имя которого начинается с '-', открываем в GUI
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

            try
            {
                for (int i = 0; i < args.Length; i++)
                {
                string a = args[i];
                if (a == "-v" || a == "--version")
                {
                    Console.WriteLine(string.Format("{0} {1} (native)", AppConstants.AppName, AppConstants.Version));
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
                    inputs.Add(a);
                }
            }
            catch (ArgumentException ex)
            {
                Console.Error.WriteLine("Ошибка параметров: " + ex.Message);
                return 2;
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

            BatchStats stats = BatchProcessor.RunBatch(
                items, opts, null,
                delegate(string line) { Console.WriteLine(line); },
                null, null);

            return stats.Failed > 0 ? 1 : 0;
        }

        private static int RunGuiSmoke()
        {
            try
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                using (MainForm form = new MainForm(null))
                {
                    form.ShowInTaskbar = false;
                    form.WindowState = FormWindowState.Minimized;
                    form.CreateControl();
                    form.PerformLayout();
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
            Console.WriteLine("Использование:");
            Console.WriteLine("  ConverterUnified.exe [файлы/папки]              — открыть графическое окно");
            Console.WriteLine("  ConverterUnified.exe --auto --mode <режим> ...  — пакетный запуск без GUI");
            Console.WriteLine();
            Console.WriteLine("Режимы (--mode):");
            Console.WriteLine("  word       Word -> PDF (.doc/.docx/.rtf), по умолчанию с эффектом скана");
            Console.WriteLine("  pdf        PDF -> PDF (эффект скана)");
            Console.WriteLine("  compress   Сжатие PDF без потерь (пропускает ЭЦП и шифрование)");
            Console.WriteLine("  md         Документы -> Markdown (+ внешний Tesseract OCR для сканов)");
            Console.WriteLine();
            Console.WriteLine("Основные параметры:");
            Console.WriteLine("  --word-mode scan|simple|merge|merge_scan  Подрежим Word (по умолч.: scan)");
            Console.WriteLine("  --dpi <число>                             DPI растра (по умолч.: 150)");
            Console.WriteLine("  --quality <15..95>                        Качество JPEG (по умолч.: 55)");
            Console.WriteLine("  --intensity <0..1>                        Сила эффекта скана (по умолч.: 0.25)");
            Console.WriteLine("  --color / --grayscale                     Цветной или ч/б скан");
            Console.WriteLine("  --rotate <градусы>                        Случайный поворот ±° (по умолч.: 0)");
            Console.WriteLine("  --ocr-lang <языки>                        Языки Tesseract (по умолч.: rus+eng)");
            Console.WriteLine("  --ocr-dpi <число>                         DPI для OCR (по умолч.: 300)");
            Console.WriteLine("  --force-ocr                               OCR даже для текстовых PDF");
            Console.WriteLine("  -o, --output <папка>                      Папка сохранения результатов");
            Console.WriteLine("  -r, --recursive                           Рекурсивный обход подпапок");
            Console.WriteLine("  --no-cache                                Не использовать кэш");
            Console.WriteLine("  --merge-name <имя>                        Имя объединённого PDF");
            Console.WriteLine("  --check                                   Диагностика среды");
            Console.WriteLine("  --gui / --gui-smoke                       Запуск GUI / smoke-проверка окна");
            Console.WriteLine("  -v, --version / -h, --help                Версия / справка");
        }
    }
}
