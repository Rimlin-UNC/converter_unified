package com.rimlin.converterunified

import org.junit.Assert.*
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import javax.xml.parsers.DocumentBuilderFactory

class PdfOfficeExporterTest {
    private fun packageContents(excel: Boolean): Map<String, String> {
        val pages = listOf(listOf(listOf(PdfOfficeExporter.Cell(10f, "=1+1 & <данные>"), PdfOfficeExporter.Cell(100f, "второй"))), listOf(listOf(PdfOfficeExporter.Cell(10f, "конец"))))
        val bytes = ByteArrayOutputStream()
        ZipOutputStream(bytes).use { zip ->
            if (excel) PdfOfficeExporter.writeExcel(zip, pages) { false }
            else PdfOfficeExporter.writeWord(zip, pages) { false }
        }
        val contents = mutableMapOf<String, String>()
        ZipInputStream(ByteArrayInputStream(bytes.toByteArray())).use { input ->
            while (true) {
                val entry = input.nextEntry ?: break
                val data = input.readBytes()
                DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(ByteArrayInputStream(data))
                contents[entry.name] = String(data, Charsets.UTF_8)
            }
        }
        return contents
    }
    @Test fun ocrWordsAreGroupedIntoRowsAndSeparatedIntoColumns() {
        val words = listOf(
            OcrEngine.WordBox("Name", 20, 20, 60, 40),
            OcrEngine.WordBox("Value", 200, 20, 260, 40),
            OcrEngine.WordBox("Alpha", 20, 80, 80, 100),
            OcrEngine.WordBox("42", 200, 80, 220, 100)
        )
        val rows = PdfOfficeExporter.rowsFromOcr(words, 0.5f, 0.5f)
        assertEquals(2, rows.size)
        assertEquals(listOf("Name", "Value"), rows[0].map { it.text })
        assertEquals(listOf("Alpha", "42"), rows[1].map { it.text })
        assertEquals(100f, rows[0][1].x, .01f)
    }
    @Test fun wordIsValidXmlAndEscapesText() {
        val files = packageContents(false)
        val document = files.getValue("word/document.xml")
        assertTrue(document.contains("&amp; &lt;данные&gt;"))
        assertTrue(document.contains("w:type=\"page\""))
        assertTrue(files.containsKey("[Content_Types].xml"))
    }
    @Test fun excelUsesInlineStringsNotFormulasAndKeepsPages() {
        val files = packageContents(true)
        val sheet = files.getValue("xl/worksheets/sheet1.xml")
        assertTrue(sheet.contains("t=\"inlineStr\""))
        assertTrue(sheet.contains("=1+1 &amp; &lt;данные&gt;"))
        assertTrue(sheet.contains("r=\"B1\""))
        assertFalse(sheet.contains("<f>"))
        assertTrue(files.containsKey("xl/worksheets/sheet2.xml"))
    }
}
