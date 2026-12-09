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
        assertTrue(FileSupport.supports("pdf", ConversionMode.SPLIT))
        assertFalse(FileSupport.supports("csv", ConversionMode.COMPRESS))
    }

    @Test
    fun outputNamesAreUniqueAndFileStemsAreSanitized() {
        assertEquals("report_2.pdf", FileSupport.uniqueName("report.pdf", setOf("report.pdf", "report_1.pdf")))
        assertEquals("report_1.pdf", FileSupport.uniqueName("report.pdf", setOf("report.pdf")))
        assertEquals("my_file", FileSupport.safeStem("my/file.docx"))
    }
}
