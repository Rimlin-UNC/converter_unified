package com.rimlin.converterunified

import android.content.Context
import android.graphics.Bitmap
import com.tom_roush.pdfbox.pdmodel.PDDocument
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.io.File
import java.nio.ByteBuffer
import java.nio.charset.CharacterCodingException
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.util.Locale

class MarkdownConverter(context: Context) {
    private val appContext = context.applicationContext
    private val cache = ConversionCache(appContext)
    private val corrections = CorrectionStore(appContext)
    private val ocr = OcrEngine(appContext)

    fun convert(
        input: File,
        settings: ConversionSettings,
        sourceTextForLearning: String? = null,
        isCancelled: () -> Boolean = { false },
        onProgress: (String) -> Unit = {}
    ): String {
        val mayUseCache = settings.useCache && sourceTextForLearning == null
        val key = if (mayUseCache) cacheKey(input, settings) else null
        if (key != null) cache.get(key)?.let { return it }

        val rawOcr = StringBuilder()
        val converted = when (input.extension.lowercase(Locale.ROOT)) {
            "docx" -> OfficeDocumentReader.readDocx(input).toMarkdown()
            "rtf" -> OfficeDocumentReader.readRtf(input).toMarkdown()
            "txt" -> readText(input)
            "html", "htm" -> HtmlMarkdown.toMarkdown(readText(input))
            "csv" -> CsvMarkdown.convert(readText(input))
            "json" -> jsonToMarkdown(readText(input))
            "xml" -> xmlToMarkdown(readText(input))
            "epub" -> OfficeDocumentReader.readEpub(input)
            "pdf" -> pdfToMarkdown(input, settings, rawOcr, isCancelled, onProgress)
            else -> throw IllegalArgumentException("Формат .${input.extension} не поддерживается для Markdown")
        }
        if (isCancelled()) throw InterruptedException("Обработка отменена")
        if (sourceTextForLearning != null && rawOcr.isNotBlank()) {
            val learned = corrections.learnFromPair(rawOcr.toString(), sourceTextForLearning)
            if (learned > 0) onProgress("Автообучение: добавлено кандидатов исправлений — $learned")
        }
        var finalText = if (settings.cleanMarkdown) cleanMarkdown(converted) else converted.trim()
        finalText = corrections.apply(finalText)
        if (finalText.isBlank()) throw IllegalStateException("После конвертации не найден текст")
        if (key != null) cache.put(key, finalText)
        return finalText
    }

    fun clearCache() = cache.clear()
    fun correctionStore(): CorrectionStore = corrections
    fun ocrEngine(): OcrEngine = ocr

    private fun pdfToMarkdown(
        input: File,
        settings: ConversionSettings,
        rawOcr: StringBuilder,
        isCancelled: () -> Boolean,
        onProgress: (String) -> Unit
    ): String {
        PdfBoxRuntime.initialize(appContext)
        val result = StringBuilder()
        PDDocument.load(input).use { document ->
            if (document.isEncrypted) throw IllegalArgumentException("Зашифрованный PDF не читается без пароля")
            if (!document.currentAccessPermission.canExtractContent()) {
                throw IllegalArgumentException("У PDF запрещено извлечение текста")
            }
            if (document.numberOfPages == 0) throw IllegalArgumentException("PDF не содержит страниц")
            PdfPageRenderer(input).use { renderer ->
                for (pageIndex in 0 until document.numberOfPages) {
                    if (isCancelled()) throw InterruptedException("Обработка отменена")
                    val pageNumber = pageIndex + 1
                    val extracted = PdfOperations.textForPage(document, pageNumber)
                    val hasUsefulText = extracted.count { !it.isWhitespace() } >= MIN_TEXT_CHARS
                    val shouldOcr = settings.forceOcr || !hasUsefulText
                    val pageText = if (shouldOcr) {
                        val bitmap = renderer.render(pageIndex, settings.dpi, isCancelled)
                        val recognized = try {
                            if (settings.smartOcr) {
                                ocr.recognizeSmart(bitmap, settings.ocrLanguage, settings.preprocessOcr)
                            } else {
                                ocr.recognize(bitmap, settings.ocrLanguage, settings.preprocessOcr)
                            }
                        } finally {
                            if (!bitmap.isRecycled) bitmap.recycle()
                        }
                        rawOcr.append(recognized).append('\n')
                        onProgress("OCR: страница $pageNumber из ${document.numberOfPages}")
                        recognized
                    } else extracted
                    result.append("### Страница ").append(pageNumber).append("\n\n")
                        .append(pageText.trim()).append("\n\n")
                }
            }
        }
        return result.toString().trim()
    }

    private fun cacheKey(input: File, settings: ConversionSettings): String {
        val sourceHash = FileDigest.sha256(input)
        val correctionState = corrections.list(500)
            .joinToString("|") { "${it.wrongText}→${it.correctText}:${it.frequency}" }
        val raw = "$ANDROID_APP_VERSION|$sourceHash|${settings.cacheFingerprint()}|$correctionState"
        return MessageDigest.getInstance("SHA-256").digest(raw.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(Locale.ROOT, it.toInt() and 0xff) }
    }

    private fun readText(file: File): String {
        if (file.length() > MAX_TEXT_FILE_BYTES) throw IllegalArgumentException("Файл текста слишком велик (лимит 64 МБ)")
        val bytes = file.readBytes()
        if (bytes.size >= 3 && bytes[0] == 0xEF.toByte() && bytes[1] == 0xBB.toByte() && bytes[2] == 0xBF.toByte()) {
            return String(bytes, 3, bytes.size - 3, StandardCharsets.UTF_8)
        }
        if (bytes.size >= 2 && bytes[0] == 0xFF.toByte() && bytes[1] == 0xFE.toByte()) {
            return String(bytes, 2, bytes.size - 2, StandardCharsets.UTF_16LE)
        }
        if (bytes.size >= 2 && bytes[0] == 0xFE.toByte() && bytes[1] == 0xFF.toByte()) {
            return String(bytes, 2, bytes.size - 2, StandardCharsets.UTF_16BE)
        }
        try {
            return StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(bytes)).toString()
        } catch (_: CharacterCodingException) {
            return try {
                CharsetForWindows1251.decode(ByteBuffer.wrap(bytes)).toString()
            } catch (_: Exception) {
                String(bytes, Charsets.ISO_8859_1)
            }
        }
    }

    private fun jsonToMarkdown(source: String): String {
        val value = JSONTokener(source).nextValue()
        val pretty = when (value) {
            is JSONObject -> value.toString(2)
            is JSONArray -> value.toString(2)
            else -> value.toString()
        }
        return "```json\n$pretty\n```"
    }

    private fun xmlToMarkdown(source: String): String {
        require(!Regex("(?is)<!DOCTYPE|<!ENTITY").containsMatchIn(source)) { "XML с DTD/ENTITY запрещён" }
        val sanitized = source.replace("```", "``\\`")
        return "```xml\n${sanitized.trim()}\n```"
    }

    private fun cleanMarkdown(source: String): String = source
        .replace("\u0000", "")
        .replace("\u200b", "")
        .replace("\r\n", "\n")
        .replace('\r', '\n')
        .replace(Regex("[ \\t]+\\n"), "\n")
        .replace(Regex("\\n{3,}"), "\n\n")
        .trim()

    companion object {
        private const val MIN_TEXT_CHARS = 40
        private const val MAX_TEXT_FILE_BYTES = 64L * 1024L * 1024L
        private val CharsetForWindows1251 = java.nio.charset.Charset.forName("windows-1251")
    }
}
