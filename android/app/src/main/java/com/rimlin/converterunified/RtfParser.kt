package com.rimlin.converterunified

import java.nio.charset.Charset
import java.nio.charset.StandardCharsets

/** Small dependency-free RTF text extractor. It skips binary/picture and metadata destinations. */
object RtfParser {
    private data class GroupState(
        var skipped: Boolean = false,
        var unicodeFallback: Int = 1
    )

    private val skippedDestinations = setOf(
        "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header",
        "footer", "headerl", "headerr", "footerl", "footerr", "filetbl", "listtable",
        "listoverridetable", "generator", "xmlnstbl", "datastore", "themedata", "colorschememapping"
    )

    fun toPlainText(bytes: ByteArray): String {
        if (bytes.isEmpty()) return ""
        val header = String(bytes, 0, minOf(bytes.size, 4096), StandardCharsets.ISO_8859_1)
        val codePage = Regex("\\\\ansicpg(\\d+)", RegexOption.IGNORE_CASE)
            .find(header)?.groupValues?.getOrNull(1)?.toIntOrNull()
        val charset = charsetFor(codePage)
        val source = String(bytes, charset)
        val output = StringBuilder(source.length)
        val stack = ArrayDeque<GroupState>()
        stack.addLast(GroupState())
        var index = 0
        var fallbackRemaining = 0

        while (index < source.length) {
            val current = source[index]
            when (current) {
                '{' -> {
                    val inherited = stack.last()
                    val state = GroupState(inherited.skipped, inherited.unicodeFallback)
                    stack.addLast(state)
                    var destinationStart = index + 1
                    if (destinationStart < source.length && source[destinationStart] == '\\') destinationStart++
                    val starredDestination = destinationStart < source.length && source[destinationStart] == '*'
                    if (starredDestination) {
                        destinationStart++
                        if (destinationStart < source.length && source[destinationStart] == '\\') destinationStart++
                    }
                    val nameStart = destinationStart
                    while (destinationStart < source.length && source[destinationStart].isLetter()) destinationStart++
                    val destination = source.substring(nameStart, destinationStart).lowercase()
                    if (starredDestination || destination in skippedDestinations) state.skipped = true
                    index++
                }
                '}' -> {
                    if (stack.size > 1) stack.removeLast()
                    index++
                }
                '\\' -> {
                    if (index + 1 >= source.length) {
                        index++
                        continue
                    }
                    val next = source[index + 1]
                    when {
                        next == '\\' || next == '{' || next == '}' -> {
                            if (!stack.last().skipped) {
                                if (fallbackRemaining > 0) fallbackRemaining-- else output.append(next)
                            }
                            index += 2
                        }
                        next == '\'' && index + 3 < source.length -> {
                            val hex = source.substring(index + 2, index + 4)
                            val byteValue = hex.toIntOrNull(16)
                            if (!stack.last().skipped && byteValue != null) {
                                if (fallbackRemaining > 0) fallbackRemaining-- else {
                                    val one = byteArrayOf(byteValue.toByte())
                                    output.append(String(one, charset))
                                }
                            }
                            index += 4
                        }
                        next == '~' || next == '-' || next == '_' -> {
                            if (!stack.last().skipped) {
                                if (fallbackRemaining > 0) fallbackRemaining-- else output.append(
                                    when (next) {
                                        '~' -> '\u00a0'
                                        '-' -> '\u00ad'
                                        else -> '\u2011'
                                    }
                                )
                            }
                            index += 2
                        }
                        next == '*' -> {
                            // The following destination control is ignored unless it is ordinary text.
                            index += 2
                        }
                        next.isLetter() -> {
                            var wordEnd = index + 1
                            while (wordEnd < source.length && source[wordEnd].isLetter()) wordEnd++
                            val word = source.substring(index + 1, wordEnd).lowercase()
                            var numberEnd = wordEnd
                            if (numberEnd < source.length && source[numberEnd] == '-') numberEnd++
                            while (numberEnd < source.length && source[numberEnd].isDigit()) numberEnd++
                            val parameter = source.substring(wordEnd, numberEnd).toIntOrNull()
                            var nextIndex = numberEnd
                            if (nextIndex < source.length && source[nextIndex] == ' ') nextIndex++

                            val state = stack.last()
                            if (word == "bin" && parameter != null && parameter > 0) {
                                nextIndex = minOf(source.length, nextIndex + parameter)
                            }
                            if (!state.skipped) {
                                if (fallbackRemaining > 0) {
                                    // RTF fallback is normally one literal byte; consume a control symbol as one.
                                    fallbackRemaining--
                                } else when (word) {
                                    "par", "line", "page" -> output.append('\n')
                                    "tab" -> output.append('\t')
                                    "emdash" -> output.append('\u2014')
                                    "endash" -> output.append('\u2013')
                                    "bullet" -> output.append('\u2022')
                                    "lquote" -> output.append('\u2018')
                                    "rquote" -> output.append('\u2019')
                                    "ldblquote" -> output.append('\u201c')
                                    "rdblquote" -> output.append('\u201d')
                                    "uc" -> if (parameter != null) state.unicodeFallback = parameter.coerceIn(0, 8)
                                    "u" -> if (parameter != null) {
                                        val unsigned = if (parameter < 0) parameter + 65536 else parameter
                                        output.append(unsigned.toChar())
                                        fallbackRemaining = state.unicodeFallback
                                    }
                                    "v" -> if (parameter == null || parameter != 0) state.skipped = true
                                }
                            }
                            index = nextIndex
                        }
                        else -> {
                            // Unknown control symbol (e.g. \~): ignore the slash and retain no noise.
                            if (fallbackRemaining > 0) fallbackRemaining--
                            index += 2
                        }
                    }
                }
                else -> {
                    if (!stack.last().skipped) {
                        if (fallbackRemaining > 0) fallbackRemaining-- else output.append(current)
                    }
                    index++
                }
            }
        }

        return output.toString()
            .replace("\r\n", "\n")
            .replace('\r', '\n')
            .replace(Regex("[\\t ]+\\n"), "\n")
            .replace(Regex("\\n{3,}"), "\n\n")
            .trim()
    }

    private fun charsetFor(codePage: Int?): Charset = try {
        when (codePage) {
            65001 -> StandardCharsets.UTF_8
            null, 0 -> Charset.forName("windows-1252")
            else -> Charset.forName("windows-$codePage")
        }
    } catch (_: Exception) {
        StandardCharsets.UTF_8
    }
}
