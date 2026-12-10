using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.CompilerServices;
using System.Windows.Forms;

namespace ConverterUnified
{
    /// <summary>Applies consistent, DPI-aware rounded clipping to WinForms controls.</summary>
    internal static class RoundedControls
    {
        private static readonly ConditionalWeakTable<Control, object> Applied =
            new ConditionalWeakTable<Control, object>();

        public static void ApplyOpenForms()
        {
            for (int i = 0; i < Application.OpenForms.Count; i++)
                ApplyTree(Application.OpenForms[i]);
        }

        public static void ApplyTree(Control root)
        {
            if (root == null) return;
            Form form = root as Form;
            if (form != null) Apply(form, 12);
            foreach (Control child in root.Controls)
            {
                if (child is Button) Apply(child, 8);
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
}
