package com.rimlin.converterunified

import org.junit.Assert.*
import org.junit.Test

class PreflightPolicyTest {
    @Test fun rasterizationAndApproximateOfficeAreExplicit() {
        val raster = PreflightPolicy.warnings(ConversionSettings(mode = ConversionMode.PDF_SCAN), 1024, emptySet()).joinToString()
        assertTrue(raster.contains("Растеризация"))
        val office = PreflightPolicy.warnings(ConversionSettings(mode = ConversionMode.PDF_EXCEL), 1024, setOf("eng")).joinToString()
        assertTrue(office.contains("приблизительное"))
        assertTrue(office.contains("Нет моделей OCR"))
    }
    @Test fun normalWordDoesNotClaimRasterizationOrExactDesktopExport() {
        val normal = PreflightPolicy.warnings(ConversionSettings(mode = ConversionMode.WORD, wordMode = WordMode.NORMAL), 1024, emptySet()).joinToString()
        assertFalse(normal.contains("Растеризация"))
        assertTrue(normal.contains("без Microsoft Word"))
    }
    @Test fun lowOrUnknownCacheSpaceNeverPromisesEnoughExternalSpace() {
        val unknown = PreflightPolicy.warnings(ConversionSettings(), 0, emptySet()).joinToString()
        assertTrue(unknown.contains("не определено"))
        assertFalse(unknown.contains("Мало места"))
        val low = PreflightPolicy.warnings(ConversionSettings(), 1, emptySet()).joinToString()
        assertTrue(low.contains("Мало места"))
        assertTrue(low.contains("не резервирует"))
    }
}
