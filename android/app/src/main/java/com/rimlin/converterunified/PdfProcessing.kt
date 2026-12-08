package com.rimlin.converterunified

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.pdf.PdfDocument
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import android.text.Layout
import android.text.SpannableStringBuilder
import android.text.StaticLayout
import android.text.TextPaint
import com.tom_roush.pdfbox.android.PDFBoxResourceLoader
import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.text.PDFTextStripper
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.Random
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

object PdfBoxRuntime {
    @Volatile private var initialized = false

    @Synchronized
    fun initialize(context: Context) {
        if (!initialized) {
            PDFBoxResourceLoader.init(context.applicationContext)
            initialized = true
        }
    }
}

/** Owns an Android PdfRenderer and returns one rendered page bitmap at a time. */
internal class PdfPageRenderer(file: File) : Closeable {
    private val descriptor = ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
    private val renderer = PdfRenderer(descriptor)
    val pageCount: Int get() = renderer.pageCount

    fun dimensions(index: Int): Pair<Int, Int> {
        val page = renderer.openPage(index)
        return try { page.width.coerceAtLeast(1) to page.height.coerceAtLeast(1) } finally { page.close() }
    }

    fun render(index: Int, dpi: Int, isCancelled: () -> Boolean = { false }): Bitmap {
        if (isCancelled()) throw InterruptedException("Обработка отменена")
        val page = renderer.openPage(index)
        try {
            val baseWidth = page.width.coerceAtLeast(1)
            val baseHeight = page.height.coerceAtLeast(1)
            val requestedScale = dpi.coerceIn(72, 600).toDouble() / 72.0
            val requestedPixels = baseWidth.toDouble() * baseHeight.toDouble() * requestedScale * requestedScale
            val scale = if (requestedPixels > MAX_RENDER_PIXELS) {
                requestedScale * sqrt(MAX_RENDER_PIXELS / requestedPixels)
            } else requestedScale
            val bitmapWidth = ceil(baseWidth * scale).toInt().coerceIn(1, MAX_RENDER_SIDE)
            val bitmapHeight = ceil(baseHeight * scale).toInt().coerceIn(1, MAX_RENDER_SIDE)
            val bitmap = Bitmap.createBitmap(bitmapWidth, bitmapHeight, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(Color.WHITE)
            val matrix = Matrix().apply { setScale(bitmapWidth.toFloat() / baseWidth, bitmapHeight.toFloat() / baseHeight) }
            page.render(bitmap, null, matrix, PdfRenderer.Page.RENDER_MODE_FOR_PRINT)
            return bitmap
        } finally {
            page.close()
        }
    }

    override fun close() {
        try { renderer.close() } finally { descriptor.close() }
    }

    companion object {
        private const val MAX_RENDER_PIXELS = 10_000_000.0
        private const val MAX_RENDER_SIDE = 5000
    }
}

object PdfOperations {
    fun pageCount(file: File): Int = PDDocument.load(file).use { it.numberOfPages }

    fun textForPage(document: PDDocument, pageNumber: Int): String {
        val stripper = PDFTextStripper().apply {
            startPage = pageNumber
            endPage = pageNumber
            sortByPosition = true
        }
        return stripper.getText(document).trim()
    }

    /** Writes a structurally re-saved PDF and keeps it only if it is smaller than its source. */
    fun compress(input: File, output: File, isCancelled: () -> Boolean = { false }): File? {
        val temp = temporarySibling(output)
        try {
            PDDocument.load(input).use { document ->
                rejectSignedOrEncrypted(document)
                if (isCancelled()) throw InterruptedException("Обработка отменена")
                document.save(temp)
            }
            if (temp.length() <= 0L) throw IOException("PDF после сжатия пуст")
            if (temp.length() >= input.length()) return null
            moveWithoutOverwrite(temp, output)
            return output
        } finally {
            temp.delete()
        }
    }

    fun merge(inputs: List<File>, output: File, isCancelled: () -> Boolean = { false }): Int {
        require(inputs.size >= 2) { "Для объединения выберите не менее двух PDF" }
        val temp = temporarySibling(output)
        var pages = 0
        try {
            PDDocument().use { merged ->
                for (input in inputs) {
                    if (isCancelled()) throw InterruptedException("Обработка отменена")
                    PDDocument.load(input).use { source ->
                        rejectSignedOrEncrypted(source)
                        for (page in source.pages) {
                            if (isCancelled()) throw InterruptedException("Обработка отменена")
                            merged.importPage(page)
                            pages++
                        }
                    }
                }
                if (pages == 0) throw IOException("В выбранных PDF нет страниц")
                merged.save(temp)
            }
            moveWithoutOverwrite(temp, output)
            return pages
        } finally {
            temp.delete()
        }
    }

    fun split(
        input: File,
        outputDirectory: File,
        splitEvery: Int,
        pageRange: String,
        isCancelled: () -> Boolean = { false }
    ): List<File> {
        val outputFiles = mutableListOf<File>()
        PDDocument.load(input).use { source ->
            rejectSignedOrEncrypted(source)
            val selected = PageRangeParser.parse(pageRange, source.numberOfPages)
                ?: (0 until source.numberOfPages).toList()
            if (selected.isEmpty()) throw IllegalArgumentException("Диапазон страниц пуст")
            val chunkSize = splitEvery.coerceIn(1, 1000)
            outputDirectory.mkdirs()
            val digits = max(2, source.numberOfPages.toString().length)
            for (group in selected.chunked(chunkSize)) {
                if (isCancelled()) throw InterruptedException("Обработка отменена")
                val first = group.first() + 1
                val last = group.last() + 1
                val suffix = if (first == last) "_стр_%0${digits}d".format(first)
                    else "_стр_%0${digits}d-%0${digits}d".format(first, last)
                val proposed = "${FileSupport.safeStem(input.name)}$suffix.pdf"
                val output = File(outputDirectory, FileSupport.uniqueName(proposed, outputFiles.map { it.name }.toSet()))
                val temp = temporarySibling(output)
                try {
                    PDDocument().use { part ->
                        group.forEach { pageIndex -> part.importPage(source.getPage(pageIndex)) }
                        part.save(temp)
                    }
                    moveWithoutOverwrite(temp, output)
                    outputFiles += output
                } finally {
                    temp.delete()
                }
            }
        }
        return outputFiles
    }

    fun validateForRewrite(file: File) {
        PDDocument.load(file).use { rejectSignedOrEncrypted(it) }
    }

    private fun rejectSignedOrEncrypted(document: PDDocument) {
        if (document.isEncrypted) throw IllegalArgumentException("Зашифрованный PDF пропущен")
        if (document.signatureDictionaries.isNotEmpty()) {
            throw IllegalArgumentException("Подписанный PDF не изменён: сохранение аннулировало бы подпись")
        }
    }

    private fun temporarySibling(output: File): File {
        output.parentFile?.mkdirs()
        return File(output.parentFile ?: output.absoluteFile.parentFile, ".${output.name}.${System.nanoTime()}.tmp")
    }

    private fun moveWithoutOverwrite(source: File, destination: File) {
        if (destination.exists()) throw IOException("Целевой файл уже существует: ${destination.name}")
        if (!source.renameTo(destination)) {
            source.inputStream().buffered().use { input ->
                FileOutputStream(destination).use { output ->
                    input.copyTo(output, 128 * 1024)
                    output.fd.sync()
                }
            }
            if (!source.delete()) destination.delete()
        }
    }
}

object PdfRasterizer {
    /** Rasterizes every page to a fresh PDF. The source is never touched. */
    fun rasterize(
        input: File,
        output: File,
        dpi: Int,
        jpegQuality: Int,
        grayscale: Boolean,
        defaultEffect: PageEffect,
        rulesSource: String,
        stampText: String,
        isCancelled: () -> Boolean = { false },
        onPage: (completed: Int, total: Int) -> Unit = { _, _ -> }
    ): Int {
        val temp = File(output.parentFile ?: output.absoluteFile.parentFile, ".${output.name}.${System.nanoTime()}.tmp")
        temp.parentFile?.mkdirs()
        var total = 0
        try {
            PdfOperations.validateForRewrite(input)
            PdfPageRenderer(input).use { renderer ->
                total = renderer.pageCount
                if (total <= 0) throw IOException("PDF не содержит страниц")
                val rules = ScanRuleParser.parse(rulesSource)
                val pdf = PdfDocument()
                try {
                    for (index in 0 until total) {
                        if (isCancelled()) throw InterruptedException("Обработка отменена")
                        val page = renderer.render(index, dpi, isCancelled)
                        try {
                            val effect = if (rulesSource.isNullOrBlank()) defaultEffect
                                else ScanRuleParser.forPage(index + 1, rules, defaultEffect)
                            val processed = processBitmap(
                                page, jpegQuality, grayscale, effect, stampText, index
                            )
                            try {
                                val (sourceWidth, sourceHeight) = renderer.dimensions(index)
                                val pageWidth = sourceWidth.coerceIn(1, 14_400)
                                val pageHeight = sourceHeight.coerceIn(1, 14_400)
                                val info = PdfDocument.PageInfo.Builder(pageWidth, pageHeight, index + 1).create()
                                val targetPage = pdf.startPage(info)
                                targetPage.canvas.drawColor(Color.WHITE)
                                targetPage.canvas.drawBitmap(
                                    processed,
                                    null,
                                    Rect(0, 0, pageWidth, pageHeight),
                                    Paint(Paint.FILTER_BITMAP_FLAG)
                                )
                                pdf.finishPage(targetPage)
                            } finally {
                                if (!processed.isRecycled) processed.recycle()
                            }
                        } finally {
                            if (!page.isRecycled) page.recycle()
                        }
                        onPage(index + 1, total)
                    }
                    FileOutputStream(temp).use { stream ->
                        pdf.writeTo(stream)
                        stream.fd.sync()
                    }
                } finally {
                    pdf.close()
                }
            }
            if (temp.length() <= 0) throw IOException("Создан пустой PDF")
            if (output.exists()) throw IOException("Целевой файл уже существует: ${output.name}")
            if (!temp.renameTo(output)) throw IOException("Не удалось атомарно сохранить PDF")
            return total
        } finally {
            temp.delete()
        }
    }

    fun renderPage(file: File, pageIndex: Int, dpi: Int, isCancelled: () -> Boolean = { false }): Bitmap =
        PdfPageRenderer(file).use { renderer -> renderer.render(pageIndex, dpi, isCancelled) }

    private fun processBitmap(
        source: Bitmap,
        jpegQuality: Int,
        grayscale: Boolean,
        effect: PageEffect,
        stampText: String,
        pageIndex: Int
    ): Bitmap {
        val processed = Bitmap.createBitmap(source.width, source.height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(processed)
        canvas.drawColor(Color.WHITE)
        val colorMatrix = ColorMatrix().apply { if (grayscale) setSaturation(0f) }
        val imagePaint = Paint(Paint.FILTER_BITMAP_FLAG).apply {
            if (grayscale) colorFilter = ColorMatrixColorFilter(colorMatrix)
        }
        val centerX = source.width / 2f
        val centerY = source.height / 2f
        canvas.save()
        canvas.rotate(effect.rotationDegrees.coerceIn(-45f, 45f), centerX, centerY)
        canvas.drawBitmap(source, null, RectF(0f, 0f, source.width.toFloat(), source.height.toFloat()), imagePaint)
        canvas.restore()
        if (effect.artifactStrength > 0f) drawScannerArtifacts(canvas, source.width, source.height, effect.artifactStrength, pageIndex)
        if (stampText.isNotBlank()) drawStamp(canvas, source.width, source.height, stampText)

        val bytes = ByteArrayOutputStream()
        processed.compress(Bitmap.CompressFormat.JPEG, jpegQuality.coerceIn(10, 100), bytes)
        val roundTrip = BitmapFactory.decodeByteArray(bytes.toByteArray(), 0, bytes.size())
        processed.recycle()
        return roundTrip ?: throw IOException("Не удалось подготовить страницу PDF")
    }

    private fun drawScannerArtifacts(canvas: Canvas, width: Int, height: Int, strength: Float, pageIndex: Int) {
        val amount = strength.coerceIn(0f, 1f)
        val random = Random((pageIndex + 1L) * 41_903L)
        val overlay = Paint(Paint.ANTI_ALIAS_FLAG)
        val edge = max(4f, min(width, height) * 0.018f * amount)
        overlay.shader = LinearGradient(0f, 0f, edge, 0f, intArrayOf(0x40000000, 0x00000000), null, Shader.TileMode.CLAMP)
        canvas.drawRect(0f, 0f, edge, height.toFloat(), overlay)
        overlay.shader = LinearGradient(width.toFloat(), 0f, width - edge, 0f, intArrayOf(0x00000000, 0x26000000), null, Shader.TileMode.CLAMP)
        canvas.drawRect(width - edge, 0f, width.toFloat(), height.toFloat(), overlay)
        overlay.shader = null
        val marks = (180 * amount).toInt().coerceAtMost(180)
        repeat(marks) {
            val alpha = (6 + random.nextInt(20) * amount).toInt().coerceIn(1, 24)
            overlay.color = if (random.nextBoolean()) Color.argb(alpha, 20, 18, 16) else Color.argb(alpha, 255, 255, 255)
            overlay.strokeWidth = if (random.nextFloat() < 0.9f) 1f else 2f
            val x = random.nextInt(width.coerceAtLeast(1)).toFloat()
            val y = random.nextInt(height.coerceAtLeast(1)).toFloat()
            canvas.drawLine(x, y, x + random.nextInt(18).toFloat(), y, overlay)
        }
    }

    private fun drawStamp(canvas: Canvas, width: Int, height: Int, label: String) {
        val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.argb(110, 160, 42, 32)
            textSize = min(width, height) * 0.045f
            typeface = Typeface.create(Typeface.DEFAULT, Typeface.BOLD)
            textAlign = Paint.Align.CENTER
        }
        canvas.save()
        canvas.rotate(-28f, width / 2f, height / 2f)
        canvas.drawText(label.take(80), width / 2f, height / 2f, textPaint)
        canvas.restore()
    }

}

/** Writes a simple, searchable text PDF for DOCX/RTF without invoking desktop Word. */
internal object WordPdfRenderer {
    fun write(document: OfficeDocument, output: File, isCancelled: () -> Boolean = { false }) {
        val temp = File(output.parentFile ?: output.absoluteFile.parentFile, ".${output.name}.${System.nanoTime()}.tmp")
        temp.parentFile?.mkdirs()
        try {
            val width = 595
            val height = 842
            val marginLeft = 48
            val marginTop = 48
            val marginBottom = 44
            val contentWidth = width - marginLeft * 2
            val availableHeight = height - marginTop - marginBottom
            val text = document.toStyledText()
            if (text.isEmpty()) text.append(" ")
            val paint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.rgb(35, 40, 46)
                textSize = 11f
                typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.NORMAL)
            }
            val layout = StaticLayout.Builder.obtain(text, 0, text.length, paint, contentWidth)
                .setAlignment(Layout.Alignment.ALIGN_NORMAL)
                .setIncludePad(true)
                .setBreakStrategy(Layout.BREAK_STRATEGY_HIGH_QUALITY)
                .build()
            val pdf = PdfDocument()
            try {
                var firstLine = 0
                var pageNumber = 1
                do {
                    if (isCancelled()) throw InterruptedException("Обработка отменена")
                    val top = layout.getLineTop(firstLine)
                    var endLine = firstLine + 1
                    while (endLine < layout.lineCount && layout.getLineBottom(endLine) - top <= availableHeight) endLine++
                    val info = PdfDocument.PageInfo.Builder(width, height, pageNumber++).create()
                    val page = pdf.startPage(info)
                    page.canvas.drawColor(Color.WHITE)
                    page.canvas.save()
                    page.canvas.translate(marginLeft.toFloat(), (marginTop - top).toFloat())
                    page.canvas.clipRect(0, top, contentWidth, top + availableHeight)
                    layout.draw(page.canvas)
                    page.canvas.restore()
                    pdf.finishPage(page)
                    firstLine = endLine
                } while (firstLine < layout.lineCount)
                FileOutputStream(temp).use { stream ->
                    pdf.writeTo(stream)
                    stream.fd.sync()
                }
            } finally {
                pdf.close()
            }
            if (output.exists()) throw IOException("Целевой файл уже существует: ${output.name}")
            if (!temp.renameTo(output)) throw IOException("Не удалось сохранить PDF")
        } finally {
            temp.delete()
        }
    }
}
