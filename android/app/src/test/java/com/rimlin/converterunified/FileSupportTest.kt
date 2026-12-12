package com.rimlin.converterunified

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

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
        assertTrue(FileSupport.supports("photo.jpeg", ConversionMode.IMAGE_COMPRESS))
        assertTrue(FileSupport.supports("photo.PNG", ConversionMode.IMAGE_CONVERT))
        assertFalse(FileSupport.supports("photo.webp", ConversionMode.IMAGE_COMPRESS))
        assertEquals("image/jpeg", FileSupport.outputMime("photo.jpg"))
        assertEquals("image/png", FileSupport.outputMime("photo.png"))
    }

    @Test
    fun outputNamesAreUniqueAndFileStemsAreSanitized() {
        assertEquals("report_2.pdf", FileSupport.uniqueName("report.pdf", setOf("report.pdf", "report_1.pdf")))
        assertEquals("report_1.pdf", FileSupport.uniqueName("report.pdf", setOf("report.pdf")))
        assertEquals("my_file", FileSupport.safeStem("my/file.docx"))
    }
}
