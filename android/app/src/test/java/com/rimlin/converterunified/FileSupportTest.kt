package com.rimlin.converterunified

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Calendar
import java.util.Locale

class FileSupportTest {
    @Test
    fun androidModesMatchSupportedPortableFormats() {
        assertTrue(FileSupport.supports("docx", ConversionMode.WORD))
        assertTrue(FileSupport.supports("rtf", ConversionMode.WORD))
        assertFalse(FileSupport.supports("doc", ConversionMode.WORD))
        assertTrue(FileSupport.supports("epub", ConversionMode.MARKDOWN))
        assertTrue(FileSupport.supports("pdf", ConversionMode.PDF_WORD))
        assertTrue(FileSupport.supports("PDF", ConversionMode.PDF_EXCEL))
        assertFalse(FileSupport.supports("xlsx", ConversionMode.PDF_EXCEL))
        assertEquals("application/vnd.openxmlformats-officedocument.wordprocessingml.document", FileSupport.outputMime("a.docx"))
        assertEquals("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", FileSupport.outputMime("a.xlsx"))
        assertTrue(FileSupport.supports("pdf", ConversionMode.SPLIT))
        assertFalse(FileSupport.supports("csv", ConversionMode.COMPRESS))
        assertTrue(FileSupport.supports("jpeg", ConversionMode.IMAGE_COMPRESS))
        assertTrue(FileSupport.supports("PNG", ConversionMode.IMAGE_CONVERT))
        assertFalse(FileSupport.supports("webp", ConversionMode.IMAGE_COMPRESS))
        assertEquals("image/jpeg", FileSupport.outputMime("photo.jpg"))
        assertEquals("image/png", FileSupport.outputMime("photo.png"))
    }

    @Test
    fun outputNamesAreUniqueAndFileStemsAreSanitized() {
        assertEquals("report_2.pdf", FileSupport.uniqueName("report.pdf", setOf("report.pdf", "report_1.pdf")))
        assertEquals("report_1.pdf", FileSupport.uniqueName("report.pdf", setOf("report.pdf")))
        assertEquals("my_file", FileSupport.safeStem("my/file.docx"))
    }

    @Test
    fun imageNameTemplateRendersFastStoneTokensAndSanitizesWindowsSpecials() {
        val takenAt = Calendar.getInstance(Locale.US).apply {
            set(2025, Calendar.MARCH, 7, 9, 5, 4)
            set(Calendar.MILLISECOND, 0)
        }.time
        val rendered = ImageProcessor.renderNameTemplate("foto_\$Y\$M\$D_\$H\$N\$S_##", "IMG 001.jpg", 2, 1, takenAt)
        assertEquals("foto_20250307_090504_03", rendered)
        assertEquals("IMG 001", ImageProcessor.renderNameTemplate("*", "IMG 001.jpg", 0, 1, takenAt))
        assertEquals("a_b", ImageProcessor.renderNameTemplate("a<>:\"/\\|?b", "x.jpg", 0, 1, takenAt))
        assertEquals("image", ImageProcessor.renderNameTemplate("   ", "x.jpg", 0, 1, takenAt))
        assertEquals("_CON", ImageProcessor.renderNameTemplate("CON", "x.jpg", 0, 1, takenAt))
        assertTrue(ImageProcessor.renderNameTemplate("#".repeat(200), "x.jpg", 0, 1, takenAt).length <= 120)
    }
}
