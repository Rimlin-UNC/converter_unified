package com.rimlin.converterunified

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.media.ExifInterface
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.Locale

/** JPEG/PNG image operations using Android's built-in Bitmap codecs. */
object ImageProcessor {
    private const val MAX_PIXELS = 20_000_000L

    fun process(
        input: File,
        originalName: String,
        mode: ConversionMode,
        outputFormat: String,
        quality: Int,
        workDirectory: File,
        isCancelled: () -> Boolean = { false },
        onProgress: (String) -> Unit = {}
    ): GeneratedDocument? {
        require(mode == ConversionMode.IMAGE_COMPRESS || mode == ConversionMode.IMAGE_CONVERT) {
            "Неизвестный режим обработки изображений"
        }
        require(quality in 1..100) { "Качество JPEG должно быть от 1 до 100" }
        val sourceExt = originalName.substringAfterLast('.', "").lowercase(Locale.ROOT)
        require(sourceExt in setOf("jpg", "jpeg", "png")) { "Поддерживаются изображения JPEG и PNG" }
        if (isCancelled()) throw InterruptedException("Обработка отменена")

        val format = if (mode == ConversionMode.IMAGE_COMPRESS) {
            if (sourceExt == "png") "png" else "jpeg"
        } else outputFormat.lowercase(Locale.ROOT).let { if (it == "jpg") "jpeg" else it }
        require(format in setOf("jpeg", "png")) { "Выходной формат должен быть JPEG или PNG" }
        val ext = if (format == "jpeg") "jpg" else "png"
        val stem = FileSupport.safeStem(originalName)
        val displayName = if (mode == ConversionMode.IMAGE_COMPRESS) {
            "${stem}_сжатый.$ext"
        } else {
            "${stem}_${if (format == "jpeg") "jpg" else "png"}.$ext"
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
        var outputBitmap: Bitmap? = null
        val temp = File.createTempFile("image_", ".$ext", workDirectory)
        try {
            val orientedBitmap = orient(decoded, input)
            oriented = orientedBitmap
            if (orientedBitmap !== decoded) decoded.recycle()
            val bitmapForEncoding = if (format == "jpeg") {
                Bitmap.createBitmap(orientedBitmap.width, orientedBitmap.height, Bitmap.Config.ARGB_8888).also { rgb ->
                    Canvas(rgb).apply {
                        drawColor(Color.WHITE)
                        drawBitmap(orientedBitmap, 0f, 0f, null)
                    }
                }
            } else orientedBitmap
            if (bitmapForEncoding !== orientedBitmap) outputBitmap = bitmapForEncoding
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
            onProgress("Изображение подготовлено: ${input.length()} → ${temp.length()} байт")
            return GeneratedDocument(temp, displayName, FileSupport.outputMime(displayName))
        } catch (error: Throwable) {
            temp.delete()
            throw error
        } finally {
            if (outputBitmap !== oriented && outputBitmap?.isRecycled == false) outputBitmap?.recycle()
            if (oriented !== decoded && oriented?.isRecycled == false) oriented?.recycle()
            if (!decoded.isRecycled) decoded.recycle()
        }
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
