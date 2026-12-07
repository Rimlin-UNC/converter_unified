using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;

namespace ConverterUnified
{
    internal static class BatchProcessor
    {
        public static string BuildEnvironmentReport()
        {
            StringBuilder sb = new StringBuilder();
            sb.AppendLine(string.Format("{0} v{1} (Native .NET Framework 4.8)", AppConstants.AppName, AppConstants.Version));
            sb.AppendLine("==========================================================");
            sb.AppendLine(string.Format("ОС: {0} ({1}-bit процесс)",
                Environment.OSVersion.VersionString, Environment.Is64BitProcess ? 64 : 32));
            sb.AppendLine(string.Format("CLR: {0}", Environment.Version));
            sb.AppendLine();
            sb.AppendLine("Компоненты:");

            bool hasPdfium = PdfEngine.IsAvailable();
            sb.AppendLine(string.Format("  [{0}] PDFium (PDF рендер / текст / склейка / сжатие): {1}",
                hasPdfium ? "OK" : "--",
                hasPdfium ? PdfEngine.LoadedDllPath : PdfEngine.LastInitError));

            sb.AppendLine(string.Format("  [OK] GDI+ ScanEffects & PurePdfWriter (эффекты сканера, запись PDF 1.4)"));
            sb.AppendLine(string.Format("  [OK] Встроенные Markdown-конвертеры (.docx, .rtf, .html, .epub, .csv, .json, .xml, .txt)"));

            bool hasWord = WordInterop.IsWordInstalled();
            sb.AppendLine(string.Format("  [{0}] Microsoft Word COM (Word -> PDF, чтение .doc)",
                hasWord ? "OK" : "--"));

            string tess = MarkdownConverters.FindTesseractExe();
            sb.AppendLine(string.Format("  [{0}] Tesseract OCR (распознавание сканов PDF): {1}",
                tess != null ? "OK" : "--",
                tess ?? "не найден (установите через setup-ocr.ps1)"));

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
            BatchStats stats = new BatchStats();
            if (log == null) log = delegate(string s) { };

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
                log("[ИНФО] Нет подходящих файлов для выбранного режима: " + AppConstants.ModeDisplayName(opts.Mode));
                return stats;
            }

            Func<bool> isCancelled = delegate()
            {
                return cancelEvent != null && cancelEvent.WaitOne(0);
            };

            string cacheBaseDir = !string.IsNullOrWhiteSpace(opts.OutputDir)
                ? opts.OutputDir
                : Path.GetDirectoryName(compatible[0].FullPath);
            ConversionCache cache = opts.UseCache ? new ConversionCache(cacheBaseDir) : null;
            string paramsHash = opts.ComputeParamsHash();

            // Специальные подрежимы объединения Word (merge / merge_scan)
            if (opts.Mode == "word" && (opts.WordMode == "merge" || opts.WordMode == "merge_scan"))
            {
                RunWordMerge(compatible, opts, isCancelled, log, onProgress, onItemStatus, stats);
                return stats;
            }

            for (int i = 0; i < compatible.Count; i++)
            {
                if (isCancelled())
                {
                    stats.Cancelled = true;
                    log("[ОТМЕНА] Обработка остановлена пользователем.");
                    break;
                }

                FileItem item = compatible[i];
                if (onProgress != null) onProgress(i, compatible.Count, item.Name);
                if (onItemStatus != null) onItemStatus(item.FullPath, "Обработка...");
                log(string.Format("[{0}/{1}] {2}", i + 1, compatible.Count, item.Name));

                try
                {
                    string fileHash = cache != null ? ConversionCache.ComputeFileHash(item.FullPath) : null;
                    string cachedOut;
                    if (cache != null && fileHash != null && cache.TryGetHit(fileHash, paramsHash, out cachedOut))
                    {
                        stats.FromCache++;
                        stats.Succeeded++;
                        stats.OutputFiles.Add(cachedOut);
                        if (onItemStatus != null) onItemStatus(item.FullPath, "Из кэша");
                        log("   [КЭШ] " + Path.GetFileName(cachedOut));
                        continue;
                    }

                    string outPath = ProcessSingleItem(item, opts, isCancelled, log);
                    if (isCancelled())
                    {
                        stats.Cancelled = true;
                        if (onItemStatus != null) onItemStatus(item.FullPath, "Отменено");
                        break;
                    }

                    if (outPath == "__SKIPPED__")
                    {
                        stats.Skipped++;
                        if (onItemStatus != null) onItemStatus(item.FullPath, "Пропущен");
                    }
                    else if (!string.IsNullOrEmpty(outPath) && File.Exists(outPath))
                    {
                        stats.Succeeded++;
                        stats.OutputFiles.Add(outPath);
                        long outSize = new FileInfo(outPath).Length;
                        if (cache != null && fileHash != null)
                        {
                            cache.Put(fileHash, paramsHash, outPath, outSize);
                        }
                        if (onItemStatus != null) onItemStatus(item.FullPath, "Готово");
                        log(string.Format("   [OK] {0} ({1})", Path.GetFileName(outPath), AppConstants.FormatSize(outSize)));
                    }
                    else
                    {
                        stats.Failed++;
                        if (onItemStatus != null) onItemStatus(item.FullPath, "Ошибка");
                    }
                }
                catch (Exception ex)
                {
                    stats.Failed++;
                    if (onItemStatus != null) onItemStatus(item.FullPath, "Ошибка");
                    log("   [ОШИБКА] " + ex.Message);
                }
            }

            if (cache != null) cache.Save();
            if (onProgress != null) onProgress(compatible.Count, compatible.Count, "Завершено");

            log(string.Format(
                "Итого: успешно {0} (Из кэша: {1}), пропущено: {2}, ошибок: {3}.",
                stats.Succeeded, stats.FromCache, stats.Skipped, stats.Failed));
            return stats;
        }

        private static string ProcessSingleItem(
            FileItem item,
            BatchOptions opts,
            Func<bool> isCancelled,
            Action<string> log)
        {
            string outDir = AtomicFile.ResolveOutputDir(item.FullPath, opts.OutputDir);
            string stem = Path.GetFileNameWithoutExtension(item.FullPath);

            if (opts.Mode == "word")
            {
                if (opts.WordMode == "simple")
                {
                    string outPdf = Path.Combine(outDir, stem + ".pdf");
                    WordInterop.ConvertToPdf(item.FullPath, outPdf, 3, log);
                    return outPdf;
                }
                // По умолчанию: word_mode == "scan"
                string tempPdf = Path.Combine(Path.GetTempPath(), "cu_w_" + Guid.NewGuid().ToString("N") + ".pdf");
                try
                {
                    log("   [ИНФО] Экспорт Word -> временный PDF...");
                    WordInterop.ConvertToPdf(item.FullPath, tempPdf, 3, log);
                    if (isCancelled()) return null;
                    log(string.Format("   [ИНФО] Эффект скана ({0} DPI, качество {1}%, шум {2:0.00})...",
                        opts.Dpi, opts.Quality, opts.Intensity));
                    return RasterizeToScanNamedPdf(tempPdf, outDir, stem, opts, isCancelled);
                }
                finally
                {
                    AtomicFile.TryDelete(tempPdf);
                }
            }

            if (opts.Mode == "pdf")
            {
                log(string.Format("   [ИНФО] Эффект скана ({0} DPI, качество {1}%, шум {2:0.00})...",
                    opts.Dpi, opts.Quality, opts.Intensity));
                return RasterizeToScanNamedPdf(item.FullPath, outDir, stem, opts, isCancelled);
            }

            if (opts.Mode == "compress")
            {
                string outPdf = Path.Combine(outDir, stem + "_сжатый.pdf");
                long origBytes = new FileInfo(item.FullPath).Length;
                long newBytes = PdfEngine.CompressPdfLossless(item.FullPath, outPdf, log);
                if (newBytes < 0) return "__SKIPPED__";
                double savedPct = origBytes > 0 ? (1.0 - (double)newBytes / origBytes) * 100.0 : 0.0;
                log(string.Format("   [ИНФО] {0} -> {1} ({2:0.0}% экономии)",
                    AppConstants.FormatSize(origBytes), AppConstants.FormatSize(newBytes), savedPct));
                return outPdf;
            }

            if (opts.Mode == "md")
            {
                string outMd = Path.Combine(outDir, stem + ".md");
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
            Func<bool> isCancelled)
        {
            List<PdfJpegPage> pages = PdfEngine.RasterizePdfWithScan(
                sourcePdf, opts.Dpi, opts.Intensity, opts.Quality,
                opts.Grayscale, opts.MaxRotateDeg, isCancelled, null);
            if (isCancelled() || pages.Count == 0) return null;

            string tempOut = Path.Combine(outDir, ".cu_scan_" + Guid.NewGuid().ToString("N") + ".pdf");
            try
            {
                PurePdfWriter.WriteJpegPages(pages, tempOut);
                long sizeKb = Math.Max(1L, (new FileInfo(tempOut).Length + 1023L) / 1024L);
                string finalPath = Path.Combine(outDir, string.Format("{0}_скан_{1}KB.pdf", stem, sizeKb));
                AtomicFile.ReplaceFile(tempOut, finalPath);
                return finalPath;
            }
            finally
            {
                AtomicFile.TryDelete(tempOut);
            }
        }

        private static void RunWordMerge(
            List<FileItem> items,
            BatchOptions opts,
            Func<bool> isCancelled,
            Action<string> log,
            Action<int, int, string> onProgress,
            Action<string, string> onItemStatus,
            BatchStats stats)
        {
            string outDir = AtomicFile.ResolveOutputDir(items[0].FullPath, opts.OutputDir);
            string baseName = !string.IsNullOrWhiteSpace(opts.MergeName)
                ? Path.GetFileNameWithoutExtension(opts.MergeName)
                : (opts.WordMode == "merge_scan" ? "Документы_объединённый_скан" : "Документы_объединённый");

            string tempDir = Path.Combine(Path.GetTempPath(), "cu_merge_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(tempDir);
            List<string> tempPdfs = new List<string>();
            try
            {
                for (int i = 0; i < items.Count; i++)
                {
                    if (isCancelled())
                    {
                        stats.Cancelled = true;
                        log("[ОТМЕНА] Объединение прервано.");
                        return;
                    }
                    FileItem it = items[i];
                    if (onProgress != null) onProgress(i, items.Count + 1, it.Name);
                    if (onItemStatus != null) onItemStatus(it.FullPath, "Экспорт...");
                    log(string.Format("[{0}/{1}] Экспорт: {2}", i + 1, items.Count, it.Name));
                    try
                    {
                        string partPdf = Path.Combine(tempDir, string.Format("part_{0:D4}.pdf", i));
                        WordInterop.ConvertToPdf(it.FullPath, partPdf, 3, log);
                        tempPdfs.Add(partPdf);
                        if (onItemStatus != null) onItemStatus(it.FullPath, "В сборке");
                    }
                    catch (Exception ex)
                    {
                        stats.Failed++;
                        if (onItemStatus != null) onItemStatus(it.FullPath, "Ошибка");
                        log("   [ОШИБКА] " + ex.Message);
                    }
                }

                if (tempPdfs.Count == 0) return;

                if (onProgress != null) onProgress(items.Count, items.Count + 1, "Сборка PDF...");
                string outPdf = Path.Combine(outDir, baseName + ".pdf");

                if (opts.WordMode == "merge")
                {
                    log("Склейка страниц без потерь через PDFium...");
                    PdfEngine.MergePdfsLossless(tempPdfs, outPdf);
                }
                else
                {
                    log("Склейка страниц с эффектом скана...");
                    List<PdfJpegPage> allPages = new List<PdfJpegPage>();
                    for (int i = 0; i < tempPdfs.Count; i++)
                    {
                        if (isCancelled())
                        {
                            stats.Cancelled = true;
                            return;
                        }
                        List<PdfJpegPage> chunk = PdfEngine.RasterizePdfWithScan(
                            tempPdfs[i], opts.Dpi, opts.Intensity, opts.Quality,
                            opts.Grayscale, opts.MaxRotateDeg, isCancelled, null);
                        allPages.AddRange(chunk);
                    }
                    string tmpMerged = Path.Combine(tempDir, "merged.pdf");
                    PurePdfWriter.WriteJpegPages(allPages, tmpMerged);
                    long kb = Math.Max(1L, (new FileInfo(tmpMerged).Length + 1023L) / 1024L);
                    outPdf = Path.Combine(outDir, string.Format("{0}_{1}KB.pdf", baseName, kb));
                    AtomicFile.ReplaceFile(tmpMerged, outPdf);
                }

                stats.Succeeded = tempPdfs.Count;
                stats.OutputFiles.Add(outPdf);
                for (int i = 0; i < items.Count; i++)
                {
                    if (onItemStatus != null) onItemStatus(items[i].FullPath, "Готово");
                }
                long finalLen = new FileInfo(outPdf).Length;
                log(string.Format("[OK] Объединённый PDF: {0} ({1})", Path.GetFileName(outPdf), AppConstants.FormatSize(finalLen)));
                if (onProgress != null) onProgress(items.Count + 1, items.Count + 1, "Завершено");
            }
            finally
            {
                AtomicFile.TryDeleteDirectory(tempDir);
            }
        }
    }
}
