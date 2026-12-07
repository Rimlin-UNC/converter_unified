using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml.Linq;

namespace ConverterUnified
{
    /// <summary>
    /// Встроенные конвертеры в Markdown без сторонних библиотек:
    /// .docx, .rtf, .doc (через Word COM), .html/.htm, .epub, .csv, .json, .xml, .txt, .pdf (PDFium + Tesseract OCR).
    /// </summary>
    internal static class MarkdownConverters
    {
        private static readonly XNamespace WNs = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
        private static readonly Encoding Cp1251 = Encoding.GetEncoding(1251);

        private static readonly Regex HeadingStyleRegex = new Regex(
            @"^(?:heading|заголовок|title)[\s_-]*([1-6])?$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex RtfTokenRegex = new Regex(
            @"\\([a-zA-Z]{1,32})(-?\d{1,10})?[ ]?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|(.)",
            RegexOptions.Singleline | RegexOptions.Compiled);

        private static readonly HashSet<string> RtfSkipGroups = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "fonttbl", "colortbl", "stylesheet", "info", "pict", "object",
            "header", "footer", "headerl", "headerr", "headerf",
            "footerl", "footerr", "footerf", "listtable", "listoverridetable",
            "rsidtbl", "generator", "themedata", "colorschememapping"
        };

        public static bool ConvertFileToMarkdown(
            string inputFile,
            string outputMd,
            BatchOptions opts,
            Func<bool> isCancelled,
            Action<string> log)
        {
            string ext = (Path.GetExtension(inputFile) ?? string.Empty).ToLowerInvariant();
            string content;
            if (ext == ".txt")
            {
                content = ReadTextBestEncoding(inputFile);
            }
            else if (ext == ".docx")
            {
                content = ConvertDocx(inputFile);
            }
            else if (ext == ".html" || ext == ".htm")
            {
                content = ConvertHtmlString(ReadTextBestEncoding(inputFile));
            }
            else if (ext == ".epub")
            {
                content = ConvertEpub(inputFile);
            }
            else if (ext == ".csv")
            {
                content = ConvertCsv(inputFile);
            }
            else if (ext == ".json")
            {
                content = "```json\n" + ReadTextBestEncoding(inputFile).Trim() + "\n```\n";
            }
            else if (ext == ".xml")
            {
                content = "```xml\n" + ReadTextBestEncoding(inputFile).Trim() + "\n```\n";
            }
            else if (ext == ".rtf")
            {
                content = ConvertRtf(inputFile);
            }
            else if (ext == ".doc")
            {
                if (log != null) log("   [ИНФО] Извлечение .doc через Microsoft Word...");
                string docText = WordInterop.ExtractPlainText(inputFile);
                if (docText == null)
                {
                    if (log != null) log("   [ОШИБКА] Для старого формата .doc нужен настольный Microsoft Word.");
                    return false;
                }
                content = docText.Trim() + "\n";
            }
            else if (ext == ".pdf")
            {
                return ConvertPdfToMarkdown(inputFile, outputMd, opts, isCancelled, log);
            }
            else
            {
                if (log != null) log("   [ОШИБКА] Неподдерживаемый формат для Markdown: " + ext);
                return false;
            }

            AtomicFile.WriteAllTextUtf8(outputMd, content);
            return true;
        }

        public static string ReadTextBestEncoding(string path)
        {
            byte[] raw = File.ReadAllBytes(path);
            if (raw.Length >= 3 && raw[0] == 0xEF && raw[1] == 0xBB && raw[2] == 0xBF)
            {
                return Encoding.UTF8.GetString(raw, 3, raw.Length - 3);
            }
            if (raw.Length >= 2 && raw[0] == 0xFF && raw[1] == 0xFE)
            {
                return Encoding.Unicode.GetString(raw, 2, raw.Length - 2);
            }
            try
            {
                UTF8Encoding strictUtf8 = new UTF8Encoding(false, true);
                return strictUtf8.GetString(raw);
            }
            catch (DecoderFallbackException)
            {
                return Cp1251.GetString(raw);
            }
        }

        private static byte[] ReadZipEntryLimited(ZipArchiveEntry entry)
        {
            if (entry.Length > AppConstants.MaxZipEntryBytes)
            {
                throw new InvalidOperationException("Слишком большой файл внутри архива: " + entry.FullName);
            }
            using (Stream s = entry.Open())
            using (MemoryStream ms = new MemoryStream())
            {
                byte[] buf = new byte[65536];
                long total = 0;
                int read;
                while ((read = s.Read(buf, 0, buf.Length)) > 0)
                {
                    total += read;
                    if (total > AppConstants.MaxZipEntryBytes)
                    {
                        throw new InvalidOperationException("Превышен лимит распаковки архива: " + entry.FullName);
                    }
                    ms.Write(buf, 0, read);
                }
                return ms.ToArray();
            }
        }

        public static string ConvertDocx(string docxPath)
        {
            byte[] xmlBytes;
            using (ZipArchive zip = ZipFile.OpenRead(docxPath))
            {
                ZipArchiveEntry docEntry = zip.GetEntry("word/document.xml");
                if (docEntry == null)
                {
                    throw new InvalidOperationException("Некорректный DOCX: отсутствует word/document.xml");
                }
                xmlBytes = ReadZipEntryLimited(docEntry);
            }

            XDocument xdoc;
            using (MemoryStream ms = new MemoryStream(xmlBytes))
            {
                xdoc = XDocument.Load(ms, LoadOptions.PreserveWhitespace);
            }
            if (xdoc.Root == null) return string.Empty;
            XElement body = xdoc.Root.Element(WNs + "body");
            if (body == null) return string.Empty;

            List<string> blocks = new List<string>();
            foreach (XElement child in body.Elements())
            {
                if (child.Name == WNs + "p")
                {
                    string line = DocxParagraphToMd(child);
                    if (!string.IsNullOrEmpty(line)) blocks.Add(line);
                }
                else if (child.Name == WNs + "tbl")
                {
                    List<List<string>> rows = new List<List<string>>();
                    foreach (XElement tr in child.Elements(WNs + "tr"))
                    {
                        List<string> cells = new List<string>();
                        foreach (XElement tc in tr.Elements(WNs + "tc"))
                        {
                            List<string> cellLines = new List<string>();
                            foreach (XElement p in tc.Elements(WNs + "p"))
                            {
                                string pl = DocxParagraphToMd(p);
                                if (!string.IsNullOrEmpty(pl)) cellLines.Add(pl);
                            }
                            cells.Add(string.Join(" ", cellLines.ToArray()));
                        }
                        if (cells.Count > 0) rows.Add(cells);
                    }
                    string tblMd = FormatMarkdownTable(rows);
                    if (!string.IsNullOrEmpty(tblMd)) blocks.Add(tblMd);
                }
            }
            return blocks.Count > 0 ? string.Join("\n\n", blocks.ToArray()) + "\n" : string.Empty;
        }

        private static string DocxParagraphToMd(XElement pElem)
        {
            string styleVal = string.Empty;
            bool isList = false;
            XElement ppr = pElem.Element(WNs + "pPr");
            if (ppr != null)
            {
                XElement pStyle = ppr.Element(WNs + "pStyle");
                if (pStyle != null)
                {
                    XAttribute valAttr = pStyle.Attribute(WNs + "val");
                    if (valAttr != null) styleVal = valAttr.Value.Trim();
                }
                if (ppr.Element(WNs + "numPr") != null) isList = true;
            }

            StringBuilder sb = new StringBuilder();
            foreach (XElement run in pElem.Descendants(WNs + "r"))
            {
                bool bold = false;
                bool italic = false;
                XElement rpr = run.Element(WNs + "rPr");
                if (rpr != null)
                {
                    bold = IsOnXmlFlag(rpr.Element(WNs + "b"));
                    italic = IsOnXmlFlag(rpr.Element(WNs + "i"));
                }
                StringBuilder runSb = new StringBuilder();
                foreach (XElement sub in run.Elements())
                {
                    if (sub.Name == WNs + "t") runSb.Append(sub.Value);
                    else if (sub.Name == WNs + "tab") runSb.Append('\t');
                    else if (sub.Name == WNs + "br" || sub.Name == WNs + "cr") runSb.Append('\n');
                }
                string chunk = runSb.ToString();
                if (chunk.Length == 0) continue;
                string core = chunk.Trim();
                if (core.Length > 0 && (bold || italic))
                {
                    int leadLen = chunk.Length - chunk.TrimStart().Length;
                    int trailLen = chunk.Length - chunk.TrimEnd().Length;
                    string lead = chunk.Substring(0, leadLen);
                    string trail = trailLen > 0 ? chunk.Substring(chunk.Length - trailLen) : string.Empty;
                    string marker = (bold && italic) ? "***" : (bold ? "**" : "*");
                    sb.Append(lead).Append(marker).Append(core).Append(marker).Append(trail);
                }
                else
                {
                    sb.Append(chunk);
                }
            }

            string text = sb.ToString().Trim();
            if (text.Length == 0) return string.Empty;

            Match hm = HeadingStyleRegex.Match(styleVal);
            if (hm.Success)
            {
                int level = 1;
                if (hm.Groups[1].Success) int.TryParse(hm.Groups[1].Value, out level);
                level = Math.Max(1, Math.Min(6, level));
                return new string('#', level) + " " + text.Replace("**", string.Empty).Trim();
            }
            if (isList) return "- " + text;
            return text;
        }

        private static bool IsOnXmlFlag(XElement flagElem)
        {
            if (flagElem == null) return false;
            XAttribute val = flagElem.Attribute(WNs + "val");
            if (val == null) return true;
            string v = val.Value.Trim().ToLowerInvariant();
            return v != "0" && v != "false" && v != "none";
        }

        public static string ConvertHtmlString(string html)
        {
            if (string.IsNullOrEmpty(html)) return string.Empty;
            string s = html;
            s = Regex.Replace(s, @"<(script|style|noscript|head|svg)\b[^>]*>.*?</\1>", " ",
                RegexOptions.IgnoreCase | RegexOptions.Singleline);
            s = Regex.Replace(s, @"<!--.*?-->", " ", RegexOptions.Singleline);

            // Заголовки h1..h6
            for (int level = 1; level <= 6; level++)
            {
                string hashes = new string('#', level);
                string pat = string.Format(@"<h{0}\b[^>]*>(.*?)</h{0}>", level);
                s = Regex.Replace(s, pat, delegate(Match m)
                {
                    string inner = StripTags(m.Groups[1].Value).Trim();
                    return string.IsNullOrEmpty(inner) ? string.Empty : ("\n\n" + hashes + " " + inner + "\n\n");
                }, RegexOptions.IgnoreCase | RegexOptions.Singleline);
            }

            // Блоки кода
            s = Regex.Replace(s, @"<pre\b[^>]*>(.*?)</pre>", delegate(Match m)
            {
                string inner = WebUtility.HtmlDecode(Regex.Replace(m.Groups[1].Value, "<[^>]+>", string.Empty));
                return "\n\n```\n" + inner.Trim() + "\n```\n\n";
            }, RegexOptions.IgnoreCase | RegexOptions.Singleline);

            // Ссылки
            s = Regex.Replace(s, @"<a\b[^>]*href\s*=\s*[""']([^""']+)[""'][^>]*>(.*?)</a>", delegate(Match m)
            {
                string href = WebUtility.HtmlDecode(m.Groups[1].Value).Trim();
                string label = StripTags(m.Groups[2].Value).Trim();
                if (href.StartsWith("javascript:", StringComparison.OrdinalIgnoreCase)) return label;
                if (string.IsNullOrEmpty(label) || label == href) return href;
                return string.Format("[{0}]({1})", label, href);
            }, RegexOptions.IgnoreCase | RegexOptions.Singleline);

            // Форматирование и списки
            s = Regex.Replace(s, @"<(strong|b)\b[^>]*>(.*?)</\1>", "**$2**", RegexOptions.IgnoreCase | RegexOptions.Singleline);
            s = Regex.Replace(s, @"<(em|i)\b[^>]*>(.*?)</\1>", "*$2*", RegexOptions.IgnoreCase | RegexOptions.Singleline);
            s = Regex.Replace(s, @"<code\b[^>]*>(.*?)</code>", "`$1`", RegexOptions.IgnoreCase | RegexOptions.Singleline);
            s = Regex.Replace(s, @"<li\b[^>]*>", "\n- ", RegexOptions.IgnoreCase);
            s = Regex.Replace(s, @"<br\s*/?>", "\n", RegexOptions.IgnoreCase);
            s = Regex.Replace(s, @"<hr\s*/?>", "\n\n---\n\n", RegexOptions.IgnoreCase);
            s = Regex.Replace(s, @"</(p|div|tr|section|article|blockquote|ul|ol|table)>", "\n\n", RegexOptions.IgnoreCase);
            s = Regex.Replace(s, @"</(td|th)>", " | ", RegexOptions.IgnoreCase);

            s = StripTags(s);
            string[] lines = s.Replace("\r\n", "\n").Replace("\r", "\n").Split('\n');
            StringBuilder outSb = new StringBuilder();
            for (int i = 0; i < lines.Length; i++)
            {
                string ln = Regex.Replace(lines[i], @"[ \t]+", " ").TrimEnd();
                outSb.AppendLine(ln);
            }
            string cleaned = Regex.Replace(outSb.ToString().Replace("\r\n", "\n"), @"\n{3,}", "\n\n").Trim();
            return cleaned.Length > 0 ? cleaned + "\n" : string.Empty;
        }

        private static string StripTags(string html)
        {
            return WebUtility.HtmlDecode(Regex.Replace(html ?? string.Empty, "<[^>]+>", string.Empty));
        }

        public static string ConvertEpub(string epubPath)
        {
            List<string> sections = new List<string>();
            using (ZipArchive zip = ZipFile.OpenRead(epubPath))
            {
                List<ZipArchiveEntry> htmlEntries = new List<ZipArchiveEntry>();
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    string low = e.FullName.ToLowerInvariant();
                    if (low.EndsWith(".xhtml") || low.EndsWith(".html") || low.EndsWith(".htm"))
                    {
                        htmlEntries.Add(e);
                    }
                }
                htmlEntries.Sort(delegate(ZipArchiveEntry a, ZipArchiveEntry b)
                {
                    return string.Compare(a.FullName, b.FullName, StringComparison.OrdinalIgnoreCase);
                });
                for (int i = 0; i < htmlEntries.Count; i++)
                {
                    byte[] raw = ReadZipEntryLimited(htmlEntries[i]);
                    string md = ConvertHtmlString(Encoding.UTF8.GetString(raw)).Trim();
                    if (!string.IsNullOrEmpty(md)) sections.Add(md);
                }
            }
            return sections.Count > 0 ? string.Join("\n\n", sections.ToArray()) + "\n" : string.Empty;
        }

        public static string ConvertCsv(string csvPath)
        {
            string text = ReadTextBestEncoding(csvPath);
            string sample = text.Length > 4096 ? text.Substring(0, 4096) : text;
            int commas = CountChar(sample, ',');
            int semis = CountChar(sample, ';');
            int tabs = CountChar(sample, '\t');
            char delim = ',';
            if (semis > commas && semis >= tabs) delim = ';';
            else if (tabs > commas && tabs > semis) delim = '\t';

            List<List<string>> rows = ParseDelimited(text, delim);
            return rows.Count > 0 ? FormatMarkdownTable(rows) + "\n" : string.Empty;
        }

        private static int CountChar(string s, char ch)
        {
            int n = 0;
            for (int i = 0; i < s.Length; i++) if (s[i] == ch) n++;
            return n;
        }

        private static List<List<string>> ParseDelimited(string text, char delim)
        {
            List<List<string>> rows = new List<List<string>>();
            List<string> row = new List<string>();
            StringBuilder cell = new StringBuilder();
            bool inQuotes = false;

            for (int i = 0; i < text.Length; i++)
            {
                char c = text[i];
                if (inQuotes)
                {
                    if (c == '"')
                    {
                        if (i + 1 < text.Length && text[i + 1] == '"')
                        {
                            cell.Append('"');
                            i++;
                        }
                        else
                        {
                            inQuotes = false;
                        }
                    }
                    else
                    {
                        cell.Append(c);
                    }
                }
                else
                {
                    if (c == '"') inQuotes = true;
                    else if (c == delim)
                    {
                        row.Add(cell.ToString());
                        cell.Length = 0;
                    }
                    else if (c == '\r' || c == '\n')
                    {
                        if (c == '\r' && i + 1 < text.Length && text[i + 1] == '\n') i++;
                        row.Add(cell.ToString());
                        cell.Length = 0;
                        if (HasNonEmptyCell(row)) rows.Add(row);
                        row = new List<string>();
                    }
                    else
                    {
                        cell.Append(c);
                    }
                }
            }
            if (cell.Length > 0 || row.Count > 0)
            {
                row.Add(cell.ToString());
                if (HasNonEmptyCell(row)) rows.Add(row);
            }
            return rows;
        }

        private static bool HasNonEmptyCell(List<string> row)
        {
            for (int i = 0; i < row.Count; i++)
            {
                if (!string.IsNullOrWhiteSpace(row[i])) return true;
            }
            return false;
        }

        public static string ConvertRtf(string rtfPath)
        {
            byte[] rawBytes = File.ReadAllBytes(rtfPath);
            string raw = Encoding.GetEncoding(28591).GetString(rawBytes);

            Stack<int> ucStack = new Stack<int>();
            Stack<bool> ignStack = new Stack<bool>();
            int ucskip = 1;
            bool ignorable = false;
            int curskip = 0;
            StringBuilder outSb = new StringBuilder();
            List<byte> hexBuf = new List<byte>();

            MatchCollection matches = RtfTokenRegex.Matches(raw);
            for (int i = 0; i < matches.Count; i++)
            {
                Match m = matches[i];
                if (m.Groups[3].Success)
                {
                    if (!ignorable)
                    {
                        if (curskip > 0) curskip--;
                        else hexBuf.Add(byte.Parse(m.Groups[3].Value, NumberStyles.HexNumber, CultureInfo.InvariantCulture));
                    }
                    continue;
                }
                if (hexBuf.Count > 0)
                {
                    outSb.Append(Cp1251.GetString(hexBuf.ToArray()));
                    hexBuf.Clear();
                }

                if (m.Groups[5].Success)
                {
                    string brace = m.Groups[5].Value;
                    if (brace == "{")
                    {
                        ucStack.Push(ucskip);
                        ignStack.Push(ignorable);
                    }
                    else
                    {
                        if (ucStack.Count > 0)
                        {
                            ucskip = ucStack.Pop();
                            ignorable = ignStack.Pop();
                        }
                        curskip = 0;
                    }
                }
                else if (m.Groups[4].Success)
                {
                    string sp = m.Groups[4].Value;
                    if (sp == "*") ignorable = true;
                    else if (!ignorable)
                    {
                        if (sp == "~") outSb.Append(' ');
                        else if (sp == "\\" || sp == "{" || sp == "}") outSb.Append(sp);
                        else if (sp == "_") outSb.Append('-');
                        else if (sp == "\r" || sp == "\n") outSb.Append('\n');
                    }
                }
                else if (m.Groups[1].Success)
                {
                    string word = m.Groups[1].Value;
                    string arg = m.Groups[2].Success ? m.Groups[2].Value : null;
                    if (RtfSkipGroups.Contains(word)) ignorable = true;
                    else if (word == "uc" && arg != null)
                    {
                        int parsed;
                        if (int.TryParse(arg, out parsed)) ucskip = Math.Max(0, parsed);
                    }
                    else if (ignorable) continue;
                    else if (word == "par" || word == "line") outSb.Append('\n');
                    else if (word == "tab") outSb.Append('\t');
                    else if (word == "u" && arg != null)
                    {
                        int code;
                        if (int.TryParse(arg, out code))
                        {
                            if (code < 0) code += 65536;
                            if (code >= 0 && code <= 0xFFFF) outSb.Append((char)code);
                            curskip = ucskip;
                        }
                    }
                    else if (word == "emdash") outSb.Append('\u2014');
                    else if (word == "endash") outSb.Append('\u2013');
                    else if (word == "lquote" || word == "rquote") outSb.Append('\'');
                    else if (word == "ldblquote" || word == "rdblquote") outSb.Append('"');
                }
                else if (m.Groups[6].Success)
                {
                    if (!ignorable)
                    {
                        if (curskip > 0) curskip--;
                        else outSb.Append(m.Groups[6].Value);
                    }
                }
            }
            if (hexBuf.Count > 0)
            {
                outSb.Append(Cp1251.GetString(hexBuf.ToArray()));
            }
            string cleaned = Regex.Replace(outSb.ToString(), @"\n{3,}", "\n\n").Trim();
            return cleaned.Length > 0 ? cleaned + "\n" : string.Empty;
        }

        private static string FormatMarkdownTable(List<List<string>> rows)
        {
            if (rows == null || rows.Count == 0) return string.Empty;
            int width = 0;
            for (int i = 0; i < rows.Count; i++)
            {
                if (rows[i].Count > width) width = rows[i].Count;
            }
            if (width == 0) return string.Empty;

            StringBuilder sb = new StringBuilder();
            for (int r = 0; r < rows.Count; r++)
            {
                sb.Append("| ");
                for (int c = 0; c < width; c++)
                {
                    if (c > 0) sb.Append(" | ");
                    string val = c < rows[r].Count ? rows[r][c] : string.Empty;
                    val = Regex.Replace(val ?? string.Empty, @"\s+", " ").Trim().Replace("|", "\\|");
                    sb.Append(val);
                }
                sb.Append(" |\n");
                if (r == 0)
                {
                    sb.Append("| ");
                    for (int c = 0; c < width; c++)
                    {
                        if (c > 0) sb.Append(" | ");
                        sb.Append("---");
                    }
                    sb.Append(" |\n");
                }
            }
            return sb.ToString().TrimEnd('\n');
        }

        public static string FindTesseractExe()
        {
            string envPath = Environment.GetEnvironmentVariable("TESSERACT_CMD");
            if (!string.IsNullOrEmpty(envPath) && File.Exists(envPath)) return envPath;

            string[] candidates = new string[]
            {
                Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "tesseract", "tesseract.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Tesseract-OCR", "tesseract.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Tesseract-OCR", "tesseract.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Tesseract-OCR", "tesseract.exe")
            };
            for (int i = 0; i < candidates.Length; i++)
            {
                if (File.Exists(candidates[i])) return candidates[i];
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            string[] dirs = pathEnv.Split(new char[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
            for (int i = 0; i < dirs.Length; i++)
            {
                try
                {
                    string p = Path.Combine(dirs[i].Trim(), "tesseract.exe");
                    if (File.Exists(p)) return p;
                }
                catch
                {
                }
            }
            return null;
        }

        public static string FindTessdataDir(string tessExe)
        {
            string envDir = Environment.GetEnvironmentVariable("TESSDATA_PREFIX");
            if (!string.IsNullOrWhiteSpace(envDir) && Directory.Exists(envDir.Trim()))
            {
                return envDir.Trim();
            }

            string localPrivate = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "ConverterUnified", "tessdata");
            if (Directory.Exists(localPrivate) &&
                Directory.GetFiles(localPrivate, "*.traineddata").Length > 0)
            {
                return localPrivate;
            }

            string besideExe = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "tessdata");
            if (Directory.Exists(besideExe) &&
                Directory.GetFiles(besideExe, "*.traineddata").Length > 0)
            {
                return besideExe;
            }

            if (!string.IsNullOrEmpty(tessExe))
            {
                string tessDir = Path.GetDirectoryName(tessExe);
                if (!string.IsNullOrEmpty(tessDir))
                {
                    string stdData = Path.Combine(tessDir, "tessdata");
                    if (Directory.Exists(stdData)) return stdData;
                }
            }
            return null;
        }

        private static bool ConvertPdfToMarkdown(
            string pdfPath,
            string outputMd,
            BatchOptions opts,
            Func<bool> isCancelled,
            Action<string> log)
        {
            PdfEngine.RequireAvailable();
            List<string> nativePages = PdfEngine.ExtractTextPages(pdfPath);
            int totalPages = nativePages.Count;
            if (totalPages == 0)
            {
                throw new InvalidOperationException("PDF не содержит страниц: " + Path.GetFileName(pdfPath));
            }

            HashSet<int> selectedPages = RuntimeProfile.ParsePageRange(opts.PageRange, totalPages);
            if (selectedPages != null && selectedPages.Count == 0)
            {
                throw new InvalidOperationException(
                    string.Format("Диапазон страниц '{0}' не попадает в документ ({1} стр.).", opts.PageRange, totalPages));
            }

            bool[] needsOcr = new bool[totalPages];
            int ocrCount = 0;
            for (int i = 0; i < totalPages; i++)
            {
                if (selectedPages != null && !selectedPages.Contains(i)) continue;
                string trimmed = (nativePages[i] ?? string.Empty).Trim();
                int nonWs = 0;
                for (int k = 0; k < trimmed.Length; k++)
                {
                    if (!char.IsWhiteSpace(trimmed[k])) nonWs++;
                }
                if (opts.ForceOcr || nonWs < 12)
                {
                    needsOcr[i] = true;
                    ocrCount++;
                }
            }

            string[] finalPages = new string[totalPages];
            for (int i = 0; i < totalPages; i++)
            {
                if (selectedPages != null && !selectedPages.Contains(i))
                {
                    finalPages[i] = string.Empty;
                }
                else
                {
                    finalPages[i] = needsOcr[i] ? string.Empty : (nativePages[i] ?? string.Empty).Trim();
                }
            }

            if (ocrCount == 0)
            {
                if (log != null) log("   [ИНФО] PDF текстовый — прямое извлечение через PDFium...");
            }
            else
            {
                string tessExe = FindTesseractExe();
                if (string.IsNullOrEmpty(tessExe))
                {
                    if (log != null)
                    {
                        log("   [ОШИБКА] Для распознавания сканов требуется Tesseract OCR. " +
                            "Установите через setup-ocr.ps1.");
                    }
                    return false;
                }

                string tessdataDir = FindTessdataDir(tessExe);
                if (log != null)
                {
                    string kind = ocrCount == totalPages
                        ? "сканированный"
                        : string.Format("смешанный (OCR для {0} из {1} стр.)", ocrCount, totalPages);
                    log(string.Format("   [ИНФО] PDF {0} — Tesseract ({1}, {2} DPI)...",
                        kind, opts.OcrLang, opts.OcrDpi));
                }

                string tempDir = Path.Combine(Path.GetTempPath(), "cu_ocr_" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(tempDir);
                try
                {
                    PdfEngine.RenderPdfPages(
                        pdfPath,
                        opts.OcrDpi,
                        delegate(int idx) { return needsOcr[idx]; },
                        delegate(int idx, int total, Bitmap bmp, double wPt, double hPt)
                        {
                            if (isCancelled != null && isCancelled()) return false;
                            string pngPath = Path.Combine(tempDir, string.Format("page_{0}.png", idx + 1));
                            bmp.Save(pngPath, ImageFormat.Png);
                            string pageText = RunTesseractOnImage(tessExe, tessdataDir, pngPath, opts.OcrLang);
                            AtomicFile.TryDelete(pngPath);
                            finalPages[idx] = (pageText ?? string.Empty).Trim();
                            if (log != null && total > 1)
                            {
                                log(string.Format("   [OCR] Страница {0}/{1}", idx + 1, total));
                            }
                            return true;
                        });
                }
                finally
                {
                    AtomicFile.TryDeleteDirectory(tempDir);
                }
            }

            if (isCancelled != null && isCancelled()) return false;

            List<string> parts = new List<string>();
            bool multi = totalPages > 1;
            for (int i = 0; i < totalPages; i++)
            {
                if (string.IsNullOrWhiteSpace(finalPages[i])) continue;
                parts.Add(multi
                    ? string.Format("## Страница {0}\n\n{1}", i + 1, finalPages[i])
                    : finalPages[i]);
            }
            string joined = parts.Count > 0 ? string.Join("\n\n", parts.ToArray()) + "\n" : string.Empty;
            AtomicFile.WriteAllTextUtf8(outputMd, joined);
            return true;
        }

        private static string RunTesseractOnImage(string tessExe, string tessdataDir, string imagePath, string lang)
        {
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = tessExe;
            string extraDirArg = !string.IsNullOrEmpty(tessdataDir)
                ? string.Format("--tessdata-dir \"{0}\" ", tessdataDir)
                : string.Empty;
            psi.Arguments = string.Format("\"{0}\" stdout {1}-l {2} --psm 3", imagePath, extraDirArg, lang);
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.StandardOutputEncoding = Encoding.UTF8;
            psi.StandardErrorEncoding = Encoding.UTF8;
            if (!string.IsNullOrEmpty(tessdataDir))
            {
                psi.EnvironmentVariables["TESSDATA_PREFIX"] = tessdataDir;
            }

            using (Process proc = Process.Start(psi))
            {
                if (proc == null) throw new InvalidOperationException("Не удалось запустить tesseract.exe");
                StringBuilder errSb = new StringBuilder();
                proc.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
                {
                    if (e.Data != null) errSb.AppendLine(e.Data);
                };
                proc.BeginErrorReadLine();
                string stdout = proc.StandardOutput.ReadToEnd();
                if (!proc.WaitForExit(180000))
                {
                    try { proc.Kill(); } catch { }
                    throw new TimeoutException("Превышено время ожидания Tesseract OCR (180 с).");
                }
                proc.WaitForExit();
                if (proc.ExitCode != 0)
                {
                    string errText = errSb.ToString().Trim();
                    throw new InvalidOperationException(string.Format(
                        "Tesseract завершился с кодом {0} (язык '{1}'): {2}",
                        proc.ExitCode, lang, string.IsNullOrEmpty(errText) ? "проверьте модели tessdata" : errText));
                }
                return stdout ?? string.Empty;
            }
        }
    }
}
