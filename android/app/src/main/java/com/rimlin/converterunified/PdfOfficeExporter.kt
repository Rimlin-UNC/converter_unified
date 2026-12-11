package com.rimlin.converterunified

import com.tom_roush.pdfbox.pdmodel.PDDocument
import com.tom_roush.pdfbox.text.PDFTextStripper
import com.tom_roush.pdfbox.text.TextPosition
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.math.max

/** Lightweight, text-only OOXML export. No document code or spreadsheet formulas are generated. */
object PdfOfficeExporter {
    data class Cell(val x: Float, val text: String)

    fun export(input: File, output: File, excel: Boolean, ocr: OcrEngine, language: String, cancelled: () -> Boolean, progress: (String) -> Unit) {
        val pages = mutableListOf<List<List<Cell>>>()
        PDDocument.load(input).use { pdf ->
            require(!pdf.isEncrypted) { "Зашифрованный PDF не поддерживается" }
            require(pdf.currentAccessPermission.canExtractContent()) { "Извлечение текста из PDF запрещено" }
            require(pdf.numberOfPages > 0) { "PDF не содержит страниц" }
            for (page in 1..pdf.numberOfPages) {
                if (cancelled()) throw InterruptedException("Обработка отменена")
                progress("Чтение страницы $page из ${pdf.numberOfPages}")
                val reader = PositionedText().apply { startPage = page; endPage = page; sortByPosition = true }
                reader.getText(pdf)
                var rows = reader.rows()
                if (rows.isEmpty()) {
                    progress("OCR: страница $page из ${pdf.numberOfPages}; языки $language")
                    PdfPageRenderer(input).use { renderer ->
                        val (width, height) = renderer.dimensions(page - 1)
                        val bitmap = renderer.render(page - 1, 300, cancelled)
                        try {
                            rows = rowsFromOcr(ocr.recognizeWords(bitmap, language, cancelled),
                                width.toFloat() / bitmap.width, height.toFloat() / bitmap.height)
                        } finally { if (!bitmap.isRecycled) bitmap.recycle() }
                    }
                    require(rows.isNotEmpty()) { "OCR не нашёл текст на странице $page; результат не сохранён" }
                }
                pages.add(rows)
            }
        }
        try {
            ZipOutputStream(output.outputStream().buffered()).use { zip ->
                if (excel) writeExcel(zip, pages, cancelled) else writeWord(zip, pages, cancelled)
            }
        } catch (e: Exception) { output.delete(); throw e }
    }

    internal fun rowsFromOcr(words: List<OcrEngine.WordBox>, scaleX: Float, scaleY: Float): List<List<Cell>> {
        val lines = mutableListOf<MutableList<OcrEngine.WordBox>>()
        for (word in words.sortedWith(compareBy<OcrEngine.WordBox> { it.top + it.bottom }.thenBy { it.left })) {
            val line = lines.lastOrNull()
            val center = (word.top + word.bottom) / 2f
            val height = (word.bottom - word.top).coerceAtLeast(1)
            if (line == null || kotlin.math.abs((line.first().top + line.first().bottom) / 2f - center) > max(2f, height * .5f)) lines.add(mutableListOf(word))
            else line.add(word)
        }
        return lines.map { line ->
            val row = mutableListOf<Cell>()
            var right = 0f
            line.sortedBy { it.left }.forEach { word ->
                val left = word.left * scaleX
                val gap = left - right
                val threshold = max(9f, (word.bottom - word.top) * scaleY * .9f)
                if (row.isNotEmpty() && gap <= threshold) {
                    val last = row.removeAt(row.lastIndex)
                    row.add(last.copy(text = last.text + " " + word.text))
                } else row.add(Cell(left, word.text))
                right = word.right * scaleX
            }
            row
        }.filter { it.isNotEmpty() }
    }

    private class PositionedText : PDFTextStripper() {
        private val positions = mutableListOf<TextPosition>()
        override fun writeString(text: String, textPositions: MutableList<TextPosition>) {
            positions.addAll(textPositions)
        }
        fun rows(): List<List<Cell>> {
            val lines = mutableListOf<MutableList<TextPosition>>()
            for (p in positions.sortedWith(compareBy<TextPosition> { it.yDirAdj }.thenBy { it.xDirAdj })) {
                val line = lines.lastOrNull()
                if (line == null || kotlin.math.abs(line.first().yDirAdj - p.yDirAdj) > max(2f, p.heightDir * 0.5f)) lines.add(mutableListOf(p))
                else line.add(p)
            }
            return lines.map { line ->
                val cells = mutableListOf<Cell>()
                var start = 0f
                var end = 0f
                val text = StringBuilder()
                for (p in line.sortedBy { it.xDirAdj }) {
                    val word = p.unicode ?: continue
                    val gap = p.xDirAdj - end
                    val space = p.widthOfSpace.takeIf { it.isFinite() && it > 0 } ?: 3f
                    if (text.isNotEmpty() && gap > max(space * 2.5f, 9f)) {
                        cells.add(Cell(start, text.toString().trim())); text.setLength(0)
                    } else if (text.isNotEmpty() && gap > space * 0.45f && !text.last().isWhitespace() && !word.firstOrNull().let { it?.isWhitespace() == true }) text.append(' ')
                    if (text.isEmpty()) start = p.xDirAdj
                    text.append(word); end = p.xDirAdj + p.widthDirAdj
                }
                if (text.isNotEmpty()) cells.add(Cell(start, text.toString().trim()))
                cells.filter { it.text.isNotBlank() }
            }.filter { it.isNotEmpty() }
        }
    }

    private fun xml(s: String): String = buildString {
        for (c in s) when (c) {
            '&' -> append("&amp;"); '<' -> append("&lt;"); '>' -> append("&gt;"); '"' -> append("&quot;")
            else -> if (c == '\t' || c == '\n' || c == '\r' || c >= ' ') append(c)
        }
    }
    private fun ZipOutputStream.entry(name: String, contents: String) {
        putNextEntry(ZipEntry(name)); write(contents.toByteArray(Charsets.UTF_8)); closeEntry()
    }
    private const val NS = "http://schemas.openxmlformats.org/"
    internal fun writeWord(zip: ZipOutputStream, pages: List<List<List<Cell>>>, cancelled: () -> Boolean) {
        zip.entry("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>""")
        zip.entry("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${NS}officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>""")
        zip.putNextEntry(ZipEntry("word/document.xml"))
        fun emit(s: String) { zip.write(s.toByteArray(Charsets.UTF_8)) }
        emit("""<w:document xmlns:w="${NS}wordprocessingml/2006/main"><w:body>""")
        pages.forEachIndexed { index, rows ->
            if (cancelled()) throw InterruptedException("Обработка отменена")
            if (index > 0) emit("<w:p><w:r><w:br w:type=\"page\"/></w:r></w:p>")
            rows.forEach { row -> emit("<w:p><w:r><w:t xml:space=\"preserve\">${xml(row.joinToString("  ") { it.text })}</w:t></w:r></w:p>") }
        }
        emit("<w:sectPr/></w:body></w:document>"); zip.closeEntry()
    }
    internal fun writeExcel(zip: ZipOutputStream, pages: List<List<List<Cell>>>, cancelled: () -> Boolean) {
        zip.entry("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>${pages.indices.joinToString("") { "<Override PartName=\"/xl/worksheets/sheet${it + 1}.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml\"/>" }}</Types>""")
        zip.entry("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${NS}officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>""")
        zip.entry("xl/workbook.xml", """<workbook xmlns="${NS}spreadsheetml/2006/main" xmlns:r="${NS}officeDocument/2006/relationships"><sheets>${pages.indices.joinToString("") { "<sheet name=\"Страница ${it + 1}\" sheetId=\"${it + 1}\" r:id=\"rId${it + 1}\"/>" }}</sheets></workbook>""")
        zip.entry("xl/_rels/workbook.xml.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">${pages.indices.joinToString("") { "<Relationship Id=\"rId${it + 1}\" Type=\"${NS}officeDocument/2006/relationships/worksheet\" Target=\"worksheets/sheet${it + 1}.xml\"/>" }}</Relationships>""")
        pages.forEachIndexed { index, rows ->
            if (cancelled()) throw InterruptedException("Обработка отменена")
            // Cluster left edges into columns, so missing cells don't shift later columns.
            val columns = mutableListOf<Float>()
            rows.flatten().sortedBy { it.x }.forEach { cell ->
                if (columns.isEmpty() || cell.x - columns.last() >= 8f) columns.add(cell.x)
            }
            require(columns.size <= 16384 && rows.size <= 1048576) { "Таблица превышает ограничения Excel" }
            zip.putNextEntry(ZipEntry("xl/worksheets/sheet${index + 1}.xml"))
            fun emit(s: String) { zip.write(s.toByteArray(Charsets.UTF_8)) }
            emit("""<worksheet xmlns="${NS}spreadsheetml/2006/main"><sheetData>""")
            rows.forEachIndexed { rowIndex, row ->
                if (cancelled()) throw InterruptedException("Обработка отменена")
                emit("<row r=\"${rowIndex + 1}\">")
                val cells = sortedMapOf<Int, String>()
                row.forEach { cell ->
                    val found = columns.binarySearch(cell.x)
                    val pos = if (found >= 0) found else -found - 1
                    val upper = pos.coerceAtMost(columns.lastIndex)
                    val col = if (pos > 0 && kotlin.math.abs(columns[pos - 1] - cell.x) <= kotlin.math.abs(columns[upper] - cell.x)) pos - 1 else upper
                    cells[col] = listOfNotNull(cells[col], cell.text).joinToString(" ")
                    require(cells.getValue(col).length <= 32767) { "Текст ячейки превышает ограничение Excel (32767 символов)" }
                }
                cells.forEach { (col, value) -> emit("<c r=\"${columnName(col)}${rowIndex + 1}\" t=\"inlineStr\"><is><t xml:space=\"preserve\">${xml(value)}</t></is></c>") }
                emit("</row>")
            }
            emit("</sheetData></worksheet>"); zip.closeEntry()
        }
    }
    private fun columnName(index: Int): String {
        var n = index + 1; val name = StringBuilder()
        while (n > 0) { n--; name.append(('A'.code + n % 26).toChar()); n /= 26 }
        return name.reverse().toString()
    }
}
