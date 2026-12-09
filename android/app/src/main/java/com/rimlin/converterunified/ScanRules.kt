package com.rimlin.converterunified

import kotlin.math.max
import kotlin.math.min

/** Per-page effect settings. Page numbers are one-based to match the desktop rules. */
data class PageEffect(val rotationDegrees: Float, val artifactStrength: Float)

data class ScanRule(
    val condition: String,
    val rotationDegrees: Float,
    val artifactStrength: Float
)

object ScanRuleParser {
    private val finiteFloat = Regex("^[+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+)$")

    fun parse(source: String?): List<ScanRule> {
        if (source.isNullOrBlank()) return listOf(ScanRule("all", 0f, 0f))
        val parsed = source.split(';').mapNotNull { part ->
            val colon = part.lastIndexOf(':')
            if (colon <= 0 || colon == part.lastIndex) return@mapNotNull null
            val condition = part.substring(0, colon).trim().lowercase()
            var rotation = 0f
            var artifact = 0f
            part.substring(colon + 1).split(',').forEach { token ->
                val pair = token.split('=', limit = 2)
                if (pair.size != 2) return@forEach
                val key = pair[0].trim().lowercase()
                val rawValue = pair[1].trim()
                if (!finiteFloat.matches(rawValue)) return@forEach
                val value = rawValue.toFloatOrNull() ?: return@forEach
                when (key) {
                    "rot", "rotation" -> if (value.isFinite()) rotation = value.coerceIn(-45f, 45f)
                    "art", "artifact" -> if (value.isFinite()) artifact = value.coerceIn(0f, 1f)
                }
            }
            if (condition.isEmpty()) null else ScanRule(condition, rotation, artifact)
        }
        return parsed.ifEmpty { listOf(ScanRule("all", 0f, 0f)) }
    }

    fun forPage(pageNumber: Int, rules: List<ScanRule>, defaults: PageEffect): PageEffect {
        val matching = rules.firstOrNull { rule ->
            when (rule.condition) {
                "all" -> true
                "odd" -> pageNumber % 2 == 1
                "even" -> pageNumber % 2 == 0
                else -> when {
                    rule.condition.startsWith("single:") ->
                        rule.condition.substringAfter(':').toIntOrNull() == pageNumber
                    rule.condition.startsWith("range:") -> {
                        val bounds = rule.condition.substringAfter(':').split('-', limit = 2)
                        if (bounds.size != 2) false else {
                            val first = bounds[0].trim().toIntOrNull()
                            val last = bounds[1].trim().toIntOrNull()
                            first != null && last != null && pageNumber in min(first, last)..max(first, last)
                        }
                    }
                    else -> false
                }
            }
        }
        return if (matching == null) defaults else PageEffect(
            rotationDegrees = matching.rotationDegrees,
            artifactStrength = matching.artifactStrength
        )
    }
}

/** Returns zero-based, sorted, unique indices; null means that every page is selected. */
object PageRangeParser {
    fun parse(spec: String?, totalPages: Int): List<Int>? {
        if (spec.isNullOrBlank()) return null
        if (totalPages <= 0) return emptyList()
        val selected = sortedSetOf<Int>()
        spec.trim().replace(';', ',').replace(" ", "").split(',').forEach { token ->
            if (token.isEmpty()) return@forEach
            if ('-' in token) {
                val parts = token.split('-', limit = 2)
                if (parts.size != 2) throw IllegalArgumentException("Некорректный диапазон: $token")
                val parsedFirst = parts[0].toIntOrNull() ?: if (parts[0].isEmpty()) 1 else null
                val parsedLast = parts[1].toIntOrNull() ?: if (parts[1].isEmpty()) totalPages else null
                if (parsedFirst == null || parsedLast == null) throw IllegalArgumentException("Некорректный диапазон: $token")
                val first = min(parsedFirst, parsedLast)
                val last = max(parsedFirst, parsedLast)
                val from = max(1, first)
                val to = min(totalPages, last)
                if (from <= to) for (page in from..to) selected += page - 1
            } else {
                val page = token.toIntOrNull()
                    ?: throw IllegalArgumentException("Некорректный номер страницы: $token")
                if (page in 1..totalPages) selected += page - 1
            }
        }
        return selected.toList()
    }
}
