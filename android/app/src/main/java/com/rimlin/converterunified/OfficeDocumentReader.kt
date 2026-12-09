package com.rimlin.converterunified

import android.text.Html
import android.text.SpannableStringBuilder
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
import android.graphics.Typeface
import org.w3c.dom.Document
import org.w3c.dom.Element
import org.w3c.dom.Node
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.net.URLDecoder
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import javax.xml.XMLConstants
import javax.xml.parsers.DocumentBuilderFactory

internal data class OfficeRun(val text: String, val bold: Boolean = false, val italic: Boolean = false)
internal data class OfficeBlock(
    val runs: List<OfficeRun>,
    val headingLevel: Int = 0,
    val listMarker: String = "",
    val tableRow: Boolean = false
) {
    val plainText: String get() = listMarker + runs.joinToString("") { it.text }
}

internal data class OfficeDocument(val blocks: List<OfficeBlock>) {
    fun toMarkdown(): String {
        val result = StringBuilder()
        var inTable = false
        var tableHeaderWritten = false
        for (block in blocks) {
            if (block.tableRow) {
                if (!inTable) {
                    inTable = true
                    tableHeaderWritten = false
                }
                val cells = block.runs.joinToString("") { it.text }
                    .split('\u001f')
                    .map { it.trim().replace("|", "\\|").replace("\n", " ") }
                result.append("| ").append(cells.joinToString(" | ")).append(" |\n")
                if (!tableHeaderWritten) {
                    result.append("| ").append(cells.joinToString(" | ") { "---" }).append(" |\n")
                    tableHeaderWritten = true
                }
                continue
            }
            if (inTable) {
                result.append('\n')
                inTable = false
            }
            val plain = block.runs.joinToString("") { run ->
                when {
                    run.bold && run.italic -> "***${run.text}***"
                    run.bold -> "**${run.text}**"
                    run.italic -> "*${run.text}*"
                    else -> run.text
                }
            }
            val prefix = when {
                block.headingLevel in 1..6 -> "${"#".repeat(block.headingLevel)} "
                block.listMarker.isNotEmpty() -> block.listMarker
                else -> ""
            }
            result.append(prefix).append(plain.trimEnd()).append("\n\n")
        }
        if (inTable) result.append('\n')
        return result.toString().trim()
    }

    fun toStyledText(): SpannableStringBuilder {
        val text = SpannableStringBuilder()
        for ((index, block) in blocks.withIndex()) {
            if (index > 0) text.append("\n\n")
            val start = text.length
            if (block.listMarker.isNotEmpty()) text.append(block.listMarker)
            for (run in block.runs) {
                val runStart = text.length
                text.append(run.text.replace("\u001f", " | "))
                val runEnd = text.length
                if (run.bold || run.italic) {
                    val style = when {
                        run.bold && run.italic -> Typeface.BOLD_ITALIC
                        run.bold -> Typeface.BOLD
                        else -> Typeface.ITALIC
                    }
                    text.setSpan(StyleSpan(style), runStart, runEnd, SpannableStringBuilder.SPAN_EXCLUSIVE_EXCLUSIVE)
                }
            }
            if (block.headingLevel in 1..6 && text.length > start) {
                text.setSpan(StyleSpan(Typeface.BOLD), start, text.length, SpannableStringBuilder.SPAN_EXCLUSIVE_EXCLUSIVE)
                val scale = (1.65f - (block.headingLevel - 1) * 0.09f).coerceAtLeast(1.1f)
                text.setSpan(RelativeSizeSpan(scale), start, text.length, SpannableStringBuilder.SPAN_EXCLUSIVE_EXCLUSIVE)
            }
            if (block.tableRow) text.append("  ")
        }
        return text
    }
}

/** Reads Office Open XML DOCX and EPUB directly from ZIP containers; it never extracts paths to disk. */
internal object OfficeDocumentReader {
    fun readDocx(file: File, hideImages: Boolean = false): OfficeDocument {
        ZipFile(file).use { zip ->
            val documentEntry = zip.getEntry("word/document.xml")
                ?: throw IllegalArgumentException("DOCX не содержит word/document.xml")
            val xml = parseXml(readZipEntry(zip, documentEntry, MAX_DOCX_XML_BYTES))
            val body = descendants(xml.documentElement).firstOrNull { localName(it) == "body" }
                ?: throw IllegalArgumentException("В DOCX не найден текст документа")
            val blocks = mutableListOf<OfficeBlock>()
            for (child in childElements(body)) {
                when (localName(child)) {
                    "p" -> parseParagraph(child, hideImages)?.let(blocks::add)
                    "tbl" -> parseTable(child, hideImages).forEach(blocks::add)
                }
            }
            return OfficeDocument(blocks)
        }
    }

    fun readRtf(file: File): OfficeDocument {
        if (file.length() > MAX_RTF_BYTES) throw IllegalArgumentException("RTF слишком велик (лимит 64 МБ)")
        val text = RtfParser.toPlainText(file.readBytes())
        val blocks = text.split(Regex("\\n{2,}"))
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .map { OfficeBlock(listOf(OfficeRun(it))) }
        return OfficeDocument(blocks)
    }

    fun readEpub(file: File): String {
        ZipFile(file).use { zip ->
            val container = zip.getEntry("META-INF/container.xml")
                ?: throw IllegalArgumentException("EPUB не содержит META-INF/container.xml")
            val containerXml = parseXml(readZipEntry(zip, container, MAX_XML_ENTRY_BYTES))
            val rootFile = descendants(containerXml.documentElement)
                .firstOrNull { localName(it) == "rootfile" }
                ?.getAttribute("full-path")?.takeIf { it.isNotBlank() }
                ?: throw IllegalArgumentException("В EPUB не найден OPF-каталог")
            val opfEntry = zip.getEntry(rootFile)
                ?: throw IllegalArgumentException("EPUB OPF-файл не найден: $rootFile")
            val opf = parseXml(readZipEntry(zip, opfEntry, MAX_XML_ENTRY_BYTES))
            val items = descendants(opf.documentElement)
                .filter { localName(it) == "item" }
                .associateBy { it.getAttribute("id") }
            val base = rootFile.substringBeforeLast('/', "")
            var totalChapterBytes = 0L
            val ordered = descendants(opf.documentElement)
                .filter { localName(it) == "itemref" }
                .take(MAX_EPUB_CHAPTERS)
                .mapNotNull { items[it.getAttribute("idref")] }
                .mapNotNull { item ->
                    val rawHref = item.getAttribute("href").replace('\\', '/').substringBefore('#').substringBefore('?')
                    val href = try { URLDecoder.decode(rawHref.replace("+", "%2B"), "UTF-8") } catch (_: Exception) { rawHref }
                    val path = normalizeZipPath(if (base.isEmpty()) href else "$base/$href")
                    zip.getEntry(path)?.let { entry ->
                        val bytes = readZipEntry(zip, entry, MAX_EPUB_CHAPTER_BYTES)
                        totalChapterBytes += bytes.size
                        if (totalChapterBytes > MAX_EPUB_TOTAL_BYTES) throw IllegalArgumentException("EPUB содержит слишком много распакованного текста")
                        HtmlMarkdown.toMarkdown(String(bytes, Charsets.UTF_8))
                    }
                }
            if (ordered.isEmpty()) throw IllegalArgumentException("В EPUB не найдено страниц для чтения")
            return ordered.joinToString("\n\n---\n\n")
        }
    }

    private fun parseParagraph(paragraph: Element, hideImages: Boolean): OfficeBlock? {
        val runs = mutableListOf<OfficeRun>()
        fun walk(node: Node, bold: Boolean, italic: Boolean) {
            if (node.nodeType != Node.ELEMENT_NODE) return
            val element = node as Element
            when (localName(element)) {
                "r" -> {
                    val props = childElements(element).firstOrNull { localName(it) == "rPr" }
                    val runBold = bold || props?.let { hasOnProperty(it, "b") } == true
                    val runItalic = italic || props?.let { hasOnProperty(it, "i") } == true
                    childElements(element).filter { localName(it) != "rPr" }.forEach { walk(it, runBold, runItalic) }
                }
                "t" -> {
                    val text = element.textContent ?: ""
                    if (text.isNotEmpty()) runs += OfficeRun(text, bold, italic)
                }
                "tab" -> runs += OfficeRun("\t", bold, italic)
                "br", "cr" -> runs += OfficeRun("\n", bold, italic)
                "drawing", "pict" -> runs += OfficeRun(
                    if (hideImages) "[изображение скрыто]" else "[изображение]", bold, italic
                )
                "delText", "instrText", "rPr", "pPr" -> Unit
                else -> childElements(element).forEach { walk(it, bold, italic) }
            }
        }
        childElements(paragraph).forEach { walk(it, false, false) }
        val text = runs.joinToString("") { it.text }.trim()
        if (text.isEmpty()) return null

        val paragraphProperties = childElements(paragraph).firstOrNull { localName(it) == "pPr" }
        val style = paragraphProperties?.let { props ->
            childElements(props).firstOrNull { localName(it) == "pStyle" }?.let { attributeByLocalName(it, "val") }
        }.orEmpty().lowercase()
        val heading = Regex("(?:heading|title)([1-6])").find(style)?.groupValues?.getOrNull(1)?.toIntOrNull()
            ?: if (style == "title") 1 else 0
        val hasNumbering = paragraphProperties?.let { props ->
            descendants(props).any { localName(it) == "numPr" }
        } == true
        val marker = if (hasNumbering) "• " else ""
        return OfficeBlock(runs, headingLevel = heading, listMarker = marker)
    }

    private fun parseTable(table: Element, hideImages: Boolean): List<OfficeBlock> {
        val rows = childElements(table).filter { localName(it) == "tr" }
        return rows.mapNotNull { row ->
            val cells = childElements(row).filter { localName(it) == "tc" }.map { cell ->
                val text = childElements(cell).filter { localName(it) == "p" }
                    .mapNotNull { parseParagraph(it, hideImages)?.runs?.joinToString("") { run -> run.text } }
                    .joinToString(" ").trim()
                text
            }
            if (cells.isEmpty()) null else OfficeBlock(
                runs = listOf(OfficeRun(cells.joinToString("\u001f"))),
                tableRow = true
            )
        }
    }

    private fun attributeByLocalName(element: Element, name: String): String {
        val direct = element.getAttribute(name)
        if (direct.isNotEmpty()) return direct
        val attributes = element.attributes
        for (index in 0 until attributes.length) {
            val attribute = attributes.item(index)
            val local = attribute.localName ?: attribute.nodeName.substringAfter(':')
            if (local == name) return attribute.nodeValue.orEmpty()
        }
        return ""
    }

    private fun hasOnProperty(properties: Element, name: String): Boolean {
        val element = descendants(properties).firstOrNull { localName(it) == name } ?: return false
        val value = attributeByLocalName(element, "val").lowercase()
        return value !in setOf("0", "false", "off", "no", "nil")
    }

    private fun readZipEntry(zip: ZipFile, entry: ZipEntry, maxBytes: Long): ByteArray {
        if (entry.size > maxBytes) throw IllegalArgumentException("Вложение ${entry.name} слишком велико")
        val output = ByteArrayOutputStream()
        zip.getInputStream(entry).buffered().use { input ->
            val buffer = ByteArray(32 * 1024)
            var total = 0L
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                total += count
                if (total > maxBytes) throw IllegalArgumentException("Вложение ${entry.name} превышает лимит распаковки")
                output.write(buffer, 0, count)
            }
        }
        return output.toByteArray()
    }

    private const val MAX_RTF_BYTES = 64L * 1024L * 1024L
    private const val MAX_DOCX_XML_BYTES = 32L * 1024L * 1024L
    private const val MAX_XML_ENTRY_BYTES = 8L * 1024L * 1024L
    private const val MAX_EPUB_CHAPTERS = 500
    private const val MAX_EPUB_CHAPTER_BYTES = 8L * 1024L * 1024L
    private const val MAX_EPUB_TOTAL_BYTES = 64L * 1024L * 1024L

    private fun parseXml(bytes: ByteArray): Document {
        require(bytes.size <= 64 * 1024 * 1024) { "XML-вложение слишком велико" }
        val factory = DocumentBuilderFactory.newInstance().apply {
            isNamespaceAware = true
            try { isXIncludeAware = false } catch (_: Exception) { }
            try { isExpandEntityReferences = false } catch (_: Exception) { }
            try { setFeature(XMLConstants.FEATURE_SECURE_PROCESSING, true) } catch (_: Exception) { }
            try { setFeature("http://apache.org/xml/features/disallow-doctype-decl", true) } catch (_: Exception) { }
            try { setFeature("http://xml.org/sax/features/external-general-entities", false) } catch (_: Exception) { }
            try { setFeature("http://xml.org/sax/features/external-parameter-entities", false) } catch (_: Exception) { }
            try { setAttribute("http://javax.xml.XMLConstants/property/accessExternalDTD", "") } catch (_: Exception) { }
            try { setAttribute("http://javax.xml.XMLConstants/property/accessExternalSchema", "") } catch (_: Exception) { }
        }
        return factory.newDocumentBuilder().parse(ByteArrayInputStream(bytes))
    }

    private fun childElements(node: Node): List<Element> {
        val result = mutableListOf<Element>()
        var child = node.firstChild
        while (child != null) {
            if (child.nodeType == Node.ELEMENT_NODE) result += child as Element
            child = child.nextSibling
        }
        return result
    }

    private fun descendants(node: Node): List<Element> {
        val result = mutableListOf<Element>()
        fun visit(current: Node) {
            var child = current.firstChild
            while (child != null) {
                if (child.nodeType == Node.ELEMENT_NODE) {
                    result += child as Element
                    visit(child)
                }
                child = child.nextSibling
            }
        }
        visit(node)
        return result
    }

    private fun localName(element: Element): String =
        (element.localName ?: element.nodeName.substringAfter(':')).lowercase()

    private fun normalizeZipPath(path: String): String {
        val parts = mutableListOf<String>()
        path.split('/').forEach { part ->
            when (part) {
                "", "." -> Unit
                ".." -> { if (parts.isNotEmpty()) parts.removeAt(parts.lastIndex) }
                else -> parts += part
            }
        }
        return parts.joinToString("/")
    }
}

internal object HtmlMarkdown {
    private val headingPattern = Regex("(?is)<h([1-6])\\b[^>]*>(.*?)</h\\1\\s*>")
    private val listItemPattern = Regex("(?is)<li\\b[^>]*>(.*?)</li\\s*>")
    private val tableRowPattern = Regex("(?is)<tr\\b[^>]*>(.*?)</tr\\s*>")
    private val tableCellPattern = Regex("(?is)<t[hd]\\b[^>]*>(.*?)</t[hd]\\s*>")

    fun toMarkdown(source: String): String {
        var html = source
            .replace(Regex("(?is)<(script|style|noscript)\\b[^>]*>.*?</\\1\\s*>"), "")
            .replace(Regex("(?is)<!--.*?-->"), "")
        html = headingPattern.replace(html) { match ->
            "\n${"#".repeat(match.groupValues[1].toInt())} ${inlineMarkdown(match.groupValues[2])}\n\n"
        }
        html = Regex("(?is)<(strong|b)\\b[^>]*>(.*?)</\\1\\s*>").replace(html) { "**${inlineMarkdown(it.groupValues[2])}**" }
        html = Regex("(?is)<(em|i)\\b[^>]*>(.*?)</\\1\\s*>").replace(html) { "*${inlineMarkdown(it.groupValues[2])}*" }
        html = Regex("(?is)<a\\b[^>]*href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>").replace(html) {
            "[${inlineMarkdown(it.groupValues[2])}](${it.groupValues[1]})"
        }
        html = listItemPattern.replace(html) { "\n- ${inlineMarkdown(it.groupValues[1])}" }
        html = tableRowPattern.replace(html) { row ->
            val cells = tableCellPattern.findAll(row.groupValues[1]).map { inlineMarkdown(it.groupValues[1]).trim() }.toList()
            if (cells.isEmpty()) "\n" else "\n| ${cells.joinToString(" | ")} |"
        }
        html = html.replace(Regex("(?i)<br\\s*/?>"), "\n")
            .replace(Regex("(?i)</(p|div|section|article|blockquote|ul|ol)\\s*>"), "\n\n")
            .replace(Regex("(?i)<hr\\s*/?>"), "\n---\n")
            .replace(Regex("(?is)<[^>]+>"), "")
        val decoded = Html.fromHtml(html, Html.FROM_HTML_MODE_COMPACT).toString()
        return decoded.replace('\u00a0', ' ').replace(Regex("[ \\t]+\\n"), "\n")
            .replace(Regex("\\n{3,}"), "\n\n").trim()
    }

    private fun inlineMarkdown(value: String): String = value
        .replace(Regex("(?is)<br\\s*/?>"), " ")
        .replace(Regex("(?is)<[^>]+>"), "")
        .replace("&nbsp;", " ")
}
