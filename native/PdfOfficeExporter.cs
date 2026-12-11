using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.Text.RegularExpressions;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Security;
using System.Text;

namespace ConverterUnified
{
    internal sealed class OfficeGlyph
    {
        public double X, Right, Y, Height;
        public string Text;
    }
    internal sealed class OfficeCell
    {
        public double X;
        public string Text;
    }

    // Minimal OOXML writer; all spreadsheet values are strings, never executable formulas.
    internal static class PdfOfficeExporter
    {
        private const string Ns = "http://schemas.openxmlformats.org/";
        private static string Escape(string value)
        {
            StringBuilder clean = new StringBuilder();
            foreach (char c in value ?? "")
                if (c == '\t' || c == '\n' || c == '\r' || (c >= 32 && c != '\ufffe' && c != '\uffff')) clean.Append(c);
            return SecurityElement.Escape(clean.ToString());
        }
        private static void Entry(ZipArchive zip, string name, string content)
        {
            using (Stream stream = zip.CreateEntry(name, CompressionLevel.Optimal).Open())
            using (StreamWriter writer = new StreamWriter(stream, new UTF8Encoding(false))) writer.Write(content);
        }
        private static void Check(Func<bool> cancelled) { if (cancelled()) throw new OperationCanceledException(); }
        internal static List<List<OfficeCell>> Layout(List<OfficeGlyph> glyphs)
        {
            glyphs.Sort(delegate(OfficeGlyph a, OfficeGlyph b) { return b.Y.CompareTo(a.Y); });
            List<List<OfficeGlyph>> lines = new List<List<OfficeGlyph>>();
            foreach (OfficeGlyph g in glyphs)
            {
                List<OfficeGlyph> line = lines.Count == 0 ? null : lines[lines.Count - 1];
                if (line == null || Math.Abs(line[0].Y - g.Y) > Math.Max(2, g.Height * 0.5))
                { line = new List<OfficeGlyph>(); lines.Add(line); }
                line.Add(g);
            }
            List<List<OfficeCell>> rows = new List<List<OfficeCell>>();
            foreach (List<OfficeGlyph> line in lines)
            {
                line.Sort(delegate(OfficeGlyph a, OfficeGlyph b) { return a.X.CompareTo(b.X); });
                List<OfficeCell> row = new List<OfficeCell>();
                StringBuilder text = new StringBuilder();
                double start = 0, end = 0;
                foreach (OfficeGlyph g in line)
                {
                    double gap = g.X - end;
                    if (text.Length > 0 && gap > Math.Max(9, g.Height * 0.9))
                    { row.Add(new OfficeCell { X = start, Text = text.ToString() }); text.Length = 0; }
                    else if (text.Length > 0 && gap > Math.Max(1.5, g.Height * 0.18)) text.Append(' ');
                    if (text.Length == 0) start = g.X;
                    text.Append(g.Text); end = Math.Max(g.X, g.Right);
                }
                if (text.Length > 0) row.Add(new OfficeCell { X = start, Text = text.ToString() });
                if (row.Count > 0) rows.Add(row);
            }
            return rows;
        }
        internal static string Convert(string source, string destination, bool excel, string language, int dpi, Func<bool> cancelled, Action<string> log, out int pageCount)
        {
            List<List<OfficeGlyph>> glyphs = PdfEngine.ExtractOfficeGlyphs(source, cancelled);
            pageCount = glyphs.Count;
            bool needsOcr = glyphs.Exists(delegate(List<OfficeGlyph> page) { return page.Count == 0; });
            if (needsOcr) AddOcrPages(source, glyphs, language, dpi, cancelled, log);
            List<List<List<OfficeCell>>> pages = new List<List<List<OfficeCell>>>();
            foreach (List<OfficeGlyph> page in glyphs) { Check(cancelled); pages.Add(Layout(page)); }
            string temp = Path.Combine(Path.GetDirectoryName(destination), ".cu_office_" + Guid.NewGuid().ToString("N") + ".tmp");
            try
            {
                using (FileStream file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                using (ZipArchive zip = new ZipArchive(file, ZipArchiveMode.Create))
                {
                    if (excel) WriteExcel(zip, pages, cancelled); else WriteWord(zip, pages, cancelled);
                }
                Check(cancelled);
                return AtomicFile.ReplaceFileUnique(temp, destination, true);
            }
            finally { AtomicFile.TryDelete(temp); }
        }
        private static void AddOcrPages(string source, List<List<OfficeGlyph>> glyphs, string language, int dpi, Func<bool> cancelled, Action<string> log)
        {
            string exe = MarkdownConverters.FindTesseractExe();
            if (string.IsNullOrEmpty(exe)) throw new InvalidOperationException("Для сканов нужен Tesseract и языковые модели; запустите setup-ocr.ps1");
            if (string.IsNullOrEmpty(language) || !Regex.IsMatch(language, @"^[A-Za-z0-9_+.-]+$")) throw new ArgumentException("Некорректный язык OCR");
            string tessdata = MarkdownConverters.FindTessdataDir(exe);
            string work = TempWorkspace.CreateDir("cu_office_ocr_");
            try
            {
                PdfEngine.RenderPdfPages(source, Math.Min(300, dpi), delegate(int index) { return glyphs[index].Count == 0; },
                    delegate(int index, int total, Bitmap image, double widthPt, double heightPt)
                    {
                        Check(cancelled);
                        string png = Path.Combine(work, "page.png");
                        try
                        {
                            if (log != null) log(string.Format("   [OCR] Страница {0}/{1}, локальный Tesseract ({2})", index + 1, total, language));
                            image.Save(png, ImageFormat.Png);
                            string tsv = RunTsv(exe, tessdata, png, language, cancelled);
                            List<OfficeGlyph> result = new List<OfficeGlyph>();
                            using (StringReader reader = new StringReader(tsv))
                            {
                                string line;
                                while ((line = reader.ReadLine()) != null)
                                {
                                    Check(cancelled);
                                    string[] parts = line.Split(new char[] { '\t' }, 12);
                                    int left, top, width, height;
                                    if (parts.Length < 12 || parts[0] != "5" || string.IsNullOrWhiteSpace(parts[11]) ||
                                        !int.TryParse(parts[6], out left) || !int.TryParse(parts[7], out top) ||
                                        !int.TryParse(parts[8], out width) || !int.TryParse(parts[9], out height)) continue;
                                    double sx = widthPt / image.Width, sy = heightPt / image.Height;
                                    result.Add(new OfficeGlyph { Text = parts[11].Trim(), X = left * sx, Right = (left + width) * sx,
                                        Y = heightPt - top * sy, Height = height * sy });
                                }
                            }
                            if (result.Count == 0) throw new InvalidOperationException("OCR не нашёл текст на странице " + (index + 1) + "; результат не сохранён");
                            glyphs[index] = result;
                            return true;
                        }
                        finally { AtomicFile.TryDelete(png); }
                    }, 10000000);
                Check(cancelled);
                for (int i = 0; i < glyphs.Count; i++)
                    if (glyphs[i].Count == 0) throw new InvalidOperationException("Не удалось распознать страницу " + (i + 1));
            }
            finally { AtomicFile.TryDeleteDirectory(work); }
        }

        private static string RunTsv(string exe, string tessdata, string png, string language, Func<bool> cancelled)
        {
            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = exe;
            psi.Arguments = "\"" + png + "\" stdout " + (string.IsNullOrEmpty(tessdata) ? "" : "--tessdata-dir \"" + tessdata + "\" ") + "-l " + language + " --psm 3 -c tessedit_create_tsv=1";
            psi.UseShellExecute = false; psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true; psi.RedirectStandardError = true;
            psi.EnvironmentVariables["OMP_THREAD_LIMIT"] = "2";
            psi.StandardOutputEncoding = Encoding.UTF8; psi.StandardErrorEncoding = Encoding.UTF8;
            StringBuilder output = new StringBuilder(), errors = new StringBuilder();
            using (Process process = new Process())
            {
                process.StartInfo = psi;
                process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e) { if (e.Data != null) output.AppendLine(e.Data); };
                process.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e) { if (e.Data != null) errors.AppendLine(e.Data); };
                if (!process.Start()) throw new InvalidOperationException("Не удалось запустить Tesseract");
                process.BeginOutputReadLine(); process.BeginErrorReadLine();
                Stopwatch watch = Stopwatch.StartNew();
                while (!process.WaitForExit(100))
                {
                    if (cancelled() || watch.ElapsedMilliseconds > 180000)
                    {
                        try { process.Kill(); } catch { }
                        if (cancelled()) throw new OperationCanceledException();
                        throw new TimeoutException("Превышено время ожидания Tesseract");
                    }
                }
                process.WaitForExit(); Check(cancelled);
                if (process.ExitCode != 0) throw new InvalidOperationException("Ошибка Tesseract: " + errors.ToString().Trim());
                return output.ToString();
            }
        }

        internal static void WriteWord(ZipArchive zip, List<List<List<OfficeCell>>> pages, Func<bool> cancelled)
        {
            Entry(zip, "[Content_Types].xml", "<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/><Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/></Types>");
            Entry(zip, "_rels/.rels", "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"" + Ns + "officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/></Relationships>");
            using (Stream stream = zip.CreateEntry("word/document.xml", CompressionLevel.Optimal).Open())
            using (StreamWriter w = new StreamWriter(stream, new UTF8Encoding(false)))
            {
                w.Write("<w:document xmlns:w=\"" + Ns + "wordprocessingml/2006/main\"><w:body>");
                for (int p = 0; p < pages.Count; p++)
                {
                    Check(cancelled);
                    if (p > 0) w.Write("<w:p><w:r><w:br w:type=\"page\"/></w:r></w:p>");
                    foreach (List<OfficeCell> row in pages[p])
                    {
                        Check(cancelled);
                        List<string> texts = new List<string>(); foreach (OfficeCell cell in row) texts.Add(cell.Text);
                        w.Write("<w:p><w:r><w:t xml:space=\"preserve\">" + Escape(string.Join("  ", texts.ToArray())) + "</w:t></w:r></w:p>");
                    }
                }
                w.Write("<w:sectPr/></w:body></w:document>");
            }
        }
        internal static void WriteExcel(ZipArchive zip, List<List<List<OfficeCell>>> pages, Func<bool> cancelled)
        {
            StringBuilder types = new StringBuilder("<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/><Default Extension=\"xml\" ContentType=\"application/xml\"/><Override PartName=\"/xl/workbook.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml\"/>");
            StringBuilder sheets = new StringBuilder(); StringBuilder rels = new StringBuilder();
            for (int i = 1; i <= pages.Count; i++)
            {
                types.Append("<Override PartName=\"/xl/worksheets/sheet" + i + ".xml\" ContentType=\"application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml\"/>");
                sheets.Append("<sheet name=\"Страница " + i + "\" sheetId=\"" + i + "\" r:id=\"rId" + i + "\"/>");
                rels.Append("<Relationship Id=\"rId" + i + "\" Type=\"" + Ns + "officeDocument/2006/relationships/worksheet\" Target=\"worksheets/sheet" + i + ".xml\"/>");
            }
            Entry(zip, "[Content_Types].xml", types.Append("</Types>").ToString());
            Entry(zip, "_rels/.rels", "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\"><Relationship Id=\"rId1\" Type=\"" + Ns + "officeDocument/2006/relationships/officeDocument\" Target=\"xl/workbook.xml\"/></Relationships>");
            Entry(zip, "xl/workbook.xml", "<workbook xmlns=\"" + Ns + "spreadsheetml/2006/main\" xmlns:r=\"" + Ns + "officeDocument/2006/relationships\"><sheets>" + sheets + "</sheets></workbook>");
            Entry(zip, "xl/_rels/workbook.xml.rels", "<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">" + rels + "</Relationships>");
            for (int p = 0; p < pages.Count; p++)
            {
                Check(cancelled);
                List<double> starts = new List<double>();
                foreach (List<OfficeCell> row in pages[p]) foreach (OfficeCell cell in row) starts.Add(cell.X);
                starts.Sort(); List<double> cols = new List<double>();
                foreach (double x in starts) if (cols.Count == 0 || x - cols[cols.Count - 1] >= 8) cols.Add(x);
                if (cols.Count > 16384 || pages[p].Count > 1048576) throw new InvalidOperationException("Таблица превышает ограничения Excel");
                using (Stream stream = zip.CreateEntry("xl/worksheets/sheet" + (p + 1) + ".xml", CompressionLevel.Optimal).Open())
                using (StreamWriter w = new StreamWriter(stream, new UTF8Encoding(false)))
                {
                    w.Write("<worksheet xmlns=\"" + Ns + "spreadsheetml/2006/main\"><sheetData>");
                    for (int r = 0; r < pages[p].Count; r++)
                    {
                        Check(cancelled); w.Write("<row r=\"" + (r + 1) + "\">");
                        SortedDictionary<int, string> values = new SortedDictionary<int, string>();
                        foreach (OfficeCell cell in pages[p][r])
                        {
                            int pos = cols.BinarySearch(cell.X);
                            if (pos < 0) pos = ~pos;
                            int best = Math.Min(pos, cols.Count - 1);
                            if (pos > 0 && Math.Abs(cols[pos - 1] - cell.X) <= Math.Abs(cols[best] - cell.X)) best = pos - 1;
                            string old; values.TryGetValue(best, out old);
                            values[best] = old == null ? cell.Text : old + " " + cell.Text;
                            if (values[best].Length > 32767) throw new InvalidOperationException("Ячейка превышает ограничение Excel");
                        }
                        foreach (KeyValuePair<int, string> pair in values)
                            w.Write("<c r=\"" + ColumnName(pair.Key) + (r + 1) + "\" t=\"inlineStr\"><is><t xml:space=\"preserve\">" + Escape(pair.Value) + "</t></is></c>");
                        w.Write("</row>");
                    }
                    w.Write("</sheetData></worksheet>");
                }
            }
        }
        private static string ColumnName(int col)
        {
            StringBuilder result = new StringBuilder();
            for (int n = col + 1; n > 0;) { n--; result.Insert(0, (char)('A' + n % 26)); n /= 26; }
            return result.ToString();
        }
    }
}
