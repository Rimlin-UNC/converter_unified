package com.rimlin.converterunified

import android.net.Uri
import java.io.File

val ANDROID_APP_VERSION: String
    get() = BuildConfig.VERSION_NAME

/** Android-native modes corresponding to the supported document workflows. */
enum class ConversionMode(val title: String, val description: String) {
    WORD("Word / RTF → PDF", "DOCX и RTF; обычный PDF или вариант скана"),
    PDF_WORD("PDF → Word", "PDF и сканы → DOCX (локальный OCR)"),
    PDF_EXCEL("PDF → Excel", "PDF и сканы → XLSX (локальный OCR)"),
    PDF_SCAN("PDF → скан-PDF", "Растеризация, DPI, поворот и эффекты сканера"),
    COMPRESS("Сжать PDF", "Пересохранение без ухудшения страниц; результат только при экономии"),
    MARKDOWN("В Markdown", "Документы, таблицы, EPUB и текст PDF с OCR сканов"),
    MERGE("Объединить PDF", "Собрать выбранные PDF в один документ"),
    SPLIT("Разделить PDF", "Части по диапазону страниц или заданному числу страниц"),
    IMAGE_COMPRESS("Сжать JPEG/PNG", "Сохранить уменьшенную копию, только если она меньше"),
    IMAGE_CONVERT("Изменить формат изображения", "Пакетная конвертация JPEG ↔ PNG")
}

enum class WordMode(val label: String) {
    NORMAL("Обычный PDF"),
    SCAN("Эффект скана"),
    SAFE_FLATTEN("Сплющенный PDF"),
    SAFE_ASIS("Без метаданных"),
    SAFE_TRANSPARENT("Скрыть изображения")
}

data class SelectedFile(
    val uri: Uri,
    val name: String,
    val sizeBytes: Long,
    val sourceTree: String? = null,
    var selected: Boolean = true,
    var pdfAssessment: String = ""
) {
    val extension: String get() = name.substringAfterLast('.', "").lowercase()
    val id: String get() = uri.toString()
}

data class GeneratedDocument(
    val file: File,
    val displayName: String,
    val mimeType: String
)

data class ConversionSettings(
    val mode: ConversionMode = ConversionMode.WORD,
    val wordMode: WordMode = WordMode.SCAN,
    val dpi: Int = 200,
    val jpegQuality: Int = 75,
    val grayscale: Boolean = false,
    val rotationDegrees: Float = 0f,
    val artifactStrength: Float = 0f,
    val scanRules: String = "",
    val ocrLanguage: String = "rus+eng",
    val forceOcr: Boolean = false,
    val smartOcr: Boolean = true,
    val preprocessOcr: Boolean = false,
    val cleanMarkdown: Boolean = true,
    val useCache: Boolean = true,
    val splitEveryPages: Int = 1,
    val pageRange: String = "",
    val mergeName: String = "PDF_объединённый",
    val stampText: String = "",
    val imageFormat: String = "jpeg",
    val imageQuality: Int = 85,
    val imageResizeMode: String = "none",
    val imageResizeValue: Int = 0,
    val imageNameTemplate: String = "",
    val imageStartNumber: Int = 1,
    val imageWatermarkText: String = "",
    val imageWatermarkPosition: String = "br",
    val imageWatermarkOpacity: Int = 60
) {
    fun cacheFingerprint(): String = listOf(
        mode.name, wordMode.name, dpi, jpegQuality, grayscale,
        rotationDegrees, artifactStrength, scanRules, ocrLanguage,
        forceOcr, smartOcr, preprocessOcr, cleanMarkdown, imageFormat, imageQuality,
        imageResizeMode, imageResizeValue, imageNameTemplate, imageStartNumber,
        imageWatermarkText, imageWatermarkPosition, imageWatermarkOpacity
    ).joinToString("|")
}

object FileSupport {
    private val markdownExtensions = setOf(
        "docx", "rtf", "pdf", "txt", "html", "htm", "csv", "json", "xml", "epub"
    )
    private val wordExtensions = setOf("docx", "rtf")
    private val imageExtensions = setOf("jpg", "jpeg", "png")

    fun supports(extension: String, mode: ConversionMode): Boolean {
        val ext = extension.lowercase().removePrefix(".")
        return when (mode) {
            ConversionMode.WORD -> ext in wordExtensions
            ConversionMode.IMAGE_COMPRESS, ConversionMode.IMAGE_CONVERT -> ext in imageExtensions
            ConversionMode.PDF_WORD,
            ConversionMode.PDF_EXCEL,
            ConversionMode.PDF_SCAN,
            ConversionMode.COMPRESS,
            ConversionMode.MERGE,
            ConversionMode.SPLIT -> ext == "pdf"
            ConversionMode.MARKDOWN -> ext in markdownExtensions
        }
    }

    fun compatibleSummary(extension: String, mode: ConversionMode): String =
        if (supports(extension, mode)) "Подходит" else when (extension.lowercase()) {
            "doc" -> "Старый .doc требует Microsoft Word и не поддерживается на Android"
            else -> "Формат не поддерживается выбранным режимом"
        }

    fun outputMime(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
        "docx" -> "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        "xlsx" -> "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        "pdf" -> "application/pdf"
        "md" -> "text/markdown"
        "jpg", "jpeg" -> "image/jpeg"
        "png" -> "image/png"
        "txt" -> "text/plain"
        else -> "application/octet-stream"
    }

    fun uniqueName(name: String, existingNames: Set<String>): String {
        if (name !in existingNames) return name
        val dot = name.lastIndexOf('.')
        val stem = if (dot > 0) name.substring(0, dot) else name
        val extension = if (dot > 0) name.substring(dot) else ""
        var suffix = 1
        while ("${stem}_$suffix$extension" in existingNames) suffix++
        return "${stem}_$suffix$extension"
    }

    fun safeStem(name: String): String {
        val withoutExtension = name.substringBeforeLast('.', name)
        val clean = withoutExtension
            .replace(Regex("[\\u0000-\\u001F\\\\/:*?\"<>|]"), "_")
            .trim().trimEnd('.', ' ')
        return clean.ifBlank { "document" }.take(120)
    }
}
