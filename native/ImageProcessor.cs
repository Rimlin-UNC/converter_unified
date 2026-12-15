using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace ConverterUnified
{
    internal static class ImageProcessor
    {
        private const long MaxPixels = 40000000L;
        private const int ExifOrientationId = 0x0112;
        private const int ExifDateTimeOriginalId = 0x9003;
        private const int ExifDateTimeDigitizedId = 0x9004;
        private const int ExifDateTimeId = 0x0132;
        private const int NameMaxLength = 120;

        private static readonly string[] WatermarkPositions = new string[]
        {
            "tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br"
        };

        public static string Process(string input, string mode, string outputFormat, int quality,
            string outputDir, bool noOverwrite, Func<bool> isCancelled, out long inputBytes, out long outputBytes)
        {
            BatchOptions opts = new BatchOptions();
            opts.Mode = mode;
            opts.ImageFormat = string.IsNullOrEmpty(outputFormat) ? "jpeg" : outputFormat;
            opts.ImageQuality = quality;
            return Process(input, opts, outputDir, noOverwrite, 0, isCancelled, out inputBytes, out outputBytes);
        }

        public static string Process(string input, BatchOptions opts, string outputDir, bool noOverwrite,
            int sequenceIndex, Func<bool> isCancelled, out long inputBytes, out long outputBytes)
        {
            inputBytes = 0L;
            outputBytes = 0L;
            if (opts == null) opts = new BatchOptions();
            string mode = opts.Mode ?? "image-compress";
            string outputFormat = opts.ImageFormat;
            int quality = opts.ImageQuality;
            string ext = Path.GetExtension(input).ToLowerInvariant();
            if (ext != ".jpg" && ext != ".jpeg" && ext != ".png")
                throw new InvalidDataException("Поддерживаются изображения JPEG и PNG.");
            if (mode != "image-compress" && mode != "image-convert")
                throw new ArgumentException("Неизвестный режим обработки изображений.");
            if (quality < 1 || quality > 100) throw new ArgumentOutOfRangeException("quality");
            if (opts.ImageDpi != 0 && (opts.ImageDpi < 24 || opts.ImageDpi > 1200))
                throw new ArgumentOutOfRangeException("dpi", "DPI должен быть от 24 до 1200.");
            if (opts.ImageWatermarkOpacity < 0 || opts.ImageWatermarkOpacity > 100)
                throw new ArgumentOutOfRangeException("opacity", "Прозрачность водяного знака должна быть от 0 до 100.");
            if (opts.ImageWatermarkScale < 0 || opts.ImageWatermarkScale > 100)
                throw new ArgumentOutOfRangeException("scale", "Масштаб водяного знака должен быть от 0 до 100.");
            if (isCancelled != null && isCancelled()) throw new OperationCanceledException("Обработка отменена.");

            string watermarkFile = (opts.ImageWatermarkFile ?? string.Empty).Trim();
            if (watermarkFile.Length > 0 && !File.Exists(watermarkFile))
                throw new InvalidDataException("Файл водяного знака не найден: " + watermarkFile);
            string watermarkPosition = NormalizePosition(opts.ImageWatermarkPosition);
            string template = (opts.ImageNameTemplate ?? string.Empty).Trim();

            inputBytes = new FileInfo(input).Length;
            string format = mode == "image-compress"
                ? (ext == ".png" ? "png" : "jpeg")
                : (string.IsNullOrEmpty(outputFormat) ? "jpeg" : outputFormat.ToLowerInvariant());
            if (format == "jpg") format = "jpeg";
            if (format != "jpeg" && format != "png") throw new InvalidDataException("Выходной формат: JPEG или PNG.");
            string targetExt = format == "jpeg" ? ".jpg" : ".png";
            string stem;
            string dir = string.IsNullOrWhiteSpace(outputDir) ? Path.GetDirectoryName(input) : outputDir;
            if (string.IsNullOrWhiteSpace(dir)) dir = Environment.CurrentDirectory;
            Directory.CreateDirectory(dir);
            string temp = Path.Combine(dir, ".cu_image_" + Guid.NewGuid().ToString("N") + targetExt);
            try
            {
                using (Image source = Image.FromFile(input, false))
                {
                    if ((long)source.Width * source.Height > MaxPixels)
                        throw new InvalidDataException("Изображение превышает безопасный лимит 40 мегапикселей.");
                    DateTime takenAt = template.Length > 0 ? ReadTakenAt(source, input) : DateTime.MinValue;
                    ApplyExifOrientation(source);

                    if (template.Length > 0)
                    {
                        stem = RenderNameTemplate(template, input, sequenceIndex, opts.ImageStartNumber, takenAt);
                        if (stem.EndsWith(targetExt, StringComparison.OrdinalIgnoreCase) && stem.Length > targetExt.Length)
                        {
                            stem = stem.Substring(0, stem.Length - targetExt.Length).Trim(' ', '.');
                            if (stem.Length == 0) stem = "image";
                        }
                    }
                    else
                    {
                        stem = Path.GetFileNameWithoutExtension(input) +
                            (mode == "image-compress" ? "_сжатый" : (format == "jpeg" ? "_jpg" : "_png"));
                    }
                    string target = Path.Combine(dir, stem + targetExt);

                    int targetWidth = source.Width;
                    int targetHeight = source.Height;
                    ComputeResizeSize(source.Width, source.Height, opts, out targetWidth, out targetHeight);
                    bool hasWatermark = (opts.ImageWatermarkText ?? string.Empty).Trim().Length > 0 || watermarkFile.Length > 0;

                    using (Bitmap canvas = new Bitmap(targetWidth, targetHeight, PixelFormat.Format32bppArgb))
                    {
                        using (Graphics graphics = Graphics.FromImage(canvas))
                        {
                            graphics.Clear(format == "jpeg" ? Color.White : Color.Transparent);
                            graphics.InterpolationMode = InterpolationMode.HighQualityBicubic;
                            graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;
                            graphics.SmoothingMode = SmoothingMode.HighQuality;
                            graphics.CompositingQuality = CompositingQuality.HighQuality;
                            if (targetWidth != source.Width || targetHeight != source.Height)
                            {
                                using (ImageAttributes attributes = new ImageAttributes())
                                {
                                    attributes.SetWrapMode(WrapMode.TileFlipXY);
                                    graphics.DrawImage(source, new Rectangle(0, 0, targetWidth, targetHeight),
                                        0, 0, source.Width, source.Height, GraphicsUnit.Pixel, attributes);
                                }
                            }
                            else
                            {
                                graphics.DrawImage(source, new Rectangle(0, 0, source.Width, source.Height));
                            }
                        }
                        if (hasWatermark)
                        {
                            using (Graphics wmGraphics = Graphics.FromImage(canvas))
                            {
                                wmGraphics.SmoothingMode = SmoothingMode.AntiAlias;
                                wmGraphics.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAlias;
                                DrawWatermark(wmGraphics, canvas.Width, canvas.Height, opts, watermarkPosition, watermarkFile);
                            }
                        }
                        if (format == "jpeg")
                        {
                            using (Bitmap rgb = new Bitmap(canvas.Width, canvas.Height, PixelFormat.Format24bppRgb))
                            using (Graphics rgbGraphics = Graphics.FromImage(rgb))
                            {
                                rgbGraphics.Clear(Color.White);
                                rgbGraphics.DrawImage(canvas, 0, 0, canvas.Width, canvas.Height);
                                if (opts.ImageDpi > 0) SetResolutionSafe(rgb, opts.ImageDpi);
                                SaveJpeg(rgb, temp, quality);
                            }
                        }
                        else
                        {
                            // New bitmap has no EXIF/GPS metadata; GDI+ PNG encoder is lossless.
                            if (opts.ImageDpi > 0) SetResolutionSafe(canvas, opts.ImageDpi);
                            canvas.Save(temp, ImageFormat.Png);
                        }
                    }
                    if (isCancelled != null && isCancelled()) throw new OperationCanceledException("Обработка отменена.");
                    outputBytes = new FileInfo(temp).Length;
                    if (mode == "image-compress" && outputBytes >= inputBytes)
                    {
                        File.Delete(temp);
                        return null;
                    }
                    string finalPath = AtomicFile.ReplaceFileUnique(temp, target, noOverwrite);
                    return finalPath;
                }
            }
            finally
            {
                AtomicFile.TryDelete(temp);
            }
        }

        private static void SetResolutionSafe(Bitmap image, int dpi)
        {
            try
            {
                image.SetResolution(dpi, dpi);
            }
            catch (ArgumentException) { }
            catch (ExternalException) { }
        }

        private static void ComputeResizeSize(int width, int height, BatchOptions opts,
            out int targetWidth, out int targetHeight)
        {
            targetWidth = width;
            targetHeight = height;
            if (width <= 0 || height <= 0) return;
            double scale = 1.0;
            if (opts.ImageMaxSide > 0)
            {
                int longest = Math.Max(width, height);
                scale = (double)opts.ImageMaxSide / longest;
            }
            else if (opts.ImagePercent > 0)
            {
                scale = opts.ImagePercent / 100.0;
            }
            else if (opts.ImageWidth > 0 && opts.ImageHeight > 0)
            {
                scale = Math.Min((double)opts.ImageWidth / width, (double)opts.ImageHeight / height);
            }
            else if (opts.ImageWidth > 0)
            {
                scale = (double)opts.ImageWidth / width;
            }
            else if (opts.ImageHeight > 0)
            {
                scale = (double)opts.ImageHeight / height;
            }
            if (scale > 1.0) scale = 1.0; // never upscale small images by default
            if (Math.Abs(scale - 1.0) < 1e-9) return;
            targetWidth = Math.Max(1, (int)Math.Round(width * scale));
            targetHeight = Math.Max(1, (int)Math.Round(height * scale));
        }

        private static string NormalizePosition(string raw)
        {
            string pos = (raw ?? string.Empty).Trim().ToLowerInvariant();
            if (pos == "center") pos = "mc";
            for (int i = 0; i < WatermarkPositions.Length; i++)
            {
                if (WatermarkPositions[i] == pos) return pos;
            }
            if (pos.Length > 0)
                throw new ArgumentException("Позиция водяного знака должна быть одной из: tl, tc, tr, ml, mc, mr, bl, bc, br.");
            return "br";
        }

        private static void DrawWatermark(Graphics graphics, int baseWidth, int baseHeight,
            BatchOptions opts, string position, string watermarkFile)
        {
            if (baseWidth < 16 || baseHeight < 16) return;
            int opacity = Math.Max(0, Math.Min(100, opts.ImageWatermarkOpacity));
            if (opacity <= 0) return;
            int alpha = (int)Math.Round(255.0 * opacity / 100.0);
            double scale = opts.ImageWatermarkScale > 0 ? opts.ImageWatermarkScale : 0.0;
            int margin = (int)Math.Round(Math.Min(baseWidth, baseHeight) * 0.02);
            int minSide = Math.Min(baseWidth, baseHeight);

            string text = (opts.ImageWatermarkText ?? string.Empty).Trim();
            if (text.Length > 0)
            {
                double textScale = scale > 0 ? scale : 4.0;
                float fontPx = (float)Math.Max(8.0, Math.Round(minSide * textScale / 100.0));
                for (int attempt = 0; attempt < 6; attempt++)
                {
                    using (Font font = new Font("Segoe UI", fontPx, FontStyle.Bold, GraphicsUnit.Pixel))
                    {
                        SizeF measured = graphics.MeasureString(text, font);
                        if (measured.Width <= baseWidth && measured.Height <= baseHeight) break;
                        if (fontPx <= 8f) break;
                        fontPx = (float)Math.Max(8.0, fontPx * 0.7);
                    }
                }
                using (Font font = new Font("Segoe UI", fontPx, FontStyle.Bold, GraphicsUnit.Pixel))
                using (StringFormat format = new StringFormat())
                {
                    SizeF measured = graphics.MeasureString(text, font);
                    float w = measured.Width;
                    float h = measured.Height;
                    if (w <= baseWidth && h <= baseHeight)
                    {
                        float x, y;
                        ComputeAnchor(position, baseWidth, baseHeight, w, h, margin, out x, out y);
                        float offset = Math.Max(1f, fontPx / 14f);
                        using (SolidBrush shadowBrush = new SolidBrush(Color.FromArgb((int)(alpha * 0.6), 0, 0, 0)))
                        {
                            graphics.DrawString(text, font, shadowBrush, x + offset, y + offset, format);
                        }
                        using (SolidBrush brush = new SolidBrush(Color.FromArgb(alpha, 255, 255, 255)))
                        {
                            graphics.DrawString(text, font, brush, x, y, format);
                        }
                    }
                }
            }

            if (watermarkFile.Length > 0)
            {
                using (Image logo = LoadLogo(watermarkFile))
                {
                    if (logo == null) return;
                    double imageScale = scale > 0 ? scale : 25.0;
                    int maxWidth = baseWidth > 2 * margin ? baseWidth - 2 * margin : baseWidth;
                    int targetWidth = (int)Math.Round(baseWidth * imageScale / 100.0);
                    if (targetWidth < 1) targetWidth = 1;
                    if (targetWidth > maxWidth) targetWidth = maxWidth;
                    int targetHeight = Math.Max(1, (int)Math.Round(logo.Height * ((double)targetWidth / logo.Width)));
                    if (targetHeight > baseHeight)
                    {
                        targetHeight = baseHeight;
                        targetWidth = Math.Max(1, (int)Math.Round(logo.Width * ((double)baseHeight / logo.Height)));
                    }
                    float x, y;
                    ComputeAnchor(position, baseWidth, baseHeight, targetWidth, targetHeight, margin, out x, out y);
                    using (ImageAttributes attributes = new ImageAttributes())
                    {
                        ColorMatrix matrix = new ColorMatrix();
                        matrix.Matrix33 = (float)opacity / 100f;
                        attributes.SetColorMatrix(matrix, ColorMatrixFlag.Default, ColorAdjustType.Bitmap);
                        graphics.DrawImage(logo, new Rectangle((int)x, (int)y, targetWidth, targetHeight),
                            0, 0, logo.Width, logo.Height, GraphicsUnit.Pixel, attributes);
                    }
                }
            }
        }

        private static Image LoadLogo(string path)
        {
            try
            {
                using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
                using (Image raw = Image.FromStream(fs, false, true))
                {
                    if (raw.Width <= 0 || raw.Height <= 0) return null;
                    if ((long)raw.Width * raw.Height > MaxPixels)
                        throw new InvalidDataException("Логотип водяного знака превышает безопасный лимит 40 мегапикселей.");
                    return new Bitmap(raw);
                }
            }
            catch (ArgumentException)
            {
                throw new InvalidDataException("Не удалось прочитать файл водяного знака: " + path);
            }
        }

        private static void ComputeAnchor(string position, int baseWidth, int baseHeight,
            float w, float h, int margin, out float x, out float y)
        {
            char row = position.Length > 0 ? position[0] : 'b';
            char col = position.Length > 1 ? position[1] : 'r';
            if (col == 'l') x = margin;
            else if (col == 'r') x = baseWidth - w - margin;
            else x = (baseWidth - w) / 2f;
            if (row == 't') y = margin;
            else if (row == 'b') y = baseHeight - h - margin;
            else y = (baseHeight - h) / 2f;
            if (x < 0) x = 0;
            if (y < 0) y = 0;
            if (x + w > baseWidth) x = Math.Max(0, baseWidth - w);
            if (y + h > baseHeight) y = Math.Max(0, baseHeight - h);
        }

        private static DateTime ReadTakenAt(Image source, string inputPath)
        {
            int[] ids = new int[] { ExifDateTimeOriginalId, ExifDateTimeDigitizedId, ExifDateTimeId };
            for (int i = 0; i < ids.Length; i++)
            {
                string raw = TryReadExifString(source, ids[i]);
                DateTime parsed;
                if (!string.IsNullOrEmpty(raw) &&
                    DateTime.TryParseExact(raw.Trim().Substring(0, Math.Min(19, raw.Trim().Length)),
                        new string[] { "yyyy:MM:dd HH:mm:ss", "yyyy-MM-dd HH:mm:ss" },
                        CultureInfo.InvariantCulture, DateTimeStyles.None, out parsed))
                {
                    return parsed;
                }
            }
            try
            {
                return File.GetLastWriteTime(inputPath);
            }
            catch
            {
                return DateTime.Now;
            }
        }

        private static string TryReadExifString(Image image, int propertyId)
        {
            try
            {
                int[] ids = image.PropertyIdList;
                bool found = false;
                for (int i = 0; i < ids.Length; i++)
                {
                    if (ids[i] == propertyId) { found = true; break; }
                }
                if (!found) return null;
                PropertyItem item = image.GetPropertyItem(propertyId);
                if (item == null || item.Value == null || item.Value.Length == 0) return null;
                string text = Encoding.ASCII.GetString(item.Value);
                int zero = text.IndexOf('\0');
                if (zero >= 0) text = text.Substring(0, zero);
                return text.Trim();
            }
            catch (ArgumentException) { return null; }
            catch (ExternalException) { return null; }
        }

        public static string RenderNameTemplate(string template, string sourcePath, int index,
            int startNumber, DateTime takenAt)
        {
            string text = template ?? string.Empty;
            string stem = Path.GetFileNameWithoutExtension(sourcePath ?? string.Empty);
            string parentName = string.Empty;
            try
            {
                string parentDir = Path.GetDirectoryName(sourcePath ?? string.Empty);
                if (!string.IsNullOrEmpty(parentDir)) parentName = Path.GetFileName(parentDir.TrimEnd('\\', '/'));
            }
            catch { }
            int number = Math.Max(0, startNumber) + Math.Max(0, index);
            StringBuilder sb = new StringBuilder();
            int i = 0;
            while (i < text.Length)
            {
                char ch = text[i];
                if (ch == '#')
                {
                    int start = i;
                    while (i < text.Length && text[i] == '#') i++;
                    int width = i - start;
                    sb.Append(number.ToString(CultureInfo.InvariantCulture).PadLeft(width, '0'));
                    continue;
                }
                if (ch == '*')
                {
                    sb.Append(stem);
                    i++;
                    continue;
                }
                if (ch == '$' && i + 1 < text.Length)
                {
                    char code = text[i + 1];
                    string replacement = null;
                    switch (code)
                    {
                        case 'P': replacement = parentName; break;
                        case 'Y': replacement = takenAt.Year.ToString("0000", CultureInfo.InvariantCulture); break;
                        case 'M': replacement = takenAt.Month.ToString("00", CultureInfo.InvariantCulture); break;
                        case 'D': replacement = takenAt.Day.ToString("00", CultureInfo.InvariantCulture); break;
                        case 'H': replacement = takenAt.Hour.ToString("00", CultureInfo.InvariantCulture); break;
                        case 'N': replacement = takenAt.Minute.ToString("00", CultureInfo.InvariantCulture); break;
                        case 'S': replacement = takenAt.Second.ToString("00", CultureInfo.InvariantCulture); break;
                    }
                    if (replacement != null)
                    {
                        sb.Append(replacement);
                        i += 2;
                        continue;
                    }
                }
                sb.Append(ch);
                i++;
            }
            return SanitizeStem(sb.ToString());
        }

        private static readonly Regex InvalidNameChars = new Regex(@"[<>:""/\\|?*\x00-\x1F]+");

        private static readonly string[] ReservedNames = new string[]
        {
            "con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5",
            "com6", "com7", "com8", "com9", "lpt1", "lpt2", "lpt3", "lpt4",
            "lpt5", "lpt6", "lpt7", "lpt8", "lpt9"
        };

        private static string SanitizeStem(string raw)
        {
            string cleaned = InvalidNameChars.Replace(raw ?? string.Empty, "_");
            cleaned = Regex.Replace(cleaned, @"\s+", " ").Trim(' ', '.');
            if (cleaned.Length > NameMaxLength) cleaned = cleaned.Substring(0, NameMaxLength).Trim(' ', '.');
            if (cleaned.Length == 0) return "image";
            string baseName = cleaned.Split('.')[0].ToLowerInvariant();
            for (int i = 0; i < ReservedNames.Length; i++)
            {
                if (ReservedNames[i] == baseName) return "_" + cleaned;
            }
            return cleaned;
        }

        private static void ApplyExifOrientation(Image image)
        {
            try
            {
                int[] propertyIds = image.PropertyIdList;
                bool hasOrientation = false;
                for (int i = 0; i < propertyIds.Length; i++)
                {
                    if (propertyIds[i] == ExifOrientationId)
                    {
                        hasOrientation = true;
                        break;
                    }
                }
                if (!hasOrientation) return;
                PropertyItem item = image.GetPropertyItem(ExifOrientationId);
                if (item == null || item.Value == null || item.Value.Length < 2) return;
                int orientation = BitConverter.ToUInt16(item.Value, 0);
                RotateFlipType flip = RotateFlipType.RotateNoneFlipNone;
                switch (orientation)
                {
                    case 2: flip = RotateFlipType.RotateNoneFlipX; break;
                    case 3: flip = RotateFlipType.Rotate180FlipNone; break;
                    case 4: flip = RotateFlipType.Rotate180FlipX; break;
                    case 5: flip = RotateFlipType.Rotate90FlipX; break;
                    case 6: flip = RotateFlipType.Rotate90FlipNone; break;
                    case 7: flip = RotateFlipType.Rotate270FlipX; break;
                    case 8: flip = RotateFlipType.Rotate270FlipNone; break;
                }
                if (flip != RotateFlipType.RotateNoneFlipNone) image.RotateFlip(flip);
            }
            catch (ArgumentException) { }
            catch (ExternalException) { }
        }

        private static void SaveJpeg(Image image, string path, int quality)
        {
            ImageCodecInfo encoder = null;
            ImageCodecInfo[] encoders = ImageCodecInfo.GetImageEncoders();
            for (int i = 0; i < encoders.Length; i++)
            {
                if (string.Equals(encoders[i].MimeType, "image/jpeg", StringComparison.OrdinalIgnoreCase))
                {
                    encoder = encoders[i];
                    break;
                }
            }
            if (encoder == null) { image.Save(path, ImageFormat.Jpeg); return; }
            using (EncoderParameters parameters = new EncoderParameters(1))
            {
                parameters.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, (long)quality);
                image.Save(path, encoder, parameters);
            }
        }
    }
}
