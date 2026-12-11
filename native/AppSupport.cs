using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace ConverterUnified
{
    /// <summary>
    /// Общие сервисы приложения для корректной работы из защищённой папки %ProgramFiles%:
    ///   • TempWorkspace — все временные файлы в %TEMP%\ConverterUnified\ с очисткой устаревших;
    ///   • AppLog — минимальный журнал ошибок в %LOCALAPPDATA%\ConverterUnified\Logs\
    ///     (без содержимого PDF и без лишних персональных данных).
    /// Запись в папку установки при работе запрещена: настройки, логи, кэш и временные файлы
    /// находятся только в пользовательских каталогах.
    /// </summary>
    internal static class AppSupport
    {
        private static bool _initialized;

        public static void Init()
        {
            if (_initialized) return;
            _initialized = true;

            // 1. Безопасный поиск DLL — до первого P/Invoke к pdfium.dll (текущий каталог
            //    исключён из поиска; сама pdfium.dll загружается только по полному доверенному пути).
            PdfEngine.HardenDllSearchPath();

            // 2. Очистка устаревших временных файлов прошлых запусков.
            TempWorkspace.CleanupStale();

            // 3. Файлы текущего процесса удаляются при выходе.
            AppDomain.CurrentDomain.ProcessExit += OnProcessExit;

            // 4. Журналирование необработанных исключений (без вмешательства в поведение).
            AppDomain.CurrentDomain.UnhandledException += OnUnhandledException;
        }

        private static void OnProcessExit(object sender, EventArgs e)
        {
            TempWorkspace.CleanupOwned();
        }

        private static void OnUnhandledException(object sender, UnhandledExceptionEventArgs e)
        {
            Exception ex = e.ExceptionObject as Exception;
            if (ex != null)
            {
                AppLog.Error(ex.GetType().FullName + ": " + ex.Message);
            }
            else if (e.ExceptionObject != null)
            {
                AppLog.Error(e.ExceptionObject.GetType().FullName);
            }
        }
    }

    /// <summary>
    /// Временные файлы приложения: %TEMP%\ConverterUnified\&lt;prefix&gt;&lt;guid&gt;.
    /// Каталоги и файлы текущего процесса удаляются при выходе; прочие остатки
    /// (после сбоев или параллельных экземпляров) очищаются при старте, если им больше суток.
    /// </summary>
    internal static class TempWorkspace
    {
        private const string RootName = "ConverterUnified";
        private static readonly object Sync = new object();
        private static readonly List<string> OwnedDirs = new List<string>();
        private static readonly List<string> OwnedFiles = new List<string>();

        public static string RootDir
        {
            get
            {
                return Path.Combine(Path.GetTempPath(), RootName);
            }
        }

        public static string CreateDir(string prefix)
        {
            lock (Sync)
            {
                string root = RootDir;
                Directory.CreateDirectory(root);
                string dir = Path.Combine(root, SafePrefix(prefix) + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(dir);
                OwnedDirs.Add(dir);
                return dir;
            }
        }

        public static string CreateFile(string prefix, string extension)
        {
            lock (Sync)
            {
                string root = RootDir;
                Directory.CreateDirectory(root);
                string ext = string.IsNullOrEmpty(extension) ? ".tmp" : extension;
                string path = Path.Combine(root, SafePrefix(prefix) + Guid.NewGuid().ToString("N") + ext);
                OwnedFiles.Add(path);
                return path;
            }
        }

        public static void CleanupStale()
        {
            CleanupOlderThan(1.0);
        }

        public static void CleanupOwned()
        {
            List<string> dirs;
            List<string> files;
            lock (Sync)
            {
                dirs = new List<string>(OwnedDirs);
                files = new List<string>(OwnedFiles);
                OwnedDirs.Clear();
                OwnedFiles.Clear();
            }
            for (int i = 0; i < files.Count; i++)
            {
                TryDeleteFile(files[i]);
            }
            for (int i = 0; i < dirs.Count; i++)
            {
                TryDeleteDir(dirs[i]);
            }
        }

        private static string SafePrefix(string prefix)
        {
            if (string.IsNullOrEmpty(prefix)) return "tmp_";
            StringBuilder sb = new StringBuilder(prefix.Length);
            for (int i = 0; i < prefix.Length; i++)
            {
                char c = prefix[i];
                if (char.IsLetterOrDigit(c) || c == '_')
                {
                    sb.Append(c);
                }
            }
            return sb.Length > 0 ? sb.ToString() : "tmp_";
        }

        private static void CleanupOlderThan(double days)
        {
            try
            {
                string root = RootDir;
                if (!Directory.Exists(root)) return;
                DateTime limit = DateTime.UtcNow.AddDays(-days);
                string[] dirs = Directory.GetDirectories(root);
                for (int i = 0; i < dirs.Length; i++)
                {
                    try
                    {
                        DirectoryInfo info = new DirectoryInfo(dirs[i]);
                        if (info.LastWriteTimeUtc < limit)
                        {
                            info.Delete(true);
                        }
                    }
                    catch
                    {
                    }
                }
                string[] files = Directory.GetFiles(root);
                for (int i = 0; i < files.Length; i++)
                {
                    try
                    {
                        FileInfo info = new FileInfo(files[i]);
                        if (info.LastWriteTimeUtc < limit)
                        {
                            info.Delete();
                        }
                    }
                    catch
                    {
                    }
                }
            }
            catch
            {
            }
        }

        private static void TryDeleteFile(string path)
        {
            try
            {
                if (File.Exists(path)) File.Delete(path);
            }
            catch
            {
            }
        }

        private static void TryDeleteDir(string path)
        {
            try
            {
                if (Directory.Exists(path)) Directory.Delete(path, true);
            }
            catch
            {
            }
        }
    }

    /// <summary>
    /// Минимальный журнал ошибок: %LOCALAPPDATA%\ConverterUnified\Logs\converter-ГГГГММДД.log.
    /// Логи не должны содержать содержимое PDF и персональные данные: длинные строки обрезаются,
    /// пути профиля пользователя заменяются на %USERPROFILE%.
    /// </summary>
    internal static class AppLog
    {
        private static readonly object Sync = new object();

        public static string LogsDir
        {
            get
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "ConverterUnified", "Logs");
            }
        }

        public static void Error(string message)
        {
            Write("ERROR", message);
        }

        public static void Info(string message)
        {
            Write("INFO", message);
        }

        private static void Write(string level, string message)
        {
            try
            {
                lock (Sync)
                {
                    string dir = LogsDir;
                    Directory.CreateDirectory(dir);
                    string path = Path.Combine(dir, "converter-" +
                        DateTime.Now.ToString("yyyyMMdd", CultureInfo.InvariantCulture) + ".log");
                    string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) +
                        " [" + level + "] " + Sanitize(message) + Environment.NewLine;
                    File.AppendAllText(path, line, Encoding.UTF8);
                }
            }
            catch
            {
            }
        }

        private static string Sanitize(string message)
        {
            if (string.IsNullOrEmpty(message)) return string.Empty;
            string flat = message.Replace('\r', ' ').Replace('\n', ' ');
            string profile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (!string.IsNullOrEmpty(profile))
            {
                flat = flat.Replace(profile, "%USERPROFILE%");
            }
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!string.IsNullOrEmpty(localAppData))
            {
                flat = flat.Replace(localAppData, "%LOCALAPPDATA%");
            }
            if (flat.Length > 500)
            {
                flat = flat.Substring(0, 500) + "...";
            }
            return flat;
        }
    }
}
