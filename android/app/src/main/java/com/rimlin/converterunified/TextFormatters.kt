package com.rimlin.converterunified

/** RFC-4180-style CSV to Markdown table converter with delimiter detection and bounded output. */
object CsvMarkdown {
    fun convert(source: String): String {
        if (source.isBlank()) return ""
        val delimiter = detectDelimiter(source)
        val parsed = parse(source, delimiter)
        if (parsed.rows.isEmpty()) return ""
        val rows = parsed.rows
        val columns = rows.maxOfOrNull { it.size }?.coerceIn(1, MAX_COLUMNS) ?: 1
        val normalized = rows.map { row ->
            (row.take(columns) + List((columns - row.size).coerceAtLeast(0)) { "" })
                .map { it.replace("|", "\\|").replace('\r', ' ').replace('\n', ' ') }
        }
        val output = StringBuilder()
        output.append("| ").append(normalized.first().joinToString(" | ")).append(" |\n")
        output.append("| ").append(List(columns) { "---" }.joinToString(" | ")).append(" |\n")
        normalized.drop(1).forEach { output.append("| ").append(it.joinToString(" | ")).append(" |\n") }
        if (parsed.truncated) output.append("\n> Показаны первые $MAX_ROWS строк.")
        return output.toString().trim()
    }

    private fun detectDelimiter(source: String): Char {
        val candidates = listOf(',', ';', '\t')
        val counts = candidates.associateWith { delimiter ->
            var total = 0
            var rows = 0
            var quoted = false
            var index = 0
            while (index < source.length && rows < 20) {
                val char = source[index]
                when {
                    char == '"' && quoted && index + 1 < source.length && source[index + 1] == '"' -> index++
                    char == '"' -> quoted = !quoted
                    !quoted && char == delimiter -> total++
                    !quoted && (char == '\n' || char == '\r') -> rows++
                }
                index++
            }
            total
        }
        return candidates.maxByOrNull { counts[it] ?: 0 } ?: ','
    }

    private fun parse(source: String, delimiter: Char): ParsedCsv {
        val rows = mutableListOf<List<String>>()
        var row = mutableListOf<String>()
        val cell = StringBuilder()
        var quoted = false
        var index = 0
        var truncated = false
        while (index < source.length) {
            val char = source[index]
            when {
                quoted && char == '"' && index + 1 < source.length && source[index + 1] == '"' -> {
                    cell.append('"')
                    index++
                }
                char == '"' -> quoted = !quoted
                !quoted && char == delimiter -> {
                    row += cell.toString()
                    cell.setLength(0)
                }
                !quoted && (char == '\n' || char == '\r') -> {
                    row += cell.toString()
                    cell.setLength(0)
                    if (row.any { it.isNotEmpty() }) rows += row
                    row = mutableListOf()
                    if (char == '\r' && index + 1 < source.length && source[index + 1] == '\n') index++
                    if (rows.size >= MAX_ROWS) {
                        truncated = source.substring(index + 1).any { !it.isWhitespace() }
                        break
                    }
                }
                else -> cell.append(char)
            }
            index++
        }
        if (!truncated && (cell.isNotEmpty() || row.isNotEmpty())) {
            row += cell.toString()
            rows += row
        }
        return ParsedCsv(rows, truncated)
    }

    private data class ParsedCsv(val rows: List<List<String>>, val truncated: Boolean)

    private const val MAX_ROWS = 5_000
    private const val MAX_COLUMNS = 80
}
