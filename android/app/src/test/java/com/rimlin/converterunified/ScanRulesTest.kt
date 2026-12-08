package com.rimlin.converterunified

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ScanRulesTest {
    @Test
    fun rulesCanAddressOddEvenSingleAndRanges() {
        val rules = ScanRuleParser.parse("range:3-5:rot=-2,art=0.4;even:rot=1.5;single:8:artifact=1")
        assertEquals(PageEffect(1.5f, 0f), ScanRuleParser.forPage(2, rules, PageEffect(0f, 0f)))
        assertEquals(PageEffect(-2f, 0.4f), ScanRuleParser.forPage(4, rules, PageEffect(0f, 0f)))
        assertEquals(PageEffect(0f, 1f), ScanRuleParser.forPage(8, rules, PageEffect(0f, 0f)))
        assertEquals(PageEffect(0f, 0f), ScanRuleParser.forPage(7, rules, PageEffect(0f, 0f)))
    }

    @Test
    fun invalidRulesFallBackAndValuesAreClamped() {
        assertEquals(listOf(ScanRule("all", 0f, 0f)), ScanRuleParser.parse("broken"))
        val rule = ScanRuleParser.parse("all:rot=120,art=-3").single()
        assertEquals(45f, rule.rotationDegrees)
        assertEquals(0f, rule.artifactStrength)
    }

    @Test
    fun pageRangesAreSortedUniqueAndOneBased() {
        assertEquals(listOf(0, 1, 2, 4, 7, 8), PageRangeParser.parse("1-3,5,8-9,3", 10))
        assertEquals(listOf(0, 1, 2), PageRangeParser.parse("3-1", 3))
        assertEquals(listOf(2, 3, 4), PageRangeParser.parse("3-", 5))
        assertNull(PageRangeParser.parse(" ", 5))
    }

    @Test(expected = IllegalArgumentException::class)
    fun malformedPageRangeIsRejected() {
        PageRangeParser.parse("1-x", 5)
    }
}
