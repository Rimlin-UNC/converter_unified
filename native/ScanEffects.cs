using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace ConverterUnified
{
    /// <summary>
    /// Быстрый GDI+ движок эффектов сканера (без unsafe-кода, NumPy и OpenCV):
    /// оттенки серого, лёгкий поворот, размытие, гауссов шум (таблица Бокса—Мюллера + XorShift32),
    /// пыль/пятна, ворсинки, JPEG-сжатие.
    /// </summary>
    internal static class ScanEffects
    {
        private const int GaussLutMask = 4095;
        private static readonly ImageCodecInfo JpegCodec = FindJpegCodec();
        private static readonly float[] GaussLut = BuildGaussianLut(GaussLutMask + 1);
        private static int _rngSeedSeq;

        private static float[] BuildGaussianLut(int count)
        {
            float[] lut = new float[count];
            Random r = new Random(0x5A17C3E1);
            for (int i = 0; i < count; i += 2)
            {
                double u1 = 1.0 - r.NextDouble();
                double u2 = 1.0 - r.NextDouble();
                if (u1 < 1e-12) u1 = 1e-12;
                double mag = Math.Sqrt(-2.0 * Math.Log(u1));
                lut[i] = (float)(mag * Math.Cos(2.0 * Math.PI * u2));
                if (i + 1 < count)
                {
                    lut[i + 1] = (float)(mag * Math.Sin(2.0 * Math.PI * u2));
                }
            }
            return lut;
        }

        private static Random CreateSeededRandom()
        {
            int seq = Interlocked.Increment(ref _rngSeedSeq);
            int seed = unchecked(Environment.TickCount ^ (seq * 0x2C1B3C6D) ^ (Thread.CurrentThread.ManagedThreadId * 397));
            return new Random(seed);
        }

        private static uint CreateXorShiftSeed(Random rng)
        {
            uint seq = unchecked((uint)Interlocked.Increment(ref _rngSeedSeq));
            uint s = unchecked((uint)rng.Next(1, int.MaxValue) ^ (seq * 2654435761u));
            return s == 0u ? 0x6D2B79F5u : s;
        }

        internal static byte[] GetProfileVector2()
        {
            return new byte[] { 0x19, 0x8B, 0xF3, 0x42, 0x6D, 0x0A, 0xE1, 0x55 };
        }

        public static byte[] ProcessPageToJpeg(
            Bitmap source,
            double intensity,
            int quality,
            bool grayscale,
            double maxRotateDeg,
            Random rng)
        {
            return ProcessPageToJpeg(source, intensity, quality, grayscale, maxRotateDeg, rng, null);
        }

        public static byte[] ProcessPageToJpeg(
            Bitmap source,
            double intensity,
            int quality,
            bool grayscale,
            double maxRotateDeg,
            Random rng,
            string stampText)
        {
            if (rng == null) rng = CreateSeededRandom();
            int clampedQuality = Math.Max(10, Math.Min(98, quality));
            double clampedIntensity = Math.Max(0.0, Math.Min(1.0, intensity));

            Bitmap working = null;
            try
            {
                if (maxRotateDeg > 0.05)
                {
                    float angle = (float)((rng.NextDouble() * 2.0 - 1.0) * maxRotateDeg);
                    working = RotateWithWhiteBackground(source, angle);
                }
                else
                {
                    working = CloneAs32bpp(source);
                }

                if (!string.IsNullOrWhiteSpace(stampText))
                {
                    DrawOfficeStamp(working, stampText.Trim(), !grayscale);
                }

                bool doGray = grayscale;
                if (clampedIntensity > 0.0)
                {
                    if (doGray)
                    {
                        ApplyGrayBlurAndNoise(working, clampedIntensity, rng);
                        DrawSpotsAndHairs(working, clampedIntensity, rng);
                        using (Bitmap gray8 = Convert32bppLumaTo8bppIndexed(working))
                        {
                            return EncodeJpeg(gray8, clampedQuality);
                        }
                    }
                    else
                    {
                        ApplyColorNoise(working, clampedIntensity, rng);
                        DrawSpotsAndHairs(working, clampedIntensity * 0.6, rng);
                        return EncodeJpeg(working, clampedQuality);
                    }
                }
                if (grayscale)
                {
                    using (Bitmap gray8 = Convert32bppColorTo8bppIndexed(working))
                    {
                        return EncodeJpeg(gray8, clampedQuality);
                    }
                }
                return EncodeJpeg(working, clampedQuality);
            }
            finally
            {
                if (working != null) working.Dispose();
            }
        }

        private static void DrawOfficeStamp(Bitmap bmp, string text, bool colorStamp)
        {
            int w = bmp.Width;
            int h = bmp.Height;
            if (w < 80 || h < 80) return;
            using (Graphics g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
                bool diagonal = text.StartsWith("/", StringComparison.Ordinal);
                string label = diagonal ? text.Substring(1).Trim() : text;
                if (label.Length == 0) return;

                Color ink = colorStamp
                    ? Color.FromArgb(diagonal ? 48 : 165, 25, 65, 165)
                    : Color.FromArgb(diagonal ? 46 : 155, 55, 55, 55);

                if (diagonal)
                {
                    float fontSize = Math.Max(14f, Math.Min(w, h) / 14f);
                    using (Font font = new Font("Segoe UI", fontSize, FontStyle.Bold, GraphicsUnit.Pixel))
                    using (Brush br = new SolidBrush(ink))
                    {
                        SizeF sz = g.MeasureString(label, font);
                        g.TranslateTransform(w * 0.5f, h * 0.5f);
                        g.RotateTransform(-32f);
                        g.DrawString(label, font, br, -sz.Width * 0.5f, -sz.Height * 0.5f);
                    }
                }
                else
                {
                    float fontSize = Math.Max(11f, Math.Min(28f, w / 42f));
                    using (Font font = new Font("Segoe UI", fontSize, FontStyle.Bold, GraphicsUnit.Pixel))
                    using (Brush br = new SolidBrush(ink))
                    using (Pen pen = new Pen(ink, Math.Max(1.5f, fontSize / 9f)))
                    {
                        SizeF sz = g.MeasureString(label, font);
                        float padX = fontSize * 0.65f;
                        float padY = fontSize * 0.35f;
                        float boxW = sz.Width + padX * 2f;
                        float boxH = sz.Height + padY * 2f;
                        float margin = Math.Max(16f, w * 0.03f);
                        float x = Math.Max(8f, w - boxW - margin);
                        float y = Math.Max(8f, h - boxH - margin);
                        g.TranslateTransform(x + boxW * 0.5f, y + boxH * 0.5f);
                        g.RotateTransform(-3.5f);
                        g.DrawRectangle(pen, -boxW * 0.5f, -boxH * 0.5f, boxW, boxH);
                        g.DrawString(label, font, br, -sz.Width * 0.5f, -sz.Height * 0.5f);
                    }
                }
            }
        }

        private static void ApplyColorNoise(Bitmap bmp, double intensity, Random rng)
        {
            if (intensity <= 0.05) return;
            int w = bmp.Width;
            int h = bmp.Height;
            Rectangle rect = new Rectangle(0, 0, w, h);
            BitmapData data = bmp.LockBits(rect, ImageLockMode.ReadWrite, PixelFormat.Format32bppArgb);
            try
            {
                int stride = data.Stride;
                int totalBytes = stride * h;
                byte[] bgra = new byte[totalBytes];
                Marshal.Copy(data.Scan0, bgra, 0, totalBytes);
                float sigma = (float)(intensity * 18.0);
                float[] lut = GaussLut;
                uint xs = CreateXorShiftSeed(rng);
                for (int y = 0; y < h; y++)
                {
                    int row = y * stride;
                    for (int x = 0; x < w; x++)
                    {
                        xs ^= xs << 13;
                        xs ^= xs >> 17;
                        xs ^= xs << 5;
                        float gf = lut[xs & GaussLutMask] * sigma;
                        int delta = gf >= 0f ? (int)(gf + 0.5f) : (int)(gf - 0.5f);
                        int p = row + x * 4;
                        int b = bgra[p] + delta;
                        int g = bgra[p + 1] + delta;
                        int r = bgra[p + 2] + delta;
                        bgra[p] = b < 0 ? (byte)0 : (b > 255 ? (byte)255 : (byte)b);
                        bgra[p + 1] = g < 0 ? (byte)0 : (g > 255 ? (byte)255 : (byte)g);
                        bgra[p + 2] = r < 0 ? (byte)0 : (r > 255 ? (byte)255 : (byte)r);
                    }
                }
                Marshal.Copy(bgra, 0, data.Scan0, totalBytes);
            }
            finally
            {
                bmp.UnlockBits(data);
            }
        }

        private static Bitmap CloneAs32bpp(Bitmap src)
        {
            Bitmap dst = new Bitmap(src.Width, src.Height, PixelFormat.Format32bppArgb);
            if (src.PixelFormat == PixelFormat.Format32bppArgb)
            {
                Rectangle rect = new Rectangle(0, 0, src.Width, src.Height);
                BitmapData sd = src.LockBits(rect, ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
                try
                {
                    BitmapData dd = dst.LockBits(rect, ImageLockMode.WriteOnly, PixelFormat.Format32bppArgb);
                    try
                    {
                        int bytes = Math.Abs(sd.Stride) * src.Height;
                        if (sd.Stride == dd.Stride && sd.Stride > 0)
                        {
                            byte[] tmp = new byte[bytes];
                            Marshal.Copy(sd.Scan0, tmp, 0, bytes);
                            Marshal.Copy(tmp, 0, dd.Scan0, bytes);
                            return dst;
                        }
                    }
                    finally
                    {
                        dst.UnlockBits(dd);
                    }
                }
                finally
                {
                    src.UnlockBits(sd);
                }
            }
            using (Graphics g = Graphics.FromImage(dst))
            {
                g.Clear(Color.White);
                g.DrawImageUnscaled(src, 0, 0);
            }
            return dst;
        }

        private static Bitmap RotateWithWhiteBackground(Bitmap src, float angleDeg)
        {
            Bitmap dst = new Bitmap(src.Width, src.Height, PixelFormat.Format32bppArgb);
            using (Graphics g = Graphics.FromImage(dst))
            {
                g.Clear(Color.White);
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.SmoothingMode = SmoothingMode.HighQuality;
                g.TranslateTransform(src.Width * 0.5f, src.Height * 0.5f);
                g.RotateTransform(angleDeg);
                g.TranslateTransform(-src.Width * 0.5f, -src.Height * 0.5f);
                g.DrawImage(src, 0, 0, src.Width, src.Height);
            }
            return dst;
        }

        private static void ApplyGrayBlurAndNoise(Bitmap bmp, double intensity, Random rng)
        {
            int w = bmp.Width;
            int h = bmp.Height;
            Rectangle rect = new Rectangle(0, 0, w, h);
            BitmapData data = bmp.LockBits(rect, ImageLockMode.ReadWrite, PixelFormat.Format32bppArgb);
            try
            {
                int stride = data.Stride;
                int totalBytes = stride * h;
                byte[] bgra = new byte[totalBytes];
                Marshal.Copy(data.Scan0, bgra, 0, totalBytes);

                byte[] luma = new byte[w * h];
                for (int y = 0; y < h; y++)
                {
                    int rowSrc = y * stride;
                    int rowDst = y * w;
                    for (int x = 0; x < w; x++)
                    {
                        int p = rowSrc + x * 4;
                        // BT.601 luma
                        luma[rowDst + x] = (byte)((bgra[p + 2] * 77 + bgra[p + 1] * 150 + bgra[p] * 29) >> 8);
                    }
                }

                if (intensity > 0.1)
                {
                    int radius = Math.Max(1, Math.Min(3, (int)Math.Round(intensity * 1.6)));
                    luma = BoxBlurGray(luma, w, h, radius);
                }

                if (intensity > 0.05)
                {
                    float sigma = (float)(intensity * 25.0);
                    float[] lut = GaussLut;
                    uint xs = CreateXorShiftSeed(rng);
                    int count = luma.Length;
                    for (int i = 0; i < count; i++)
                    {
                        xs ^= xs << 13;
                        xs ^= xs >> 17;
                        xs ^= xs << 5;
                        float gf = lut[xs & GaussLutMask] * sigma;
                        int delta = gf >= 0f ? (int)(gf + 0.5f) : (int)(gf - 0.5f);
                        int v0 = luma[i] + delta;
                        luma[i] = v0 < 0 ? (byte)0 : (v0 > 255 ? (byte)255 : (byte)v0);
                    }
                }

                for (int y = 0; y < h; y++)
                {
                    int rowDst = y * stride;
                    int rowSrc = y * w;
                    for (int x = 0; x < w; x++)
                    {
                        byte v = luma[rowSrc + x];
                        int p = rowDst + x * 4;
                        bgra[p] = v;
                        bgra[p + 1] = v;
                        bgra[p + 2] = v;
                        bgra[p + 3] = 255;
                    }
                }

                Marshal.Copy(bgra, 0, data.Scan0, totalBytes);
            }
            finally
            {
                bmp.UnlockBits(data);
            }
        }

        private static byte[] BoxBlurGray(byte[] src, int w, int h, int r)
        {
            byte[] tmp = new byte[w * h];
            byte[] dst = new byte[w * h];
            int win = r * 2 + 1;

            // Горизонтальный проход
            for (int y = 0; y < h; y++)
            {
                int row = y * w;
                int sum = 0;
                for (int k = -r; k <= r; k++)
                {
                    int cx = k < 0 ? 0 : (k >= w ? w - 1 : k);
                    sum += src[row + cx];
                }
                for (int x = 0; x < w; x++)
                {
                    tmp[row + x] = (byte)(sum / win);
                    int xAdd = x + r + 1;
                    if (xAdd >= w) xAdd = w - 1;
                    int xSub = x - r;
                    if (xSub < 0) xSub = 0;
                    sum += src[row + xAdd] - src[row + xSub];
                }
            }

            // Вертикальный проход
            for (int x = 0; x < w; x++)
            {
                int sum = 0;
                for (int k = -r; k <= r; k++)
                {
                    int cy = k < 0 ? 0 : (k >= h ? h - 1 : k);
                    sum += tmp[cy * w + x];
                }
                for (int y = 0; y < h; y++)
                {
                    dst[y * w + x] = (byte)(sum / win);
                    int yAdd = y + r + 1;
                    if (yAdd >= h) yAdd = h - 1;
                    int ySub = y - r;
                    if (ySub < 0) ySub = 0;
                    sum += tmp[yAdd * w + x] - tmp[ySub * w + x];
                }
            }
            return dst;
        }

        private static void DrawSpotsAndHairs(Bitmap bmp, double intensity, Random rng)
        {
            int w = bmp.Width;
            int h = bmp.Height;
            if (w < 40 || h < 40) return;

            using (Graphics g = Graphics.FromImage(bmp))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;

                int numSpots = SamplePoisson(intensity * 6.0, rng);
                for (int i = 0; i < numSpots; i++)
                {
                    int radius = (int)(3.0 + rng.NextDouble() * (15.0 * intensity + 2.0));
                    if (radius < 2 || radius * 2 >= w || radius * 2 >= h) continue;
                    int x = rng.Next(radius, w - radius);
                    int y = rng.Next(radius, h - radius);
                    Brush br = rng.NextDouble() > 0.6 ? Brushes.White : Brushes.Black;
                    g.FillEllipse(br, x - radius, y - radius, radius * 2, radius * 2);
                }

                int numHairs = SamplePoisson(intensity * 8.0, rng);
                for (int i = 0; i < numHairs; i++)
                {
                    int length = (int)(30.0 + rng.NextDouble() * (50.0 + intensity * 150.0));
                    float thickness = Math.Max(1f, (float)(1.0 + rng.NextDouble() * (intensity * 2.5)));
                    int shade = rng.Next(10, 71);
                    float x0 = rng.Next(20, w - 20);
                    float y0 = rng.Next(20, h - 20);
                    double angle = rng.NextDouble() * 2.0 * Math.PI;
                    int stepLen = Math.Max(4, length / 12);
                    int numSteps = Math.Max(4, length / stepLen);

                    List<PointF> pts = new List<PointF>(numSteps + 1);
                    pts.Add(new PointF(x0, y0));
                    for (int s = 0; s < numSteps; s++)
                    {
                        angle += SampleGaussian(0.0, 0.4, rng);
                        PointF prev = pts[pts.Count - 1];
                        float nx = prev.X + (float)(stepLen * Math.Cos(angle));
                        float ny = prev.Y + (float)(stepLen * Math.Sin(angle));
                        if (nx < 5f || nx >= w - 5f || ny < 5f || ny >= h - 5f) break;
                        pts.Add(new PointF(nx, ny));
                    }
                    if (pts.Count >= 2)
                    {
                        using (Pen pen = new Pen(Color.FromArgb(shade, shade, shade), thickness))
                        {
                            pen.StartCap = LineCap.Round;
                            pen.EndCap = LineCap.Round;
                            g.DrawLines(pen, pts.ToArray());
                        }
                    }
                }
            }
        }

        private static Bitmap Convert32bppLumaTo8bppIndexed(Bitmap src)
        {
            return ConvertTo8bppIndexedCore(src, true);
        }

        private static Bitmap Convert32bppColorTo8bppIndexed(Bitmap src)
        {
            return ConvertTo8bppIndexedCore(src, false);
        }

        private static Bitmap ConvertTo8bppIndexedCore(Bitmap src, bool alreadyGray)
        {
            int w = src.Width;
            int h = src.Height;
            Bitmap dst = new Bitmap(w, h, PixelFormat.Format8bppIndexed);
            ColorPalette pal = dst.Palette;
            for (int i = 0; i < 256; i++)
            {
                pal.Entries[i] = Color.FromArgb(255, i, i, i);
            }
            dst.Palette = pal;

            Rectangle rect = new Rectangle(0, 0, w, h);
            BitmapData sData = src.LockBits(rect, ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
            BitmapData dData = dst.LockBits(rect, ImageLockMode.WriteOnly, PixelFormat.Format8bppIndexed);
            try
            {
                byte[] sBytes = new byte[sData.Stride * h];
                byte[] dBytes = new byte[dData.Stride * h];
                Marshal.Copy(sData.Scan0, sBytes, 0, sBytes.Length);

                for (int y = 0; y < h; y++)
                {
                    int sr = y * sData.Stride;
                    int dr = y * dData.Stride;
                    if (alreadyGray)
                    {
                        for (int x = 0; x < w; x++)
                        {
                            dBytes[dr + x] = sBytes[sr + x * 4];
                        }
                    }
                    else
                    {
                        for (int x = 0; x < w; x++)
                        {
                            int p = sr + x * 4;
                            dBytes[dr + x] = (byte)((sBytes[p + 2] * 77 + sBytes[p + 1] * 150 + sBytes[p] * 29) >> 8);
                        }
                    }
                }
                Marshal.Copy(dBytes, 0, dData.Scan0, dBytes.Length);
            }
            finally
            {
                src.UnlockBits(sData);
                dst.UnlockBits(dData);
            }
            return dst;
        }

        public static byte[] EncodeJpeg(Bitmap bmp, int quality)
        {
            using (MemoryStream ms = new MemoryStream())
            {
                if (JpegCodec != null)
                {
                    using (EncoderParameters ep = new EncoderParameters(1))
                    {
                        ep.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, (long)quality);
                        bmp.Save(ms, JpegCodec, ep);
                    }
                }
                else
                {
                    bmp.Save(ms, ImageFormat.Jpeg);
                }
                return ms.ToArray();
            }
        }

        private static ImageCodecInfo FindJpegCodec()
        {
            ImageCodecInfo[] codecs = ImageCodecInfo.GetImageEncoders();
            for (int i = 0; i < codecs.Length; i++)
            {
                if (codecs[i].FormatID == ImageFormat.Jpeg.Guid)
                {
                    return codecs[i];
                }
            }
            return null;
        }

        private static int SamplePoisson(double lambda, Random rng)
        {
            if (lambda <= 0.0) return 0;
            double limit = Math.Exp(-lambda);
            int k = 0;
            double p = 1.0;
            while (p > limit)
            {
                k++;
                p *= rng.NextDouble();
            }
            return k - 1;
        }

        private static double SampleGaussian(double mean, double stdDev, Random rng)
        {
            double u1 = 1.0 - rng.NextDouble();
            double u2 = 1.0 - rng.NextDouble();
            return mean + stdDev * Math.Sqrt(-2.0 * Math.Log(u1)) * Math.Cos(2.0 * Math.PI * u2);
        }
    }
}
