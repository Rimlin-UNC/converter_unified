package com.rimlin.converterunified

import android.content.Context
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.Locale
import java.util.UUID

class ConversionEngine(context: Context) {
    private val appContext = context.applicationContext
    private val markdownConverter = MarkdownConverter(appContext)

    init {
        PdfBoxRuntime.initialize(appContext)
    }

    fun processSingle(
        input: File,
        originalName: String,
        settings: ConversionSettings,
        workDirectory: File,
        sourceTextForLearning: String? = null,
        isCancelled: () -> Boolean = { false },
        onProgress: (String) -> Unit = {}
    ): List<GeneratedDocument> {
        workDirectory.mkdirs()
        val stem = FileSupport.safeStem(originalName)
        return when (settings.mode) {
            ConversionMode.WORD -> convertWord(input, originalName, stem, settings, workDirectory, isCancelled, onProgress)
            ConversionMode.PDF_WORD, ConversionMode.PDF_EXCEL -> {
                val excel = settings.mode == ConversionMode.PDF_EXCEL
                val ext = if (excel) "xlsx" else "docx"
                val output = File(workDirectory, "office_${UUID.randomUUID()}.$ext")
                onProgress("Страницы без текста распознаются через OCR. Скан, встроенный в страницу с текстом, может быть пропущен; проверьте результат.")
                PdfOfficeExporter.export(input, output, excel, markdownConverter.ocrEngine(), settings.ocrLanguage, isCancelled, onProgress)
                listOf(GeneratedDocument(output, "$stem.$ext", FileSupport.outputMime("file.$ext")))
            }
            ConversionMode.PDF_SCAN -> scanPdf(input, originalName, stem, settings, workDirectory, isCancelled, onProgress)
            ConversionMode.COMPRESS -> compressPdf(input, stem, workDirectory, isCancelled)
            ConversionMode.MARKDOWN -> convertMarkdown(input, originalName, stem, settings, workDirectory, sourceTextForLearning, isCancelled, onProgress)
            ConversionMode.SPLIT -> splitPdf(input, stem, settings, workDirectory, isCancelled, onProgress)
            ConversionMode.IMAGE_COMPRESS, ConversionMode.IMAGE_CONVERT -> {
                val generated = ImageProcessor.process(
                    input, originalName, settings.mode, settings.imageFormat, settings.imageQuality,
                    workDirectory, isCancelled, onProgress
                )
                if (generated == null) emptyList() else listOf(generated)
            }
            ConversionMode.MERGE -> throw IllegalArgumentException("Объединение обрабатывается одним общим заданием")
        }
    }

    fun mergePdfs(
        inputs: List<Pair<File, String>>,
        settings: ConversionSettings,
        workDirectory: File,
        isCancelled: () -> Boolean = { false },
        onProgress: (String) -> Unit = {}
    ): GeneratedDocument {
        require(settings.mode == ConversionMode.MERGE)
        val output = newWorkFile(workDirectory, "merged")
        val names = inputs.map { it.second }
        val requested = settings.mergeName.trim().take(100).ifBlank { "PDF_объединённый" }
        val outputName = "${FileSupport.safeStem(requested)}.pdf"
        onProgress("Объединение ${inputs.size} PDF-файлов…")
        val count = PdfOperations.merge(inputs.map { it.first }, output, isCancelled)
        onProgress("Готово: $count страниц из ${names.size} файлов")
        return GeneratedDocument(output, outputName, "application/pdf")
    }

    fun markdownSourceText(file: File): String? = try {
        when (file.extension.lowercase(Locale.ROOT)) {
            "docx" -> OfficeDocumentReader.readDocx(file).blocks.joinToString("\n") { it.plainText }
            "rtf" -> OfficeDocumentReader.readRtf(file).blocks.joinToString("\n") { it.plainText }
            else -> null
        }
    } catch (_: Exception) {
        null
    }

    fun clearCache() = markdownConverter.clearCache()
    fun correctionStore(): CorrectionStore = markdownConverter.correctionStore()
    fun ocrEngine(): OcrEngine = markdownConverter.ocrEngine()

    private fun convertWord(
        input: File,
        originalName: String,
        stem: String,
        settings: ConversionSettings,
        workDirectory: File,
        isCancelled: () -> Boolean,
        onProgress: (String) -> Unit
    ): List<GeneratedDocument> {
        onProgress("Чтение Word/RTF…")
        val hideImages = settings.wordMode == WordMode.SAFE_TRANSPARENT
        val document = when (input.extension.lowercase(Locale.ROOT)) {
            "docx" -> OfficeDocumentReader.readDocx(input, hideImages)
            "rtf" -> OfficeDocumentReader.readRtf(input)
            else -> throw IllegalArgumentException("На Android поддерживаются DOCX и RTF; бинарный .doc требует Word COM")
        }
        if (document.blocks.isEmpty()) throw IllegalArgumentException("В документе не найден текст")
        val basePdf = newWorkFile(workDirectory, "word-base")
        WordPdfRenderer.write(document, basePdf, isCancelled)
        val needsRaster = settings.wordMode == WordMode.SCAN || settings.wordMode == WordMode.SAFE_FLATTEN
        if (!needsRaster) {
            return listOf(GeneratedDocument(basePdf, "$stem.pdf", "application/pdf"))
        }
        val output = newWorkFile(workDirectory, "word-raster")
        try {
            val effect = if (settings.wordMode == WordMode.SCAN) {
                PageEffect(settings.rotationDegrees, settings.artifactStrength)
            } else PageEffect(0f, 0f)
            PdfRasterizer.rasterize(
                basePdf,
                output,
                settings.dpi,
                settings.jpegQuality,
                settings.grayscale,
                effect,
                if (settings.wordMode == WordMode.SCAN) settings.scanRules else "",
                settings.stampText,
                isCancelled,
                { current, total -> onProgress("Обработка страниц: $current / $total") }
            )
        } finally {
            basePdf.delete()
        }
        val sizeKb = ((output.length() + 1023) / 1024).coerceAtLeast(1)
        val suffix = if (settings.wordMode == WordMode.SCAN) "_скан_${sizeKb}KB" else "_сплющенный"
        onProgress("PDF подготовлен: режим «${settings.wordMode.label}»")
        return listOf(GeneratedDocument(output, "$stem$suffix.pdf", "application/pdf"))
    }

    private fun scanPdf(
        input: File,
        originalName: String,
        stem: String,
        settings: ConversionSettings,
        workDirectory: File,
        isCancelled: () -> Boolean,
        onProgress: (String) -> Unit
    ): List<GeneratedDocument> {
        val output = newWorkFile(workDirectory, "scan")
        val count = PdfRasterizer.rasterize(
            input,
            output,
            settings.dpi,
            settings.jpegQuality,
            settings.grayscale,
            PageEffect(settings.rotationDegrees, settings.artifactStrength),
            settings.scanRules,
            settings.stampText,
            isCancelled,
            { current, total -> onProgress("Страница $current из $total") }
        )
        val sizeKb = ((output.length() + 1023) / 1024).coerceAtLeast(1)
        onProgress("Готово: $count страниц, $sizeKb КБ")
        return listOf(GeneratedDocument(output, "${stem}_скан_${sizeKb}KB.pdf", "application/pdf"))
    }

    private fun compressPdf(
        input: File,
        stem: String,
        workDirectory: File,
        isCancelled: () -> Boolean
    ): List<GeneratedDocument> {
        val output = newWorkFile(workDirectory, "compressed")
        val result = PdfOperations.compress(input, output, isCancelled)
        if (result == null) {
            output.delete()
            throw NoCompressionBenefitException("Структурное пересохранение не уменьшило файл; исходник оставлен без изменений")
        }
        return listOf(GeneratedDocument(result, "${stem}_сжатый.pdf", "application/pdf"))
    }

    private fun convertMarkdown(
        input: File,
        originalName: String,
        stem: String,
        settings: ConversionSettings,
        workDirectory: File,
        sourceTextForLearning: String?,
        isCancelled: () -> Boolean,
        onProgress: (String) -> Unit
    ): List<GeneratedDocument> {
        onProgress("Конвертация ${originalName} в Markdown…")
        val text = markdownConverter.convert(input, settings, sourceTextForLearning, isCancelled, onProgress)
        if (isCancelled()) throw InterruptedException("Обработка отменена")
        val output = newWorkFile(workDirectory, "markdown")
        writeAtomically(output, text)
        return listOf(GeneratedDocument(output, "$stem.md", "text/markdown"))
    }

    private fun splitPdf(
        input: File,
        stem: String,
        settings: ConversionSettings,
        workDirectory: File,
        isCancelled: () -> Boolean,
        onProgress: (String) -> Unit
    ): List<GeneratedDocument> {
        val outputDir = File(workDirectory, "split").apply { mkdirs() }
        val parts = PdfOperations.split(
            input,
            outputDir,
            settings.splitEveryPages,
            settings.pageRange,
            isCancelled
        )
        onProgress("Создано частей: ${parts.size}")
        return parts.map { part ->
            val displayName = part.name.replaceFirst(Regex("^${Regex.escape(FileSupport.safeStem(input.name))}"), stem)
            GeneratedDocument(part, displayName, "application/pdf")
        }
    }

    private fun newWorkFile(directory: File, prefix: String): File {
        directory.mkdirs()
        return File(directory, "${prefix}_${UUID.randomUUID()}.pdf")
    }

    private fun writeAtomically(output: File, text: String) {
        output.parentFile?.mkdirs()
        val temp = File(output.parentFile ?: output.absoluteFile.parentFile, ".${output.name}.tmp")
        try {
            FileOutputStream(temp).use { stream ->
                stream.write(text.toByteArray(Charsets.UTF_8))
                stream.fd.sync()
            }
            if (output.exists()) throw IOException("Целевой файл уже существует")
            if (!temp.renameTo(output)) throw IOException("Не удалось сохранить Markdown")
        } finally {
            temp.delete()
        }
    }
}

class NoCompressionBenefitException(message: String) : IOException(message)
