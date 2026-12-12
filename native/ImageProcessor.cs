using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace ConverterUnified
{
    internal static class ImageProcessor
    {
        private const long MaxPixels = 40000000L;
        private const int ExifOrientationId = 0x0112;

        public static string Process(string input, string mode, string outputFormat, int quality,
            string outputDir, bool noOverwrite, Func<bool> isCancelled, out long inputBytes, out long outputBytes)
        {
            inputBytes = 0L;
            outputBytes = 0L;
            string ext = Path.GetExtension(input).ToLowerInvariant();
            if (ext != ".jpg" && ext != ".jpeg" && ext != ".png")
                throw new InvalidDataException("Поддерживаются изображения JPEG и PNG.");
            if (mode != "image-compress" && mode != "image-convert")
                throw new ArgumentException("Неизвестный режим обработки изображений.");
            if (quality < 1 || quality > 100) throw new ArgumentOutOfRangeException("quality");
            if (isCancelled != null && isCancelled()) throw new OperationCanceledException("Обработка отменена.");

            inputBytes = new FileInfo(input).Length;
            string format = mode == "image-compress"
                ? (ext == ".png" ? "png" : "jpeg")
                : (string.IsNullOrEmpty(outputFormat) ? "jpeg" : outputFormat.ToLowerInvariant());
            if (format != "jpeg" && format != "png") throw new InvalidDataException("Выходной формат: JPEG или PNG.");
            string targetExt = format == "jpeg" ? ".jpg" : ".png";
            string stem = Path.GetFileNameWithoutExtension(input) +
                (mode == "image-compress" ? "_сжатый" : (format == "jpeg" ? "_jpg" : "_png"));
            string dir = string.IsNullOrWhiteSpace(outputDir) ? Path.GetDirectoryName(input) : outputDir;
            if (string.IsNullOrWhiteSpace(dir)) dir = Environment.CurrentDirectory;
            Directory.CreateDirectory(dir);
            string target = Path.Combine(dir, stem + targetExt);
            string temp = Path.Combine(dir, ".cu_image_" + Guid.NewGuid().ToString("N") + targetExt);
            try
            {
                using (Image source = Image.FromFile(input, false))
                {
                    if ((long)source.Width * source.Height > MaxPixels)
                        throw new InvalidDataException("Изображение превышает безопасный лимит 40 мегапикселей.");
                    ApplyExifOrientation(source);
                    using (Bitmap canvas = new Bitmap(source.Width, source.Height, PixelFormat.Format32bppArgb))
                    {
                        using (Graphics graphics = Graphics.FromImage(canvas))
                        {
                            graphics.Clear(format == "jpeg" ? Color.White : Color.Transparent);
                            graphics.DrawImage(source, new Rectangle(0, 0, source.Width, source.Height));
                        }
                        if (format == "jpeg")
                        {
                            using (Bitmap rgb = new Bitmap(canvas.Width, canvas.Height, PixelFormat.Format24bppRgb))
                            using (Graphics rgbGraphics = Graphics.FromImage(rgb))
                            {
                                rgbGraphics.Clear(Color.White);
                                rgbGraphics.DrawImage(canvas, 0, 0, canvas.Width, canvas.Height);
                                SaveJpeg(rgb, temp, quality);
                            }
                        }
                        else
                        {
                            // New bitmap has no EXIF/GPS metadata; GDI+ PNG encoder is lossless.
                            canvas.Save(temp, ImageFormat.Png);
                        }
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
            finally
            {
                AtomicFile.TryDelete(temp);
            }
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
