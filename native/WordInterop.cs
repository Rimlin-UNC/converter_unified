using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;

namespace ConverterUnified
{
    /// <summary>
    /// Parent facade for supervised Word work. COM objects live only inside the
    /// private worker after PID ownership has been acknowledged by its parent.
    /// </summary>
    internal sealed class WordComSession : IDisposable
    {
        private readonly int _recycleEvery;
        private readonly Action<object> _claimWord;
        private object _word;
        private object _docs;
        private int _processedInInstance;
        private bool _disposed;

        public WordComSession(int recycleEvery) : this(recycleEvery, null) { }

        internal WordComSession(int recycleEvery, Action<object> claimWord)
        {
            _recycleEvery = Math.Max(5, recycleEvery);
            _claimWord = claimWord;
        }

        private void EnsureStarted()
        {
            if (_disposed) throw new ObjectDisposedException("WordComSession");
            if (_word != null && _processedInInstance >= _recycleEvery)
            {
                ResetInstance();
            }
            if (_word != null) return;

            Type wordType = Type.GetTypeFromProgID("Word.Application");
            if (wordType == null)
            {
                throw new InvalidOperationException(
                    "Настольный Microsoft Word не найден (ProgID Word.Application отсутствует).");
            }
            _word = Activator.CreateInstance(wordType);
            try { _claimWord(_word); }
            catch
            {
                object unowned = _word;
                _word = null;
                WordInterop.ReleaseCom(ref unowned); // Never Quit an unconfirmed instance.
                throw;
            }
            WordInterop.SetProp(_word, "Visible", false);
            WordInterop.TrySetProp(_word, "DisplayAlerts", 0);
            WordInterop.TrySetProp(_word, "ScreenUpdating", false);
            WordInterop.SetProp(_word, "AutomationSecurity", WordInterop.MsoAutomationSecurityForceDisable);
            _docs = WordInterop.GetProp(_word, "Documents");
            _processedInInstance = 0;
        }

        public void ResetInstance()
        {
            WordInterop.QuitAndReleaseWord(ref _docs, ref _word);
            _processedInInstance = 0;
        }

        public void ConvertToPdf(string inputFile, string outputPdf, int retries, Action<string> log)
        {
            ConvertToPdf(inputFile, outputPdf, retries, log, null, WordProcessSupervisor.DefaultTimeoutMilliseconds);
        }

        public void ConvertToPdf(string inputFile, string outputPdf, int retries, Action<string> log,
            Func<bool> cancelled, int timeoutMilliseconds)
        {
            if (_disposed) throw new ObjectDisposedException("WordComSession");
            if (_claimWord == null)
            {
                WordProcessSupervisor.ConvertToPdf(inputFile, outputPdf, retries, cancelled, timeoutMilliseconds);
                return;
            }
            string fullIn = AppConstants.SafeGetFullPath(inputFile);
            string fullOut = AppConstants.SafeGetFullPath(outputPdf);
            if (!File.Exists(fullIn))
            {
                throw new FileNotFoundException("Файл Word не найден: " + fullIn, fullIn);
            }
            string outDir = Path.GetDirectoryName(fullOut);
            if (!string.IsNullOrEmpty(outDir) && !Directory.Exists(outDir))
            {
                Directory.CreateDirectory(outDir);
            }

            int maxAttempts = Math.Max(1, retries);
            Exception lastError = null;
            for (int attempt = 1; attempt <= maxAttempts; attempt++)
            {
                object doc = null;
                string tempPdf = fullOut + ".word_" + Guid.NewGuid().ToString("N") + ".pdf";
                try
                {
                    EnsureStarted();
                    doc = WordInterop.OpenReadOnlyDocument(_docs, fullIn);
                    if (doc == null)
                    {
                        throw new InvalidOperationException(
                            "Microsoft Word вернул пустой документ (возможно, сработал «Защищённый просмотр» " +
                            "для файла из интернета — снимите галочку «Разблокировать» в свойствах файла).");
                    }

                    WordInterop.ExportDocumentAsPdf(doc, tempPdf);

                    if (!File.Exists(tempPdf) || new FileInfo(tempPdf).Length == 0)
                    {
                        throw new InvalidOperationException(
                            "Word завершил экспорт, но PDF не создан или имеет размер 0 байт.");
                    }

                    WordInterop.CloseAndReleaseDoc(ref doc);
                    _processedInInstance++;
                    AtomicFile.ReplaceFile(tempPdf, fullOut);
                    return;
                }
                catch (Exception ex)
                {
                    lastError = WordInterop.UnwrapTargetInvocation(ex);
                    AtomicFile.TryDelete(tempPdf);
                    WordInterop.CloseAndReleaseDoc(ref doc);
                    // При COM-ошибке пересоздаём изолированный экземпляр Word
                    ResetInstance();
                    if (attempt < maxAttempts)
                    {
                        if (log != null)
                        {
                            log(string.Format("   [ПОВТОР {0}/{1}] Word COM: {2}", attempt, maxAttempts, lastError.Message));
                        }
                        Thread.Sleep(500 * attempt);
                    }
                }
            }
            if (lastError != null) throw lastError;
        }

        public void Dispose()
        {
            if (_disposed) return;
            _disposed = true;
            ResetInstance();
        }
    }

    /// <summary>
    /// Позднее COM-связывание с настольным Microsoft Word без Office PIA DLL.
    /// </summary>
    internal static class WordInterop
    {
        private const int WdExportFormatPdf = 17;
        private const int WdFormatPdf = 17;
        private const int WdDoNotSaveChanges = 0;
        internal const int MsoAutomationSecurityForceDisable = 3;

        public static bool IsWordInstalled()
        {
            try
            {
                return Type.GetTypeFromProgID("Word.Application") != null;
            }
            catch
            {
                return false;
            }
        }

        public static void ConvertToPdf(string inputFile, string outputPdf, int retries, Action<string> log)
        {
            RunOnSta(delegate
            {
                using (WordComSession session = new WordComSession(AppConstants.WordSessionRecycleEvery))
                {
                    session.ConvertToPdf(inputFile, outputPdf, retries, log);
                }
            });
        }

        public static string ExtractPlainText(string inputFile)
        {
            return WordProcessSupervisor.ExtractPlainText(inputFile, null);
        }

        internal static string ExtractPlainTextInProcess(string inputFile, Action<object> claimWord)
        {
            string fullIn = AppConstants.SafeGetFullPath(inputFile);
            string extracted = null;
            RunOnSta(delegate
            {
                extracted = ExtractPlainTextCore(fullIn, claimWord);
            });
            return extracted;
        }

        internal static void RunOnSta(Action action)
        {
            if (Thread.CurrentThread.GetApartmentState() == ApartmentState.STA)
            {
                action();
                return;
            }
            Exception captured = null;
            Thread t = new Thread(delegate()
            {
                try
                {
                    action();
                }
                catch (Exception ex)
                {
                    captured = ex;
                }
            });
            t.SetApartmentState(ApartmentState.STA);
            t.IsBackground = true;
            t.Start();
            t.Join();
            if (captured != null)
            {
                throw new InvalidOperationException(captured.Message, captured);
            }
        }

        private static string ExtractPlainTextCore(string inputFile, Action<object> claimWord)
        {
            Type wordType = Type.GetTypeFromProgID("Word.Application");
            if (wordType == null) return null;

            object word = null;
            object docs = null;
            object doc = null;
            object content = null;
            try
            {
                word = Activator.CreateInstance(wordType);
                try { claimWord(word); }
                catch
                {
                    object unowned = word;
                    word = null;
                    ReleaseCom(ref unowned);
                    throw;
                }
                SetProp(word, "Visible", false);
                TrySetProp(word, "DisplayAlerts", 0);
                SetProp(word, "AutomationSecurity", MsoAutomationSecurityForceDisable);
                docs = GetProp(word, "Documents");
                doc = OpenReadOnlyDocument(docs, inputFile);
                if (doc == null) return null;
                content = GetProp(doc, "Content");
                object textObj = GetProp(content, "Text");
                if (textObj == null) return string.Empty;
                return textObj.ToString().Replace("\r\n", "\n").Replace("\r", "\n").Replace("\x07", "\t");
            }
            finally
            {
                ReleaseCom(ref content);
                CloseAndReleaseDoc(ref doc);
                QuitAndReleaseWord(ref docs, ref word);
            }
        }

        internal static object OpenReadOnlyDocument(object docs, string inputFile)
        {
            try
            {
                return docs.GetType().InvokeMember(
                    "Open",
                    BindingFlags.InvokeMethod,
                    null,
                    docs,
                    new object[] { inputFile, false, true, false, false },
                    null,
                    null,
                    new string[] { "FileName", "ConfirmConversions", "ReadOnly", "AddToRecentFiles", "Visible" });
            }
            catch
            {
                return docs.GetType().InvokeMember(
                    "Open",
                    BindingFlags.InvokeMethod,
                    null,
                    docs,
                    new object[] { inputFile, Type.Missing, true, false },
                    null,
                    null,
                    null);
            }
        }

        internal static void ExportDocumentAsPdf(object doc, string tempPdf)
        {
            Exception firstErr = null;
            try
            {
                doc.GetType().InvokeMember(
                    "ExportAsFixedFormat",
                    BindingFlags.InvokeMethod,
                    null,
                    doc,
                    new object[] { tempPdf, WdExportFormatPdf, false, 0, 1 },
                    null,
                    null,
                    new string[] { "OutputFileName", "ExportFormat", "OpenAfterExport", "OptimizeFor", "CreateBookmarks" });
                if (File.Exists(tempPdf) && new FileInfo(tempPdf).Length > 0) return;
            }
            catch (Exception ex)
            {
                firstErr = UnwrapTargetInvocation(ex);
            }

            try
            {
                doc.GetType().InvokeMember(
                    "SaveAs2",
                    BindingFlags.InvokeMethod,
                    null,
                    doc,
                    new object[] { tempPdf, WdFormatPdf },
                    null,
                    null,
                    new string[] { "FileName", "FileFormat" });
                if (File.Exists(tempPdf) && new FileInfo(tempPdf).Length > 0) return;
            }
            catch
            {
            }

            try
            {
                doc.GetType().InvokeMember(
                    "SaveAs",
                    BindingFlags.InvokeMethod,
                    null,
                    doc,
                    new object[] { tempPdf, WdFormatPdf },
                    null,
                    null,
                    new string[] { "FileName", "FileFormat" });
                if (File.Exists(tempPdf) && new FileInfo(tempPdf).Length > 0) return;
            }
            catch (Exception ex3)
            {
                if (firstErr != null) throw firstErr;
                throw UnwrapTargetInvocation(ex3);
            }

            if (firstErr != null) throw firstErr;
        }

        internal static void CloseAndReleaseDoc(ref object doc)
        {
            if (doc == null) return;
            try
            {
                doc.GetType().InvokeMember(
                    "Close",
                    BindingFlags.InvokeMethod,
                    null,
                    doc,
                    new object[] { WdDoNotSaveChanges });
            }
            catch
            {
            }
            ReleaseCom(ref doc);
        }

        internal static void QuitAndReleaseWord(ref object docs, ref object word)
        {
            ReleaseCom(ref docs);
            if (word == null) return;
            try
            {
                word.GetType().InvokeMember(
                    "Quit",
                    BindingFlags.InvokeMethod,
                    null,
                    word,
                    new object[] { WdDoNotSaveChanges });
            }
            catch
            {
            }
            ReleaseCom(ref word);
        }

        internal static void ReleaseCom(ref object obj)
        {
            if (obj == null) return;
            try
            {
                if (Marshal.IsComObject(obj)) Marshal.FinalReleaseComObject(obj);
            }
            catch
            {
            }
            obj = null;
        }

        internal static object GetProp(object target, string name)
        {
            return target.GetType().InvokeMember(name, BindingFlags.GetProperty, null, target, null);
        }

        internal static void SetProp(object target, string name, object value)
        {
            target.GetType().InvokeMember(name, BindingFlags.SetProperty, null, target, new object[] { value });
        }

        internal static void TrySetProp(object target, string name, object value)
        {
            try
            {
                SetProp(target, name, value);
            }
            catch
            {
            }
        }

        internal static Exception UnwrapTargetInvocation(Exception ex)
        {
            while (ex is TargetInvocationException && ex.InnerException != null)
            {
                ex = ex.InnerException;
            }
            return ex;
        }
    }
}
