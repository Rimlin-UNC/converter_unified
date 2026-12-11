using System;
using System.Collections.Generic;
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
        internal static string Convert(string source, string destination, bool excel, Func<bool> cancelled, out int pageCount)
        {
            List<List<OfficeGlyph>> glyphs = PdfEngine.ExtractOfficeGlyphs(source, cancelled);
            pageCount = glyphs.Count;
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
