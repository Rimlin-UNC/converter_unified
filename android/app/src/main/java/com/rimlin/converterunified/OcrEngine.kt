package com.rimlin.converterunified

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Paint
import com.googlecode.tesseract.android.TessBaseAPI
import java.io.BufferedInputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.Locale

class MissingOcrModelsException(val missing: Set<String>) :
    IllegalStateException("Не установлены языковые модели OCR: ${missing.joinToString(", ")}")

/** On-device Tesseract engine; language data is downloaded only after an explicit user action. */
class OcrEngine(private val context: Context) {
    private val tessdataDir = File(context.filesDir, "tessdata")

    fun installedLanguages(): Set<String> = tessdataDir.listFiles()
        ?.filter { it.isFile && it.name.endsWith(".traineddata") && it.length() > MIN_MODEL_BYTES }
        ?.map { it.name.removeSuffix(".traineddata") }
        ?.toSet().orEmpty()

    fun missingLanguages(language: String): Set<String> = languageParts(language)
        .filterNot { File(tessdataDir, "$it.traineddata").let { file -> file.isFile && file.length() > MIN_MODEL_BYTES } }
        .toSet()

    fun requireModels(language: String) {
        val missing = missingLanguages(language)
        if (missing.isNotEmpty()) throw MissingOcrModelsException(missing)
    }

    /** Downloads immutable official tessdata_fast blobs and verifies their Git SHA-1 object IDs. */
    fun downloadModels(
        languages: Set<String>,
        onProgress: (language: String, received: Long, expected: Long) -> Unit,
        isCancelled: () -> Boolean = { false }
    ) {
        require(languages.all { it in SUPPORTED_LANGUAGES }) { "Неподдерживаемый язык модели" }
        tessdataDir.mkdirs()
        for (language in languages.sorted()) {
            if (isCancelled()) throw InterruptedException("Загрузка OCR отменена")
            val destination = File(tessdataDir, "$language.traineddata")
            if (destination.isFile && destination.length() > MIN_MODEL_BYTES) continue
            val part = File(tessdataDir, "$language.traineddata.part")
            part.delete()
            val url = URL("$MODEL_BASE_URL$language.traineddata")
            val connection = (url.openConnection() as HttpURLConnection).apply {
                connectTimeout = 20_000
                readTimeout = 60_000
                instanceFollowRedirects = true
                useCaches = false
                setRequestProperty("User-Agent", "ConverterUnifiedAndroid/$ANDROID_APP_VERSION")
                setRequestProperty("Accept", "application/octet-stream")
            }
            try {
                connection.connect()
                val response = connection.responseCode
                if (response !in 200..299) throw IllegalStateException("GitHub вернул HTTP $response")
                val finalHost = connection.url.host.lowercase(Locale.ROOT)
                if (finalHost !in setOf("github.com", "raw.githubusercontent.com")) {
                    throw IllegalStateException("Неожиданный адрес загрузки OCR-модели")
                }
                val spec = MODEL_SPECS.getValue(language)
                val contentLength = connection.contentLengthLong
                if (contentLength > MAX_MODEL_BYTES) throw IllegalStateException("Файл модели превышает допустимый размер")
                if (contentLength > 0 && contentLength != spec.sizeBytes) {
                    throw IllegalStateException("Размер модели $language не совпадает с закреплённой версией")
                }
                val expected = spec.sizeBytes
                val digest = MessageDigest.getInstance("SHA-1").apply {
                    update("blob $expected\u0000".toByteArray(Charsets.US_ASCII))
                }
                var received = 0L
                BufferedInputStream(connection.inputStream).use { input ->
                    FileOutputStream(part).use { output ->
                        val buffer = ByteArray(128 * 1024)
                        while (true) {
                            if (isCancelled()) throw InterruptedException("Загрузка OCR отменена")
                            val count = input.read(buffer)
                            if (count < 0) break
                            received += count
                            if (received > MAX_MODEL_BYTES || received > expected) throw IllegalStateException("Файл модели слишком велик")
                            digest.update(buffer, 0, count)
                            output.write(buffer, 0, count)
                            onProgress(language, received, expected)
                        }
                        output.fd.sync()
                    }
                }
                if (received != expected) throw IllegalStateException("Неполная модель $language: получено $received из $expected байт")
                val gitBlobId = digest.digest().joinToString("") { "%02x".format(Locale.ROOT, it.toInt() and 0xff) }
                if (!gitBlobId.equals(spec.gitSha1, ignoreCase = true)) {
                    throw IllegalStateException("Контрольная сумма модели $language не совпала")
                }
                if (destination.exists() && !destination.delete()) throw IllegalStateException("Не удалось заменить старую модель")
                if (!part.renameTo(destination)) throw IllegalStateException("Не удалось сохранить OCR-модель")
            } catch (error: Throwable) {
                part.delete()
                throw error
            } finally {
                connection.disconnect()
            }
        }
    }

    data class WordBox(val text: String, val left: Int, val top: Int, val right: Int, val bottom: Int)

    /** Word coordinates are in bitmap pixels. Tesseract remains local and runs once per page. */
    fun recognizeWords(bitmap: Bitmap, language: String, isCancelled: () -> Boolean): List<WordBox> {
        requireModels(language)
        val api = TessBaseAPI()
        try {
            if (!api.init(context.filesDir.absolutePath, language)) {
                throw IllegalStateException("Не удалось инициализировать Tesseract ($language)")
            }
            if (isCancelled()) throw InterruptedException("Обработка отменена")
            api.setImage(bitmap)
            api.getUTF8Text() // Triggers recognition before requesting the iterator.
            if (isCancelled()) throw InterruptedException("Обработка отменена")
            val iterator = api.resultIterator ?: return emptyList()
            try {
                val result = mutableListOf<WordBox>()
                val level = TessBaseAPI.PageIteratorLevel.RIL_WORD
                iterator.begin()
                do {
                    if (isCancelled()) throw InterruptedException("Обработка отменена")
                    val text = iterator.getUTF8Text(level)?.trim().orEmpty()
                    if (text.isNotEmpty()) {
                        val box = iterator.getBoundingRect(level)
                        result.add(WordBox(text, box.left, box.top, box.right, box.bottom))
                    }
                } while (iterator.next(level))
                return result
            } finally { iterator.delete() }
        } finally { api.recycle() }
    }

    fun recognize(bitmap: Bitmap, language: String, preprocess: Boolean): String {
        requireModels(language)
        val image = if (preprocess) preprocess(bitmap) else bitmap
        return try {
            recognizeWithLanguage(image, language)
        } finally {
            if (image !== bitmap && !image.isRecycled) image.recycle()
        }
    }

    fun recognizeSmart(bitmap: Bitmap, language: String, preprocess: Boolean): String {
        val available = languageParts(language).filter { it !in missingLanguages(it) }
        if (available.isEmpty()) throw MissingOcrModelsException(languageParts(language).toSet())
        val combined = available.joinToString("+")
        val primary = recognize(bitmap, combined, preprocess)
        if (!looksWeak(primary) || available.size == 1) return primary
        val alternates = available.mapNotNull { lang ->
            try { recognize(bitmap, lang, preprocess) } catch (_: Exception) { null }
        }
        return (listOf(primary) + alternates).maxByOrNull(::qualityScore).orEmpty()
    }

    private fun recognizeWithLanguage(bitmap: Bitmap, language: String): String {
        val api = TessBaseAPI()
        try {
            if (!api.init(context.filesDir.absolutePath, language)) {
                throw IllegalStateException("Не удалось инициализировать Tesseract ($language)")
            }
            api.setImage(bitmap)
            return api.getUTF8Text()?.trim().orEmpty()
        } finally {
            try { api.recycle() } catch (_: Exception) { }
        }
    }

    private fun preprocess(source: Bitmap): Bitmap {
        val result = Bitmap.createBitmap(source.width, source.height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(result)
        val matrix = ColorMatrix().apply {
            setSaturation(0f)
            val contrast = 1.18f
            val offset = 128f * (1f - contrast)
            postConcat(ColorMatrix(floatArrayOf(
                contrast, 0f, 0f, 0f, offset,
                0f, contrast, 0f, 0f, offset,
                0f, 0f, contrast, 0f, offset,
                0f, 0f, 0f, 1f, 0f
            )))
        }
        val paint = Paint(Paint.FILTER_BITMAP_FLAG).apply { colorFilter = ColorMatrixColorFilter(matrix) }
        canvas.drawBitmap(source, 0f, 0f, paint)
        return result
    }

    private fun languageParts(language: String): List<String> = language
        .split('+', ',', ' ', ';')
        .map { it.trim().lowercase(Locale.ROOT) }
        .filter { it.isNotEmpty() }
        .distinct()

    private fun qualityScore(text: String): Int {
        val visible = text.count { !it.isWhitespace() }
        val letters = text.count { it.isLetter() }
        val replacement = text.count { it == '\uFFFD' || it == '\u25A1' }
        return letters * 4 + visible - replacement * 8
    }

    private fun looksWeak(text: String): Boolean {
        val visible = text.count { !it.isWhitespace() }
        val letters = text.count { it.isLetter() }
        return visible < 30 || letters * 100 / visible.coerceAtLeast(1) < 35
    }

    private data class ModelSpec(val sizeBytes: Long, val gitSha1: String)

    companion object {
        private const val MIN_MODEL_BYTES = 100_000L
        private const val MAX_MODEL_BYTES = 40L * 1024L * 1024L
        private const val MODEL_COMMIT = "87416418657359cb625c412a48b6e1d6d41c29bd"
        private const val MODEL_BASE_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/$MODEL_COMMIT/"
        private val MODEL_SPECS = mapOf(
            "rus" to ModelSpec(3_861_738L, "b146cb2263acbc6383f8e92ea0ce759537687bb8"),
            "eng" to ModelSpec(4_113_088L, "bbef4675053b5b468cdb477053e28b1c698ba08e")
        )
        private val SUPPORTED_LANGUAGES = MODEL_SPECS.keys
    }
}
