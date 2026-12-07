using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;

namespace ConverterUnified
{
    /// <summary>
    /// Позднее COM-связывание с настольным Microsoft Word без Office PIA DLL.
    /// Гарантирует:
    ///   • изолированный скрытый экземпляр (Activator.CreateInstance);
    ///   • AutomationSecurity = 3 (блокировка макросов);
    ///   • ReadOnly = true, ConfirmConversions = false;
    ///   • защиту от Protected View (doc == null);
    ///   • цепочку ExportAsFixedFormat(ExportFormat=17) -> SaveAs2(FileFormat=17) -> SaveAs(FileFormat=17);
    ///   • проверку, что PDF реально создан и > 0 байт;
    ///   • обязательный STA-поток и ReleaseComObject в finally.
    /// </summary>
    internal static class WordInterop
    {
        private const int WdExportFormatPdf = 17;
        private const int WdFormatPdf = 17;
        private const int WdDoNotSaveChanges = 0;
        private const int MsoAutomationSecurityForceDisable = 3;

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

            RunOnSta(delegate
            {
                ConvertToPdfCore(fullIn, fullOut, Math.Max(1, retries), log);
            });
        }

        public static string ExtractPlainText(string inputFile)
        {
            string fullIn = AppConstants.SafeGetFullPath(inputFile);
            string extracted = null;
            RunOnSta(delegate
            {
                extracted = ExtractPlainTextCore(fullIn);
            });
            return extracted;
        }

        private static void RunOnSta(Action action)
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

        private static void ConvertToPdfCore(string inputFile, string outputPdf, int retries, Action<string> log)
        {
            Type wordType = Type.GetTypeFromProgID("Word.Application");
            if (wordType == null)
            {
                throw new InvalidOperationException(
                    "Настольный Microsoft Word не найден (ProgID Word.Application отсутствует).");
            }

            Exception lastError = null;
            for (int attempt = 1; attempt <= retries; attempt++)
            {
                object word = null;
                object docs = null;
                object doc = null;
                string tempPdf = outputPdf + ".word_" + Guid.NewGuid().ToString("N") + ".pdf";
                try
                {
                    word = Activator.CreateInstance(wordType);
                    SetProp(word, "Visible", false);
                    TrySetProp(word, "DisplayAlerts", 0);
                    TrySetProp(word, "ScreenUpdating", false);
                    TrySetProp(word, "AutomationSecurity", MsoAutomationSecurityForceDisable);

                    docs = GetProp(word, "Documents");
                    doc = OpenReadOnlyDocument(docs, inputFile);
                    if (doc == null)
                    {
                        throw new InvalidOperationException(
                            "Microsoft Word вернул пустой документ (возможно, сработал «Защищённый просмотр» " +
                            "для файла из интернета — снимите галочку «Разблокировать» в свойствах файла).");
                    }

                    ExportDocumentAsPdf(doc, tempPdf);

                    if (!File.Exists(tempPdf) || new FileInfo(tempPdf).Length == 0)
                    {
                        throw new InvalidOperationException(
                            "Word завершил экспорт, но PDF не создан или имеет размер 0 байт.");
                    }

                    CloseAndReleaseDoc(ref doc);
                    QuitAndReleaseWord(ref docs, ref word);

                    AtomicFile.ReplaceFile(tempPdf, outputPdf);
                    return;
                }
                catch (Exception ex)
                {
                    lastError = UnwrapTargetInvocation(ex);
                    AtomicFile.TryDelete(tempPdf);
                    CloseAndReleaseDoc(ref doc);
                    QuitAndReleaseWord(ref docs, ref word);
                    if (attempt < retries)
                    {
                        if (log != null)
                        {
                            log(string.Format("   [ПОВТОР {0}/{1}] Word COM: {2}", attempt, retries, lastError.Message));
                        }
                        Thread.Sleep(600 * attempt);
                    }
                }
            }
            if (lastError != null) throw lastError;
        }

        private static string ExtractPlainTextCore(string inputFile)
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
                SetProp(word, "Visible", false);
                TrySetProp(word, "DisplayAlerts", 0);
                TrySetProp(word, "AutomationSecurity", MsoAutomationSecurityForceDisable);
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

        private static object OpenReadOnlyDocument(object docs, string inputFile)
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

        private static void ExportDocumentAsPdf(object doc, string tempPdf)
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

        private static void CloseAndReleaseDoc(ref object doc)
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

        private static void QuitAndReleaseWord(ref object docs, ref object word)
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

        private static void ReleaseCom(ref object obj)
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

        private static object GetProp(object target, string name)
        {
            return target.GetType().InvokeMember(name, BindingFlags.GetProperty, null, target, null);
        }

        private static void SetProp(object target, string name, object value)
        {
            target.GetType().InvokeMember(name, BindingFlags.SetProperty, null, target, new object[] { value });
        }

        private static void TrySetProp(object target, string name, object value)
        {
            try
            {
                SetProp(target, name, value);
            }
            catch
            {
            }
        }

        private static Exception UnwrapTargetInvocation(Exception ex)
        {
            while (ex is TargetInvocationException && ex.InnerException != null)
            {
                ex = ex.InnerException;
            }
            return ex;
        }
    }
}
