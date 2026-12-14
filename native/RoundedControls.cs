using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Microsoft.Win32;

namespace ConverterUnified
{
    /// <summary>Central design tokens. Values are logical 96-DPI units, never control pixels.</summary>
    internal static class CornerRadiusTokens
    {
        public const int WindowDip = 8;
        public const int ContainerDip = 6;
        public const int ControlDip = 4;
        public const string FeatureFlagVariable = "CONVERTER_UNIFIED_ROUNDED_UI";
        private static readonly bool EnabledAtStartup = ReadEnabled();

        public static bool Enabled { get { return EnabledAtStartup; } }

        private static bool ReadEnabled()
        {
            string value = Environment.GetEnvironmentVariable(FeatureFlagVariable);
            return !string.Equals(value, "0", StringComparison.OrdinalIgnoreCase)
                && !string.Equals(value, "false", StringComparison.OrdinalIgnoreCase)
                && !string.Equals(value, "off", StringComparison.OrdinalIgnoreCase)
                && !string.Equals(value, "no", StringComparison.OrdinalIgnoreCase);
        }

        public static int Scale(Control control, int dip)
        {
            return Math.Max(0, (int)Math.Round((double)dip * GetDpi(control) / 96.0));
        }

        public static int ToDip(Control control, int pixels)
        {
            return Math.Max(0, (int)Math.Round((double)pixels * 96.0 / GetDpi(control)));
        }

        private static int GetDpi(Control control)
        {
            try
            {
                if (control != null && control.DeviceDpi > 0) return control.DeviceDpi;
            }
            catch { }
            try
            {
                using (Graphics graphics = Graphics.FromHwnd(IntPtr.Zero))
                    return Math.Max(96, (int)Math.Round(graphics.DpiX));
            }
            catch { return 96; }
        }
    }

    internal interface IRoundedControl
    {
        void RefreshRoundedGeometry();
    }

    internal sealed class RoundedUiPalette
    {
        public readonly Color WindowBackground;
        public readonly Color Surface;
        public readonly Color InputSurface;
        public readonly Color Border;
        public readonly Color TextPrimary;
        public readonly Color TextMuted;
        public readonly Color Accent;
        public readonly Color AccentHover;
        public readonly Color AccentTint;
        public readonly Color AccentBorder;
        public readonly Color AccentOn;
        public readonly Color WarningBackground;
        public readonly Color WarningBorder;
        public readonly Color WarningText;
        public readonly Color Success;
        public readonly Color Error;
        public readonly Color Skip;
        public readonly Color DisabledSurface;
        public readonly Color DisabledText;
        public readonly Color ProgressTrack;

        public RoundedUiPalette(Color windowBackground, Color surface, Color inputSurface,
            Color border, Color textPrimary, Color textMuted, Color accent, Color accentHover,
            Color accentTint, Color accentBorder, Color accentOn, Color warningBackground,
            Color warningBorder, Color warningText, Color success, Color error, Color skip,
            Color disabledSurface, Color disabledText, Color progressTrack)
        {
            WindowBackground = windowBackground;
            Surface = surface;
            InputSurface = inputSurface;
            Border = border;
            TextPrimary = textPrimary;
            TextMuted = textMuted;
            Accent = accent;
            AccentHover = accentHover;
            AccentTint = accentTint;
            AccentBorder = accentBorder;
            AccentOn = accentOn;
            WarningBackground = warningBackground;
            WarningBorder = warningBorder;
            WarningText = warningText;
            Success = success;
            Error = error;
            Skip = skip;
            DisabledSurface = disabledSurface;
            DisabledText = disabledText;
            ProgressTrack = progressTrack;
        }

        public Color MapBackground(Color value, RoundedUiPalette target)
        {
            if (Same(value, WindowBackground)) return target.WindowBackground;
            if (Same(value, Surface)) return target.Surface;
            if (Same(value, InputSurface)) return target.InputSurface;
            if (Same(value, Border)) return target.Border;
            if (Same(value, Accent)) return target.Accent;
            if (Same(value, AccentHover)) return target.AccentHover;
            if (Same(value, AccentTint)) return target.AccentTint;
            if (Same(value, AccentBorder)) return target.AccentBorder;
            if (Same(value, WarningBackground)) return target.WarningBackground;
            if (Same(value, WarningBorder)) return target.WarningBorder;
            if (Same(value, DisabledSurface)) return target.DisabledSurface;
            if (Same(value, ProgressTrack)) return target.ProgressTrack;
            return value;
        }

        public Color MapForeground(Color value, RoundedUiPalette target)
        {
            if (Same(value, TextPrimary)) return target.TextPrimary;
            if (Same(value, TextMuted)) return target.TextMuted;
            // WinForms controls often keep their default system foreground instead of
            // inheriting the form's ForeColor. Map those defaults too, or controls
            // created with an implicit ControlText can stay black on a dark surface.
            if (Same(value, SystemColors.ControlText)
                || Same(value, SystemColors.WindowText)
                || Same(value, SystemColors.MenuText)
                || Same(value, SystemColors.InfoText)) return target.TextPrimary;
            if (Same(value, SystemColors.GrayText)
                || Same(value, SystemColors.InactiveCaptionText)) return target.DisabledText;
            if (Same(value, Accent)) return target.Accent;
            if (Same(value, AccentHover)) return target.AccentHover;
            if (Same(value, WarningText)) return target.WarningText;
            if (Same(value, Success)) return target.Success;
            if (Same(value, Error)) return target.Error;
            if (Same(value, Skip)) return target.Skip;
            if (Same(value, AccentOn)) return target.AccentOn;
            if (Same(value, DisabledText)) return target.DisabledText;
            return value;
        }

        private static bool Same(Color left, Color right)
        {
            return left.IsEmpty == right.IsEmpty && left.ToArgb() == right.ToArgb();
        }
    }

    /// <summary>User-selectable light/dark palettes, High Contrast, and live Windows theme propagation.</summary>
    internal static class RoundedUiTheme
    {
        private static readonly ConditionalWeakTable<Form, ThemeSubscription> Subscriptions =
            new ConditionalWeakTable<Form, ThemeSubscription>();
        private static readonly object SubscriptionLock = new object();
        private static readonly List<ThemeSubscription> ActiveSubscriptions = new List<ThemeSubscription>();
        private static string _mode = "system";
        private static RoundedUiPalette _current = DetectPalette();

        public static event EventHandler Changed;

        public static RoundedUiPalette Current { get { return _current; } }
        public static string Mode { get { return _mode; } }
        public static bool IsDark
        {
            get
            {
                if (IsHighContrast) return false;
                if (_mode == "dark") return true;
                if (_mode == "light") return false;
                return IsDarkTheme();
            }
        }
        public static bool IsHighContrast
        {
            get
            {
                try { return SystemInformation.HighContrast; }
                catch { return false; }
            }
        }

        public static void SetMode(string mode)
        {
            string next = NormalizeMode(mode);
            if (string.Equals(_mode, next, StringComparison.Ordinal)) return;
            _mode = next;
            ApplyModeToAllForms();
        }

        public static void Attach(Form form)
        {
            if (form == null || form.IsDisposed) return;
            ThemeSubscription subscription;
            if (Subscriptions.TryGetValue(form, out subscription)) return;
            subscription = new ThemeSubscription(form);
            try
            {
                Subscriptions.Add(form, subscription);
                lock (SubscriptionLock) ActiveSubscriptions.Add(subscription);
            }
            catch (ArgumentException) { subscription.Dispose(); }
        }

        private static string NormalizeMode(string mode)
        {
            if (string.Equals(mode, "light", StringComparison.OrdinalIgnoreCase)) return "light";
            if (string.Equals(mode, "dark", StringComparison.OrdinalIgnoreCase)) return "dark";
            return "system";
        }

        private static void ApplyModeToAllForms()
        {
            RoundedUiPalette next = DetectPalette();
            _current = next;
            ThemeSubscription[] subscriptions;
            lock (SubscriptionLock) subscriptions = ActiveSubscriptions.ToArray();
            for (int i = 0; i < subscriptions.Length; i++)
                subscriptions[i].ApplyPalette(next);
            NotifyChanged();
        }

        private static void NotifyChanged()
        {
            EventHandler handler = Changed;
            if (handler != null) handler(null, EventArgs.Empty);
        }

        private static RoundedUiPalette DetectPalette()
        {
            if (IsHighContrast) return CreateHighContrastPalette();
            if (_mode == "dark") return CreateDarkPalette();
            if (_mode == "light") return CreateLightPalette();
            return IsDarkTheme() ? CreateDarkPalette() : CreateLightPalette();
        }

        private static RoundedUiPalette CreateHighContrastPalette()
        {
            return new RoundedUiPalette(
                SystemColors.Window, SystemColors.Window, SystemColors.Window,
                SystemColors.WindowText, SystemColors.WindowText, SystemColors.WindowText,
                SystemColors.Highlight, SystemColors.Highlight, SystemColors.Control,
                SystemColors.WindowText, SystemColors.HighlightText, SystemColors.Control,
                SystemColors.WindowText, SystemColors.WindowText, SystemColors.Highlight,
                SystemColors.WindowText, SystemColors.GrayText, SystemColors.Control,
                SystemColors.GrayText, SystemColors.Control);
        }

        private static RoundedUiPalette CreateDarkPalette()
        {
            return new RoundedUiPalette(
                Color.FromArgb(32, 33, 36), Color.FromArgb(42, 43, 47),
                Color.FromArgb(36, 37, 41), Color.FromArgb(69, 71, 77),
                Color.White, Color.FromArgb(174, 176, 184),
                Color.FromArgb(255, 154, 60), Color.FromArgb(255, 177, 102),
                Color.FromArgb(65, 47, 32), Color.FromArgb(133, 87, 42),
                Color.FromArgb(32, 33, 36), Color.FromArgb(61, 47, 28),
                Color.FromArgb(166, 112, 48), Color.FromArgb(255, 202, 130),
                Color.FromArgb(105, 200, 140), Color.FromArgb(255, 115, 105),
                Color.FromArgb(145, 148, 154), Color.FromArgb(70, 72, 77),
                Color.FromArgb(190, 192, 198), Color.FromArgb(63, 65, 70));
        }

        private static RoundedUiPalette CreateLightPalette()
        {
            return new RoundedUiPalette(
                Color.FromArgb(245, 245, 247), Color.White, Color.FromArgb(250, 250, 252),
                Color.FromArgb(226, 226, 231), Color.Black, Color.FromArgb(110, 110, 115),
                Color.FromArgb(182, 83, 11), Color.FromArgb(158, 66, 8), Color.FromArgb(255, 242, 232),
                Color.FromArgb(230, 185, 149), Color.White, Color.FromArgb(255, 244, 232),
                Color.FromArgb(214, 121, 39), Color.FromArgb(120, 53, 15), Color.FromArgb(39, 117, 71),
                Color.FromArgb(180, 35, 24), Color.FromArgb(140, 140, 145), Color.FromArgb(245, 245, 247),
                Color.FromArgb(90, 90, 95), Color.FromArgb(232, 232, 237));
        }

        private static bool IsDarkTheme()
        {
            try
            {
                object value = Registry.GetValue(
                    @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                    "AppsUseLightTheme", 1);
                return value != null && Convert.ToInt32(value) == 0;
            }
            catch { return false; }
        }

        private static void ApplyColors(Control control, RoundedUiPalette oldPalette,
            RoundedUiPalette newPalette)
        {
            if (control == null || control.IsDisposed) return;

            // Keep foreground updates independent from background updates. Some native
            // controls can reject a surface-color change; that must not leave their text
            // in the old palette or prevent their child controls from being refreshed.
            try
            {
                Color back = oldPalette.MapBackground(control.BackColor, newPalette);
                if (!back.Equals(control.BackColor)) control.BackColor = back;
            }
            catch { }
            try
            {
                Color fore = oldPalette.MapForeground(control.ForeColor, newPalette);
                if (!fore.Equals(control.ForeColor)) control.ForeColor = fore;
            }
            catch { }

            try
            {
                RoundedPanel panel = control as RoundedPanel;
                if (panel != null) panel.BorderColor = oldPalette.MapBackground(panel.BorderColor, newPalette);
                RoundedGroupBox group = control as RoundedGroupBox;
                if (group != null) group.BorderColor = oldPalette.MapBackground(group.BorderColor, newPalette);
                RoundedInputPanel input = control as RoundedInputPanel;
                if (input != null) input.BorderColor = oldPalette.MapBackground(input.BorderColor, newPalette);
                RoundedProgressBar progress = control as RoundedProgressBar;
                if (progress != null)
                {
                    progress.FillColor = oldPalette.MapForeground(progress.FillColor, newPalette);
                    progress.TrackColor = oldPalette.MapBackground(progress.TrackColor, newPalette);
                }
            }
            catch { }

            try
            {
                Button button = control as Button;
                if (button != null)
                {
                    button.FlatAppearance.BorderColor = oldPalette.MapBackground(button.FlatAppearance.BorderColor, newPalette);
                    button.FlatAppearance.MouseOverBackColor = oldPalette.MapBackground(button.FlatAppearance.MouseOverBackColor, newPalette);
                    button.FlatAppearance.MouseDownBackColor = oldPalette.MapBackground(button.FlatAppearance.MouseDownBackColor, newPalette);
                }
            }
            catch { }

            try
            {
                LinkLabel link = control as LinkLabel;
                if (link != null)
                {
                    link.LinkColor = oldPalette.MapForeground(link.LinkColor, newPalette);
                    link.ActiveLinkColor = oldPalette.MapForeground(link.ActiveLinkColor, newPalette);
                    link.VisitedLinkColor = oldPalette.MapForeground(link.VisitedLinkColor, newPalette);
                }
            }
            catch { }

            try
            {
                ListView list = control as ListView;
                if (list != null)
                {
                    for (int i = 0; i < list.Items.Count; i++)
                    {
                        ListViewItem item = list.Items[i];
                        item.ForeColor = oldPalette.MapForeground(item.ForeColor, newPalette);
                        for (int j = 0; j < item.SubItems.Count; j++)
                            item.SubItems[j].ForeColor = oldPalette.MapForeground(item.SubItems[j].ForeColor, newPalette);
                    }
                }
            }
            catch { }

            for (int i = 0; i < control.Controls.Count; i++)
                ApplyColors(control.Controls[i], oldPalette, newPalette);
        }

        private sealed class ThemeSubscription : IDisposable
        {
            private readonly Form _form;
            private RoundedUiPalette _appliedPalette;
            private bool _disposed;

            public ThemeSubscription(Form form)
            {
                _form = form;
                _appliedPalette = Current;
                SystemEvents.UserPreferenceChanged += OnUserPreferenceChanged;
                _form.FormClosed += OnFormClosed;
                _form.Disposed += OnFormDisposed;
            }

            private void OnUserPreferenceChanged(object sender, UserPreferenceChangedEventArgs e)
            {
                if (_disposed) return;
                try
                {
                    if (_form.IsDisposed || !_form.IsHandleCreated) return;
                    if (_form.InvokeRequired)
                        _form.BeginInvoke((MethodInvoker)ApplyCurrentPalette);
                    else
                        ApplyCurrentPalette();
                }
                catch (ObjectDisposedException) { }
                catch (InvalidOperationException) { }
            }

            private void ApplyCurrentPalette()
            {
                if (_disposed || _form.IsDisposed) return;
                RoundedUiPalette next = DetectPalette();
                _current = next;
                ApplyPalette(next);
                NotifyChanged();
            }

            public void ApplyPalette(RoundedUiPalette next)
            {
                if (_disposed || _form.IsDisposed || next == null) return;
                try
                {
                    if (_form.InvokeRequired)
                    {
                        // Coalesce delayed cross-thread notifications against the latest
                        // palette so an older queued request cannot undo a newer toggle.
                        _form.BeginInvoke((MethodInvoker)delegate { ApplyPalette(Current); });
                        return;
                    }
                }
                catch (ObjectDisposedException) { return; }
                catch (InvalidOperationException) { return; }

                RoundedUiPalette old = _appliedPalette;
                ApplyColors(_form, old, next);
                _appliedPalette = next;
                RoundedControlStyler.RefreshRoundedGeometry(_form);
                RoundedWindowHelper.Refresh(_form);
                _form.Refresh();
            }

            private void OnFormClosed(object sender, FormClosedEventArgs e) { Dispose(); }
            private void OnFormDisposed(object sender, EventArgs e) { Dispose(); }

            public void Dispose()
            {
                if (_disposed) return;
                _disposed = true;
                SystemEvents.UserPreferenceChanged -= OnUserPreferenceChanged;
                _form.FormClosed -= OnFormClosed;
                _form.Disposed -= OnFormDisposed;
                Subscriptions.Remove(_form);
                lock (SubscriptionLock) ActiveSubscriptions.Remove(this);
            }
        }
    }

    internal static class RoundedNativeMethods
    {
        [DllImport("dwmapi.dll", PreserveSig = true)]
        internal static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute,
            ref int value, int valueSize);

        [DllImport("gdi32.dll", SetLastError = true)]
        internal static extern IntPtr CreateRoundRectRgn(int left, int top, int right, int bottom,
            int ellipseWidth, int ellipseHeight);

        [DllImport("gdi32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        internal static extern bool DeleteObject(IntPtr handle);

        [DllImport("user32.dll", SetLastError = true)]
        internal static extern int SetWindowRgn(IntPtr hwnd, IntPtr region,
            [MarshalAs(UnmanagedType.Bool)] bool redraw);
    }

    /// <summary>Attaches DWM corners on supported Windows versions and a Win32 region fallback.</summary>
    internal static class RoundedWindowHelper
    {
        private static readonly ConditionalWeakTable<Form, FormCorners> Attached =
            new ConditionalWeakTable<Form, FormCorners>();

        public static void Attach(Form form)
        {
            if (form == null || form.IsDisposed) return;
            FormCorners existing;
            if (Attached.TryGetValue(form, out existing)) return;
            FormCorners state = new FormCorners(form);
            try { Attached.Add(form, state); }
            catch (ArgumentException) { state.Dispose(); }
        }

        internal static void Refresh(Form form)
        {
            if (form == null || form.IsDisposed) return;
            FormCorners state;
            if (Attached.TryGetValue(form, out state)) state.Apply();
        }

        internal static void SetControlRegion(Control control, bool rounded, int radius)
        {
            if (control == null || control.IsDisposed || !control.IsHandleCreated) return;
            if (!rounded || radius <= 0 || control.Width < 2 || control.Height < 2)
            {
                RoundedNativeMethods.SetWindowRgn(control.Handle, IntPtr.Zero, true);
                return;
            }
            IntPtr region = RoundedNativeMethods.CreateRoundRectRgn(0, 0,
                control.Width + 1, control.Height + 1, radius * 2, radius * 2);
            if (region == IntPtr.Zero) return;
            if (RoundedNativeMethods.SetWindowRgn(control.Handle, region, true) == 0)
                RoundedNativeMethods.DeleteObject(region);
        }

        private sealed class FormCorners : IDisposable
        {
            private const int DwmwaWindowCornerPreference = 33;
            private const int DwmWindowCornerDoNotRound = 1;
            private const int DwmWindowCornerRound = 2;
            private readonly Form _form;
            private bool _disposed;

            public FormCorners(Form form)
            {
                _form = form;
                _form.HandleCreated += OnHandleCreated;
                _form.SizeChanged += OnSizeChanged;
                _form.DpiChanged += OnDpiChanged;
                _form.FormClosed += OnFormClosed;
                _form.Disposed += OnFormDisposed;
                if (_form.IsHandleCreated) Apply();
            }

            public void Apply()
            {
                if (_disposed || _form.IsDisposed || !_form.IsHandleCreated) return;
                bool enabled = CornerRadiusTokens.Enabled;
                bool square = IsMaximizedOrFullscreen(_form);
                int preference = !enabled || square
                    ? DwmWindowCornerDoNotRound : DwmWindowCornerRound;
                bool dwmApplied = false;
                try
                {
                    dwmApplied = RoundedNativeMethods.DwmSetWindowAttribute(_form.Handle,
                        DwmwaWindowCornerPreference, ref preference, sizeof(int)) == 0;
                }
                catch (DllNotFoundException) { }
                catch (EntryPointNotFoundException) { }
                catch (ExternalException) { }

                if (dwmApplied)
                {
                    SetWindowRegion(_form, false, 0);
                    return;
                }
                SetWindowRegion(_form, enabled && !square,
                    CornerRadiusTokens.Scale(_form, CornerRadiusTokens.WindowDip));
            }

            private static bool IsMaximizedOrFullscreen(Form form)
            {
                if (form.WindowState == FormWindowState.Maximized) return true;
                if (form.FormBorderStyle != FormBorderStyle.None || !form.IsHandleCreated) return false;
                try
                {
                    Rectangle bounds = form.Bounds;
                    Rectangle screen = Screen.FromControl(form).Bounds;
                    return bounds.Left <= screen.Left && bounds.Top <= screen.Top
                        && bounds.Right >= screen.Right && bounds.Bottom >= screen.Bottom;
                }
                catch { return false; }
            }

            private static void SetWindowRegion(Form form, bool rounded, int radius)
            {
                if (!form.IsHandleCreated) return;
                if (!rounded || radius <= 0 || form.Width < 2 || form.Height < 2)
                {
                    RoundedNativeMethods.SetWindowRgn(form.Handle, IntPtr.Zero, true);
                    return;
                }
                IntPtr region = RoundedNativeMethods.CreateRoundRectRgn(0, 0,
                    form.Width + 1, form.Height + 1, radius * 2, radius * 2);
                if (region == IntPtr.Zero) return;
                if (RoundedNativeMethods.SetWindowRgn(form.Handle, region, true) == 0)
                    RoundedNativeMethods.DeleteObject(region);
                // On success Windows owns the HRGN; do not delete it here.
            }

            private void OnHandleCreated(object sender, EventArgs e) { Apply(); }
            private void OnSizeChanged(object sender, EventArgs e) { Apply(); }
            private void OnDpiChanged(object sender, DpiChangedEventArgs e)
            {
                Apply();
                RoundedControlStyler.RefreshRoundedGeometry(_form);
            }
            private void OnFormClosed(object sender, FormClosedEventArgs e) { Dispose(); }
            private void OnFormDisposed(object sender, EventArgs e) { Dispose(); }

            public void Dispose()
            {
                if (_disposed) return;
                _disposed = true;
                _form.HandleCreated -= OnHandleCreated;
                _form.SizeChanged -= OnSizeChanged;
                _form.DpiChanged -= OnDpiChanged;
                _form.FormClosed -= OnFormClosed;
                _form.Disposed -= OnFormDisposed;
                if (_form.IsHandleCreated)
                {
                    try { RoundedNativeMethods.SetWindowRgn(_form.Handle, IntPtr.Zero, true); }
                    catch { }
                }
                Attached.Remove(_form);
            }
        }
    }

    internal static class RoundedPathFactory
    {
        public static GraphicsPath Create(Rectangle bounds, int radius)
        {
            GraphicsPath path = new GraphicsPath(FillMode.Winding);
            if (bounds.Width <= 1 || bounds.Height <= 1 || radius <= 0)
            {
                path.AddRectangle(bounds);
                return path;
            }

            int diameter = Math.Min(Math.Min(bounds.Width, bounds.Height), radius * 2);
            if (diameter <= 1)
            {
                path.AddRectangle(bounds);
                return path;
            }
            path.AddArc(bounds.Left, bounds.Top, diameter, diameter, 180f, 90f);
            path.AddArc(bounds.Right - diameter, bounds.Top, diameter, diameter, 270f, 90f);
            path.AddArc(bounds.Right - diameter, bounds.Bottom - diameter, diameter, diameter, 0f, 90f);
            path.AddArc(bounds.Left, bounds.Bottom - diameter, diameter, diameter, 90f, 90f);
            path.CloseFigure();
            return path;
        }
    }

    internal sealed class RoundedPathCache : IDisposable
    {
        private GraphicsPath _path;
        private Rectangle _bounds;
        private int _radius = -1;

        public GraphicsPath Get(Rectangle bounds, int radius)
        {
            if (_path == null || bounds != _bounds || radius != _radius)
            {
                DisposePath();
                _bounds = bounds;
                _radius = radius;
                _path = RoundedPathFactory.Create(bounds, radius);
            }
            return _path;
        }

        private void DisposePath()
        {
            if (_path != null)
            {
                _path.Dispose();
                _path = null;
            }
        }

        public void Dispose() { DisposePath(); }
    }

    internal class RoundedPanel : Panel, IRoundedControl
    {
        private readonly RoundedPathCache _pathCache = new RoundedPathCache();
        private int _radiusDip = CornerRadiusTokens.ContainerDip;
        private Color _borderColor = RoundedUiTheme.Current.Border;
        private int _borderThickness = 1;
        private bool _hitTestRounded;

        public int RadiusDip
        {
            get { return _radiusDip; }
            set { _radiusDip = Math.Max(0, value); RefreshRoundedGeometry(); }
        }

        public Color BorderColor
        {
            get { return _borderColor; }
            set { _borderColor = value; Invalidate(); }
        }

        public int BorderThickness
        {
            get { return _borderThickness; }
            set { _borderThickness = Math.Max(0, value); Invalidate(); }
        }

        public bool HitTestRounded
        {
            get { return _hitTestRounded; }
            set
            {
                if (_hitTestRounded == value) return;
                _hitTestRounded = value;
                RefreshRoundedGeometry();
            }
        }

        public RoundedPanel()
        {
            DoubleBuffered = true;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer
                | ControlStyles.ResizeRedraw, true);
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled)
            {
                base.OnPaintBackground(e);
                return;
            }
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            if (parentColor.A < 255 && Parent != null && Parent.Parent != null)
                parentColor = Parent.Parent.BackColor;
            using (SolidBrush parentBrush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(parentBrush, ClientRectangle);
            if (BackColor.A == 0) return;

            int radius = CornerRadiusTokens.Scale(this, RadiusDip);
            Rectangle bounds = ClientRectangle;
            bounds.Width = Math.Max(1, bounds.Width - 1);
            bounds.Height = Math.Max(1, bounds.Height - 1);
            GraphicsPath path = _pathCache.Get(bounds, radius);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            e.Graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;
            using (SolidBrush surfaceBrush = new SolidBrush(BackColor))
                e.Graphics.FillPath(surfaceBrush, path);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (BorderThickness <= 0) return;
            Rectangle bounds = ClientRectangle;
            bounds.Width = Math.Max(1, bounds.Width - 1);
            bounds.Height = Math.Max(1, bounds.Height - 1);
            int radius = CornerRadiusTokens.Enabled ? CornerRadiusTokens.Scale(this, RadiusDip) : 0;
            using (GraphicsPath path = RoundedPathFactory.Create(bounds, radius))
            using (Pen pen = new Pen(BorderColor, Math.Max(1, BorderThickness)))
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                e.Graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;
                e.Graphics.DrawPath(pen, path);
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            RefreshRoundedGeometry();
        }

        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            RefreshRoundedGeometry();
        }

        public void RefreshRoundedGeometry()
        {
            Invalidate();
            if (IsHandleCreated)
                RoundedWindowHelper.SetControlRegion(this, _hitTestRounded && CornerRadiusTokens.Enabled,
                    CornerRadiusTokens.Scale(this, RadiusDip));
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) _pathCache.Dispose();
            base.Dispose(disposing);
        }
    }

    internal sealed class RoundedCard : RoundedPanel
    {
        public RoundedCard()
        {
            RadiusDip = CornerRadiusTokens.ContainerDip;
        }
    }

    internal sealed class RoundedGroupBox : GroupBox, IRoundedControl
    {
        private readonly RoundedPathCache _pathCache = new RoundedPathCache();
        private Color _borderColor = RoundedUiTheme.Current.Border;
        private int _radiusDip = CornerRadiusTokens.ContainerDip;

        public Color BorderColor
        {
            get { return _borderColor; }
            set { _borderColor = value; Invalidate(); }
        }

        public int RadiusDip
        {
            get { return _radiusDip; }
            set { _radiusDip = Math.Max(0, value); Invalidate(); }
        }

        public RoundedGroupBox()
        {
            if (CornerRadiusTokens.Enabled)
                SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint
                    | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled)
            {
                base.OnPaintBackground(e);
                return;
            }
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            if (parentColor.A < 255 && Parent != null && Parent.Parent != null)
                parentColor = Parent.Parent.BackColor;
            using (SolidBrush parentBrush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(parentBrush, ClientRectangle);

            Rectangle bounds = GetFrameBounds();
            int radius = CornerRadiusTokens.Scale(this, RadiusDip);
            GraphicsPath path = _pathCache.Get(bounds, radius);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush brush = new SolidBrush(BackColor)) e.Graphics.FillPath(brush, path);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled)
            {
                base.OnPaint(e);
                return;
            }
            base.OnPaint(e);

            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            using (SolidBrush parentBrush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(parentBrush, ClientRectangle);
            Rectangle bounds = GetFrameBounds();
            int radius = CornerRadiusTokens.Scale(this, RadiusDip);
            GraphicsPath path = _pathCache.Get(bounds, radius);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush brush = new SolidBrush(BackColor)) e.Graphics.FillPath(brush, path);
            using (Pen pen = new Pen(BorderColor, 1f)) e.Graphics.DrawPath(pen, path);

            if (!string.IsNullOrEmpty(Text))
            {
                Size titleSize = TextRenderer.MeasureText(Text, Font,
                    new Size(Math.Max(1, Width - 24), Font.Height + 4),
                    TextFormatFlags.NoPadding | TextFormatFlags.SingleLine);
                Rectangle title = new Rectangle(10, 0, Math.Min(Width - 12, titleSize.Width + 8), Font.Height + 3);
                using (SolidBrush titleBrush = new SolidBrush(BackColor)) e.Graphics.FillRectangle(titleBrush, title);
                TextRenderer.DrawText(e.Graphics, Text, Font,
                    new Rectangle(14, 1, Math.Max(1, title.Width - 8), Font.Height + 2),
                    ForeColor, TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix
                    | TextFormatFlags.EndEllipsis | TextFormatFlags.SingleLine);
            }
        }

        private Rectangle GetFrameBounds()
        {
            int titleOffset = Math.Max(3, Font.Height / 2);
            return new Rectangle(0, titleOffset, Math.Max(1, Width - 1),
                Math.Max(1, Height - titleOffset - 1));
        }

        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            Invalidate();
        }

        public void RefreshRoundedGeometry() { Invalidate(); }

        protected override void Dispose(bool disposing)
        {
            if (disposing) _pathCache.Dispose();
            base.Dispose(disposing);
        }
    }

    internal sealed class RoundedButton : Button, IRoundedControl
    {
        private readonly RoundedPathCache _pathCache = new RoundedPathCache();
        private bool _hovered;
        private bool _pressed;
        private int _radiusDip = CornerRadiusTokens.ControlDip;

        public int RadiusDip
        {
            get { return _radiusDip; }
            set { _radiusDip = Math.Max(0, value); RefreshRoundedGeometry(); }
        }

        public RoundedButton()
        {
            FlatStyle = FlatStyle.Flat;
            UseVisualStyleBackColor = false;
            Padding = new Padding(8, 4, 8, 4);
            if (CornerRadiusTokens.Enabled)
                SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint
                    | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
            MouseEnter += delegate { _hovered = true; Invalidate(); };
            MouseLeave += delegate { _hovered = false; _pressed = false; Invalidate(); };
            MouseDown += delegate { _pressed = true; Invalidate(); };
            MouseUp += delegate { _pressed = false; Invalidate(); };
            GotFocus += delegate { Invalidate(); };
            LostFocus += delegate { _pressed = false; Invalidate(); };
            EnabledChanged += delegate { if (!Enabled) _pressed = false; Invalidate(); };
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled)
            {
                base.OnPaintBackground(e);
                return;
            }
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            if (parentColor.A < 255 && Parent != null && Parent.Parent != null)
                parentColor = Parent.Parent.BackColor;
            using (SolidBrush brush = new SolidBrush(parentColor))
                e.Graphics.FillRectangle(brush, ClientRectangle);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (!CornerRadiusTokens.Enabled) return;
            if (Width <= 1 || Height <= 1) return;

            Graphics graphics = e.Graphics;
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;
            Rectangle bounds = ClientRectangle;
            bounds.Width = Math.Max(1, bounds.Width - 1);
            bounds.Height = Math.Max(1, bounds.Height - 1);
            int radius = CornerRadiusTokens.Scale(this, RadiusDip);
            GraphicsPath path = _pathCache.Get(bounds, radius);

            RoundedUiPalette palette = RoundedUiTheme.Current;
            Color fill = !Enabled ? palette.DisabledSurface : BackColor;
            if (Enabled && _pressed)
                fill = ChooseColor(FlatAppearance.MouseDownBackColor, palette.AccentTint, fill);
            else if (Enabled && _hovered)
                fill = ChooseColor(FlatAppearance.MouseOverBackColor, palette.AccentTint, fill);
            using (SolidBrush brush = new SolidBrush(fill)) graphics.FillPath(brush, path);

            if (FlatAppearance.BorderSize > 0)
            {
                int borderInset = Math.Max(1, FlatAppearance.BorderSize);
                Rectangle borderBounds = Rectangle.Inflate(bounds, -borderInset / 2, -borderInset / 2);
                int borderRadius = Math.Max(0, radius - borderInset);
                using (GraphicsPath borderPath = RoundedPathFactory.Create(borderBounds, borderRadius))
                using (Pen pen = new Pen(FlatAppearance.BorderColor.IsEmpty ? palette.Border : FlatAppearance.BorderColor,
                    Math.Max(1, FlatAppearance.BorderSize)))
                    graphics.DrawPath(pen, borderPath);
            }

            DrawContent(graphics, palette);
            if (Focused && ShowFocusCues && Enabled)
            {
                Rectangle focusBounds = Rectangle.Inflate(bounds, -5, -4);
                if (focusBounds.Width > 2 && focusBounds.Height > 2)
                {
                    using (GraphicsPath focusPath = RoundedPathFactory.Create(focusBounds, Math.Max(1, radius - 2)))
                    using (Pen focusPen = new Pen(palette.Accent))
                    {
                        focusPen.DashStyle = DashStyle.Dot;
                        graphics.DrawPath(focusPen, focusPath);
                    }
                }
            }
        }

        private void DrawContent(Graphics graphics, RoundedUiPalette palette)
        {
            Rectangle content = ClientRectangle;
            content.X += Math.Max(3, Padding.Left);
            content.Y += Math.Max(2, Padding.Top);
            content.Width = Math.Max(1, content.Width - Math.Max(3, Padding.Left) - Math.Max(3, Padding.Right));
            content.Height = Math.Max(1, content.Height - Math.Max(2, Padding.Top) - Math.Max(2, Padding.Bottom));
            Color textColor = Enabled ? ForeColor : palette.DisabledText;
            Image image = Image;
            if (image == null)
            {
                DrawText(graphics, Text, content, textColor, TextAlign);
                return;
            }

            Size imageSize = image.Size;
            if (imageSize.Width > content.Width || imageSize.Height > content.Height)
            {
                double scale = Math.Min((double)content.Width / Math.Max(1, imageSize.Width),
                    (double)content.Height / Math.Max(1, imageSize.Height));
                imageSize = new Size(Math.Max(1, (int)Math.Round(image.Width * scale)),
                    Math.Max(1, (int)Math.Round(image.Height * scale)));
            }

            Rectangle imageBounds;
            Rectangle textBounds = content;
            if (!string.IsNullOrEmpty(Text) && TextImageRelation != TextImageRelation.Overlay)
            {
                Size textSize = TextRenderer.MeasureText(Text, Font, content.Size,
                    TextFormatFlags.NoPrefix | TextFormatFlags.EndEllipsis | TextFormatFlags.WordBreak);
                if (TextImageRelation == TextImageRelation.ImageAboveText
                    || TextImageRelation == TextImageRelation.TextAboveImage)
                {
                    int totalHeight = Math.Min(content.Height, imageSize.Height + 4 + textSize.Height);
                    int top = content.Top + Math.Max(0, (content.Height - totalHeight) / 2);
                    bool imageFirst = TextImageRelation == TextImageRelation.ImageAboveText;
                    imageBounds = new Rectangle(content.Left + (content.Width - imageSize.Width) / 2,
                        imageFirst ? top : top + totalHeight - imageSize.Height, imageSize.Width, imageSize.Height);
                    textBounds = new Rectangle(content.Left, imageFirst ? imageBounds.Bottom + 2 : top,
                        content.Width, Math.Max(1, totalHeight - imageSize.Height - 2));
                }
                else
                {
                    int totalWidth = Math.Min(content.Width, imageSize.Width + 6 + textSize.Width);
                    int left = content.Left + Math.Max(0, (content.Width - totalWidth) / 2);
                    bool imageFirst = TextImageRelation == TextImageRelation.ImageBeforeText;
                    imageBounds = new Rectangle(imageFirst ? left : left + totalWidth - imageSize.Width,
                        content.Top + (content.Height - imageSize.Height) / 2, imageSize.Width, imageSize.Height);
                    textBounds = new Rectangle(imageFirst ? imageBounds.Right + 6 : left,
                        content.Top, Math.Max(1, totalWidth - imageSize.Width - 6), content.Height);
                }
                graphics.DrawImage(image, imageBounds);
            }
            else
            {
                imageBounds = Align(imageSize, content, ImageAlign);
                graphics.DrawImage(image, imageBounds);
            }
            if (!string.IsNullOrEmpty(Text)) DrawText(graphics, Text, textBounds, textColor, TextAlign);
        }

        private void DrawText(Graphics graphics, string text, Rectangle bounds,
            Color color, ContentAlignment alignment)
        {
            if (string.IsNullOrEmpty(text) || bounds.Width <= 0 || bounds.Height <= 0) return;
            TextFormatFlags flags = TextFormatFlags.EndEllipsis;
            if (!UseMnemonic) flags |= TextFormatFlags.NoPrefix;
            else if (!ShowKeyboardCues) flags |= TextFormatFlags.HidePrefix;
            if (text.IndexOf('\n') >= 0 || text.IndexOf('\r') >= 0) flags |= TextFormatFlags.WordBreak;
            else flags |= TextFormatFlags.SingleLine;
            if (RightToLeft == RightToLeft.Yes) flags |= TextFormatFlags.RightToLeft;
            flags |= AlignmentFlags(alignment);
            TextRenderer.DrawText(graphics, text, Font, bounds, color, flags);
        }

        private static Rectangle Align(Size size, Rectangle bounds, ContentAlignment alignment)
        {
            int x = bounds.Left;
            int y = bounds.Top;
            if (alignment == ContentAlignment.TopCenter || alignment == ContentAlignment.MiddleCenter
                || alignment == ContentAlignment.BottomCenter) x += (bounds.Width - size.Width) / 2;
            else if (alignment == ContentAlignment.TopRight || alignment == ContentAlignment.MiddleRight
                || alignment == ContentAlignment.BottomRight) x += bounds.Width - size.Width;
            if (alignment == ContentAlignment.MiddleLeft || alignment == ContentAlignment.MiddleCenter
                || alignment == ContentAlignment.MiddleRight) y += (bounds.Height - size.Height) / 2;
            else if (alignment == ContentAlignment.BottomLeft || alignment == ContentAlignment.BottomCenter
                || alignment == ContentAlignment.BottomRight) y += bounds.Height - size.Height;
            return new Rectangle(x, y, size.Width, size.Height);
        }

        internal static TextFormatFlags AlignmentFlags(ContentAlignment alignment)
        {
            TextFormatFlags flags = TextFormatFlags.Default;
            if (alignment == ContentAlignment.TopCenter || alignment == ContentAlignment.MiddleCenter
                || alignment == ContentAlignment.BottomCenter) flags |= TextFormatFlags.HorizontalCenter;
            else if (alignment == ContentAlignment.TopRight || alignment == ContentAlignment.MiddleRight
                || alignment == ContentAlignment.BottomRight) flags |= TextFormatFlags.Right;
            else flags |= TextFormatFlags.Left;
            if (alignment == ContentAlignment.MiddleLeft || alignment == ContentAlignment.MiddleCenter
                || alignment == ContentAlignment.MiddleRight) flags |= TextFormatFlags.VerticalCenter;
            else if (alignment == ContentAlignment.BottomLeft || alignment == ContentAlignment.BottomCenter
                || alignment == ContentAlignment.BottomRight) flags |= TextFormatFlags.Bottom;
            else flags |= TextFormatFlags.Top;
            return flags;
        }

        private static Color ChooseColor(Color preferred, Color fallback, Color current)
        {
            return preferred.IsEmpty || preferred.A == 0 ? fallback : preferred;
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            RefreshRoundedGeometry();
        }

        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            RefreshRoundedGeometry();
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.KeyCode == Keys.Space || e.KeyCode == Keys.Enter)
            {
                _pressed = true;
                Invalidate();
            }
        }

        protected override void OnKeyUp(KeyEventArgs e)
        {
            base.OnKeyUp(e);
            if (e.KeyCode == Keys.Space || e.KeyCode == Keys.Enter)
            {
                _pressed = false;
                Invalidate();
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) _pathCache.Dispose();
            base.Dispose(disposing);
        }

        public void RefreshRoundedGeometry()
        {
            Invalidate();
            if (IsHandleCreated)
                RoundedWindowHelper.SetControlRegion(this,
                    CornerRadiusTokens.Enabled,
                    CornerRadiusTokens.Scale(this, RadiusDip));
        }
    }

    internal sealed class RoundedProgressBar : ProgressBar, IRoundedControl
    {
        private readonly RoundedPathCache _pathCache = new RoundedPathCache();
        private Color _fillColor = RoundedUiTheme.Current.Accent;
        private Color _trackColor = RoundedUiTheme.Current.ProgressTrack;
        private int _radiusDip = CornerRadiusTokens.ControlDip;

        public Color FillColor { get { return _fillColor; } set { _fillColor = value; Invalidate(); } }
        public Color TrackColor { get { return _trackColor; } set { _trackColor = value; Invalidate(); } }
        public int RadiusDip { get { return _radiusDip; } set { _radiusDip = Math.Max(0, value); RefreshRoundedGeometry(); } }
        public new ProgressBarStyle Style
        {
            get { return base.Style; }
            set
            {
                if (base.Style == value) return;
                base.Style = value;
                UpdatePaintMode();
            }
        }

        public RoundedProgressBar()
        {
            if (CornerRadiusTokens.Enabled && Style != ProgressBarStyle.Marquee)
                SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint
                    | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
        }

        protected override void OnStyleChanged(EventArgs e)
        {
            base.OnStyleChanged(e);
            UpdatePaintMode();
        }

        private void UpdatePaintMode()
        {
            bool customPaint = CornerRadiusTokens.Enabled && base.Style != ProgressBarStyle.Marquee;
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint
                | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, customPaint);
            if (IsHandleCreated) UpdateStyles();
            RefreshRoundedGeometry();
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled) { base.OnPaintBackground(e); return; }
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            using (SolidBrush brush = new SolidBrush(parentColor)) e.Graphics.FillRectangle(brush, ClientRectangle);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (!CornerRadiusTokens.Enabled || Style == ProgressBarStyle.Marquee) return;
            Rectangle bounds = ClientRectangle;
            bounds.Inflate(-1, -2);
            if (bounds.Width < 2 || bounds.Height < 2) return;
            int radius = CornerRadiusTokens.Scale(this, RadiusDip);
            GraphicsPath track = _pathCache.Get(bounds, radius);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            e.Graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;
            using (SolidBrush brush = new SolidBrush(TrackColor)) e.Graphics.FillPath(brush, track);

            int range = Math.Max(1, Maximum - Minimum);
            int value = Math.Max(Minimum, Math.Min(Maximum, Value));
            int width = (int)Math.Round((double)(value - Minimum) / range * bounds.Width);
            if (width <= 0) return;
            Rectangle valueBounds = new Rectangle(bounds.Left, bounds.Top, Math.Min(bounds.Width, width), bounds.Height);
            GraphicsState state = e.Graphics.Save();
            try
            {
                e.Graphics.SetClip(track, CombineMode.Intersect);
                using (GraphicsPath valuePath = RoundedPathFactory.Create(valueBounds, radius))
                using (SolidBrush brush = new SolidBrush(FillColor)) e.Graphics.FillPath(brush, valuePath);
            }
            finally { e.Graphics.Restore(state); }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            RefreshRoundedGeometry();
        }

        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            RefreshRoundedGeometry();
        }

        public void RefreshRoundedGeometry()
        {
            Invalidate();
            if (IsHandleCreated)
                RoundedWindowHelper.SetControlRegion(this,
                    CornerRadiusTokens.Enabled,
                    CornerRadiusTokens.Scale(this, RadiusDip));
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) _pathCache.Dispose();
            base.Dispose(disposing);
        }
    }

    internal sealed class RoundedCheckBox : CheckBox, IRoundedControl
    {
        private bool _hovered;
        private bool _pressed;

        public RoundedCheckBox()
        {
            FlatStyle = FlatStyle.Flat;
            UseVisualStyleBackColor = false;
            if (CornerRadiusTokens.Enabled)
            {
                SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint
                    | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true);
                // ButtonBase sets Opaque, which skips OnPaintBackground. Clear it so each
                // repaint erases the previous glyphs and caption before our custom paint.
                SetStyle(ControlStyles.Opaque, false);
            }
            MouseEnter += delegate { _hovered = true; Invalidate(); };
            MouseLeave += delegate { _hovered = false; _pressed = false; Invalidate(); };
            MouseDown += delegate { _pressed = true; Invalidate(); };
            MouseUp += delegate { _pressed = false; Invalidate(); };
            GotFocus += delegate { Invalidate(); };
            LostFocus += delegate { _pressed = false; Invalidate(); };
            CheckedChanged += delegate { Invalidate(); };
            EnabledChanged += delegate { if (!Enabled) _pressed = false; Invalidate(); };
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.KeyCode == Keys.Space)
            {
                _pressed = true;
                Invalidate();
            }
        }

        protected override void OnKeyUp(KeyEventArgs e)
        {
            base.OnKeyUp(e);
            if (e.KeyCode == Keys.Space)
            {
                _pressed = false;
                Invalidate();
            }
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled) { base.OnPaintBackground(e); return; }
            if (BackColor.A < 255)
            {
                base.OnPaintBackground(e);
                return;
            }
            using (SolidBrush brush = new SolidBrush(BackColor)) e.Graphics.FillRectangle(brush, ClientRectangle);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled)
            {
                base.OnPaint(e);
                return;
            }

            // The base CheckBox painter draws its own glyph and caption. This control
            // paints both itself, so calling base here would render every label twice.
            Graphics graphics = e.Graphics;
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            graphics.PixelOffsetMode = PixelOffsetMode.HighQuality;
            RoundedUiPalette palette = RoundedUiTheme.Current;
            int glyph = Math.Max(12, CornerRadiusTokens.Scale(this, 16));
            Rectangle indicator = GetIndicatorBounds(glyph);
            int radius = Math.Max(1, CornerRadiusTokens.Scale(this, CornerRadiusTokens.ControlDip));
            Color indicatorFill = !Enabled ? palette.DisabledSurface
                : (CheckState == CheckState.Checked ? palette.Accent
                    : (_pressed ? palette.AccentTint : BackColor));
            Color indicatorBorder = Enabled && (_hovered || CheckState == CheckState.Checked)
                ? palette.Accent : palette.Border;
            using (GraphicsPath path = RoundedPathFactory.Create(indicator, radius))
            using (SolidBrush brush = new SolidBrush(indicatorFill))
            using (Pen pen = new Pen(indicatorBorder, 1f))
            {
                graphics.FillPath(brush, path);
                graphics.DrawPath(pen, path);
            }

            if (CheckState == CheckState.Checked)
            {
                using (Pen checkPen = new Pen(Enabled ? palette.AccentOn : palette.DisabledText,
                    Math.Max(1.5f, CornerRadiusTokens.Scale(this, 2))))
                {
                    checkPen.StartCap = LineCap.Round;
                    checkPen.EndCap = LineCap.Round;
                    checkPen.LineJoin = LineJoin.Round;
                    Point first = new Point(indicator.Left + indicator.Width / 4, indicator.Top + indicator.Height / 2);
                    Point middle = new Point(indicator.Left + indicator.Width * 2 / 5, indicator.Top + indicator.Height * 3 / 4);
                    Point last = new Point(indicator.Left + indicator.Width * 3 / 4, indicator.Top + indicator.Height / 4);
                    graphics.DrawLines(checkPen, new Point[] { first, middle, last });
                }
            }
            else if (CheckState == CheckState.Indeterminate)
            {
                Rectangle dash = Rectangle.Inflate(indicator, -indicator.Width / 4, -indicator.Height / 3);
                using (SolidBrush brush = new SolidBrush(palette.Accent)) graphics.FillRectangle(brush, dash);
            }

            Rectangle textBounds = GetTextBounds(indicator);
            Color textColor = Enabled ? palette.TextPrimary : palette.DisabledText;
            if (!string.IsNullOrEmpty(Text))
            {
                TextFormatFlags flags = TextFormatFlags.SingleLine | TextFormatFlags.VerticalCenter;
                if (!UseMnemonic) flags |= TextFormatFlags.NoPrefix;
                else if (!ShowKeyboardCues) flags |= TextFormatFlags.HidePrefix;
                if (RightToLeft == RightToLeft.Yes) flags |= TextFormatFlags.RightToLeft;
                flags |= RoundedButton.AlignmentFlags(TextAlign);
                TextRenderer.DrawText(graphics, Text, Font, textBounds, textColor, flags);
            }
            if (Focused && ShowFocusCues)
            {
                Rectangle focus = Rectangle.Inflate(ClientRectangle, -1, -1);
                ControlPaint.DrawFocusRectangle(graphics, focus, textColor, BackColor);
            }
        }

        private Rectangle GetIndicatorBounds(int size)
        {
            ContentAlignment alignment = CheckAlign;
            if (RightToLeft == RightToLeft.Yes)
            {
                if (alignment == ContentAlignment.TopLeft) alignment = ContentAlignment.TopRight;
                else if (alignment == ContentAlignment.MiddleLeft) alignment = ContentAlignment.MiddleRight;
                else if (alignment == ContentAlignment.BottomLeft) alignment = ContentAlignment.BottomRight;
                else if (alignment == ContentAlignment.TopRight) alignment = ContentAlignment.TopLeft;
                else if (alignment == ContentAlignment.MiddleRight) alignment = ContentAlignment.MiddleLeft;
                else if (alignment == ContentAlignment.BottomRight) alignment = ContentAlignment.BottomLeft;
            }

            int x = Padding.Left;
            if (alignment == ContentAlignment.TopCenter || alignment == ContentAlignment.MiddleCenter
                || alignment == ContentAlignment.BottomCenter)
                x = Math.Max(0, (Width - size) / 2);
            else if (alignment == ContentAlignment.TopRight || alignment == ContentAlignment.MiddleRight
                || alignment == ContentAlignment.BottomRight)
                x = Math.Max(0, Width - size - Padding.Right);

            int y = Math.Max(Padding.Top, (Height - size) / 2);
            if (alignment == ContentAlignment.TopLeft || alignment == ContentAlignment.TopCenter
                || alignment == ContentAlignment.TopRight) y = Padding.Top;
            else if (alignment == ContentAlignment.BottomLeft || alignment == ContentAlignment.BottomCenter
                || alignment == ContentAlignment.BottomRight) y = Math.Max(0, Height - size - Padding.Bottom);
            return new Rectangle(x, y, Math.Min(size, Math.Max(1, Width - x)), Math.Min(size, Math.Max(1, Height - y)));
        }

        private Rectangle GetTextBounds(Rectangle indicator)
        {
            Rectangle text = ClientRectangle;
            if (RightToLeft == RightToLeft.Yes)
                text.Width = Math.Max(1, indicator.Left - text.Left - 6);
            else
            {
                text.X = indicator.Right + 6;
                text.Width = Math.Max(1, ClientRectangle.Right - text.X - Padding.Right);
            }
            return text;
        }

        public void RefreshRoundedGeometry() { Invalidate(); }
    }

    internal sealed class RoundedInputPanel : Panel, IRoundedControl
    {
        private readonly RoundedPathCache _pathCache = new RoundedPathCache();
        private bool _containsFocus;
        private bool _hovered;
        private int _radiusDip = CornerRadiusTokens.ControlDip;
        private Color _borderColor = RoundedUiTheme.Current.Border;

        public int RadiusDip { get { return _radiusDip; } set { _radiusDip = Math.Max(0, value); Invalidate(); } }
        public Color BorderColor { get { return _borderColor; } set { _borderColor = value; Invalidate(); } }

        public RoundedInputPanel()
        {
            TabStop = false;
            AccessibleRole = AccessibleRole.None;
            DoubleBuffered = true;
            SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer
                | ControlStyles.ResizeRedraw, true);
            MouseEnter += delegate { _hovered = true; Invalidate(); };
            MouseLeave += delegate { _hovered = false; Invalidate(); };
            ControlAdded += delegate(object sender, ControlEventArgs e)
            {
                if (e.Control == null) return;
                e.Control.GotFocus += delegate { _containsFocus = true; Invalidate(); };
                e.Control.LostFocus += delegate { _containsFocus = false; Invalidate(); };
                e.Control.MouseEnter += delegate { _hovered = true; Invalidate(); };
                e.Control.MouseLeave += delegate { _hovered = false; Invalidate(); };
                e.Control.VisibleChanged += delegate { Invalidate(); };
                e.Control.EnabledChanged += delegate { Invalidate(); };
            };
        }

        private bool HasVisibleInput()
        {
            return Controls.Count > 0 && Controls[0] != null && Controls[0].Visible;
        }

        protected override void OnPaintBackground(PaintEventArgs e)
        {
            if (!CornerRadiusTokens.Enabled) { base.OnPaintBackground(e); return; }
            Color parentColor = Parent != null ? Parent.BackColor : SystemColors.Control;
            using (SolidBrush parentBrush = new SolidBrush(parentColor)) e.Graphics.FillRectangle(parentBrush, ClientRectangle);
            if (!HasVisibleInput()) return;
            int radius = CornerRadiusTokens.Scale(this, RadiusDip);
            Rectangle bounds = ClientRectangle;
            bounds.Width = Math.Max(1, bounds.Width - 1);
            bounds.Height = Math.Max(1, bounds.Height - 1);
            GraphicsPath path = _pathCache.Get(bounds, radius);
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (SolidBrush brush = new SolidBrush(BackColor)) e.Graphics.FillPath(brush, path);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            if (!CornerRadiusTokens.Enabled || !HasVisibleInput()) return;
            int radius = CornerRadiusTokens.Scale(this, RadiusDip);
            Color border = _containsFocus ? RoundedUiTheme.Current.Accent
                : (_hovered ? RoundedUiTheme.Current.AccentHover : BorderColor);
            Rectangle bounds = ClientRectangle;
            bounds.Width = Math.Max(1, bounds.Width - 1);
            bounds.Height = Math.Max(1, bounds.Height - 1);
            using (GraphicsPath path = RoundedPathFactory.Create(bounds, radius))
            using (Pen pen = new Pen(border, 1f))
            {
                e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                e.Graphics.DrawPath(pen, path);
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            RefreshRoundedGeometry();
        }

        protected override void OnSizeChanged(EventArgs e)
        {
            base.OnSizeChanged(e);
            RefreshRoundedGeometry();
        }

        public void RefreshRoundedGeometry() { Invalidate(); }

        protected override void Dispose(bool disposing)
        {
            if (disposing) _pathCache.Dispose();
            base.Dispose(disposing);
        }
    }

    internal static class RoundedInputInstaller
    {
        public static void Apply(Control root)
        {
            if (root == null || !CornerRadiusTokens.Enabled) return;
            Control[] children = new Control[root.Controls.Count];
            root.Controls.CopyTo(children, 0);
            for (int i = 0; i < children.Length; i++)
            {
                Control child = children[i];
                if (child == null || child.IsDisposed) continue;
                if (child is RoundedInputPanel) continue;
                if (IsInput(child) && !IsHostedMultilineOutput(child))
                {
                    Wrap(child);
                    continue;
                }
                Apply(child);
            }
        }

        private static bool IsInput(Control control)
        {
            return control is TextBoxBase || control is ComboBox || control is NumericUpDown
                || control is DateTimePicker;
        }

        private static bool IsHostedMultilineOutput(Control control)
        {
            TextBoxBase textBox = control as TextBoxBase;
            return textBox != null && textBox.Multiline && control.Parent is RoundedPanel;
        }

        private static void Wrap(Control control)
        {
            Control owner = control.Parent;
            if (owner == null || control.IsDisposed) return;
            int childIndex = owner.Controls.GetChildIndex(control);
            Rectangle bounds = control.Bounds;
            AnchorStyles anchor = control.Anchor;
            DockStyle dock = control.Dock;
            Padding margin = control.Margin;
            int tabIndex = control.TabIndex;

            RoundedInputPanel shell = new RoundedInputPanel();
            shell.BackColor = RoundedUiTheme.Current.InputSurface;
            shell.BorderColor = RoundedUiTheme.Current.Border;
            shell.Margin = margin;
            shell.TabIndex = tabIndex;
            shell.Bounds = bounds;
            if (dock != DockStyle.None) shell.Dock = dock;
            else shell.Anchor = anchor;
            shell.Padding = new Padding(4, 1, 4, 1);

            TextBoxBase textBox = control as TextBoxBase;
            if (textBox != null) textBox.BorderStyle = BorderStyle.None;
            NumericUpDown numeric = control as NumericUpDown;
            if (numeric != null) numeric.BorderStyle = BorderStyle.None;
            ComboBox combo = control as ComboBox;
            if (combo != null) combo.FlatStyle = FlatStyle.Flat;
            control.BackColor = RoundedUiTheme.Current.InputSurface;
            shell.SuspendLayout();
            owner.SuspendLayout();
            try
            {
                owner.Controls.Remove(control);
                shell.Controls.Add(control);
                control.Dock = DockStyle.Fill;
                control.Margin = Padding.Empty;
                control.TabIndex = 0;
                owner.Controls.Add(shell);
                owner.Controls.SetChildIndex(shell, Math.Min(childIndex, owner.Controls.Count - 1));

                bool syncingVisibility = false;
                EventHandler syncVisibility = delegate
                {
                    if (syncingVisibility || shell.IsDisposed || owner.IsDisposed || !owner.Visible) return;
                    syncingVisibility = true;
                    try
                    {
                        if (!shell.Visible) shell.Visible = true;
                        shell.Visible = control.Visible;
                    }
                    finally { syncingVisibility = false; }
                };
                bool syncingEnabled = false;
                EventHandler syncEnabled = delegate
                {
                    if (syncingEnabled || shell.IsDisposed || owner.IsDisposed || !owner.Enabled) return;
                    syncingEnabled = true;
                    try
                    {
                        if (!shell.Enabled) shell.Enabled = true;
                        shell.Enabled = control.Enabled;
                    }
                    finally { syncingEnabled = false; }
                };
                control.VisibleChanged += syncVisibility;
                owner.VisibleChanged += syncVisibility;
                control.EnabledChanged += syncEnabled;
                owner.EnabledChanged += syncEnabled;
                shell.Disposed += delegate
                {
                    control.VisibleChanged -= syncVisibility;
                    owner.VisibleChanged -= syncVisibility;
                    control.EnabledChanged -= syncEnabled;
                    owner.EnabledChanged -= syncEnabled;
                };
            }
            finally
            {
                shell.ResumeLayout(false);
                owner.ResumeLayout(false);
            }
        }
    }

    internal static class RoundedControlStyler
    {
        public static void RefreshRoundedGeometry(Control root)
        {
            if (root == null || root.IsDisposed) return;
            IRoundedControl rounded = root as IRoundedControl;
            if (rounded != null) rounded.RefreshRoundedGeometry();
            for (int i = 0; i < root.Controls.Count; i++)
                RefreshRoundedGeometry(root.Controls[i]);
        }
    }
}
