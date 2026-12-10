using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace ConverterUnified
{
    /// <summary>Applies consistent, DPI-aware rounded clipping to WinForms controls.</summary>
    internal static class RoundedControls
    {
        private static readonly ConditionalWeakTable<Control, object> Applied =
            new ConditionalWeakTable<Control, object>();
        private static readonly ConditionalWeakTable<Form, object> WindowCornersApplied =
            new ConditionalWeakTable<Form, object>();

        [DllImport("dwmapi.dll", PreserveSig = true)]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute,
            ref int value, int valueSize);

        public static void ApplyOpenForms()
        {
            for (int i = 0; i < Application.OpenForms.Count; i++)
            {
                Form form = Application.OpenForms[i];
                ApplyNativeWindowCorners(form);
                ApplyTree(form);
            }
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

        public static void ApplyTree(Control root)
        {
            if (root == null) return;
            foreach (Control child in root.Controls)
            {
                if (child is RoundedButton) { }
                else if (child is RoundedPanel) Apply(child, ((RoundedPanel)child).CornerRadius);
                else if (child is RoundedGroupBox) Apply(child, ((RoundedGroupBox)child).CornerRadius);
                else if (child is Button) Apply(child, 8);
                else if (child is TextBoxBase || child is ComboBox || child is NumericUpDown) Apply(child, 6);
                else if (child is ListView || child is DataGridView || child is TreeView) Apply(child, 9);
                else if (child is TabControl || child is GroupBox) Apply(child, 10);
                ApplyTree(child);
            }
        }

        public static void Apply(Control control, int radius)
        {
            if (control == null) return;
            object marker;
            if (Applied.TryGetValue(control, out marker)) return;
            Applied.Add(control, new object());
            EventHandler resize = null;
            resize = delegate
            {
                if (control.IsDisposed) return;
                Region old = control.Region;
                control.Region = CreateRegion(control.ClientSize, radius);
                if (old != null) old.Dispose();
            };
            control.SizeChanged += resize;
            resize(control, EventArgs.Empty);
        }

        public static void DrawBorder(Graphics graphics, Rectangle bounds, Color color, int radius)
        {
            if (graphics == null || bounds.Width < 2 || bounds.Height < 2) return;
            int r = Math.Max(2, Math.Min(radius, Math.Min(bounds.Width, bounds.Height) / 2));
            int d = r * 2;
            Rectangle b = new Rectangle(bounds.X, bounds.Y, bounds.Width - 1, bounds.Height - 1);
            using (GraphicsPath path = new GraphicsPath())
            using (Pen pen = new Pen(color))
            {
                path.AddArc(b.Left, b.Top, d, d, 180, 90);
                path.AddArc(b.Right - d, b.Top, d, d, 270, 90);
                path.AddArc(b.Right - d, b.Bottom - d, d, d, 0, 90);
                path.AddArc(b.Left, b.Bottom - d, d, d, 90, 90);
                path.CloseFigure();
                graphics.DrawPath(pen, path);
            }
        }

        private static Region CreateRegion(Size size, int radius)
        {
            int r = Math.Max(2, Math.Min(radius, Math.Min(size.Width, size.Height) / 2));
            Rectangle rect = new Rectangle(0, 0, Math.Max(1, size.Width), Math.Max(1, size.Height));
            int d = r * 2;
            GraphicsPath path = new GraphicsPath();
            path.AddArc(rect.Left, rect.Top, d, d, 180, 90);
            path.AddArc(rect.Right - d, rect.Top, d, d, 270, 90);
            path.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0, 90);
            path.AddArc(rect.Left, rect.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            Region region = new Region(path);
            path.Dispose();
            return region;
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

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            Rectangle r = ClientRectangle;
            r.Width = Math.Max(1, r.Width - 1);
            r.Height = Math.Max(1, r.Height - 1);
            int radius = Math.Min(10, Math.Max(4, Math.Min(r.Width, r.Height) / 3));
            Color fill = !Enabled ? SystemColors.Control : (_pressed
                ? FlatAppearance.MouseDownBackColor : (_hovered ? FlatAppearance.MouseOverBackColor : BackColor));
            if (fill == Color.Empty || fill == Color.Transparent) fill = BackColor;
            using (GraphicsPath path = RoundedPath(r, radius))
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
                Rectangle focus = Rectangle.Inflate(ClientRectangle, -7, -6);
                if (focus.Width > 0 && focus.Height > 0)
                    ControlPaint.DrawFocusRectangle(g, focus, textColor, fill);
            }
        }

        internal static GraphicsPath RoundedPath(Rectangle rect, int radius)
        {
            int d = Math.Max(2, Math.Min(radius * 2, Math.Min(rect.Width, rect.Height)));
            GraphicsPath path = new GraphicsPath();
            path.AddArc(rect.Left, rect.Top, d, d, 180, 90);
            path.AddArc(rect.Right - d, rect.Top, d, d, 270, 90);
            path.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0, 90);
            path.AddArc(rect.Left, rect.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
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

        protected override void OnPaint(PaintEventArgs e)
        {
            Rectangle r = ClientRectangle;
            r.Inflate(-1, -2);
            if (r.Width < 2 || r.Height < 2) return;
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            int radius = Math.Max(2, r.Height / 2);
            using (GraphicsPath track = RoundedButton.RoundedPath(r, radius))
            using (SolidBrush brush = new SolidBrush(TrackColor)) e.Graphics.FillPath(brush, track);
            int range = Math.Max(1, Maximum - Minimum);
            int valueWidth = (int)Math.Round((double)(Value - Minimum) / range * r.Width);
            if (valueWidth > 0)
            {
                Rectangle valueRect = new Rectangle(r.X, r.Y, Math.Min(r.Width, valueWidth), r.Height);
                using (GraphicsPath valuePath = RoundedButton.RoundedPath(valueRect, radius))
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
            CornerRadius = 12;
            BorderThickness = 1;
            BorderColor = Color.FromArgb(226, 226, 231);
            DoubleBuffered = true;
            SetStyle(ControlStyles.ResizeRedraw | ControlStyles.AllPaintingInWmPaint, true);
            RoundedControls.Apply(this, CornerRadius);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            Rectangle r = ClientRectangle;
            r.Inflate(-1, -1);
            using (GraphicsPath path = RoundedButton.RoundedPath(r, CornerRadius))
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
            RoundedControls.Apply(this, CornerRadius);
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
            using (GraphicsPath path = RoundedButton.RoundedPath(r, CornerRadius))
            using (Pen pen = new Pen(BorderColor, 1f))
                g.DrawPath(pen, path);
            if (!string.IsNullOrEmpty(Text))
            {
                Rectangle title = new Rectangle(10, 0, titleSize.Width + 8, titleSize.Height);
                using (SolidBrush brush = new SolidBrush(BackColor)) g.FillRectangle(brush, title);
                TextRenderer.DrawText(g, Text, Font, new Rectangle(14, 0, titleSize.Width, titleSize.Height),
                    ForeColor, TextFormatFlags.NoPadding | TextFormatFlags.EndEllipsis);
            }
        }
    }
}
