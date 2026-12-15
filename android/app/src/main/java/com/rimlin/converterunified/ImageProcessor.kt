package com.rimlin.converterunified

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.Typeface
import android.media.ExifInterface
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** JPEG/PNG image operations using Android's built-in Bitmap codecs. */
object ImageProcessor {
    private const val MAX_PIXELS = 20_000_000L
    private const val NAME_MAX_LENGTH = 120
    private val WATERMARK_POSITIONS = setOf("tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br")
    private val RESERVED_NAMES = setOf(
        "con", "prn", "aux", "nul",
        "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8", "com9",
        "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9"
    )

    fun process(
        input: File,
        originalName: String,
        settings: ConversionSettings,
        workDirectory: File,
        sequenceIndex: Int = 0,
        isCancelled: () -> Boolean = { false },
        onProgress: (String) -> Unit = {}
    ): GeneratedDocument? {
        val mode = settings.mode
        val outputFormat = settings.imageFormat
        val quality = settings.imageQuality
        require(mode == ConversionMode.IMAGE_COMPRESS || mode == ConversionMode.IMAGE_CONVERT) {
            "Неизвестный режим обработки изображений"
        }
        require(quality in 1..100) { "Качество JPEG должно быть от 1 до 100" }
        require(
            settings.imageResizeMode in setOf("none", "max_side", "percent", "width", "height")
        ) { "Неизвестный режим масштабирования изображения" }
        require(settings.imageWatermarkOpacity in 0..100) { "Прозрачность водяного знака должна быть от 0 до 100" }
        val sourceExt = originalName.substringAfterLast('.', "").lowercase(Locale.ROOT)
        require(sourceExt in setOf("jpg", "jpeg", "png")) { "Поддерживаются изображения JPEG и PNG" }
        if (isCancelled()) throw InterruptedException("Обработка отменена")

        val format = if (mode == ConversionMode.IMAGE_COMPRESS) {
            if (sourceExt == "png") "png" else "jpeg"
        } else outputFormat.lowercase(Locale.ROOT).let { if (it == "jpg") "jpeg" else it }
        require(format in setOf("jpeg", "png")) { "Выходной формат должен быть JPEG или PNG" }
        val ext = if (format == "jpeg") "jpg" else "png"
        val stem = FileSupport.safeStem(originalName)
        val template = settings.imageNameTemplate.trim()
        val watermarkPos = settings.imageWatermarkPosition.lowercase(Locale.ROOT).let {
            if (it in WATERMARK_POSITIONS) it else "br"
        }

        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(input.absolutePath, bounds)
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) throw IOException("Файл не является читаемым изображением")
        if (bounds.outWidth.toLong() * bounds.outHeight.toLong() > MAX_PIXELS) {
            throw IOException("Изображение превышает безопасный лимит 20 мегапикселей на Android")
        }
        if (isCancelled()) throw InterruptedException("Обработка отменена")

        val options = BitmapFactory.Options().apply { inPreferredConfig = Bitmap.Config.ARGB_8888 }
        val decoded = BitmapFactory.decodeFile(input.absolutePath, options)
            ?: throw IOException("Не удалось декодировать изображение")
        var oriented: Bitmap? = null
        var resized: Bitmap? = null
        var composed: Bitmap? = null
        var outputBitmap: Bitmap? = null
        val temp = File.createTempFile("image_", ".$ext", workDirectory)
        try {
            val orientedBitmap = orient(decoded, input)
            oriented = orientedBitmap
            if (orientedBitmap !== decoded) decoded.recycle()

            val scaled = resize(orientedBitmap, settings.imageResizeMode, settings.imageResizeValue)
            if (scaled !== orientedBitmap) resized = scaled
            val base = scaled

            val withWatermark = applyWatermark(base, settings, watermarkPos)
            if (withWatermark !== base) composed = withWatermark
            val current = withWatermark

            val bitmapForEncoding = if (format == "jpeg") {
                Bitmap.createBitmap(current.width, current.height, Bitmap.Config.ARGB_8888).also { rgb ->
                    Canvas(rgb).apply {
                        drawColor(Color.WHITE)
                        drawBitmap(current, 0f, 0f, null)
                    }
                }
            } else current
            if (bitmapForEncoding !== current) outputBitmap = bitmapForEncoding
            if (isCancelled()) throw InterruptedException("Обработка отменена")

            val codec = if (format == "jpeg") Bitmap.CompressFormat.JPEG else Bitmap.CompressFormat.PNG
            FileOutputStream(temp).use { stream ->
                if (!bitmapForEncoding.compress(codec, quality, stream)) throw IOException("Кодировщик не создал выходной файл")
                stream.fd.sync()
            }
            if (isCancelled()) throw InterruptedException("Обработка отменена")
            if (mode == ConversionMode.IMAGE_COMPRESS && temp.length() >= input.length()) {
                temp.delete()
                onProgress("Экономии нет; копия не создана")
                return null
            }
            val displayName = if (template.isNotEmpty()) {
                var rendered = renderNameTemplate(template, originalName, sequenceIndex, settings.imageStartNumber, readTakenAt(input))
                val suffix = ".$ext"
                if (rendered.endsWith(suffix, ignoreCase = true) && rendered.length > suffix.length) {
                    rendered = rendered.dropLast(suffix.length).trim(' ', '.').ifBlank { "image" }
                }
                "$rendered.$ext"
            } else if (mode == ConversionMode.IMAGE_COMPRESS) {
                "${stem}_сжатый.$ext"
            } else {
                "${stem}_${if (format == "jpeg") "jpg" else "png"}.$ext"
            }
            onProgress("Изображение подготовлено: ${input.length()} → ${temp.length()} байт")
            return GeneratedDocument(temp, displayName, FileSupport.outputMime(displayName))
        } catch (error: Throwable) {
            temp.delete()
            throw error
        } finally {
            if (outputBitmap !== oriented && outputBitmap?.isRecycled == false) outputBitmap?.recycle()
            if (composed !== oriented && composed?.isRecycled == false) composed?.recycle()
            if (resized !== oriented && resized?.isRecycled == false) resized?.recycle()
            if (oriented !== decoded && oriented?.isRecycled == false) oriented?.recycle()
            if (!decoded.isRecycled) decoded.recycle()
        }
    }

    private fun resize(source: Bitmap, mode: String, value: Int): Bitmap {
        if (mode == "none" || value <= 0) return source
        val w = source.width
        val h = source.height
        if (w <= 0 || h <= 0) return source
        val scale = when (mode) {
            "max_side" -> value.toDouble() / maxOf(w, h)
            "percent" -> value.toDouble() / 100.0
            "width" -> value.toDouble() / w
            "height" -> value.toDouble() / h
            else -> 1.0
        }
        val safeScale = if (scale > 1.0) 1.0 else scale
        if (safeScale <= 0.0 || kotlin.math.abs(safeScale - 1.0) < 1e-9) return source
        val targetW = maxOf(1, kotlin.math.round(w * safeScale).toInt())
        val targetH = maxOf(1, kotlin.math.round(h * safeScale).toInt())
        if (targetW == w && targetH == h) return source
        return Bitmap.createScaledBitmap(source, targetW, targetH, true)
    }

    private fun applyWatermark(source: Bitmap, settings: ConversionSettings, position: String): Bitmap {
        val text = settings.imageWatermarkText.trim()
        val opacity = settings.imageWatermarkOpacity.coerceIn(0, 100)
        if (text.isEmpty() || opacity <= 0) return source
        if (source.width < 16 || source.height < 16) return source
        val minSide = minOf(source.width, source.height)
        val margin = (minSide * 0.02f).toInt()
        var fontPx = maxOf(8f, minSide * 4f / 100f)
        val probePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            textSize = fontPx
        }
        var bounds = Rect()
        for (attempt in 0 until 6) {
            probePaint.textSize = fontPx
            probePaint.getTextBounds(text, 0, text.length, bounds)
            if (bounds.width() <= source.width && bounds.height() <= source.height) break
            if (fontPx <= 8f) break
            fontPx = maxOf(8f, fontPx * 0.7f)
        }
        val result = source.copy(Bitmap.Config.ARGB_8888, true)
        val canvas = Canvas(result)
        probePaint.textSize = fontPx
        probePaint.getTextBounds(text, 0, text.length, bounds)
        val w = bounds.width().toFloat()
        val h = bounds.height().toFloat()
        if (w <= result.width && h <= result.height) {
            val x = anchorX(position, result.width, w, margin)
            val y = anchorY(position, result.height, h, margin)
            val alpha = (255f * opacity / 100f).toInt()
            val shadow = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
                textSize = fontPx
                color = Color.argb((alpha * 0.6f).toInt(), 0, 0, 0)
            }
            val offset = maxOf(1f, fontPx / 14f)
            canvas.drawText(text, x + offset, y - bounds.top + offset, shadow)
            probePaint.color = Color.argb(alpha, 255, 255, 255)
            canvas.drawText(text, x, y - bounds.top, probePaint)
        }
        return result
    }

    private fun anchorX(position: String, baseWidth: Int, w: Float, margin: Int): Float {
        val col = position.getOrNull(1) ?: 'r'
        val raw = when (col) {
            'l' -> margin.toFloat()
            'r' -> baseWidth - w - margin
            else -> (baseWidth - w) / 2f
        }
        return raw.coerceIn(0f, maxOf(0f, baseWidth - w))
    }

    private fun anchorY(position: String, baseHeight: Int, h: Float, margin: Int): Float {
        val row = position.getOrNull(0) ?: 'b'
        val raw = when (row) {
            't' -> margin.toFloat()
            'b' -> baseHeight - h - margin
            else -> (baseHeight - h) / 2f
        }
        return raw.coerceIn(0f, maxOf(0f, baseHeight - h))
    }

    fun readTakenAt(file: File): Date {
        try {
            val exif = ExifInterface(file.absolutePath)
            for (tag in listOf(
                ExifInterface.TAG_DATETIME_ORIGINAL,
                ExifInterface.TAG_DATETIME_DIGITIZED,
                ExifInterface.TAG_DATETIME
            )) {
                val raw = exif.getAttribute(tag)?.trim()
                if (!raw.isNullOrEmpty()) {
                    val parsed = runCatching {
                        SimpleDateFormat("yyyy:MM:dd HH:mm:ss", Locale.US).parse(raw.take(19))
                    }.getOrNull()
                    if (parsed != null) return parsed
                }
            }
        } catch (_: Exception) {
        }
        return Date(file.lastModified())
    }

    /**
     * FastStone-style output name template: * source stem, $P parent folder (empty on Android
     * because SAF does not expose folder paths), $Y $M $D $H $N $S date/time, # sequence digits.
     */
    fun renderNameTemplate(
        template: String,
        originalName: String,
        index: Int,
        startNumber: Int,
        takenAt: Date
    ): String {
        val stem = originalName.substringBeforeLast('.', originalName)
        val parentName = ""
        val number = maxOf(0, startNumber) + maxOf(0, index)
        val calendar = java.util.Calendar.getInstance().apply { time = takenAt }
        val out = StringBuilder()
        var i = 0
        while (i < template.length) {
            val ch = template[i]
            if (ch == '#') {
                val start = i
                while (i < template.length && template[i] == '#') i++
                val width = i - start
                out.append(number.toString().padStart(width, '0'))
                continue
            }
            if (ch == '*') {
                out.append(stem)
                i++
                continue
            }
            if (ch == '$' && i + 1 < template.length) {
                val replacement = when (template[i + 1]) {
                    'P' -> parentName
                    'Y' -> String.format(Locale.US, "%04d", calendar.get(java.util.Calendar.YEAR))
                    'M' -> String.format(Locale.US, "%02d", calendar.get(java.util.Calendar.MONTH) + 1)
                    'D' -> String.format(Locale.US, "%02d", calendar.get(java.util.Calendar.DAY_OF_MONTH))
                    'H' -> String.format(Locale.US, "%02d", calendar.get(java.util.Calendar.HOUR_OF_DAY))
                    'N' -> String.format(Locale.US, "%02d", calendar.get(java.util.Calendar.MINUTE))
                    'S' -> String.format(Locale.US, "%02d", calendar.get(java.util.Calendar.SECOND))
                    else -> null
                }
                if (replacement != null) {
                    out.append(replacement)
                    i += 2
                    continue
                }
            }
            out.append(ch)
            i++
        }
        return sanitizeStem(out.toString())
    }

    fun sanitizeStem(raw: String): String {
        var cleaned = raw.replace(Regex("[<>:\"/\\\\|?*\\u0000-\\u001F]+"), "_")
        cleaned = cleaned.replace(Regex("\\s+"), " ").trim(' ', '.')
        if (cleaned.length > NAME_MAX_LENGTH) cleaned = cleaned.take(NAME_MAX_LENGTH).trim(' ', '.')
        if (cleaned.isEmpty()) return "image"
        val baseName = cleaned.substringBefore('.').lowercase(Locale.ROOT)
        return if (baseName in RESERVED_NAMES) "_$cleaned" else cleaned
    }

    private fun orient(bitmap: Bitmap, file: File): Bitmap {
        val orientation = try {
            ExifInterface(file.absolutePath).getAttributeInt(
                ExifInterface.TAG_ORIENTATION,
                ExifInterface.ORIENTATION_NORMAL
            )
        } catch (_: Exception) {
            ExifInterface.ORIENTATION_NORMAL
        }
        val matrix = Matrix()
        when (orientation) {
            ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> matrix.setScale(-1f, 1f)
            ExifInterface.ORIENTATION_ROTATE_180 -> matrix.setRotate(180f)
            ExifInterface.ORIENTATION_FLIP_VERTICAL -> matrix.setScale(1f, -1f)
            ExifInterface.ORIENTATION_TRANSPOSE -> { matrix.setRotate(90f); matrix.postScale(-1f, 1f) }
            ExifInterface.ORIENTATION_ROTATE_90 -> matrix.setRotate(90f)
            ExifInterface.ORIENTATION_TRANSVERSE -> { matrix.setRotate(-90f); matrix.postScale(-1f, 1f) }
            ExifInterface.ORIENTATION_ROTATE_270 -> matrix.setRotate(270f)
            else -> return bitmap
        }
        return Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, matrix, true)
    }
}
