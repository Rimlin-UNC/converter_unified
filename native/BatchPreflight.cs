using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace ConverterUnified
{
    internal sealed class PreflightResult
    {
        public int Count;
        public readonly List<string> Errors = new List<string>();
        public readonly List<string> Warnings = new List<string>();
        public readonly List<string> Destinations = new List<string>();

        public string Summary()
        {
            StringBuilder text = new StringBuilder();
            text.AppendLine("Подходящих файлов: " + Count);
            text.AppendLine("Исходники не перезаписываются.");
            for (int i = 0; i < Math.Min(8, Destinations.Count); i++) text.AppendLine(Destinations[i]);
            if (Destinations.Count > 8) text.AppendLine("Дополнительных папок: " + (Destinations.Count - 8));
            foreach (string warning in Warnings) text.AppendLine(warning);
            text.AppendLine("Проверка места не оценивает потребность и не резервирует диск. Проверка не исключает последующих изменений файлов/прав.");
            return text.ToString();
        }
    }

    internal static class BatchPreflight
    {
        internal static PreflightResult Inspect(IList<FileItem> items, BatchOptions options, Func<bool> cancelled)
        {
            PreflightResult result = new PreflightResult();
            HashSet<string> destinations = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (FileItem item in items)
            {
                CheckCancellation(cancelled);
                if (!item.Checked || !AppConstants.IsCategorySupportedInMode(item.Category, options.Mode)) continue;
                result.Count++;
                try
                {
                    using (FileStream input = new FileStream(item.FullPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                    { input.ReadByte(); }
                    string target = !string.IsNullOrWhiteSpace(options.OutputDir)
                        ? options.OutputDir : Path.GetDirectoryName(Path.GetFullPath(item.FullPath));
                    destinations.Add(Path.GetFullPath(target));
                }
                catch (Exception ex) { result.Errors.Add("Вход " + item.FullPath + ": " + ex.Message); }
            }
            if (result.Count == 0) result.Errors.Add("Нет подходящих файлов.");
            foreach (string target in destinations)
            {
                CheckCancellation(cancelled);
                ProbeDirectory(target, result, false);
            }
            CheckCancellation(cancelled);
            ProbeDirectory(Path.GetTempPath(), result, true);
            if (options.KeepTree) result.Warnings.Add("Сохранение дерева: проверена корневая папка назначения; вложенные папки могут иметь другие права.");
            if (options.Mode == "pdf" ||
                (options.Mode == "word" && (options.WordMode == "scan" || options.WordMode == "safe-flatten" || options.WordMode == "merge_scan")))
                result.Warnings.Add("Растеризация: поиск, редактирование и интерактивные элементы PDF могут быть потеряны.");
            if (options.Mode == "pdfdocx" || options.Mode == "pdfxlsx")
                result.Warnings.Add("PDF → Office — приблизительное извлечение. Числа, таблицы и вёрстку сверьте с оригиналом.");
            if (options.Mode == "word")
            {
                bool needsExcel = false, needsWord = false;
                foreach (FileItem item in items)
                {
                    if (!item.Checked || !AppConstants.IsCategorySupportedInMode(item.Category, options.Mode)) continue;
                    if (AppConstants.IsExcel(item.FullPath)) needsExcel = true;
                    else needsWord = true;
                }
                foreach (string application in new string[] { "Word", "Excel" })
                {
                    if ((application == "Word" && !needsWord) || (application == "Excel" && !needsExcel)) continue;
                    try
                    {
                        if (Type.GetTypeFromProgID(application + ".Application") == null)
                            result.Errors.Add("Microsoft " + application + " COM не зарегистрирован.");
                    }
                    catch (Exception ex) { result.Errors.Add("Проверка регистрации " + application + ": " + ex.Message); }
                }
                if (needsExcel) result.Warnings.Add("Excel: используются сохранённые области печати и разбиение страниц; ссылки не обновляются, формулы не пересчитываются. Скрытые листы не печатаются. Сверьте PDF перед отправкой.");
            }
            return result;
        }

        internal static void SelfTest(string workspace)
        {
            string root = Path.Combine(workspace, "preflight");
            Directory.CreateDirectory(root);
            string source = Path.Combine(root, "input.txt");
            File.WriteAllText(source, "original");
            BatchOptions options = new BatchOptions();
            options.Mode = "md";
            options.OutputDir = Path.Combine(root, "new", "nested");
            List<FileItem> files = new List<FileItem>();
            FileItem item = new FileItem();
            item.FullPath = source;
            item.Category = "text";
            files.Add(item);
            PreflightResult plan = Inspect(files, options, null);
            if (plan.Count != 1 || plan.Errors.Count != 0 || Directory.Exists(Path.Combine(root, "new")) ||
                File.ReadAllText(source) != "original" || Directory.GetFiles(root, ".cu_probe_*").Length != 0)
                throw new InvalidOperationException("Preflight changed input/destination or left a write probe.");
            string blocker = Path.Combine(root, "blocked");
            File.WriteAllText(blocker, "keep");
            options.OutputDir = Path.Combine(blocker, "nested");
            if (Inspect(files, options, null).Errors.Count == 0 || File.ReadAllText(blocker) != "keep")
                throw new InvalidOperationException("Preflight accepted a file as destination directory.");
            options.OutputDir = root;
            item.FullPath = Path.Combine(root, "missing.txt");
            if (Inspect(files, options, null).Errors.Count == 0)
                throw new InvalidOperationException("Preflight accepted missing input.");
            bool cancelled = false;
            try { Inspect(files, options, delegate { return true; }); }
            catch (OperationCanceledException) { cancelled = true; }
            if (!cancelled) throw new InvalidOperationException("Preflight ignored cancellation.");
            item.FullPath = source;
            item.Category = "pdf";
            options.Mode = "pdf";
            if (!Inspect(files, options, null).Summary().Contains("Растеризация"))
                throw new InvalidOperationException("Missing rasterization warning.");
            options.Mode = "pdfdocx";
            if (!Inspect(files, options, null).Summary().Contains("приблизительное"))
                throw new InvalidOperationException("Missing approximate Office warning.");
        }

        private static void CheckCancellation(Func<bool> cancelled)
        {
            if (cancelled != null && cancelled()) throw new OperationCanceledException();
        }

        private static void ProbeDirectory(string target, PreflightResult result, bool temporary)
        {
            try
            {
                string ancestor = Path.GetFullPath(target);
                while (!Directory.Exists(ancestor) && !File.Exists(ancestor))
                {
                    string parent = Path.GetDirectoryName(ancestor);
                    if (string.IsNullOrEmpty(parent) || parent == ancestor) break;
                    ancestor = parent;
                }
                if (!Directory.Exists(ancestor)) throw new IOException("Путь не является папкой");
                string probe = Path.Combine(ancestor, ".cu_probe_" + Guid.NewGuid().ToString("N"));
                using (FileStream output = new FileStream(probe, FileMode.CreateNew, FileAccess.Write,
                    FileShare.None, 4096, FileOptions.DeleteOnClose))
                { output.WriteByte(1); output.Flush(); }
                long free = RuntimeProfile.GetFreeDiskSpaceBytes(ancestor);
                string label = (temporary ? "Временная папка: " : "Назначение: ") + target;
                result.Destinations.Add(label + (free >= 0 ? "; свободно " + AppConstants.FormatSize(free) : "; место не определено"));
                if (free >= 0 && free < AppConstants.LowDiskWarningBytes) result.Warnings.Add("Мало места: " + target);
                if (!Directory.Exists(target)) result.Warnings.Add("Папка ещё не создана; проверен ближайший существующий родитель: " + target);
            }
            catch (Exception ex) { result.Errors.Add((temporary ? "Временная папка: " : "Папка назначения: ") + target + ": " + ex.Message); }
        }
    }
}
