package com.rimlin.converterunified

import android.content.Context
import android.net.Uri
import java.io.File

/** Policy is independent of provider I/O and does not claim OCR/layout confidence. */
object PreflightPolicy {
    fun warnings(settings: ConversionSettings, freeCacheBytes: Long, missingLanguages: Set<String>): List<String> {
        val result = mutableListOf<String>()
        if (settings.mode == ConversionMode.PDF_SCAN || (settings.mode == ConversionMode.WORD &&
                settings.wordMode in setOf(WordMode.SCAN, WordMode.SAFE_FLATTEN))) {
            result += "Растеризация: поиск, редактирование и интерактивные элементы могут быть потеряны."
        }
        if (settings.mode in setOf(ConversionMode.PDF_WORD, ConversionMode.PDF_EXCEL)) {
            result += "PDF → Office: извлечение приблизительное; текст, числа и таблицы сверьте с оригиналом."
        }
        if (settings.mode == ConversionMode.WORD) result += "Android экспортирует DOCX/RTF упрощённо, без Microsoft Word."
        if (settings.mode in setOf(ConversionMode.MARKDOWN, ConversionMode.PDF_WORD, ConversionMode.PDF_EXCEL) && missingLanguages.isNotEmpty()) {
            result += "Нет моделей OCR: ${missingLanguages.sorted().joinToString(" + ")}. Текстовый PDF может обрабатываться без OCR, сканы — нет."
        }
        result += if (freeCacheBytes > 0) "Кэш: свободно ${freeCacheBytes / (1024 * 1024)} МБ." else "Свободное место кэша не определено."
        if (freeCacheBytes in 1 until 512L * 1024 * 1024) result += "Мало места в кэше: нужны временные копии входов и результатов."
        result += "Место внешнего/облачного провайдера не оценено. Проверка не резервирует диск и не гарантирует последующий доступ."
        return result
    }
}

data class AndroidPreflightResult(val count: Int, val errors: List<String>, val warnings: List<String>) {
    fun summary(): String = "Подходящих файлов: $count\nИсходники не изменяются.\n\n" + warnings.joinToString("\n\n")
}

object AndroidPreflight {
    fun inspect(context: Context, files: List<SelectedFile>, settings: ConversionSettings,
                outputTree: Uri?, isCancelled: () -> Boolean): AndroidPreflightResult {
        val errors = mutableListOf<String>()
        fun checkCancellation() { if (isCancelled()) throw InterruptedException("Проверка отменена") }
        if (files.isEmpty()) errors += "Нет подходящих файлов"
        for (item in files) {
            checkCancellation()
            try {
                if (item.sizeBytes > 1024L * 1024 * 1024) throw IllegalArgumentException("Файл превышает лимит 1 ГБ")
                val input = context.contentResolver.openInputStream(item.uri)
                    ?: throw java.io.IOException("Провайдер не открыл файл")
                input.use { it.read() }
            } catch (error: Exception) {
                errors += "${item.name}: ${error.message ?: error.javaClass.simpleName}"
            }
        }
        checkCancellation()
        try {
            val probe = File.createTempFile("cu_probe_", ".tmp", context.cacheDir)
            try { probe.outputStream().use { it.write(1) } }
            finally { if (!probe.delete()) throw java.io.IOException("Не удалена проба кэша: ${probe.name}") }
        } catch (error: Exception) { errors += "Кэш недоступен: ${error.message}" }
        if (errors.isEmpty()) checkCancellation()
        // Avoid creating provider documents when input checks have already failed.
        if (errors.isEmpty()) {
            try { OutputRepository(context).probeDestination(outputTree, isCancelled) }
            catch (error: InterruptedException) { throw error }
            catch (error: Exception) { errors += "Назначение недоступно: ${error.message}" }
        }
        if (errors.isEmpty()) checkCancellation()
        val missing = OcrEngine(context).missingLanguages(settings.ocrLanguage)
        if (settings.mode == ConversionMode.MARKDOWN && settings.forceOcr && files.any { it.extension == "pdf" } && missing.isNotEmpty()) {
            errors += "Принудительный OCR требует модели: ${missing.sorted().joinToString(" + ")}. Загрузите их перед запуском."
        }
        val warnings = PreflightPolicy.warnings(settings, context.cacheDir.usableSpace, missing).toMutableList()
        warnings += if (outputTree == null) "Назначение: Downloads/Converter Unified" else "Назначение: выбранная SAF-папка"
        return AndroidPreflightResult(files.size, errors, warnings)
    }
}
