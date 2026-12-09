package com.rimlin.converterunified

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CsvMarkdownTest {
    @Test
    fun parsesQuotedCommasAndEscapedQuotes() {
        val result = CsvMarkdown.convert("name,comment\nAlice,\"hello, world\"\nBob,\"said \"\"yes\"\"\"")
        assertTrue(result.contains("| Alice | hello, world |"))
        assertTrue(result.contains("| Bob | said \"yes\" |"))
    }

    @Test
    fun detectsSemicolonDelimiterAndPreservesDecimalCommas() {
        val result = CsvMarkdown.convert("value;description\n10,50;Сумма")
        assertTrue(result.contains("| 10,50 | Сумма |"))
        assertTrue(result.contains("| value | description |"))
    }

    @Test
    fun normalizesUnevenRowsAndEscapesMarkdownPipes() {
        val result = CsvMarkdown.convert("a,b,c\n1,2\n3,4,5|6")
        assertEquals(true, result.contains("| 1 | 2 |  |"))
        assertTrue(result.contains("5\\|6"))
    }

    @Test
    fun emptyInputHasNoTable() {
        assertEquals("", CsvMarkdown.convert(" \n\t"))
    }
}
