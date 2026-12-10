using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ConverterUnified
{
    /// <summary>Windows corner hints and shared rounded-geometry helpers.</summary>
    internal static class RoundedControls
    {
        private static readonly ConditionalWeakTable<Form, object> WindowCornersApplied =
            new ConditionalWeakTable<Form, object>();

        [DllImport("dwmapi.dll", PreserveSig = true)]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute,
            ref int value, int valueSize);

        public static void ApplyOpenForms()
        {
            for (int i = 0; i < Application.OpenForms.Count; i++)
                ApplyNativeWindowCorners(Application.OpenForms[i]);
        }

        private static void ApplyNativeWindowCorners(Form form)
        {
            object marker;
            if (form == null || !form.IsHandleCreated || WindowCornersApplied.TryGetValue(form, out marker)) return;
            try
            {
                const int DwmwaWindowCornerPreference = 33;
                const int DwmWindowCornerRound = 2;
                int preference = DwmWindowCornerRound;
                DwmSetWindowAttribute(form.Handle, DwmwaWindowCornerPreference,
                    ref preference, sizeof(int));
            }
            catch { }
            WindowCornersApplied.Add(form, new object());
        }

        public static GraphicsPath CreateRoundedPath(Rectangle rect, int radius)
        {
            GraphicsPath path = new GraphicsPath();
            if (rect.Width <= 1 || rect.Height <= 1)
            {
                path.AddRectangle(rect);
                return path;
            }
            int d = Math.Min(Math.Min(rect.Width, rect.Height), Math.Max(2, radius * 2));
            path.AddArc(rect.Left, rect.Top, d, d, 180, 90);
            path.AddArc(rect.Right - d, rect.Top, d, d, 270, 90);
            path.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0, 90);
            path.AddArc(rect.Left, rect.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        public static void DrawBorder(Graphics graphics, Rectangle bounds, Color color, int radius)
        {
            if (graphics == null || bounds.Width < 2 || bounds.Height < 2) return;
            Rectangle b = new Rectangle(bounds.X + 1, bounds.Y + 1,
                Math.Max(1, bounds.Width - 3), Math.Max(1, bounds.Height - 3));
            using (GraphicsPath path = CreateRoundedPath(b, radius))
            using (Pen pen = new Pen(color))
                graphics.DrawPath(pen, path);
        }
    }

    internal sealed class RoundedButton : Button
    {
        private bool _hovered;
        private bool _pressed;

        public RoundedButton()
        {
            FlatStyle = FlatStyle.Flat;
            FlatAppearance.BorderSize = 1;
            UseVisualStyleBackColor = false;
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            MouseEnter += delegate { _hovered = true; Invalidate(); };
            MouseLeave += delegate { _hovered = false; _pressed = false; Invalidate(); };
            MouseDown += delegate { _pressed = true; Invalidate(); };
            MouseUp += delegate { _pressed = false; Invalidate(); };
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            if (parentColor.A < 255 && Parent != null && Parent.Parent != null)
                parentColor = Parent.Parent.BackColor;
            using (SolidBrush brush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(brush, ClientRectangle);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            Rectangle r = ClientRectangle;
            r.Width = Math.Max(1, r.Width - 1);
            r.Height = Math.Max(1, r.Height - 1);
            int radius = Math.Min(10, Math.Min(r.Width, r.Height) / 2);
            Color fill = !Enabled ? SystemColors.Control : (_pressed
                ? FlatAppearance.MouseDownBackColor : (_hovered ? FlatAppearance.MouseOverBackColor : BackColor));
            if (fill == Color.Empty || fill == Color.Transparent) fill = BackColor;
            using (GraphicsPath path = RoundedControls.CreateRoundedPath(r, radius))
            using (SolidBrush brush = new SolidBrush(fill))
            {
                g.FillPath(brush, path);
                if (FlatAppearance.BorderSize > 0)
                {
                    Color border = FlatAppearance.BorderColor;
                    if (border == Color.Empty) border = fill;
                    using (Pen pen = new Pen(border, FlatAppearance.BorderSize)) g.DrawPath(pen, path);
                }
            }
            Color textColor = Enabled ? ForeColor : SystemColors.GrayText;
            TextRenderer.DrawText(g, Text, Font, ClientRectangle, textColor,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
            if (Focused && ShowFocusCues)
            {
                Rectangle focus = Rectangle.Inflate(ClientRectangle, -6, -5);
                if (focus.Width > 2 && focus.Height > 2)
                {
                    using (GraphicsPath focusPath = RoundedControls.CreateRoundedPath(focus, Math.Max(3, radius - 3)))
                    using (Pen focusPen = new Pen(FlatAppearance.BorderColor == Color.Empty ? ForeColor : FlatAppearance.BorderColor))
                    {
                        focusPen.DashStyle = DashStyle.Dot;
                        g.DrawPath(focusPen, focusPath);
                    }
                }
            }
        }


    }

    internal sealed class RoundedProgressBar : ProgressBar
    {
        public Color FillColor { get; set; }
        public Color TrackColor { get; set; }

        public RoundedProgressBar()
        {
            FillColor = Color.FromArgb(182, 83, 11);
            TrackColor = Color.FromArgb(232, 232, 237);
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            using (SolidBrush brush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(brush, ClientRectangle);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Rectangle r = ClientRectangle;
            r.Inflate(-1, -2);
            if (r.Width < 2 || r.Height < 2) return;
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            int radius = Math.Min(10, Math.Max(2, r.Height / 2));
            using (GraphicsPath track = RoundedControls.CreateRoundedPath(r, radius))
            using (SolidBrush brush = new SolidBrush(TrackColor)) e.Graphics.FillPath(brush, track);
            int range = Math.Max(1, Maximum - Minimum);
            int valueWidth = (int)Math.Round((double)(Value - Minimum) / range * r.Width);
            if (valueWidth > 0)
            {
                Rectangle valueRect = new Rectangle(r.X, r.Y, Math.Min(r.Width, valueWidth), r.Height);
                using (GraphicsPath valuePath = RoundedControls.CreateRoundedPath(valueRect, radius))
                using (SolidBrush brush = new SolidBrush(FillColor)) e.Graphics.FillPath(brush, valuePath);
            }
        }
    }

    internal class RoundedPanel : Panel
    {
        public int CornerRadius { get; set; }
        public Color BorderColor { get; set; }
        public int BorderThickness { get; set; }

        public RoundedPanel()
        {
            CornerRadius = 10;
            BorderThickness = 1;
            BorderColor = Color.FromArgb(226, 226, 231);
            DoubleBuffered = true;
            SetStyle(ControlStyles.ResizeRedraw | ControlStyles.AllPaintingInWmPaint, true);
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            if (parentColor.A < 255 && Parent != null && Parent.Parent != null)
                parentColor = Parent.Parent.BackColor;
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush parentBrush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(parentBrush, ClientRectangle);
            Rectangle surface = ClientRectangle;
            surface.Inflate(-1, -1);
            using (GraphicsPath path = RoundedControls.CreateRoundedPath(surface, CornerRadius))
            using (SolidBrush surfaceBrush = new SolidBrush(BackColor))
                e.Graphics.FillPath(surfaceBrush, path);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            Rectangle r = ClientRectangle;
            r.Inflate(-1, -1);
            using (GraphicsPath path = RoundedControls.CreateRoundedPath(r, CornerRadius))
            using (Pen pen = new Pen(BorderColor, Math.Max(1, BorderThickness)))
                e.Graphics.DrawPath(pen, path);
        }
    }

    internal sealed class RoundedGroupBox : GroupBox
    {
        public int CornerRadius { get; set; }
        public Color BorderColor { get; set; }

        public RoundedGroupBox()
        {
            CornerRadius = 10;
            BorderColor = Color.FromArgb(226, 226, 231);
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            if (parentColor.A < 255 && Parent != null && Parent.Parent != null)
                parentColor = Parent.Parent.BackColor;
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush parentBrush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(parentBrush, ClientRectangle);
            Rectangle surface = ClientRectangle;
            surface.Inflate(-1, -1);
            using (GraphicsPath path = RoundedControls.CreateRoundedPath(surface, CornerRadius))
            using (SolidBrush surfaceBrush = new SolidBrush(BackColor))
                e.Graphics.FillPath(surfaceBrush, path);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            Size titleSize = TextRenderer.MeasureText(Text, Font);
            Rectangle r = ClientRectangle;
            r.Inflate(-1, -1);
            r.Y += titleSize.Height / 2;
            r.Height -= titleSize.Height / 2 + 1;
            using (GraphicsPath path = RoundedControls.CreateRoundedPath(r, CornerRadius))
            using (Pen pen = new Pen(BorderColor, 1f))
                g.DrawPath(pen, path);
            if (!string.IsNullOrEmpty(Text))
            {
                Rectangle title = new Rectangle(10, 0, titleSize.Width + 8, titleSize.Height);
                Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
                if (parentColor.A < 255 && Parent != null && Parent.Parent != null)
                    parentColor = Parent.Parent.BackColor;
                using (SolidBrush brush = new SolidBrush(parentColor)) g.FillRectangle(brush, title);
                TextRenderer.DrawText(g, Text, Font, new Rectangle(14, 0, titleSize.Width, titleSize.Height),
                    ForeColor, TextFormatFlags.NoPadding | TextFormatFlags.EndEllipsis);
            }
        }
    }
}
