using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;

namespace ConverterUnified
{
    internal static class BatchProcessor
    {
        public static string BuildEnvironmentReport()
        {
            RuntimeProfile.RequireValid();
            StringBuilder sb = new StringBuilder();
            sb.AppendLine(string.Format("{0} v{1} (Native .NET Framework 4.8)", AppConstants.AppName, AppConstants.Version));
            sb.AppendLine(string.Format("Разработчик: {0} | Сайт: {1} | Год: {2}",
                RuntimeProfile.OwnerName, RuntimeProfile.SiteUrl, RuntimeProfile.ReleaseYear));
            sb.AppendLine(string.Format("Ключ целостности: OK [{0}]", RuntimeProfile.KeyFingerprint));
            sb.AppendLine("==================================================================");
            sb.AppendLine(string.Format("ОС: {0} ({1}-bit процесс, CPU ядер: {2})",
                Environment.OSVersion.VersionString, Environment.Is64BitProcess ? 64 : 32, Environment.ProcessorCount));
            sb.AppendLine(string.Format("CLR: {0}", Environment.Version));
            sb.AppendLine();
            sb.AppendLine("Компоненты:");

            bool hasPdfium = PdfEngine.IsAvailable();
            sb.AppendLine(string.Format("  [{0}] PDFium (потоковый рендер / текст / склейка / деление / сжатие): {1}",
                hasPdfium ? "OK" : "--",
                hasPdfium ? PdfEngine.LoadedDllPath : PdfEngine.LastInitError));

            sb.AppendLine("  [OK] StreamingPdfWriter + GDI+ ScanEffects (PDF 1.4, ~O(1) ОЗУ на 1000+ стр., штампы)");
            sb.AppendLine("  [OK] Встроенные Markdown-конвертеры (.docx, .rtf, .html, .epub, .csv, .json, .xml, .txt)");

            bool hasWord = WordInterop.IsWordInstalled();
            sb.AppendLine(string.Format("  [{0}] Microsoft Word COM (пул сессий с пересозданием каждые {1} док.)",
                hasWord ? "OK" : "--", AppConstants.WordSessionRecycleEvery));

            string tess = MarkdownConverters.FindTesseractExe();
            string tessData = tess != null ? MarkdownConverters.FindTessdataDir(tess) : null;
            sb.AppendLine(string.Format("  [{0}] Tesseract OCR: {1}{2}",
                tess != null ? "OK" : "--",
                tess ?? "не найден (установите через setup-ocr.ps1)",
                tessData != null ? (" [tessdata: " + tessData + "]") : string.Empty));

            return sb.ToString();
        }

        public static BatchStats RunBatch(
            IList<FileItem> selectedItems,
            BatchOptions opts,
            ManualResetEvent cancelEvent,
            Action<string> log,
            Action<int, int, string> onProgress,
            Action<string, string> onItemStatus)
        {
            return RunBatch(selectedItems, opts, cancelEvent, null, log, onProgress, onItemStatus);
        }

        public static BatchStats RunBatch(
            IList<FileItem> selectedItems,
            BatchOptions opts,
            ManualResetEvent cancelEvent,
            ManualResetEvent pauseEvent,
            Action<string> log,
            Action<int, int, string> onProgress,
            Action<string, string> onItemStatus)
        {
            RuntimeProfile.RequireValid();

            BatchStats stats = new BatchStats();
            object logLock = new object();
            Action<string> safeLog = delegate(string msg)
            {
                if (log == null) return;
                lock (logLock) { log(msg); }
            };

            List<FileItem> compatible = new List<FileItem>();
            for (int i = 0; i < selectedItems.Count; i++)
            {
                FileItem it = selectedItems[i];
                if (!it.Checked) continue;
                if (AppConstants.IsCategorySupportedInMode(it.Category, opts.Mode))
                {
                    compatible.Add(it);
                }
                else
                {
                    stats.Skipped++;
                    if (onItemStatus != null) onItemStatus(it.FullPath, "Не подходит");
                }
            }

            stats.Total = compatible.Count;
            if (compatible.Count == 0)
            {
                safeLog("[ИНФО] Нет подходящих файлов для выбранного режима: " + AppConstants.ModeDisplayName(opts.Mode));
                return stats;
            }

            Stopwatch batchWatch = Stopwatch.StartNew();

            Func<bool> isCancelled = delegate()
            {
                return cancelEvent != null && cancelEvent.WaitOne(0);
            };
            Action waitIfPaused = delegate()
            {
                if (pauseEvent == null) return;
                while (!pauseEvent.WaitOne(120))
                {
                    if (isCancelled()) return;
                }
            };

            // Проверка свободного места на целевом диске перед крупным пакетом
            string targetProbeDir = !string.IsNullOrWhiteSpace(opts.OutputDir)
                ? opts.OutputDir
                : Path.GetDirectoryName(compatible[0].FullPath);
            long freeBytes = RuntimeProfile.GetFreeDiskSpaceBytes(targetProbeDir);
            if (freeBytes >= 0 && freeBytes < AppConstants.LowDiskWarningBytes)
            {
                safeLog(string.Format("[ПРЕДУПРЕЖДЕНИЕ] На диске назначения осталось мало места: {0}.",
                    AppConstants.FormatSize(freeBytes)));
            }

            // Групповые режимы объединения (Word merge / merge_scan и PDF merge)
            if (opts.Mode == "merge")
            {
                RunPdfMerge(compatible, opts, isCancelled, waitIfPaused, safeLog, onProgress, onItemStatus, stats, batchWatch);
                FinalizeReport(opts, stats, safeLog);
                return stats;
            }
            if (opts.Mode == "word" && (opts.WordMode == "merge" || opts.WordMode == "merge_scan"))
            {
                RunWordMerge(compatible, opts, isCancelled, waitIfPaused, safeLog, onProgress, onItemStatus, stats, batchWatch);
                FinalizeReport(opts, stats, safeLog);
                return stats;
            }

            string commonBaseDir = AppConstants.FindCommonBaseDirectory(compatible);
            ConversionCache cache = (opts.UseCache && opts.Mode != "split")
                ? new ConversionCache(targetProbeDir)
                : null;
            string paramsHash = opts.ComputeParamsHash();

            bool isImageMode = (opts.Mode == "image-compress" || opts.Mode == "image-convert");
            Dictionary<string, int> imageSequence = null;
            if (isImageMode)
            {
                // Детерминированная нумерация по алфавиту (как в Python-версии), независимо от потоков
                List<string> sortedPaths = new List<string>();
                for (int i = 0; i < compatible.Count; i++) sortedPaths.Add(compatible[i].FullPath);
                sortedPaths.Sort(delegate(string a, string b)
                {
                    return string.Compare(a, b, StringComparison.OrdinalIgnoreCase);
                });
                imageSequence = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
                for (int i = 0; i < sortedPaths.Count; i++) imageSequence[sortedPaths[i]] = i;
            }

            bool isWordMode = (opts.Mode == "word");
            int workerCount = (isWordMode || opts.Mode == "pdfdocx" || opts.Mode == "pdfxlsx")
                ? 1
                : Math.Max(1, Math.Min(Math.Min(8, compatible.Count), Math.Max(1, opts.Threads)));

            if (compatible.Count >= 20)
            {
                safeLog(string.Format("[ДВИЖОК] Пакет: {0} док. | Потоков: {1} | Потоковый PDF (~O(1) ОЗУ) | Чекпоинт кэша каждые {2} док.",
                    compatible.Count, workerCount, AppConstants.CacheCheckpointEvery));
            }

            if (isWordMode)
            {
                // Выделенный STA-поток с переиспользуемой сессией WordComSession (автоперезапуск каждые 50 док.)
                WordInterop.RunOnSta(delegate
                {
                    using (WordComSession wordSession = new WordComSession(AppConstants.WordSessionRecycleEvery))
                    {
                        for (int i = 0; i < compatible.Count; i++)
                        {
                            waitIfPaused();
                            if (isCancelled())
                            {
                                stats.Cancelled = true;
                                safeLog("[ОТМЕНА] Обработка остановлена пользователем.");
                                break;
                            }
                            ProcessOneIndexed(
                                compatible[i], i, compatible.Count, opts, commonBaseDir,
                                cache, paramsHash, wordSession, imageSequence,
                                isCancelled, waitIfPaused, safeLog, onProgress, onItemStatus,
                                stats, batchWatch, null);
                        }
                    }
                });
            }
            else if (workerCount == 1)
            {
                for (int i = 0; i < compatible.Count; i++)
                {
                    waitIfPaused();
                    if (isCancelled())
                    {
                        stats.Cancelled = true;
                        safeLog("[ОТМЕНА] Обработка остановлена пользователем.");
                        break;
                    }
                    ProcessOneIndexed(
                        compatible[i], i, compatible.Count, opts, commonBaseDir,
                        cache, paramsHash, null, imageSequence,
                        isCancelled, waitIfPaused, safeLog, onProgress, onItemStatus,
                        stats, batchWatch, null);
                }
            }
            else
            {
                object statsLock = new object();
                int nextIdx = -1;
                int completedCount = 0;
                Thread[] workers = new Thread[workerCount];
                for (int w = 0; w < workerCount; w++)
                {
                    workers[w] = new Thread(delegate()
                    {
                        while (true)
                        {
                            waitIfPaused();
                            if (isCancelled())
                            {
                                lock (statsLock) { stats.Cancelled = true; }
                                break;
                            }
                            int idx = Interlocked.Increment(ref nextIdx);
                            if (idx >= compatible.Count) break;

                            ProcessOneIndexed(
                                compatible[idx], idx, compatible.Count, opts, commonBaseDir,
                                cache, paramsHash, null, imageSequence,
                                isCancelled, waitIfPaused, safeLog,
                                delegate(int c, int t, string label)
                                {
                                    int doneNow = Thread.VolatileRead(ref completedCount);
                                    if (onProgress != null) onProgress(doneNow, t, label);
                                },
                                onItemStatus, stats, batchWatch, statsLock);

                            int nowDone = Interlocked.Increment(ref completedCount);
                            if (onProgress != null)
                            {
                                onProgress(nowDone, compatible.Count,
                                    FormatEtaLabel(nowDone, compatible.Count, batchWatch.Elapsed.TotalSeconds, compatible[idx].Name));
                            }
                        }
                    });
                    workers[w].IsBackground = true;
                    workers[w].Start();
                }
                for (int w = 0; w < workerCount; w++)
                {
                    workers[w].Join();
                }
            }

            if (cache != null) cache.Save();
            batchWatch.Stop();
            stats.ElapsedSeconds = batchWatch.Elapsed.TotalSeconds;

            if (onProgress != null)
            {
                onProgress(stats.Succeeded + stats.Failed + stats.Skipped, compatible.Count,
                    stats.Cancelled ? "Остановлено" : "Завершено");
            }

            double ratePerMin = stats.ElapsedSeconds > 0.2
                ? (stats.Succeeded / stats.ElapsedSeconds) * 60.0
                : 0.0;
            safeLog(string.Format(
                CultureInfo.InvariantCulture,
                "Итого: успешно {0} (Из кэша: {1}), пропущено: {2}, ошибок: {3} | Время: {4} ({5:0.1} док/мин).",
                stats.Succeeded, stats.FromCache, stats.Skipped, stats.Failed,
                RuntimeProfile.FormatDuration(stats.ElapsedSeconds), ratePerMin));

            FinalizeReport(opts, stats, safeLog);
            return stats;
        }

        private static string FormatEtaLabel(int done, int total, double elapsedSec, string currentName)
        {
            if (done <= 0 || total <= 1 || elapsedSec < 0.3) return currentName;
            double remaining = ((elapsedSec / done) * Math.Max(0, total - done));
            double perMin = (done / elapsedSec) * 60.0;
            return string.Format(CultureInfo.InvariantCulture,
                "{0} • ~{1} ({2:0.0} док/мин)",
                currentName, RuntimeProfile.FormatDuration(remaining), perMin);
        }

        private static void ProcessOneIndexed(
            FileItem item,
            int index,
            int total,
            BatchOptions opts,
            string commonBaseDir,
            ConversionCache cache,
            string paramsHash,
            WordComSession wordSession,
            Dictionary<string, int> imageSequence,
            Func<bool> isCancelled,
            Action waitIfPaused,
            Action<string> log,
            Action<int, int, string> onProgress,
            Action<string, string> onItemStatus,
            BatchStats stats,
            Stopwatch batchWatch,
            object statsLock)
        {
            Stopwatch itemWatch = Stopwatch.StartNew();
            if (statsLock == null && onProgress != null)
            {
                onProgress(index, total, FormatEtaLabel(index, total, batchWatch.Elapsed.TotalSeconds, item.Name));
            }
            if (onItemStatus != null) onItemStatus(item.FullPath, "Обработка...");
            log(string.Format("[{0}/{1}] {2}", index + 1, total, item.Name));

            BatchRecord rec = new BatchRecord();
            rec.InputPath = item.FullPath;
            rec.InputBytes = item.SizeBytes;

            try
            {
                string fileHash = cache != null ? ConversionCache.ComputeFileHash(item.FullPath) : null;
                string cachedOut;
                if (cache != null && fileHash != null && cache.TryGetHit(fileHash, paramsHash, out cachedOut))
                {
                    long cachedLen = new FileInfo(cachedOut).Length;
                    itemWatch.Stop();
                    rec.OutputPath = cachedOut;
                    rec.OutputBytes = cachedLen;
                    rec.Status = "Из кэша";
                    rec.ElapsedSeconds = itemWatch.Elapsed.TotalSeconds;
                    item.LastError = string.Empty;
                    RecordResult(stats, statsLock, rec, true, true, false, false, cachedOut, null);
                    if (onItemStatus != null) onItemStatus(item.FullPath, "Из кэша");
                    log("   [КЭШ] " + Path.GetFileName(cachedOut));
                    return;
                }

                int sequenceIndex = 0;
                if (imageSequence != null) imageSequence.TryGetValue(item.FullPath, out sequenceIndex);
                int pagesProcessed;
                string outPath = ProcessSingleItem(
                    item, opts, commonBaseDir, wordSession, sequenceIndex, isCancelled, waitIfPaused, log,
                    delegate(int pgDone, int pgTotal)
                    {
                        if (pgTotal >= 10 && (pgDone == 1 || pgDone % 10 == 0 || pgDone == pgTotal))
                        {
                            if (onItemStatus != null)
                            {
                                onItemStatus(item.FullPath, string.Format("Стр. {0}/{1}", pgDone, pgTotal));
                            }
                        }
                    },
                    out pagesProcessed);

                itemWatch.Stop();
                rec.PageCount = pagesProcessed;
                rec.ElapsedSeconds = itemWatch.Elapsed.TotalSeconds;

                if (isCancelled())
                {
                    rec.Status = "Отменено";
                    RecordResult(stats, statsLock, rec, false, false, true, false, null, null);
                    if (onItemStatus != null) onItemStatus(item.FullPath, "Отменено");
                    return;
                }

                if (outPath == "__SKIPPED__")
                {
                    rec.Status = "Пропущен";
                    RecordResult(stats, statsLock, rec, false, false, true, false, null, null);
                    if (onItemStatus != null) onItemStatus(item.FullPath, "Пропущен");
                }
                else if (!string.IsNullOrEmpty(outPath) && (File.Exists(outPath) || Directory.Exists(outPath)))
                {
                    if (File.Exists(outPath)) ValidateResult(outPath, item.FullPath, opts, log);
                    long outSize = File.Exists(outPath) ? new FileInfo(outPath).Length : 0L;
                    if (cache != null && fileHash != null && File.Exists(outPath))
                    {
                        cache.Put(fileHash, paramsHash, outPath, outSize);
                    }
                    rec.OutputPath = outPath;
                    rec.OutputBytes = outSize;
                    rec.Status = "Готово";
                    item.LastError = string.Empty;
                    RecordResult(stats, statsLock, rec, true, false, false, false, outPath, null);
                    if (onItemStatus != null) onItemStatus(item.FullPath, "Готово");
                    if (File.Exists(outPath))
                    {
                        log(string.Format("   [OK] {0} ({1}{2})",
                            Path.GetFileName(outPath),
                            AppConstants.FormatSize(outSize),
                            pagesProcessed > 0 ? string.Format(", {0} стр.", pagesProcessed) : string.Empty));
                    }
                    else
                    {
                        log(string.Format("   [OK] Папка: {0} ({1} частей)", outPath, pagesProcessed));
                    }
                }
                else
                {
                    rec.Status = "Ошибка";
                    rec.Error = "Выходной файл не создан";
                    item.LastError = rec.Error;
                    RecordResult(stats, statsLock, rec, false, false, false, true, null, item.FullPath);
                    if (onItemStatus != null) onItemStatus(item.FullPath, "Ошибка");
                }
            }
            catch (OperationCanceledException)
            {
                itemWatch.Stop();
                stats.Cancelled = true;
                rec.Status = "Отменено";
                rec.ElapsedSeconds = itemWatch.Elapsed.TotalSeconds;
                RecordResult(stats, statsLock, rec, false, false, true, false, null, null);
                if (onItemStatus != null) onItemStatus(item.FullPath, "Отменено");
            }
            catch (Exception ex)
            {
                itemWatch.Stop();
                rec.Status = "Ошибка";
                rec.Error = ex.Message;
                rec.ElapsedSeconds = itemWatch.Elapsed.TotalSeconds;
                item.LastError = ex.Message;
                RecordResult(stats, statsLock, rec, false, false, false, true, null, item.FullPath);
                if (onItemStatus != null) onItemStatus(item.FullPath, "Ошибка");
                log("   [ОШИБКА] " + ex.Message);
            }
        }

        // Structural checks are not a guarantee of OCR/layout accuracy.
        private static void ValidateResult(string output, string source, BatchOptions opts, Action<string> log)
        {
            if (new FileInfo(output).Length == 0)
                throw new InvalidDataException("Результат пуст.");
            string ext = Path.GetExtension(output).ToLowerInvariant();
            if (ext == ".pdf")
            {
                if (!PdfEngine.IsAvailable())
                {
                    log("   [ПРЕДУПРЕЖДЕНИЕ] PDF создан, но структурная проверка недоступна без PDFium.");
                    return;
                }
                int count = PdfEngine.GetPageCount(output);
                if (count < 1) throw new InvalidDataException("PDF не содержит страниц.");
                if ((opts.Mode == "pdf" || opts.Mode == "compress") &&
                    string.IsNullOrWhiteSpace(opts.PageRange) && count != PdfEngine.GetPageCount(source))
                    throw new InvalidDataException("Количество страниц результата не соответствует исходнику.");
            }
            else if (ext == ".docx" || ext == ".xlsx")
            {
                using (System.IO.Compression.ZipArchive zip = System.IO.Compression.ZipFile.OpenRead(output))
                {
                    string main = ext == ".docx" ? "word/document.xml" : "xl/workbook.xml";
                    foreach (string name in new string[] { "[Content_Types].xml", "_rels/.rels", main })
                    {
                        System.IO.Compression.ZipArchiveEntry entry = zip.GetEntry(name);
                        if (entry == null) throw new InvalidDataException("Некорректная структура Office: " + name);
                        System.Xml.XmlReaderSettings settings = new System.Xml.XmlReaderSettings();
                        settings.DtdProcessing = System.Xml.DtdProcessing.Prohibit;
                        settings.XmlResolver = null;
                        using (Stream stream = entry.Open())
                        using (System.Xml.XmlReader reader = System.Xml.XmlReader.Create(stream, settings))
                            while (reader.Read()) { }
                    }
                }
                log("   [ПРЕДУПРЕЖДЕНИЕ] Структура Office проверена; текст, числа и вёрстку сверьте с оригиналом.");
            }
        }

        private static void RecordResult(
            BatchStats stats,
            object statsLock,
            BatchRecord rec,
            bool ok,
            bool cached,
            bool skipped,
            bool failed,
            string outPath,
            string failedPath)
        {
            Action apply = delegate
            {
                stats.Records.Add(rec);
                stats.TotalInputBytes += rec.InputBytes;
                stats.TotalOutputBytes += rec.OutputBytes;
                stats.TotalPagesProcessed += rec.PageCount;
                if (ok) stats.Succeeded++;
                if (cached) stats.FromCache++;
                if (skipped) stats.Skipped++;
                if (failed) stats.Failed++;
                if (!string.IsNullOrEmpty(outPath)) stats.OutputFiles.Add(outPath);
                if (!string.IsNullOrEmpty(failedPath)) stats.FailedInputPaths.Add(failedPath);
            };
            if (statsLock != null)
            {
                lock (statsLock) { apply(); }
            }
            else
            {
                apply();
            }
        }

        private static string ProcessSingleItem(
            FileItem item,
            BatchOptions opts,
            string commonBaseDir,
            WordComSession wordSession,
            int sequenceIndex,
            Func<bool> isCancelled,
            Action waitIfPaused,
            Action<string> log,
            Action<int, int> onPageProgress,
            out int pagesProcessed)
        {
            pagesProcessed = 0;
            string rootForTree = !string.IsNullOrEmpty(item.SourceRoot) ? item.SourceRoot : commonBaseDir;
            string outDir = AtomicFile.ResolveOutputDir(item.FullPath, opts.OutputDir, rootForTree, opts.KeepTree);
            string stem = Path.GetFileNameWithoutExtension(item.FullPath);

            if (opts.Mode == "word")
            {
                if (opts.WordMode == "simple")
                {
                    string outPdf = AtomicFile.MakeUniquePathIfNeeded(Path.Combine(outDir, stem + ".pdf"), opts.NoOverwrite);
                    if (wordSession != null) wordSession.ConvertToPdf(item.FullPath, outPdf, 3, log, isCancelled, WordProcessSupervisor.DefaultTimeoutMilliseconds);
                    else WordProcessSupervisor.ConvertToPdf(item.FullPath, outPdf, 3, isCancelled, WordProcessSupervisor.DefaultTimeoutMilliseconds);
                    if (PdfEngine.IsAvailable())
                    {
                        try { pagesProcessed = PdfEngine.GetPageCount(outPdf); } catch { }
                    }
                    return outPdf;
                }
                string tempPdf = TempWorkspace.CreateFile("cu_w_", ".pdf");
                try
                {
                    log("   [ИНФО] Экспорт Word -> временный PDF...");
                    if (wordSession != null) wordSession.ConvertToPdf(item.FullPath, tempPdf, 3, log, isCancelled, WordProcessSupervisor.DefaultTimeoutMilliseconds);
                    else WordProcessSupervisor.ConvertToPdf(item.FullPath, tempPdf, 3, isCancelled, WordProcessSupervisor.DefaultTimeoutMilliseconds);
                    if (isCancelled()) return null;
                    log(string.Format("   [ИНФО] Потоковый эффект скана ({0} DPI, JPEG {1}%, шум {2:0.00})...",
                        opts.Dpi, opts.Quality, opts.Intensity));
                    return RasterizeToScanNamedPdf(tempPdf, outDir, stem, opts, isCancelled, waitIfPaused, onPageProgress, out pagesProcessed);
                }
                finally
                {
                    AtomicFile.TryDelete(tempPdf);
                }
            }

            if (opts.Mode == "pdf")
            {
                log(string.Format("   [ИНФО] Потоковый эффект скана ({0} DPI, JPEG {1}%, шум {2:0.00})...",
                    opts.Dpi, opts.Quality, opts.Intensity));
                return RasterizeToScanNamedPdf(item.FullPath, outDir, stem, opts, isCancelled, waitIfPaused, onPageProgress, out pagesProcessed);
            }

            if (opts.Mode == "image-compress" || opts.Mode == "image-convert")
            {
                waitIfPaused();
                if (isCancelled()) throw new OperationCanceledException("Обработка отменена.");
                long inputBytes;
                long outputBytes;
                // Изображения всегда пишутся с уникальным именем (_1, _2...), как в Python-версии.
                string imagePath = ImageProcessor.Process(item.FullPath, opts, outDir, true,
                    sequenceIndex, isCancelled, out inputBytes, out outputBytes);
                if (string.IsNullOrEmpty(imagePath))
                {
                    log("   [ИНФО] Экономии нет; копия не создана.");
                    return "__SKIPPED__";
                }
                log(string.Format("   [ИНФО] {0} -> {1} ({2:0.0}% экономии)",
                    AppConstants.FormatSize(inputBytes), AppConstants.FormatSize(outputBytes),
                    inputBytes > 0 ? (1.0 - (double)outputBytes / inputBytes) * 100.0 : 0.0));
                return imagePath;
            }

            if (opts.Mode == "compress")
            {
                string outPdf = AtomicFile.MakeUniquePathIfNeeded(Path.Combine(outDir, stem + "_сжатый.pdf"), opts.NoOverwrite);
                long origBytes = new FileInfo(item.FullPath).Length;
                long newBytes = PdfEngine.CompressPdfLossless(item.FullPath, outPdf, log);
                if (newBytes < 0) return "__SKIPPED__";
                try { pagesProcessed = PdfEngine.GetPageCount(outPdf); } catch { }
                double savedPct = origBytes > 0 ? (1.0 - (double)newBytes / origBytes) * 100.0 : 0.0;
                log(string.Format("   [ИНФО] {0} -> {1} ({2:0.0}% экономии)",
                    AppConstants.FormatSize(origBytes), AppConstants.FormatSize(newBytes), savedPct));
                return outPdf;
            }

            if (opts.Mode == "split")
            {
                string splitFolder = Path.Combine(outDir, stem + "_части");
                List<string> parts = PdfEngine.SplitPdfLossless(
                    item.FullPath, splitFolder, opts.SplitEvery, opts.PageRange, opts.NoOverwrite, isCancelled);
                pagesProcessed = parts.Count;
                return parts.Count > 0 ? splitFolder : null;
            }

            if (opts.Mode == "pdfdocx" || opts.Mode == "pdfxlsx")
            {
                bool excel = opts.Mode == "pdfxlsx";
                log("   [ИНФО] Текст извлекается напрямую, страницы без текста распознаются локально. Скан на странице с текстом может быть пропущен; проверьте результат. Таблицы приблизительные.");
                string output = Path.Combine(outDir, stem + (excel ? ".xlsx" : ".docx"));
                return PdfOfficeExporter.Convert(item.FullPath, output, excel, opts.OcrLang, opts.OcrDpi, isCancelled, log, out pagesProcessed);
            }

            if (opts.Mode == "md")
            {
                string outMd = AtomicFile.MakeUniquePathIfNeeded(Path.Combine(outDir, stem + ".md"), opts.NoOverwrite);
                bool ok = MarkdownConverters.ConvertFileToMarkdown(item.FullPath, outMd, opts, isCancelled, log);
                return ok ? outMd : null;
            }

            throw new InvalidOperationException("Неизвестный режим: " + opts.Mode);
        }

        private static string RasterizeToScanNamedPdf(
            string sourcePdf,
            string outDir,
            string stem,
            BatchOptions opts,
            Func<bool> isCancelled,
            Action waitIfPaused,
            Action<int, int> onPageProgress,
            out int pagesWritten)
        {
            pagesWritten = 0;
            string tempOut = Path.Combine(outDir, ".cu_scan_" + Guid.NewGuid().ToString("N") + ".pdf");
            try
            {
                long finalBytes;
                using (StreamingPdfWriter writer = new StreamingPdfWriter(tempOut, stem))
                {
                    pagesWritten = PdfEngine.RasterizePdfIntoWriter(
                        sourcePdf, writer,
                        opts.Dpi, opts.Intensity, opts.Quality,
                        opts.Grayscale, opts.MaxRotateDeg,
                        opts.PageRange, opts.StampText,
                        isCancelled, waitIfPaused, onPageProgress);
                    if (isCancelled() || pagesWritten == 0) return null;
                    finalBytes = writer.Complete();
                }
                long sizeKb = Math.Max(1L, (finalBytes + 1023L) / 1024L);
                string desiredPath = Path.Combine(outDir, string.Format("{0}_скан_{1}KB.pdf", stem, sizeKb));
                return AtomicFile.ReplaceFileUnique(tempOut, desiredPath, opts.NoOverwrite);
            }
            finally
            {
                AtomicFile.TryDelete(tempOut);
            }
        }

        private static void RunPdfMerge(
            List<FileItem> items,
            BatchOptions opts,
            Func<bool> isCancelled,
            Action waitIfPaused,
            Action<string> log,
            Action<int, int, string> onProgress,
            Action<string, string> onItemStatus,
            BatchStats stats,
            Stopwatch batchWatch)
        {
            string outDir = AtomicFile.ResolveOutputDir(items[0].FullPath, opts.OutputDir);
            string baseName = !string.IsNullOrWhiteSpace(opts.MergeName)
                ? Path.GetFileNameWithoutExtension(opts.MergeName)
                : "PDF_объединённый";
            // Always reserve a new name: the requested merge name might match an input
            // or an older result, and neither should be silently replaced.
            string outPdf = AtomicFile.ReserveUniquePath(Path.Combine(outDir, baseName + ".pdf"));

            List<string> inputs = new List<string>(items.Count);
            long inBytes = 0L;
            for (int i = 0; i < items.Count; i++)
            {
                inputs.Add(items[i].FullPath);
                inBytes += items[i].SizeBytes;
                if (onItemStatus != null) onItemStatus(items[i].FullPath, "В сборке");
            }

            try
            {
                log(string.Format("Объединение {0} PDF без потерь через PDFium...", items.Count));
                waitIfPaused();
                int totalPages = PdfEngine.MergePdfsLossless(inputs, outPdf, isCancelled,
                    delegate(int done, int total)
                    {
                        if (onProgress != null) onProgress(done, total, string.Format("Склейка {0}/{1}", done, total));
                    });
                if (isCancelled())
                {
                    stats.Cancelled = true;
                    return;
                }
                long outLen = new FileInfo(outPdf).Length;
                stats.Succeeded = items.Count;
                stats.TotalPagesProcessed = totalPages;
                stats.TotalInputBytes = inBytes;
                stats.TotalOutputBytes = outLen;
                stats.OutputFiles.Add(outPdf);
                for (int i = 0; i < items.Count; i++)
                {
                    if (onItemStatus != null) onItemStatus(items[i].FullPath, "Готово");
                }
                BatchRecord rec = new BatchRecord();
                rec.InputPath = string.Format("({0} файлов)", items.Count);
                rec.OutputPath = outPdf;
                rec.Status = "Готово";
                rec.InputBytes = inBytes;
                rec.OutputBytes = outLen;
                rec.PageCount = totalPages;
                rec.ElapsedSeconds = batchWatch.Elapsed.TotalSeconds;
                stats.Records.Add(rec);
                log(string.Format("[OK] Объединённый PDF: {0} ({1}, {2} стр.)",
                    Path.GetFileName(outPdf), AppConstants.FormatSize(outLen), totalPages));
            }
            catch (Exception ex)
            {
                stats.Failed = items.Count;
                for (int i = 0; i < items.Count; i++)
                {
                    stats.FailedInputPaths.Add(items[i].FullPath);
                    if (onItemStatus != null) onItemStatus(items[i].FullPath, "Ошибка");
                }
                log("[ОШИБКА] Склейка PDF: " + ex.Message);
            }
            finally
            {
                try
                {
                    if (File.Exists(outPdf) && new FileInfo(outPdf).Length == 0)
                        AtomicFile.TryDelete(outPdf);
                }
                catch { }
                batchWatch.Stop();
                stats.ElapsedSeconds = batchWatch.Elapsed.TotalSeconds;
            }
        }

        private static void RunWordMerge(
            List<FileItem> items,
            BatchOptions opts,
            Func<bool> isCancelled,
            Action waitIfPaused,
            Action<string> log,
            Action<int, int, string> onProgress,
            Action<string, string> onItemStatus,
            BatchStats stats,
            Stopwatch batchWatch)
        {
            string outDir = AtomicFile.ResolveOutputDir(items[0].FullPath, opts.OutputDir);
            string baseName = !string.IsNullOrWhiteSpace(opts.MergeName)
                ? Path.GetFileNameWithoutExtension(opts.MergeName)
                : (opts.WordMode == "merge_scan" ? "Документы_объединённый_скан" : "Документы_объединённый");

            string tempDir = TempWorkspace.CreateDir("cu_merge_");
            List<string> tempPdfs = new List<string>();
            List<FileItem> okItems = new List<FileItem>();
            try
            {
                WordInterop.RunOnSta(delegate
                {
                    using (WordComSession wordSession = new WordComSession(AppConstants.WordSessionRecycleEvery))
                    {
                        for (int i = 0; i < items.Count; i++)
                        {
                            waitIfPaused();
                            if (isCancelled())
                            {
                                stats.Cancelled = true;
                                log("[ОТМЕНА] Объединение прервано.");
                                return;
                            }
                            FileItem it = items[i];
                            if (onProgress != null) onProgress(i, items.Count + 1, FormatEtaLabel(i, items.Count, batchWatch.Elapsed.TotalSeconds, it.Name));
                            if (onItemStatus != null) onItemStatus(it.FullPath, "Экспорт...");
                            log(string.Format("[{0}/{1}] Экспорт: {2}", i + 1, items.Count, it.Name));
                            try
                            {
                                string partPdf = Path.Combine(tempDir, string.Format("part_{0:D5}.pdf", i));
                                wordSession.ConvertToPdf(it.FullPath, partPdf, 3, log, isCancelled, WordProcessSupervisor.DefaultTimeoutMilliseconds);
                                tempPdfs.Add(partPdf);
                                okItems.Add(it);
                                if (onItemStatus != null) onItemStatus(it.FullPath, "В сборке");
                            }
                            catch (OperationCanceledException)
                            {
                                stats.Cancelled = true;
                                return;
                            }
                            catch (Exception ex)
                            {
                                stats.Failed++;
                                stats.FailedInputPaths.Add(it.FullPath);
                                it.LastError = ex.Message;
                                if (onItemStatus != null) onItemStatus(it.FullPath, "Ошибка");
                                log("   [ОШИБКА] " + ex.Message);
                            }
                        }
                    }
                });

                if (tempPdfs.Count == 0 || stats.Cancelled) return;

                if (onProgress != null) onProgress(items.Count, items.Count + 1, "Сборка PDF...");
                string outPdf = AtomicFile.MakeUniquePathIfNeeded(Path.Combine(outDir, baseName + ".pdf"), opts.NoOverwrite);
                int totalPages = 0;

                if (opts.WordMode == "merge")
                {
                    log("Склейка страниц без потерь через PDFium...");
                    totalPages = PdfEngine.MergePdfsLossless(tempPdfs, outPdf, isCancelled, null);
                }
                else
                {
                    log("Потоковая склейка страниц с эффектом скана (~O(1) ОЗУ)...");
                    string tmpMerged = Path.Combine(tempDir, "merged.pdf");
                    using (StreamingPdfWriter writer = new StreamingPdfWriter(tmpMerged, baseName))
                    {
                        for (int i = 0; i < tempPdfs.Count; i++)
                        {
                            waitIfPaused();
                            if (isCancelled())
                            {
                                stats.Cancelled = true;
                                return;
                            }
                            totalPages += PdfEngine.RasterizePdfIntoWriter(
                                tempPdfs[i], writer,
                                opts.Dpi, opts.Intensity, opts.Quality,
                                opts.Grayscale, opts.MaxRotateDeg,
                                string.Empty, opts.StampText,
                                isCancelled, waitIfPaused, null);
                            // Удаляем временный PDF сразу после потоковой записи на диск
                            AtomicFile.TryDelete(tempPdfs[i]);
                        }
                        if (totalPages == 0) return;
                        long len = writer.Complete();
                        long kb = Math.Max(1L, (len + 1023L) / 1024L);
                        outPdf = AtomicFile.MakeUniquePathIfNeeded(
                            Path.Combine(outDir, string.Format("{0}_{1}KB.pdf", baseName, kb)),
                            opts.NoOverwrite);
                    }
                    AtomicFile.ReplaceFile(tmpMerged, outPdf);
                }

                long finalLen = new FileInfo(outPdf).Length;
                stats.Succeeded = okItems.Count;
                stats.TotalPagesProcessed = totalPages;
                stats.TotalOutputBytes = finalLen;
                stats.OutputFiles.Add(outPdf);
                for (int i = 0; i < okItems.Count; i++)
                {
                    if (onItemStatus != null) onItemStatus(okItems[i].FullPath, "Готово");
                }
                log(string.Format("[OK] Объединённый PDF: {0} ({1}, {2} стр.)",
                    Path.GetFileName(outPdf), AppConstants.FormatSize(finalLen), totalPages));
                if (onProgress != null) onProgress(items.Count + 1, items.Count + 1, "Завершено");
            }
            finally
            {
                batchWatch.Stop();
                stats.ElapsedSeconds = batchWatch.Elapsed.TotalSeconds;
                AtomicFile.TryDeleteDirectory(tempDir);
            }
        }

        private static void FinalizeReport(BatchOptions opts, BatchStats stats, Action<string> log)
        {
            if (string.IsNullOrWhiteSpace(opts.ReportPath)) return;
            try
            {
                WriteCsvReport(opts.ReportPath, stats);
                log("[ОТЧЁТ] CSV сохранён: " + opts.ReportPath);
            }
            catch (Exception ex)
            {
                log("[ПРЕДУПРЕЖДЕНИЕ] Не удалось сохранить CSV-отчёт: " + ex.Message);
            }
        }

        public static void WriteCsvReport(string path, BatchStats stats)
        {
            StringBuilder sb = new StringBuilder();
            sb.AppendLine("Файл;Статус;Вход (байт);Выход (байт);Экономия %;Страниц;Время (с);Выходной файл;Ошибка");
            for (int i = 0; i < stats.Records.Count; i++)
            {
                BatchRecord r = stats.Records[i];
                double saved = (r.InputBytes > 0 && r.OutputBytes > 0)
                    ? (1.0 - (double)r.OutputBytes / r.InputBytes) * 100.0
                    : 0.0;
                sb.Append(CsvEscape(r.InputPath)).Append(';')
                  .Append(CsvEscape(r.Status)).Append(';')
                  .Append(r.InputBytes).Append(';')
                  .Append(r.OutputBytes).Append(';')
                  .Append(saved.ToString("0.0", CultureInfo.InvariantCulture)).Append(';')
                  .Append(r.PageCount).Append(';')
                  .Append(r.ElapsedSeconds.ToString("0.00", CultureInfo.InvariantCulture)).Append(';')
                  .Append(CsvEscape(r.OutputPath)).Append(';')
                  .Append(CsvEscape(r.Error)).AppendLine();
            }
            AtomicFile.WriteAllTextUtf8Bom(path, sb.ToString());
        }

        private static string CsvEscape(string s)
        {
            if (string.IsNullOrEmpty(s)) return string.Empty;
            string cleaned = s.Replace("\r", " ").Replace("\n", " ");
            if (cleaned.IndexOf(';') >= 0 || cleaned.IndexOf('"') >= 0)
            {
                return "\"" + cleaned.Replace("\"", "\"\"") + "\"";
            }
            return cleaned;
        }
    }
}
