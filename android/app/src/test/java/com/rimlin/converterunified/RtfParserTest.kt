package com.rimlin.converterunified

import org.junit.Assert.assertEquals
import org.junit.Test
import java.nio.charset.StandardCharsets

class RtfParserTest {
    @Test
    fun decodesUnicodeEscapesAndParagraphs() {
        val input = "{\\rtf1\\ansi\\uc1 \\u1055?\\u1088?\\u1080?\\u1074?\\u1077?\\u1090?\\par \\b OK\\b0}"
        assertEquals("Привет\nOK", RtfParser.toPlainText(input.toByteArray(StandardCharsets.UTF_8)))
    }

    @Test
    fun skipsFontAndStarredMetadataGroups() {
        val input = "{\\rtf1{\\fonttbl{\\f0 Arial;}}{\\*\\generator Secret; }Visible}"
        assertEquals("Visible", RtfParser.toPlainText(input.toByteArray(StandardCharsets.UTF_8)))
    }

    @Test
    fun preservesEscapedBracesAndTabs() {
        val input = "{\\rtf1 A\\{B\\}\\tab C}"
        assertEquals("A{B}\tC", RtfParser.toPlainText(input.toByteArray(StandardCharsets.UTF_8)))
    }
}
