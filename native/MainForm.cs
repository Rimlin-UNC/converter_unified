using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace ConverterUnified
{
    internal sealed class MainForm : Form
    {
        // Palette is shared with rounded controls and follows the saved mode or Windows preferences.
        private Color _bg { get { return RoundedUiTheme.Current.WindowBackground; } }
        private Color _surface { get { return RoundedUiTheme.Current.Surface; } }
        private Color _surfaceAlt { get { return RoundedUiTheme.Current.InputSurface; } }
        private Color _accent { get { return RoundedUiTheme.Current.Accent; } }
        private Color _accentDark { get { return RoundedUiTheme.Current.AccentHover; } }
        private Color _accentTint { get { return RoundedUiTheme.Current.AccentTint; } }
        private Color _accentBorder { get { return RoundedUiTheme.Current.AccentBorder; } }
        private Color _border { get { return RoundedUiTheme.Current.Border; } }
        private Color _textPrimary { get { return RoundedUiTheme.Current.TextPrimary; } }
        private Color _textMuted { get { return RoundedUiTheme.Current.TextMuted; } }
        private Color _warnBg { get { return RoundedUiTheme.Current.WarningBackground; } }
        private Color _warnBorder { get { return RoundedUiTheme.Current.WarningBorder; } }
        private Color _warnText { get { return RoundedUiTheme.Current.WarningText; } }
        private Color _accentOn { get { return RoundedUiTheme.Current.AccentOn; } }
        private Color _okColor { get { return RoundedUiTheme.Current.Success; } }
        private Color _errColor { get { return RoundedUiTheme.Current.Error; } }
        private Color _skipColor { get { return RoundedUiTheme.Current.Skip; } }

        private readonly List<FileItem> _items = new List<FileItem>();
        private readonly HashSet<string> _pathSet = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        private readonly object _assessmentLock = new object();
        private readonly Dictionary<string, ListViewItem> _lviByPath = new Dictionary<string, ListViewItem>(StringComparer.OrdinalIgnoreCase);

        // Потокобезопасные очереди для батч-обновления UI при 300–1000+ файлах
        private readonly object _uiQueueLock = new object();
        private readonly List<string> _pendingLogs = new List<string>();
        private readonly Dictionary<string, string> _pendingStatuses = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        private bool _hasPendingProgress;
        private int _pendingProgCur;
        private int _pendingProgTotal;
        private string _pendingProgLabel;
        private System.Windows.Forms.Timer _uiFlushTimer;

        private bool _suppressItemCheck;
        private bool _suppressPresetEvent;
        private bool _isRunning;
        private bool _isPaused;
        private string _currentMode = "word"; // По умолчанию: Word -> PDF (со сканом)
        private string _suggestedMode;
        private string _lastOutputDir;
        private BatchStats _lastStats;
        private ManualResetEvent _cancelEvent;
        private ManualResetEvent _pauseEvent;
        private Thread _workerThread;

        private readonly Dictionary<string, Button> _modeButtons = new Dictionary<string, Button>();
        private Image _logoImage;
        private Panel _logoWrap;
        private PictureBox _picLogo;
        private bool _logoHovered;
        private Label _lblSubtitle;
        private Label _lblBrandHeader;
        private Label _lblFooterCopy;
        private LinkLabel _lnkFooterSite;
        private Label _lblCounters;
        private Label _lblEstHeadline;
        private Label _lblEstDetail;
        private Label _lblEstInline;
        private RoundedCard _estCard;
        private RoundedPanel _bannerPanel;
        private Label _lblBannerText;
        private Button _btnBannerSwitch;
        private ListView _listView;
        private Button _btnAddFiles;
        private Button _btnAddFolder;
        private Button _btnMoveUp;
        private Button _btnMoveDown;
        private Button _btnCheckAll;
        private Button _btnUncheckAll;
        private Button _btnRemoveSelected;
        private Button _btnClearAll;

        // Панель параметров
        private FlowLayoutPanel _settingsHost;
        private GroupBox _grpWord;
        private RadioButton _rbWordScan;
        private RadioButton _rbWordSimple;
        private RadioButton _rbWordMerge;
        private RadioButton _rbWordMergeScan;
        private TextBox _txtMergeName;
        private Label _lblMergeName;

        private GroupBox _grpScan;
        private ComboBox _cbPreset;
        private NumericUpDown _numDpi;
        private NumericUpDown _numQuality;
        private NumericUpDown _numIntensity;
        private NumericUpDown _numRotate;
        private CheckBox _chkGrayscale;
        private TextBox _txtStamp;

        private GroupBox _grpPdfRange;
        private TextBox _txtPages;
        private Label _lblSplitEvery;
        private NumericUpDown _numSplitEvery;
        private Label _lblMergePdfName;
        private TextBox _txtMergePdfName;

        private GroupBox _grpImage;
        private Label _lblImageFormat;
        private ComboBox _cbImageFormat;
        private NumericUpDown _numImageQuality;
        private Label _lblImageResizeMode;
        private ComboBox _cbImageResizeMode;
        private NumericUpDown _numImageResizeValue;
        private Label _lblImageNameTemplate;
        private TextBox _txtImageNameTemplate;
        private Label _lblImageStartNumber;
        private NumericUpDown _numImageStartNumber;
        private Label _lblImageWatermark;
        private TextBox _txtImageWatermark;
        private Label _lblImageWmPos;
        private ComboBox _cbImageWatermarkPos;
        private Label _lblImageWmOpacity;
        private NumericUpDown _numImageWatermarkOpacity;
        private Label _lblImageHint;

        private GroupBox _grpMd;
        private TextBox _txtOcrLang;
        private NumericUpDown _numOcrDpi;
        private CheckBox _chkForceOcr;
        private Label _lblTessHint;

        private GroupBox _grpCommon;
        private TextBox _txtOutputDir;
        private Button _btnBrowseOut;
        private NumericUpDown _numThreads;
        private CheckBox _chkKeepTree;
        private CheckBox _chkNoOverwrite;
        private CheckBox _chkUseCache;
        private CheckBox _chkRecursive;

        // Нижняя панель
        private Button _btnRun;
        private Button _btnPause;
        private Button _btnStop;
        private Button _btnRetryFailed;
        private Button _btnExportCsv;
        private Button _btnOpenOut;
        private Button _btnSendTo;
        private ToolTip _headerTip;
        private ToolTip _estimateTip;
        private Button _btnCheckEnv;
        private Button _btnGuide;
        private Button _btnAbout;
        private Button _btnUpdate;
        private RoundedCheckBox _chkDarkTheme;
        private bool _updatingThemeToggle;
        private RoundedProgressBar _progress;
        private Label _lblProgress;
        private TextBox _logBox;

        private const int MaxLogChars = 160000;

        public MainForm(IList<string> initialPaths)
        {
            RuntimeProfile.RequireValid();
            UserSettings savedSettings = UserSettings.LoadSafe();
            RoundedUiTheme.SetMode(savedSettings.ThemeMode);

            Text = string.Format("{0} v{1} — {2}",
                AppConstants.AppName, AppConstants.Version, RuntimeProfile.OwnerName);
            AutoScaleDimensions = new SizeF(96F, 96F);
            AutoScaleMode = AutoScaleMode.Dpi;
            Rectangle workArea = Screen.PrimaryScreen != null
                ? Screen.PrimaryScreen.WorkingArea : new Rectangle(0, 0, 1280, 800);
            int workWidthDip = CornerRadiusTokens.ToDip(null, workArea.Width);
            int workHeightDip = CornerRadiusTokens.ToDip(null, workArea.Height);
            int minWidth = Math.Min(940, Math.Max(760, workWidthDip - 24));
            int minHeight = Math.Min(620, Math.Max(520, workHeightDip - 24));
            MinimumSize = new Size(minWidth, minHeight);
            // The ten mode buttons need about 1,304 logical pixels including margins.
            // Start wider so the two image actions are visible on normal desktop screens;
            // keep the window inside the working area on smaller displays.
            Size = new Size(
                Math.Min(1360, Math.Max(minWidth, workWidthDip - 12)),
                Math.Min(860, Math.Max(minHeight, workHeightDip - 72)));
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = _bg;
            ForeColor = _textPrimary;
            Font = new Font("Segoe UI", 9.0f, FontStyle.Regular);
            AllowDrop = true;
            KeyPreview = true;

            try
            {
                Icon exeIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                if (exeIcon != null) Icon = exeIcon;
            }
            catch
            {
            }

            BuildUi();
            RoundedUiTheme.Attach(this);
            RoundedUiTheme.Changed += OnRoundedThemeChanged;
            Disposed += OnMainFormDisposed;
            RoundedWindowHelper.Attach(this);
            RoundedInputInstaller.Apply(this);
            SetupUiTimer();
            LoadSavedSettings(savedSettings);
            UpdateThemeToggle();
            UpdateSendToButtonState();
            UpdateSizeEstimate();

            DragEnter += OnDragEnterFiles;
            DragDrop += OnDragDropFiles;
            KeyDown += OnFormKeyDown;
            FormClosing += OnFormClosingHandler;

            SetMode(_currentMode, false);

            if (initialPaths != null && initialPaths.Count > 0)
            {
                AddInputPaths(initialPaths, _chkRecursive.Checked);
            }
            else
            {
                AppendLogLine(string.Format("{0} v{1} готов к работе. Разработчик: {2} ({3}, {4}).",
                    AppConstants.AppName, AppConstants.Version,
                    RuntimeProfile.OwnerName, RuntimeProfile.SiteUrl, RuntimeProfile.ReleaseYear));
                AppendLogLine("По умолчанию: Word -> PDF (со сканом). Поддерживаются пакеты 300–1000+ документов и многостраничные PDF (~O(1) ОЗУ).");
            }
        }

        public bool VerifyBrandPresence()
        {
            if (!RuntimeProfile.EnsureVerified()) return false;
            string owner = RuntimeProfile.OwnerName;
            string url = RuntimeProfile.SiteUrl;
            string year = RuntimeProfile.ReleaseYear;
            if (_lblBrandHeader == null || _lblBrandHeader.Text.IndexOf(owner, StringComparison.Ordinal) < 0) return false;
            if (_lblFooterCopy == null || _lblFooterCopy.Text.IndexOf(owner, StringComparison.Ordinal) < 0) return false;
            if (_lblFooterCopy.Text.IndexOf(year, StringComparison.Ordinal) < 0) return false;
            if (_lnkFooterSite == null || _lnkFooterSite.Text.IndexOf(url, StringComparison.Ordinal) < 0) return false;
            if (_picLogo == null || _picLogo.Image == null) return false;
            if (_lblEstHeadline == null || string.IsNullOrWhiteSpace(_lblEstHeadline.Text)) return false;
            if (_btnSendTo == null || string.IsNullOrWhiteSpace(_btnSendTo.Text)) return false;
            if (_btnGuide == null || string.IsNullOrWhiteSpace(_btnGuide.Text)) return false;
            return true;
        }

        internal bool VerifyThemeColorsForSmokeTest()
        {
            RoundedUiPalette palette = RoundedUiTheme.Current;
            Button activeMode;
            Button idleMode = null;
            if (!_modeButtons.TryGetValue(_currentMode, out activeMode)) return false;
            foreach (KeyValuePair<string, Button> item in _modeButtons)
            {
                if (item.Key != _currentMode)
                {
                    idleMode = item.Value;
                    break;
                }
            }

            return idleMode != null
                && BackColor.ToArgb() == palette.WindowBackground.ToArgb()
                && _lblSubtitle != null && _lblSubtitle.ForeColor.ToArgb() == palette.TextMuted.ToArgb()
                && _logBox != null && _logBox.BackColor.ToArgb() == palette.InputSurface.ToArgb()
                && _logBox.ForeColor.ToArgb() == palette.TextPrimary.ToArgb()
                && _listView != null && _listView.BackColor.ToArgb() == palette.Surface.ToArgb()
                && _listView.ForeColor.ToArgb() == palette.TextPrimary.ToArgb()
                && _grpImage != null && _grpImage.ForeColor.ToArgb() == palette.TextPrimary.ToArgb()
                && _chkDarkTheme != null && _chkDarkTheme.ForeColor.ToArgb() == palette.TextPrimary.ToArgb()
                && _btnRun != null && _btnRun.BackColor.ToArgb() == palette.Accent.ToArgb()
                && _btnRun.ForeColor.ToArgb() == palette.AccentOn.ToArgb()
                && activeMode.BackColor.ToArgb() == palette.Accent.ToArgb()
                && activeMode.ForeColor.ToArgb() == palette.AccentOn.ToArgb()
                && idleMode.BackColor.ToArgb() == palette.Surface.ToArgb()
                && idleMode.ForeColor.ToArgb() == palette.TextPrimary.ToArgb()
                && _progress != null && _progress.TrackColor.ToArgb() == palette.ProgressTrack.ToArgb();
        }

        private static Image LoadBrandLogoImage()
        {
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                using (Stream res = asm.GetManifestResourceStream("brand_logo.png"))
                {
                    if (res != null)
                    {
                        using (MemoryStream ms = new MemoryStream())
                        {
                            res.CopyTo(ms);
                            ms.Position = 0;
                            using (Image tmp = Image.FromStream(ms))
                            {
                                return new Bitmap(tmp);
                            }
                        }
                    }
                }
            }
            catch
            {
            }
            try
            {
                string exeDir = Path.GetDirectoryName(Application.ExecutablePath) ?? string.Empty;
                string[] candidates = new string[]
                {
                    Path.Combine(exeDir, "assets", "brand_logo.png"),
                    Path.Combine(exeDir, "brand_logo.png")
                };
                for (int i = 0; i < candidates.Length; i++)
                {
                    if (File.Exists(candidates[i]))
                    {
                        byte[] data = File.ReadAllBytes(candidates[i]);
                        using (MemoryStream ms = new MemoryStream(data))
                        using (Image tmp = Image.FromStream(ms))
                        {
                            return new Bitmap(tmp);
                        }
                    }
                }
            }
            catch
            {
            }
            return null;
        }

        private void SetupUiTimer()
        {
            _uiFlushTimer = new System.Windows.Forms.Timer();
            _uiFlushTimer.Interval = 60;
            _uiFlushTimer.Tick += delegate { FlushUiQueues(); };
            _uiFlushTimer.Start();
        }

        private void FlushUiQueues()
        {
            List<string> logsCopy = null;
            Dictionary<string, string> statusCopy = null;
            bool progChanged = false;
            int progCur = 0;
            int progTotal = 0;
            string progLabel = null;

            lock (_uiQueueLock)
            {
                if (_pendingLogs.Count > 0)
                {
                    logsCopy = new List<string>(_pendingLogs);
                    _pendingLogs.Clear();
                }
                if (_pendingStatuses.Count > 0)
                {
                    statusCopy = new Dictionary<string, string>(_pendingStatuses, StringComparer.OrdinalIgnoreCase);
                    _pendingStatuses.Clear();
                }
                if (_hasPendingProgress)
                {
                    progChanged = true;
                    progCur = _pendingProgCur;
                    progTotal = _pendingProgTotal;
                    progLabel = _pendingProgLabel;
                    _hasPendingProgress = false;
                }
            }

            if (statusCopy != null && _listView != null && !_listView.IsDisposed)
            {
                _listView.BeginUpdate();
                try
                {
                    foreach (KeyValuePair<string, string> kv in statusCopy)
                    {
                        ListViewItem lvi;
                        if (_lviByPath.TryGetValue(kv.Key, out lvi))
                        {
                            FileItem fi = lvi.Tag as FileItem;
                            if (fi != null) fi.Status = kv.Value;
                            lvi.SubItems[3].Text = kv.Value;
                            ApplyStatusColor(lvi, kv.Value);
                        }
                    }
                }
                finally
                {
                    _listView.EndUpdate();
                }
            }

            if (progChanged && _progress != null && !_progress.IsDisposed)
            {
                _progress.Maximum = Math.Max(1, progTotal);
                _progress.Value = Math.Max(0, Math.Min(_progress.Maximum, progCur));
                _lblProgress.Text = string.Format("{0}/{1} — {2}", progCur, progTotal, progLabel ?? string.Empty);
            }

            if (logsCopy != null && _logBox != null && !_logBox.IsDisposed)
            {
                StringBuilder sb = new StringBuilder();
                for (int i = 0; i < logsCopy.Count; i++)
                {
                    sb.AppendLine(logsCopy[i]);
                }
                string toAdd = sb.ToString();
                if (_logBox.TextLength + toAdd.Length > MaxLogChars)
                {
                    string existing = _logBox.Text;
                    int keepFrom = Math.Max(0, existing.Length - (MaxLogChars / 2));
                    int nl = existing.IndexOf('\n', keepFrom);
                    if (nl >= 0 && nl + 1 < existing.Length) keepFrom = nl + 1;
                    _logBox.Text = "[... старые строки журнала усечены для экономии памяти ...]\r\n" +
                        existing.Substring(keepFrom) + toAdd;
                    _logBox.SelectionStart = _logBox.TextLength;
                    _logBox.ScrollToCaret();
                }
                else
                {
                    _logBox.AppendText(toAdd);
                }
            }
        }

        private void ApplyStatusColor(ListViewItem lvi, string status)
        {
            if (status == "Готово" || status == "Из кэша") lvi.ForeColor = _okColor;
            else if (status == "Ошибка") lvi.ForeColor = _errColor;
            else if (status == "Не подходит" || status == "Пропущен" || status == "Отменено") lvi.ForeColor = _skipColor;
            else if (status.StartsWith("Стр.", StringComparison.Ordinal) || status == "Обработка..." || status == "Экспорт...") lvi.ForeColor = _accentDark;
            else lvi.ForeColor = _textPrimary;
        }

        private void BuildUi()
        {
            // 1. Шапка с кликабельным логотипом разработчика
            RoundedPanel header = new RoundedPanel();
            header.Dock = DockStyle.Top;
            header.Height = 84;
            header.Width = 1090;
            header.BackColor = _surface;
            header.BorderThickness = 0;
            header.Padding = new Padding(16, 8, 16, 8);
            header.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(_border))
                {
                    e.Graphics.DrawLine(p, 0, header.Height - 1, header.Width, header.Height - 1);
                }
            };

            _logoImage = LoadBrandLogoImage();
            int titleLeft = 16;
            _headerTip = new ToolTip();
            ToolTip headerTip = _headerTip;
            if (_logoImage != null)
            {
                _logoWrap = new RoundedPanel();
                RoundedPanel logoSurface = _logoWrap as RoundedPanel;
                if (logoSurface != null)
                {
                    logoSurface.RadiusDip = CornerRadiusTokens.ControlDip;
                    logoSurface.HitTestRounded = true;
                    logoSurface.BorderColor = _border;
                    logoSurface.BorderThickness = 1;
                }
                _logoWrap.Location = new Point(16, 15);
                _logoWrap.Size = new Size(64, 52);
                _logoWrap.BackColor = _surface;
                _logoWrap.Padding = new Padding(6);
                _logoWrap.Cursor = Cursors.Hand;
                _logoWrap.MouseEnter += delegate
                {
                    _logoHovered = true;
                    if (logoSurface != null) logoSurface.BorderColor = _accent;
                };
                _logoWrap.MouseLeave += delegate
                {
                    _logoHovered = false;
                    if (logoSurface != null) logoSurface.BorderColor = _border;
                };

                _picLogo = new PictureBox();
                _picLogo.Dock = DockStyle.Fill;
                _picLogo.Image = _logoImage;
                _picLogo.SizeMode = PictureBoxSizeMode.Zoom;
                _picLogo.BackColor = _surface;
                _picLogo.Cursor = Cursors.Hand;
                _picLogo.Click += delegate { OpenWebsite(); };
                _logoWrap.Click += delegate { OpenWebsite(); };
                _picLogo.MouseEnter += delegate
                {
                    _logoHovered = true;
                    if (logoSurface != null) logoSurface.BorderColor = _accent;
                };
                _picLogo.MouseLeave += delegate
                {
                    _logoHovered = false;
                    if (logoSurface != null) logoSurface.BorderColor = _border;
                };

                string logoHint = string.Format("{0} — перейти на {1}",
                    RuntimeProfile.OwnerName, RuntimeProfile.SiteUrl);
                headerTip.SetToolTip(_picLogo, logoHint);
                headerTip.SetToolTip(_logoWrap, logoHint);

                _logoWrap.Controls.Add(_picLogo);
                header.Controls.Add(_logoWrap);
                titleLeft = 92;
            }

            Label lblTitle = new Label();
            lblTitle.Text = string.Format("{0}  v{1}", AppConstants.AppName, AppConstants.Version);
            lblTitle.Font = new Font("Segoe UI Semibold", 16.0f, FontStyle.Bold);
            lblTitle.ForeColor = _textPrimary;
            lblTitle.AutoSize = true;
            lblTitle.Location = new Point(titleLeft, 10);
            header.Controls.Add(lblTitle);

            _lblBrandHeader = new Label();
            _lblBrandHeader.Text = RuntimeProfile.OwnerName;
            _lblBrandHeader.Font = new Font("Segoe UI Semibold", 8.8f, FontStyle.Bold);
            _lblBrandHeader.ForeColor = _accentDark;
            _lblBrandHeader.Cursor = Cursors.Hand;
            _lblBrandHeader.AutoSize = true;
            _lblBrandHeader.Location = new Point(titleLeft, 58);
            _lblBrandHeader.Click += delegate { OpenWebsite(); };
            headerTip.SetToolTip(_lblBrandHeader, "Открыть " + RuntimeProfile.SiteUrl);
            header.Controls.Add(_lblBrandHeader);

            _lblSubtitle = new Label();
            _lblSubtitle.Text = "Word  ·  PDF  ·  OCR  |  Исходники сохраняются без изменений";
            _lblSubtitle.ForeColor = _textMuted;
            _lblSubtitle.Font = new Font("Segoe UI", 8.6f);
            _lblSubtitle.AutoSize = false;
            _lblSubtitle.AutoEllipsis = true;
            int brandWidth = TextRenderer.MeasureText(_lblBrandHeader.Text, _lblBrandHeader.Font).Width;
            _lblSubtitle.Location = new Point(titleLeft + brandWidth + 12, 58);
            _lblSubtitle.Size = new Size(Math.Max(220, header.Width - titleLeft - brandWidth - 540), 18);
            _lblSubtitle.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            header.Controls.Add(_lblSubtitle);

            _btnAbout = MakeSmallButton("О программе", 104);
            _btnAbout.Location = new Point(header.Width - 120, 24);
            _btnAbout.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnAbout.Click += delegate { ShowAboutDialog(); };
            header.Controls.Add(_btnAbout);

            _btnUpdate = MakeSmallButton("Обновиться", 104);
            _btnUpdate.Location = new Point(header.Width - 620, 24);
            _btnUpdate.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnUpdate.Click += delegate { CheckForUpdates(); };
            header.Controls.Add(_btnUpdate);

            _btnGuide = MakeSmallButton("Инструкция", 104);
            _btnGuide.Location = new Point(header.Width - 232, 24);
            _btnGuide.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnGuide.Click += delegate { ShowUserGuide(); };
            header.Controls.Add(_btnGuide);

            _btnCheckEnv = MakeSmallButton("Диагностика", 104);
            _btnCheckEnv.Location = new Point(header.Width - 344, 24);
            _btnCheckEnv.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnCheckEnv.Click += delegate { ShowDiagnostics(); };
            header.Controls.Add(_btnCheckEnv);

            _btnSendTo = MakeSmallButton("Добавить в SendTo", 148);
            _btnSendTo.Location = new Point(header.Width - 500, 24);
            _btnSendTo.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnSendTo.Font = new Font("Segoe UI Semibold", 8.6f, FontStyle.Bold);
            _btnSendTo.Click += delegate { ToggleSendToShortcut(); };
            header.Controls.Add(_btnSendTo);

            _chkDarkTheme = new RoundedCheckBox
            {
                Text = "Тёмная тема",
                Location = new Point(header.Width - 140, 58),
                Size = new Size(124, 22),
                AutoSize = false,
                CheckAlign = ContentAlignment.MiddleLeft,
                TextAlign = ContentAlignment.MiddleLeft,
                Checked = RoundedUiTheme.IsDark,
                Enabled = !RoundedUiTheme.IsHighContrast,
                BackColor = _surface,
                ForeColor = _textPrimary,
                Font = new Font("Segoe UI", 8.2f, FontStyle.Regular),
                Anchor = AnchorStyles.Top | AnchorStyles.Right
            };
            _chkDarkTheme.AccessibleName = "Тёмная тема";
            _chkDarkTheme.AccessibleDescription =
                "Установите флажок для тёмного фона и светлого текста; снимите для светлой темы и тёмного текста.";
            _chkDarkTheme.CheckedChanged += OnDarkThemeCheckedChanged;
            headerTip.SetToolTip(_chkDarkTheme,
                "Переключает светлую и тёмную тему; выбранный режим сохраняется.");
            header.Controls.Add(_chkDarkTheme);

            // 2. Полоса 6 режимов
            RoundedPanel modeBar = new RoundedPanel();
            modeBar.Dock = DockStyle.Top;
            modeBar.Height = 76;
            modeBar.Width = 1090;
            modeBar.BackColor = _surface;
            modeBar.BorderColor = _border;
            modeBar.BorderThickness = 1;
            modeBar.Padding = new Padding(16, 10, 16, 10);

            FlowLayoutPanel modeFlow = new FlowLayoutPanel();
            modeFlow.Dock = DockStyle.Fill;
            modeFlow.FlowDirection = FlowDirection.LeftToRight;
            modeFlow.WrapContents = false;
            modeFlow.AutoScroll = true;
            modeFlow.BackColor = _surface;

            AddModeButton(modeFlow, "word", "Word / Excel → PDF", 156);
            AddModeButton(modeFlow, "pdf", "PDF → Скан", 112);
            AddModeButton(modeFlow, "compress", "Сжать PDF", 108);
            AddModeButton(modeFlow, "merge", "Склеить PDF", 116);
            AddModeButton(modeFlow, "split", "Разделить PDF", 126);
            AddModeButton(modeFlow, "md", "→ Markdown", 114);
            AddModeButton(modeFlow, "pdfdocx", "PDF → Word", 118);
            AddModeButton(modeFlow, "pdfxlsx", "PDF → Excel", 118);
            AddModeButton(modeFlow, "image-convert", "Формат изображений", 152);
            modeBar.Controls.Add(modeFlow);

            // 3. Нижняя строка авторства (footer)
            RoundedPanel footer = new RoundedPanel();
            footer.Dock = DockStyle.Bottom;
            footer.Height = 32;
            footer.Width = 1090;
            footer.BackColor = _surface;
            footer.BorderThickness = 0;
            footer.Padding = new Padding(0, 4, 0, 2);
            footer.Paint += delegate(object s, PaintEventArgs e)
            {
                using (Pen p = new Pen(_border))
                {
                    e.Graphics.DrawLine(p, 0, 0, footer.Width, 0);
                }
            };

            _lblFooterCopy = new Label();
            _lblFooterCopy.Text = string.Format("© {0} {1}  |  Официальный сайт:",
                RuntimeProfile.ReleaseYear, RuntimeProfile.OwnerName);
            _lblFooterCopy.AutoSize = true;
            _lblFooterCopy.Font = new Font("Segoe UI", 8.2f);
            _lblFooterCopy.ForeColor = _textMuted;
            _lblFooterCopy.Location = new Point(16, 6);
            footer.Controls.Add(_lblFooterCopy);

            _lnkFooterSite = new LinkLabel();
            _lnkFooterSite.Text = RuntimeProfile.SiteUrl;
            _lnkFooterSite.AutoSize = true;
            _lnkFooterSite.Font = new Font("Segoe UI", 8.2f);
            _lnkFooterSite.LinkColor = _accent;
            _lnkFooterSite.ActiveLinkColor = _accentDark;
            _lnkFooterSite.LinkBehavior = LinkBehavior.HoverUnderline;
            _lnkFooterSite.Location = new Point(268, 6);
            _lnkFooterSite.LinkClicked += delegate { OpenWebsite(); };
            footer.Controls.Add(_lnkFooterSite);

            Label lblHotkeys = new Label();
            lblHotkeys.Text = "Ctrl+O: файлы • Ctrl+Shift+O: папка • F5: старт • Esc: стоп • Del: удалить";
            lblHotkeys.AutoSize = true;
            lblHotkeys.Font = new Font("Segoe UI", 8.0f);
            lblHotkeys.ForeColor = _skipColor;
            lblHotkeys.Location = new Point(footer.Width - 430, 6);
            lblHotkeys.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            footer.Controls.Add(lblHotkeys);

            // 4. Нижняя панель: кнопки запуска + прогресс/ETA + лог
            RoundedPanel bottomPanel = new RoundedPanel();
            bottomPanel.Dock = DockStyle.Bottom;
            bottomPanel.Height = 204;
            bottomPanel.Width = 1090;
            bottomPanel.Padding = new Padding(16, 8, 16, 10);
            bottomPanel.BackColor = _bg;
            bottomPanel.BorderThickness = 0;

            RoundedPanel actionRow = new RoundedPanel();
            actionRow.Dock = DockStyle.Top;
            actionRow.Height = 54;
            actionRow.Width = 1058;
            actionRow.BackColor = _surface;
            actionRow.BorderColor = _border;
            actionRow.BorderThickness = 1;
            actionRow.Padding = new Padding(8, 6, 8, 6);

            _btnRun = new RoundedButton();
            _btnRun.Text = "▶  Запустить";
            _btnRun.Size = new Size(158, 36);
            _btnRun.Location = new Point(12, 9);
            _btnRun.FlatStyle = FlatStyle.Flat;
            _btnRun.FlatAppearance.BorderSize = 0;
            _btnRun.BackColor = _accent;
            _btnRun.ForeColor = _accentOn;
            _btnRun.FlatAppearance.MouseOverBackColor = _accentDark;
            _btnRun.FlatAppearance.MouseDownBackColor = _accentDark;
            _btnRun.Font = new Font("Segoe UI Semibold", 9.5f, FontStyle.Bold);
            _btnRun.Cursor = Cursors.Hand;
            _btnRun.Click += delegate { StartBatch(); };
            actionRow.Controls.Add(_btnRun);

            _btnPause = MakeSmallButton("⏸ Пауза", 94);
            _btnPause.Height = 36;
            _btnPause.Location = new Point(178, 9);
            _btnPause.Enabled = false;
            _btnPause.Click += delegate { TogglePause(); };
            actionRow.Controls.Add(_btnPause);

            _btnStop = MakeSmallButton("■ Стоп", 80);
            _btnStop.Height = 36;
            _btnStop.Location = new Point(278, 9);
            _btnStop.Enabled = false;
            _btnStop.Click += delegate { RequestStop(); };
            actionRow.Controls.Add(_btnStop);

            _btnRetryFailed = MakeSmallButton("↻ Повторить ошибки", 142);
            _btnRetryFailed.Height = 36;
            _btnRetryFailed.Location = new Point(366, 9);
            _btnRetryFailed.Enabled = false;
            _btnRetryFailed.Click += delegate { RetryFailedItems(); };
            actionRow.Controls.Add(_btnRetryFailed);

            _btnExportCsv = MakeSmallButton("Отчёт CSV", 92);
            _btnExportCsv.Height = 36;
            _btnExportCsv.Location = new Point(514, 9);
            _btnExportCsv.Enabled = false;
            _btnExportCsv.Click += delegate { ExportCsvReportDialog(); };
            actionRow.Controls.Add(_btnExportCsv);

            _btnOpenOut = MakeSmallButton("Открыть папку", 112);
            _btnOpenOut.Height = 36;
            _btnOpenOut.Location = new Point(612, 9);
            _btnOpenOut.Enabled = false;
            _btnOpenOut.Click += delegate { OpenLastOutputFolder(); };
            actionRow.Controls.Add(_btnOpenOut);

            _progress = new RoundedProgressBar();
            _progress.Location = new Point(742, 16);
            _progress.Size = new Size(actionRow.Width - 758, 12);
            _progress.FillColor = _accent;
            _progress.TrackColor = RoundedUiTheme.Current.ProgressTrack;
            _progress.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            _progress.Minimum = 0;
            _progress.Maximum = 100;
            _progress.Style = ProgressBarStyle.Continuous;
            _progress.ForeColor = _accent;
            _progress.BackColor = _surface;
            actionRow.Controls.Add(_progress);

            _lblProgress = new Label();
            _lblProgress.Text = "Ожидание файлов";
            _lblProgress.ForeColor = _textMuted;
            _lblProgress.Font = new Font("Segoe UI", 8.2f);
            _lblProgress.Location = new Point(742, 32);
            _lblProgress.Size = new Size(actionRow.Width - 758, 15);
            _lblProgress.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            _lblProgress.AutoEllipsis = true;
            actionRow.Controls.Add(_lblProgress);

            _logBox = new TextBox();
            _logBox.Dock = DockStyle.Fill;
            _logBox.Multiline = true;
            _logBox.ReadOnly = true;
            _logBox.ScrollBars = ScrollBars.Vertical;
            _logBox.BackColor = _surfaceAlt;
            _logBox.ForeColor = _textPrimary;
            _logBox.BorderStyle = BorderStyle.None;
            _logBox.Font = new Font("Consolas", 9.0f);

            RoundedPanel logWrap = new RoundedPanel();
            logWrap.Dock = DockStyle.Fill;
            logWrap.Padding = new Padding(6);
            logWrap.BackColor = _surface;
            logWrap.BorderColor = _border;
            logWrap.BorderThickness = 1;
            logWrap.Controls.Add(_logBox);

            bottomPanel.Controls.Add(logWrap);
            bottomPanel.Controls.Add(actionRow);

            // 5. Центральная область: SplitContainer (параметры слева + чек-лист файлов справа)
            SplitContainer split = new SplitContainer();
            split.Size = new Size(1060, 420);
            split.Dock = DockStyle.Fill;
            split.Orientation = Orientation.Vertical;
            split.BackColor = _bg;
            split.SplitterWidth = 8;
            split.Panel1MinSize = 275;
            split.Panel2MinSize = 420;
            split.SplitterDistance = 326;
            split.Panel1.Padding = new Padding(16, 4, 4, 4);
            split.Panel2.Padding = new Padding(4, 4, 16, 4);

            RoundedPanel splitFrame = new RoundedPanel();
            splitFrame.Dock = DockStyle.Fill;
            splitFrame.BackColor = _bg;
            splitFrame.BorderColor = _border;
            splitFrame.BorderThickness = 1;
            splitFrame.Padding = new Padding(4);
            splitFrame.Controls.Add(split);

            // Левая панель настроек
            _settingsHost = new FlowLayoutPanel();
            _settingsHost.Dock = DockStyle.Fill;
            _settingsHost.FlowDirection = FlowDirection.TopDown;
            _settingsHost.WrapContents = false;
            _settingsHost.AutoScroll = true;
            _settingsHost.BackColor = _bg;

            BuildSettingsGroups();
            split.Panel1.Controls.Add(_settingsHost);

            // Правая панель: чек-лист файлов
            RoundedPanel filesCard = new RoundedPanel();
            filesCard.Dock = DockStyle.Fill;
            filesCard.BackColor = _surface;
            filesCard.BorderColor = _border;
            filesCard.BorderThickness = 1;
            filesCard.Padding = new Padding(14);

            RoundedPanel toolbar = new RoundedPanel();
            toolbar.Dock = DockStyle.Top;
            toolbar.Height = 42;
            toolbar.BackColor = _surface;
            toolbar.BorderThickness = 0;

            FlowLayoutPanel tbFlow = new FlowLayoutPanel();
            tbFlow.Dock = DockStyle.Fill;
            tbFlow.FlowDirection = FlowDirection.LeftToRight;
            tbFlow.WrapContents = false;
            tbFlow.BackColor = _surface;

            Label lblFilesTitle = new Label();
            lblFilesTitle.Text = "Документы";
            lblFilesTitle.AutoSize = true;
            lblFilesTitle.Font = new Font("Segoe UI Semibold", 10.5f, FontStyle.Bold);
            lblFilesTitle.ForeColor = _textPrimary;
            lblFilesTitle.Margin = new Padding(0, 8, 10, 0);
            tbFlow.Controls.Add(lblFilesTitle);

            _btnAddFiles = MakeSmallButton("+ Файлы", 84);
            _btnAddFiles.Click += delegate { BrowseFiles(); };
            _btnAddFolder = MakeSmallButton("+ Папка", 80);
            _btnAddFolder.Click += delegate { BrowseFolder(); };
            _btnMoveUp = MakeSmallButton("▲", 32);
            _btnMoveUp.Click += delegate { MoveSelectedItems(-1); };
            _btnMoveDown = MakeSmallButton("▼", 32);
            _btnMoveDown.Click += delegate { MoveSelectedItems(1); };
            _btnCheckAll = MakeSmallButton("Все", 50);
            _btnCheckAll.Click += delegate { SetAllChecked(true); };
            _btnUncheckAll = MakeSmallButton("Снять", 58);
            _btnUncheckAll.Click += delegate { SetAllChecked(false); };
            _btnRemoveSelected = MakeSmallButton("Убрать", 66);
            _btnRemoveSelected.Click += delegate { RemoveSelectedItems(); };
            _btnClearAll = MakeSmallButton("Очистить", 78);
            _btnClearAll.Click += delegate { ClearAllItems(); };

            tbFlow.Controls.Add(_btnAddFiles);
            tbFlow.Controls.Add(_btnAddFolder);
            tbFlow.Controls.Add(_btnMoveUp);
            tbFlow.Controls.Add(_btnMoveDown);
            tbFlow.Controls.Add(_btnCheckAll);
            tbFlow.Controls.Add(_btnUncheckAll);
            tbFlow.Controls.Add(_btnRemoveSelected);
            tbFlow.Controls.Add(_btnClearAll);
            toolbar.Controls.Add(tbFlow);

            _bannerPanel = new RoundedPanel();
            _bannerPanel.Dock = DockStyle.Top;
            _bannerPanel.Height = 36;
            _bannerPanel.Width = 680;
            _bannerPanel.BackColor = _warnBg;
            _bannerPanel.BorderColor = _warnBorder;
            _bannerPanel.BorderThickness = 1;
            _bannerPanel.Visible = false;
            _bannerPanel.Padding = new Padding(8, 5, 8, 5);

            _btnBannerSwitch = MakeSmallButton("Переключить режим", 150);
            _btnBannerSwitch.Dock = DockStyle.Right;
            _btnBannerSwitch.BackColor = _accent;
            _btnBannerSwitch.ForeColor = _accentOn;
            _btnBannerSwitch.FlatAppearance.BorderSize = 0;
            _btnBannerSwitch.FlatAppearance.MouseOverBackColor = _accentDark;
            _btnBannerSwitch.FlatAppearance.MouseDownBackColor = _accentDark;
            _btnBannerSwitch.Click += delegate
            {
                if (!string.IsNullOrEmpty(_suggestedMode))
                {
                    SetMode(_suggestedMode, true);
                }
            };

            _lblBannerText = new Label();
            _lblBannerText.Dock = DockStyle.Fill;
            _lblBannerText.TextAlign = ContentAlignment.MiddleLeft;
            _lblBannerText.Font = new Font("Segoe UI", 8.4f);
            _lblBannerText.ForeColor = _warnText;
            _bannerPanel.Controls.Add(_lblBannerText);
            _bannerPanel.Controls.Add(_btnBannerSwitch);

            RoundedPanel countersRow = new RoundedPanel();
            countersRow.Dock = DockStyle.Bottom;
            countersRow.Height = 24;
            countersRow.Width = 680;
            countersRow.BorderThickness = 0;

            _lblEstInline = new Label();
            _lblEstInline.Dock = DockStyle.Right;
            _lblEstInline.Width = 285;
            _lblEstInline.TextAlign = ContentAlignment.MiddleRight;
            _lblEstInline.ForeColor = _accentDark;
            _lblEstInline.Font = new Font("Segoe UI Semibold", 8.3f, FontStyle.Bold);
            _lblEstInline.AutoEllipsis = true;
            _lblEstInline.Text = "Прогноз: расчёт...";

            _lblCounters = new Label();
            _lblCounters.Dock = DockStyle.Fill;
            _lblCounters.TextAlign = ContentAlignment.MiddleLeft;
            _lblCounters.ForeColor = _textMuted;
            _lblCounters.Font = new Font("Segoe UI", 8.4f);
            _lblCounters.AutoEllipsis = true;
            _lblCounters.Text = "Добавьте документы перетаскиванием или кнопками «+ Файлы» / «+ Папка». Оригиналы сохраняются.";

            countersRow.Controls.Add(_lblCounters);
            countersRow.Controls.Add(_lblEstInline);

            _listView = new ListView();
            _listView.Dock = DockStyle.Fill;
            _listView.View = View.Details;
            _listView.FullRowSelect = true;
            _listView.GridLines = false;
            _listView.CheckBoxes = true;
            _listView.HideSelection = false;
            _listView.BorderStyle = BorderStyle.None;
            _listView.HeaderStyle = ColumnHeaderStyle.Nonclickable;
            _listView.BackColor = _surface;
            _listView.ForeColor = _textPrimary;
            _listView.Font = new Font("Segoe UI", 9.0f);
            _listView.Columns.Add("Файл", 270);
            _listView.Columns.Add("Тип", 72);
            _listView.Columns.Add("Размер", 78, HorizontalAlignment.Right);
            _listView.Columns.Add("Статус", 104);
            _listView.Columns.Add("Папка", 190);
            _listView.Resize += delegate { ResizeFileColumns(); };
            _listView.ItemChecked += OnListItemChecked;
            _listView.DoubleClick += OnListDoubleClick;

            filesCard.Controls.Add(_listView);
            filesCard.Controls.Add(_bannerPanel);
            filesCard.Controls.Add(toolbar);
            filesCard.Controls.Add(countersRow);

            split.Panel2.Controls.Add(filesCard);

            // Порядок добавления для корректного Dock layout
            Controls.Add(splitFrame);
            Controls.Add(bottomPanel);
            Controls.Add(footer);
            Controls.Add(modeBar);
            Controls.Add(header);
            ApplyControlStyles(this);
        }

        private void ApplyControlStyles(Control parent)
        {
            if (parent == null) return;
            foreach (Control control in parent.Controls)
            {
                TextBox textBox = control as TextBox;
                if (textBox != null && textBox != _logBox && !textBox.Multiline)
                {
                    textBox.BorderStyle = BorderStyle.FixedSingle;
                    textBox.BackColor = _surfaceAlt;
                    textBox.ForeColor = _textPrimary;
                    textBox.Font = new Font("Segoe UI", 9.0f);
                }
                ComboBox combo = control as ComboBox;
                if (combo != null)
                {
                    combo.FlatStyle = FlatStyle.Flat;
                    combo.BackColor = _surfaceAlt;
                    combo.ForeColor = _textPrimary;
                    combo.Font = new Font("Segoe UI", 9.0f);
                }
                NumericUpDown numeric = control as NumericUpDown;
                if (numeric != null)
                {
                    numeric.BorderStyle = BorderStyle.FixedSingle;
                    numeric.BackColor = _surfaceAlt;
                    numeric.ForeColor = _textPrimary;
                    numeric.Font = new Font("Segoe UI", 9.0f);
                }
                CheckBox check = control as CheckBox;
                if (check != null)
                {
                    check.BackColor = check.Parent != null ? check.Parent.BackColor : _surface;
                    check.ForeColor = _textPrimary;
                    check.Font = new Font("Segoe UI", 8.8f);
                }
                RadioButton radio = control as RadioButton;
                if (radio != null)
                {
                    radio.BackColor = radio.Parent != null ? radio.Parent.BackColor : _surface;
                    radio.ForeColor = _textPrimary;
                    radio.Font = new Font("Segoe UI", 8.8f);
                }
                ApplyControlStyles(control);
            }
        }

        private void BuildSettingsGroups()
        {
            const int grpW = 286;

            // 0. Карточка прогнозируемого размера (пересчитывается мгновенно при любом изменении параметров)
            _estCard = new RoundedCard();
            _estCard.Size = new Size(grpW, 68);
            _estCard.BackColor = _accentTint;
            _estCard.BorderColor = _accentBorder;
            _estCard.BorderThickness = 1;
            _estCard.Margin = new Padding(0, 0, 0, 8);
            _estCard.Padding = new Padding(10, 7, 10, 6);

            Label lblEstCap = new Label();
            lblEstCap.Text = "ВОЗМОЖНЫЙ РАЗМЕР РЕЗУЛЬТАТА";
            lblEstCap.Font = new Font("Segoe UI Semibold", 7.4f, FontStyle.Bold);
            lblEstCap.ForeColor = _accentDark;
            lblEstCap.Location = new Point(10, 6);
            lblEstCap.AutoSize = true;
            _estCard.Controls.Add(lblEstCap);

            _lblEstHeadline = new Label();
            _lblEstHeadline.Text = "расчёт...";
            _lblEstHeadline.Font = new Font("Segoe UI Semibold", 10.6f, FontStyle.Bold);
            _lblEstHeadline.ForeColor = _textPrimary;
            _lblEstHeadline.Location = new Point(10, 22);
            _lblEstHeadline.Size = new Size(grpW - 20, 21);
            _lblEstHeadline.AutoEllipsis = true;
            _estCard.Controls.Add(_lblEstHeadline);

            _lblEstDetail = new Label();
            _lblEstDetail.Text = string.Empty;
            _lblEstDetail.Font = new Font("Segoe UI", 7.8f);
            _lblEstDetail.ForeColor = _textMuted;
            _lblEstDetail.Location = new Point(10, 44);
            _lblEstDetail.Size = new Size(grpW - 20, 17);
            _lblEstDetail.AutoEllipsis = true;
            _estCard.Controls.Add(_lblEstDetail);

            _estimateTip = new ToolTip();
            _estimateTip.SetToolTip(_estCard,
                "Откалиброванный прогноз итогового размера по реальным замерам JPEG/PDF " +
                "(средняя погрешность ~8–11% на офисных документах A4). " +
                "Автоматически пересчитывается при изменении DPI, качества, шума, цвета, диапазона страниц и списка файлов.");
            _settingsHost.Controls.Add(_estCard);

            // 1. Word -> PDF
            _grpWord = MakeGroup("Подрежим Word / Excel → PDF", grpW, 152);
            _rbWordScan = new RadioButton { Text = "Со сканом (по умолчанию)", Location = new Point(12, 22), AutoSize = true, Checked = true };
            _rbWordSimple = new RadioButton { Text = "Обычный векторный PDF", Location = new Point(12, 44), AutoSize = true };
            _rbWordMerge = new RadioButton { Text = "Объединить все в 1 PDF", Location = new Point(12, 66), AutoSize = true };
            _rbWordMergeScan = new RadioButton { Text = "Объединить + эффект скана", Location = new Point(12, 88), AutoSize = true };

            EventHandler onWordChange = delegate { UpdateSettingsVisibility(); UpdateSizeEstimate(); };
            _rbWordScan.CheckedChanged += onWordChange;
            _rbWordSimple.CheckedChanged += onWordChange;
            _rbWordMerge.CheckedChanged += onWordChange;
            _rbWordMergeScan.CheckedChanged += onWordChange;

            _lblMergeName = new Label { Text = "Имя файла:", Location = new Point(12, 117), AutoSize = true, ForeColor = _textMuted };
            _txtMergeName = new TextBox { Location = new Point(92, 114), Width = 178, Text = "Документы_объединённый" };

            _grpWord.Controls.Add(_rbWordScan);
            _grpWord.Controls.Add(_rbWordSimple);
            _grpWord.Controls.Add(_rbWordMerge);
            _grpWord.Controls.Add(_rbWordMergeScan);
            _grpWord.Controls.Add(_lblMergeName);
            _grpWord.Controls.Add(_txtMergeName);
            _settingsHost.Controls.Add(_grpWord);

            // 2. Параметры скана + пресеты + штамп
            _grpScan = MakeGroup("Параметры скана и штамп", grpW, 206);
            _grpScan.Controls.Add(new Label { Text = "Пресет:", Location = new Point(12, 24), AutoSize = true });
            _cbPreset = new ComboBox { Location = new Point(82, 21), Width = 188, DropDownStyle = ComboBoxStyle.DropDownList };
            for (int i = 0; i < RuntimeProfile.Presets.Length; i++)
            {
                _cbPreset.Items.Add(RuntimeProfile.Presets[i].Label);
            }
            _cbPreset.SelectedIndex = 1; // standard
            _cbPreset.SelectedIndexChanged += OnPresetSelected;
            _grpScan.Controls.Add(_cbPreset);

            _grpScan.Controls.Add(new Label { Text = "DPI (72–400):", Location = new Point(12, 54), AutoSize = true });
            _numDpi = new NumericUpDown { Location = new Point(168, 51), Width = 102, Minimum = 72, Maximum = 400, Value = 150 };

            _grpScan.Controls.Add(new Label { Text = "Качество JPEG (%):", Location = new Point(12, 81), AutoSize = true });
            _numQuality = new NumericUpDown { Location = new Point(168, 78), Width = 102, Minimum = 15, Maximum = 95, Value = 55 };

            _grpScan.Controls.Add(new Label { Text = "Шум/зерно (0–1):", Location = new Point(12, 108), AutoSize = true });
            _numIntensity = new NumericUpDown { Location = new Point(168, 105), Width = 102, Minimum = 0, Maximum = 1, DecimalPlaces = 2, Increment = 0.05m, Value = 0.25m };

            _grpScan.Controls.Add(new Label { Text = "Поворот ±°:", Location = new Point(12, 135), AutoSize = true });
            _numRotate = new NumericUpDown { Location = new Point(168, 132), Width = 102, Minimum = 0, Maximum = 5, DecimalPlaces = 1, Increment = 0.2m, Value = 0.0m };

            _chkGrayscale = new RoundedCheckBox { Text = "Чёрно-белый (оттенки серого)", Location = new Point(12, 157), AutoSize = false, Size = new Size(grpW - 24, 20), Checked = true };

            _grpScan.Controls.Add(new Label { Text = "Штамп:", Location = new Point(12, 180), AutoSize = true });
            _txtStamp = new TextBox { Location = new Point(70, 177), Width = 200 };
            ToolTip tip = new ToolTip();
            tip.SetToolTip(_txtStamp, "Например: КОПИЯ ВЕРНА (угловой) или /ЧЕРНОВИК (по диагонали)");

            EventHandler markCustom = delegate
            {
                if (!_suppressPresetEvent)
                {
                    _suppressPresetEvent = true;
                    try { _cbPreset.SelectedIndex = RuntimeProfile.Presets.Length - 1; }
                    finally { _suppressPresetEvent = false; }
                }
                UpdateSizeEstimate();
            };
            KeyEventHandler onNumericKey = delegate { UpdateSizeEstimate(); };
            _numDpi.ValueChanged += markCustom;
            _numDpi.KeyUp += onNumericKey;
            _numQuality.ValueChanged += markCustom;
            _numQuality.KeyUp += onNumericKey;
            _numIntensity.ValueChanged += markCustom;
            _numIntensity.KeyUp += onNumericKey;
            _numRotate.ValueChanged += markCustom;
            _numRotate.KeyUp += onNumericKey;
            _chkGrayscale.CheckedChanged += markCustom;
            _txtStamp.TextChanged += delegate { UpdateSizeEstimate(); };

            _grpScan.Controls.Add(_numDpi);
            _grpScan.Controls.Add(_numQuality);
            _grpScan.Controls.Add(_numIntensity);
            _grpScan.Controls.Add(_numRotate);
            _grpScan.Controls.Add(_chkGrayscale);
            _grpScan.Controls.Add(_txtStamp);
            _settingsHost.Controls.Add(_grpScan);

            // 3. Страницы / разделение / склейка PDF
            _grpPdfRange = MakeGroup("Страницы и операции PDF", grpW, 114);
            _grpPdfRange.Controls.Add(new Label { Text = "Страницы:", Location = new Point(12, 25), AutoSize = true });
            _txtPages = new TextBox { Location = new Point(92, 22), Width = 178 };
            tip.SetToolTip(_txtPages, "Оставьте пустым для всех страниц. Примеры: 1-5, 1-3,7,10-");
            _txtPages.TextChanged += delegate { UpdateSizeEstimate(); };
            _grpPdfRange.Controls.Add(_txtPages);

            _lblSplitEvery = new Label { Text = "Стр. на файл (split):", Location = new Point(12, 54), AutoSize = true };
            _numSplitEvery = new NumericUpDown { Location = new Point(168, 51), Width = 102, Minimum = 1, Maximum = 1000, Value = 1 };
            _numSplitEvery.ValueChanged += delegate { UpdateSizeEstimate(); };
            _numSplitEvery.KeyUp += onNumericKey;
            _grpPdfRange.Controls.Add(_lblSplitEvery);
            _grpPdfRange.Controls.Add(_numSplitEvery);

            _lblMergePdfName = new Label { Text = "Имя склейки:", Location = new Point(12, 82), AutoSize = true };
            _txtMergePdfName = new TextBox { Location = new Point(108, 79), Width = 162, Text = "PDF_объединённый" };
            _grpPdfRange.Controls.Add(_lblMergePdfName);
            _grpPdfRange.Controls.Add(_txtMergePdfName);
            _settingsHost.Controls.Add(_grpPdfRange);

            // 4. Сжатие и конвертация изображений
            _grpImage = MakeGroup("Изображения JPEG / PNG", grpW, 312);
            _lblImageFormat = new Label { Text = "Выходной формат:", Location = new Point(12, 25), AutoSize = true };
            _grpImage.Controls.Add(_lblImageFormat);
            _cbImageFormat = new ComboBox { Location = new Point(132, 22), Width = 138, DropDownStyle = ComboBoxStyle.DropDownList };
            _cbImageFormat.Items.AddRange(new object[] { "JPEG", "PNG" });
            _cbImageFormat.SelectedIndex = 0;
            _cbImageFormat.SelectedIndexChanged += delegate { UpdateSettingsVisibility(); UpdateSizeEstimate(); };
            _grpImage.Controls.Add(_cbImageFormat);
            _grpImage.Controls.Add(new Label { Text = "Качество JPEG:", Location = new Point(12, 55), AutoSize = true });
            _numImageQuality = new NumericUpDown { Location = new Point(132, 52), Width = 138, Minimum = 1, Maximum = 100, Value = 85 };
            _numImageQuality.ValueChanged += delegate { UpdateSizeEstimate(); };
            _grpImage.Controls.Add(_numImageQuality);

            _lblImageResizeMode = new Label { Text = "Уменьшить размер:", Location = new Point(12, 85), AutoSize = true };
            _grpImage.Controls.Add(_lblImageResizeMode);
            _cbImageResizeMode = new ComboBox { Location = new Point(132, 82), Width = 82, DropDownStyle = ComboBoxStyle.DropDownList };
            _cbImageResizeMode.Items.AddRange(new object[] { "не менять", "длинная сторона", "проценты", "ширина", "высота" });
            _cbImageResizeMode.SelectedIndex = 0;
            _cbImageResizeMode.SelectedIndexChanged += delegate { UpdateSettingsVisibility(); UpdateSizeEstimate(); };
            _grpImage.Controls.Add(_cbImageResizeMode);
            _numImageResizeValue = new NumericUpDown { Location = new Point(218, 82), Width = 52, Minimum = 0, Maximum = 100000, Value = 0 };
            _numImageResizeValue.ValueChanged += delegate { UpdateSizeEstimate(); };
            _grpImage.Controls.Add(_numImageResizeValue);

            _lblImageNameTemplate = new Label { Text = "Шаблон имени:", Location = new Point(12, 113), AutoSize = true };
            _grpImage.Controls.Add(_lblImageNameTemplate);
            _txtImageNameTemplate = new TextBox { Location = new Point(132, 110), Width = 138 };
            _lblImageStartNumber = new Label { Text = "Начальный №:", Location = new Point(12, 141), AutoSize = true };
            _grpImage.Controls.Add(_lblImageStartNumber);
            _numImageStartNumber = new NumericUpDown { Location = new Point(132, 138), Width = 60, Minimum = 0, Maximum = 999999, Value = 1 };
            _grpImage.Controls.Add(_numImageStartNumber);
            _grpImage.Controls.Add(_txtImageNameTemplate);

            _lblImageWatermark = new Label { Text = "Водяной знак:", Location = new Point(12, 169), AutoSize = true };
            _grpImage.Controls.Add(_lblImageWatermark);
            _txtImageWatermark = new TextBox { Location = new Point(132, 166), Width = 138 };
            _txtImageWatermark.TextChanged += delegate { UpdateSizeEstimate(); };
            _txtImageNameTemplate.TextChanged += delegate { UpdateSizeEstimate(); };
            _grpImage.Controls.Add(_txtImageWatermark);
            _lblImageWmPos = new Label { Text = "Позиция:", Location = new Point(12, 197), AutoSize = true };
            _grpImage.Controls.Add(_lblImageWmPos);
            _cbImageWatermarkPos = new ComboBox { Location = new Point(132, 194), Width = 60, DropDownStyle = ComboBoxStyle.DropDownList };
            _cbImageWatermarkPos.Items.AddRange(new object[] { "tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br" });
            _cbImageWatermarkPos.SelectedIndex = 8;
            _grpImage.Controls.Add(_cbImageWatermarkPos);
            _lblImageWmOpacity = new Label { Text = "Прозрачность %:", Location = new Point(12, 225), AutoSize = true };
            _grpImage.Controls.Add(_lblImageWmOpacity);
            _numImageWatermarkOpacity = new NumericUpDown { Location = new Point(132, 222), Width = 60, Minimum = 0, Maximum = 100, Value = 60 };
            _grpImage.Controls.Add(_numImageWatermarkOpacity);
            _lblImageHint = new Label
            {
                Text = "Токены: * имя, $P папка, $Y $M $D $H $N $S дата, # номер.",
                Location = new Point(12, 250),
                AutoSize = false,
                Size = new Size(grpW - 24, 30),
                ForeColor = _textMuted,
                Font = new Font("Segoe UI", 7.6f)
            };
            _grpImage.Controls.Add(_lblImageHint);
            _grpImage.Controls.Add(new Label { Text = "PNG без потерь; экономия не гарантируется.", Location = new Point(12, 284), AutoSize = true, ForeColor = _textMuted });
            _settingsHost.Controls.Add(_grpImage);

            // 5. Markdown / OCR
            _grpMd = MakeGroup("Параметры Markdown / OCR", grpW, 126);
            _grpMd.Controls.Add(new Label { Text = "Языки OCR:", Location = new Point(12, 25), AutoSize = true });
            _txtOcrLang = new TextBox { Location = new Point(128, 22), Width = 142, Text = "rus+eng" };
            _grpMd.Controls.Add(new Label { Text = "DPI для OCR:", Location = new Point(12, 53), AutoSize = true });
            _numOcrDpi = new NumericUpDown { Location = new Point(168, 50), Width = 102, Minimum = 120, Maximum = 450, Value = 300 };
            _chkForceOcr = new RoundedCheckBox { Text = "Принудительный OCR для всех PDF", Location = new Point(12, 77), AutoSize = false, Size = new Size(grpW - 24, 20) };

            bool hasTess = MarkdownConverters.FindTesseractExe() != null;
            _lblTessHint = new Label
            {
                Text = hasTess ? "Tesseract OCR: найден" : "Tesseract не найден (OCR сканов отключён)",
                ForeColor = hasTess ? _okColor : _textMuted,
                Font = new Font("Segoe UI", 8.0f),
                Location = new Point(12, 100),
                AutoSize = true
            };
            _grpMd.Controls.Add(_txtOcrLang);
            _grpMd.Controls.Add(_numOcrDpi);
            _grpMd.Controls.Add(_chkForceOcr);
            _grpMd.Controls.Add(_lblTessHint);
            _settingsHost.Controls.Add(_grpMd);

            // 5. Общие настройки и производительность
            _grpCommon = MakeGroup("Сохранение и производительность", grpW, 168);
            _grpCommon.Controls.Add(new Label { Text = "Папка (пусто = рядом):", Location = new Point(12, 21), AutoSize = true, ForeColor = _textMuted });
            _txtOutputDir = new TextBox { Location = new Point(12, 40), Width = 224 };
            _btnBrowseOut = MakeSmallButton("...", 32);
            _btnBrowseOut.Height = 23;
            _btnBrowseOut.Location = new Point(240, 39);
            _btnBrowseOut.Click += delegate { BrowseOutputDir(); };

            _grpCommon.Controls.Add(new Label { Text = "Потоков (PDF/MD):", Location = new Point(12, 70), AutoSize = true });
            int defaultThreads = Math.Max(1, Math.Min(4, Environment.ProcessorCount));
            _numThreads = new NumericUpDown { Location = new Point(168, 67), Width = 102, Minimum = 1, Maximum = 8, Value = defaultThreads };

            _chkKeepTree = new RoundedCheckBox { Text = "Сохранять структуру подпапок", Location = new Point(12, 92), AutoSize = false, Size = new Size(grpW - 24, 20) };
            _chkNoOverwrite = new RoundedCheckBox { Text = "Не перезаписывать (_1, _2...)", Location = new Point(12, 113), AutoSize = false, Size = new Size(grpW - 24, 20) };
            _chkUseCache = new RoundedCheckBox { Text = "Кэш (чекпоинт каждые 25 док.)", Location = new Point(12, 134), AutoSize = false, Size = new Size(grpW - 24, 20), Checked = true };
            _chkRecursive = new RoundedCheckBox { Text = "Обходить подпапки", Location = new Point(12, 155), AutoSize = false, Size = new Size(grpW - 24, 20), Visible = false };

            _grpCommon.Controls.Add(_txtOutputDir);
            _grpCommon.Controls.Add(_btnBrowseOut);
            _grpCommon.Controls.Add(_numThreads);
            _grpCommon.Controls.Add(_chkKeepTree);
            _grpCommon.Controls.Add(_chkNoOverwrite);
            _grpCommon.Controls.Add(_chkUseCache);
            _grpCommon.Controls.Add(_chkRecursive);
            _settingsHost.Controls.Add(_grpCommon);

            // Компактный чекбокс «Обходить подпапки» вынесен чуть ниже внутри группы
            _grpCommon.Height = 184;
            _chkRecursive.Visible = true;
            _chkRecursive.Location = new Point(12, 155);
        }

        private void OnPresetSelected(object sender, EventArgs e)
        {
            if (_suppressPresetEvent) return;
            int idx = _cbPreset.SelectedIndex;
            if (idx < 0 || idx >= RuntimeProfile.Presets.Length) return;
            ScanPreset p = RuntimeProfile.Presets[idx];
            if (p.Id == "custom") return;

            _suppressPresetEvent = true;
            try
            {
                _numDpi.Value = ClampDecimal(p.Dpi, _numDpi);
                _numQuality.Value = ClampDecimal(p.Quality, _numQuality);
                _numIntensity.Value = ClampDecimal((decimal)p.Intensity, _numIntensity);
                _chkGrayscale.Checked = p.Grayscale;
            }
            finally
            {
                _suppressPresetEvent = false;
            }
            UpdateSizeEstimate();
        }

        private static decimal ClampDecimal(decimal val, NumericUpDown nud)
        {
            if (val < nud.Minimum) return nud.Minimum;
            if (val > nud.Maximum) return nud.Maximum;
            return val;
        }

        private void LoadSavedSettings(UserSettings s)
        {
            if (s == null) s = new UserSettings();
            // Режим первого запуска всегда Word -> PDF (со сканом)
            _currentMode = AppConstants.DefaultMode;
            _suppressPresetEvent = true;
            try
            {
                _rbWordScan.Checked = true;
                _numDpi.Value = ClampDecimal(s.Dpi, _numDpi);
                _numQuality.Value = ClampDecimal(s.Quality, _numQuality);
                _numIntensity.Value = ClampDecimal(Math.Max(0, Math.Min(100, s.IntensityPct)) / 100.0m, _numIntensity);
                _numRotate.Value = ClampDecimal((decimal)s.RotateDeg, _numRotate);
                _chkGrayscale.Checked = s.Grayscale;
                _txtStamp.Text = s.StampText ?? string.Empty;
                _numSplitEvery.Value = ClampDecimal(s.SplitEvery > 0 ? s.SplitEvery : 1, _numSplitEvery);
                _txtOcrLang.Text = string.IsNullOrWhiteSpace(s.OcrLang) ? "rus+eng" : s.OcrLang;
                _numOcrDpi.Value = ClampDecimal(s.OcrDpi, _numOcrDpi);
                _chkForceOcr.Checked = s.ForceOcr;
                _txtOutputDir.Text = s.OutputDir ?? string.Empty;
                _chkKeepTree.Checked = s.KeepTree;
                if (_cbImageFormat != null)
                {
                    _cbImageFormat.SelectedIndex = string.Equals(s.ImageFormat, "png", StringComparison.OrdinalIgnoreCase) ? 1 : 0;
                }
                if (_numImageQuality != null)
                {
                    _numImageQuality.Value = Math.Max(_numImageQuality.Minimum, Math.Min(_numImageQuality.Maximum, s.ImageQuality > 0 ? s.ImageQuality : 85));
                }
                if (_cbImageResizeMode != null)
                {
                    int rIdx = 0;
                    string rm = s.ImageResizeMode ?? "none";
                    if (rm == "max_side") rIdx = 1;
                    else if (rm == "percent") rIdx = 2;
                    else if (rm == "width") rIdx = 3;
                    else if (rm == "height") rIdx = 4;
                    _cbImageResizeMode.SelectedIndex = rIdx;
                }
                if (_numImageResizeValue != null)
                {
                    _numImageResizeValue.Value = Math.Max(_numImageResizeValue.Minimum, Math.Min(_numImageResizeValue.Maximum, s.ImageResizeValue));
                }
                if (_txtImageNameTemplate != null) _txtImageNameTemplate.Text = s.ImageNameTemplate ?? string.Empty;
                if (_numImageStartNumber != null)
                {
                    _numImageStartNumber.Value = Math.Max(_numImageStartNumber.Minimum, Math.Min(_numImageStartNumber.Maximum, s.ImageStartNumber));
                }
                if (_txtImageWatermark != null) _txtImageWatermark.Text = s.ImageWatermarkText ?? string.Empty;
                if (_cbImageWatermarkPos != null)
                {
                    int wpIdx = _cbImageWatermarkPos.Items.IndexOf((s.ImageWatermarkPos ?? "br").ToLowerInvariant());
                    _cbImageWatermarkPos.SelectedIndex = wpIdx >= 0 ? wpIdx : 8;
                }
                if (_numImageWatermarkOpacity != null)
                {
                    _numImageWatermarkOpacity.Value = Math.Max(_numImageWatermarkOpacity.Minimum, Math.Min(_numImageWatermarkOpacity.Maximum, s.ImageWatermarkOpacity));
                }
                _chkUseCache.Checked = !s.NoCache;
                _chkRecursive.Checked = s.Recursive;
                _numThreads.Value = ClampDecimal(s.Threads > 0 ? s.Threads : 2, _numThreads);

                int pIdx = RuntimeProfile.Presets.Length - 1;
                for (int i = 0; i < RuntimeProfile.Presets.Length; i++)
                {
                    if (string.Equals(RuntimeProfile.Presets[i].Id, s.PresetId, StringComparison.OrdinalIgnoreCase))
                    {
                        pIdx = i;
                        break;
                    }
                }
                _cbPreset.SelectedIndex = pIdx;
            }
            finally
            {
                _suppressPresetEvent = false;
            }
        }

        private void OnDarkThemeCheckedChanged(object sender, EventArgs e)
        {
            if (_updatingThemeToggle || _chkDarkTheme == null) return;
            RoundedUiTheme.SetMode(_chkDarkTheme.Checked ? "dark" : "light");
            SaveCurrentSettings();
        }

        private void OnRoundedThemeChanged(object sender, EventArgs e)
        {
            if (IsDisposed) return;
            try
            {
                if (IsHandleCreated && InvokeRequired)
                    BeginInvoke((MethodInvoker)RefreshThemeDependentUi);
                else
                    RefreshThemeDependentUi();
            }
            catch (ObjectDisposedException) { }
            catch (InvalidOperationException) { }
        }

        private void RefreshThemeDependentUi()
        {
            if (IsDisposed) return;
            UpdateThemeToggle();
            UpdateModeButtonColors();

            if (_listView != null && !_listView.IsDisposed)
            {
                _listView.BeginUpdate();
                try
                {
                    for (int i = 0; i < _listView.Items.Count; i++)
                    {
                        ListViewItem item = _listView.Items[i];
                        FileItem file = item.Tag as FileItem;
                        if (file != null) ApplyStatusColor(item, file.Status);
                    }
                }
                finally { _listView.EndUpdate(); }
            }

            UpdateSendToButtonState();
            Invalidate(true);
            Refresh();
        }

        private void UpdateThemeToggle()
        {
            if (_chkDarkTheme == null || _chkDarkTheme.IsDisposed) return;
            _updatingThemeToggle = true;
            try
            {
                bool dark = RoundedUiTheme.IsDark;
                bool highContrast = RoundedUiTheme.IsHighContrast;
                if (_chkDarkTheme.Checked != dark) _chkDarkTheme.Checked = dark;
                _chkDarkTheme.Enabled = !highContrast;
                _chkDarkTheme.AccessibleDescription = highContrast
                    ? "Активна высококонтрастная тема Windows; цветовую палитру задаёт система."
                    : "Установите флажок для тёмного фона и светлого текста; снимите для светлой темы и тёмного текста.";
                if (_headerTip != null)
                    _headerTip.SetToolTip(_chkDarkTheme, highContrast
                        ? "Высококонтрастная тема Windows активна; переключатель отключён."
                        : "Переключает светлую и тёмную тему; выбранный режим сохраняется.");
            }
            finally { _updatingThemeToggle = false; }
        }

        private void OnMainFormDisposed(object sender, EventArgs e)
        {
            RoundedUiTheme.Changed -= OnRoundedThemeChanged;
        }

        private void SaveCurrentSettings()
        {
            UserSettings s = new UserSettings();
            int pIdx = _cbPreset.SelectedIndex;
            s.PresetId = (pIdx >= 0 && pIdx < RuntimeProfile.Presets.Length) ? RuntimeProfile.Presets[pIdx].Id : "standard";
            s.Dpi = (int)_numDpi.Value;
            s.Quality = (int)_numQuality.Value;
            s.IntensityPct = (int)Math.Round((double)_numIntensity.Value * 100.0);
            s.Grayscale = _chkGrayscale.Checked;
            s.RotateDeg = (double)_numRotate.Value;
            s.StampText = _txtStamp.Text.Trim();
            s.SplitEvery = (int)_numSplitEvery.Value;
            s.OcrLang = _txtOcrLang.Text.Trim();
            s.OcrDpi = (int)_numOcrDpi.Value;
            s.ForceOcr = _chkForceOcr.Checked;
            s.OutputDir = _txtOutputDir.Text.Trim();
            s.KeepTree = _chkKeepTree.Checked;
            s.ImageFormat = _cbImageFormat != null && _cbImageFormat.SelectedIndex == 1 ? "png" : "jpeg";
            s.ImageQuality = _numImageQuality != null ? (int)_numImageQuality.Value : 85;
            s.ImageResizeMode = GetImageResizeMode();
            s.ImageResizeValue = _numImageResizeValue != null ? (int)_numImageResizeValue.Value : 0;
            s.ImageNameTemplate = _txtImageNameTemplate != null ? _txtImageNameTemplate.Text.Trim() : string.Empty;
            s.ImageStartNumber = _numImageStartNumber != null ? (int)_numImageStartNumber.Value : 1;
            s.ImageWatermarkText = _txtImageWatermark != null ? _txtImageWatermark.Text.Trim() : string.Empty;
            s.ImageWatermarkPos = _cbImageWatermarkPos != null && _cbImageWatermarkPos.SelectedItem != null
                ? Convert.ToString(_cbImageWatermarkPos.SelectedItem) : "br";
            s.ImageWatermarkOpacity = _numImageWatermarkOpacity != null ? (int)_numImageWatermarkOpacity.Value : 60;
            s.NoCache = !_chkUseCache.Checked;
            s.Recursive = _chkRecursive.Checked;
            s.Threads = (int)_numThreads.Value;
            s.ThemeMode = RoundedUiTheme.Mode;
            if (WindowState == FormWindowState.Normal)
            {
                s.WindowWidth = Width;
                s.WindowHeight = Height;
            }
            s.SaveSafe();
        }

        private GroupBox MakeGroup(string title, int width, int height)
        {
            GroupBox g = new RoundedGroupBox();
            g.Text = title;
            g.Size = new Size(width, height);
            g.BackColor = _surface;
            g.ForeColor = _textPrimary;
            RoundedGroupBox roundedGroup = g as RoundedGroupBox;
            if (roundedGroup != null) roundedGroup.BorderColor = _border;
            g.Font = new Font("Segoe UI Semibold", 9.0f, FontStyle.Bold);
            g.Padding = new Padding(12, 7, 12, 8);
            g.Margin = new Padding(0, 0, 0, 10);
            return g;
        }

        private Button MakeSmallButton(string text, int width)
        {
            Button b = new RoundedButton();
            b.Text = text;
            b.Size = new Size(width, 32);
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderColor = _border;
            b.FlatAppearance.BorderSize = 1;
            b.FlatAppearance.MouseOverBackColor = _accentTint;
            b.FlatAppearance.MouseDownBackColor = _accentBorder;
            b.BackColor = _surface;
            b.ForeColor = _textPrimary;
            b.Font = new Font("Segoe UI", 8.8f);
            b.Cursor = Cursors.Hand;
            b.Margin = new Padding(0, 2, 6, 2);
            return b;
        }

        private void AddModeButton(FlowLayoutPanel flow, string modeKey, string title, int width)
        {
            Button b = new RoundedButton();
            b.Text = title;
            b.Size = new Size(width, 36);
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderSize = 1;
            b.FlatAppearance.BorderColor = _border;
            b.FlatAppearance.MouseOverBackColor = _accentTint;
            b.FlatAppearance.MouseDownBackColor = _accentBorder;
            b.BackColor = _surface;
            b.ForeColor = _textPrimary;
            b.Cursor = Cursors.Hand;
            b.Font = new Font("Segoe UI Semibold", 9.0f, FontStyle.Bold);
            b.Margin = new Padding(0, 0, 8, 0);
            b.Click += delegate { SetMode(modeKey, true); };
            _modeButtons[modeKey] = b;
            flow.Controls.Add(b);
        }

        private void UpdateModeButtonColors()
        {
            foreach (KeyValuePair<string, Button> kv in _modeButtons)
            {
                bool active = kv.Key == _currentMode;
                kv.Value.BackColor = active ? _accent : _surface;
                kv.Value.ForeColor = active ? _accentOn : _textPrimary;
                kv.Value.FlatAppearance.BorderColor = active ? _accent : _border;
                kv.Value.FlatAppearance.MouseOverBackColor = active ? _accentDark : _accentTint;
                kv.Value.FlatAppearance.MouseDownBackColor = _accentDark;
            }
        }

        private void SetMode(string mode, bool logChange)
        {
            if (_isRunning) return;
            _currentMode = AppConstants.IsKnownMode(mode) ? mode : "word";
            UpdateModeButtonColors();
            UpdateSettingsVisibility();
            RefreshCompatibilityIndicators();
            if (logChange)
            {
                AppendLogLine("Режим переключён: " + AppConstants.ModeDisplayName(_currentMode));
            }
        }

        private void UpdateSettingsVisibility()
        {
            bool isWord = _currentMode == "word";
            bool isPdf = _currentMode == "pdf";
            bool isMerge = _currentMode == "merge";
            bool isSplit = _currentMode == "split";
            bool isMd = _currentMode == "md";
            bool isImageMode = _currentMode == "image-compress" || _currentMode == "image-convert";
            bool wordMerge = isWord && (_rbWordMerge.Checked || _rbWordMergeScan.Checked);
            bool wordNeedsScan = isWord && (_rbWordScan.Checked || _rbWordMergeScan.Checked);

            _grpWord.Visible = isWord;
            _lblMergeName.Visible = wordMerge;
            _txtMergeName.Visible = wordMerge;
            _grpWord.Height = wordMerge ? 148 : 116;

            _grpScan.Visible = isPdf || wordNeedsScan;

            _grpPdfRange.Visible = isPdf || isSplit || isMerge || isMd;
            _lblSplitEvery.Visible = isSplit;
            _numSplitEvery.Visible = isSplit;
            _lblMergePdfName.Visible = isMerge;
            _txtMergePdfName.Visible = isMerge;
            if (isSplit) _grpPdfRange.Height = 84;
            else if (isMerge)
            {
                _lblMergePdfName.Location = new Point(12, 54);
                _txtMergePdfName.Location = new Point(108, 51);
                _grpPdfRange.Height = 84;
            }
            else _grpPdfRange.Height = 56;

            _grpImage.Visible = isImageMode;
            bool imageJpeg = _currentMode == "image-compress"
                ? (_cbImageFormat != null && string.Equals(Convert.ToString(_cbImageFormat.SelectedItem), "JPEG", StringComparison.OrdinalIgnoreCase))
                : (_cbImageFormat != null && _cbImageFormat.SelectedIndex == 0);
            if (_cbImageFormat != null) _cbImageFormat.Visible = _currentMode == "image-convert";
            if (_lblImageFormat != null) _lblImageFormat.Visible = _currentMode == "image-convert";
            if (_numImageQuality != null) _numImageQuality.Enabled = imageJpeg;

            bool isOffice = _currentMode == "pdfdocx" || _currentMode == "pdfxlsx";
            _grpMd.Visible = isMd || isOffice;
            _grpMd.Text = isOffice ? "OCR для сканов PDF → Office" : "Параметры Markdown / OCR";
            _chkForceOcr.Visible = isMd;
            _numThreads.Enabled = !isWord && !isMerge;
        }

        private void OnDragEnterFiles(object sender, DragEventArgs e)
        {
            if (!_isRunning && e.Data != null && e.Data.GetDataPresent(DataFormats.FileDrop))
            {
                e.Effect = DragDropEffects.Copy;
            }
            else
            {
                e.Effect = DragDropEffects.None;
            }
        }

        private void OnDragDropFiles(object sender, DragEventArgs e)
        {
            if (_isRunning || e.Data == null) return;
            string[] dropped = e.Data.GetData(DataFormats.FileDrop) as string[];
            if (dropped != null && dropped.Length > 0)
            {
                AddInputPaths(dropped, _chkRecursive.Checked);
            }
        }

        private void OnFormKeyDown(object sender, KeyEventArgs e)
        {
            if (e.KeyCode == Keys.F1)
            {
                e.SuppressKeyPress = true;
                ShowUserGuide();
            }
            else if (e.Control && e.Shift && e.KeyCode == Keys.O)
            {
                e.SuppressKeyPress = true;
                if (!_isRunning) BrowseFolder();
            }
            else if (e.Control && e.KeyCode == Keys.O)
            {
                e.SuppressKeyPress = true;
                if (!_isRunning) BrowseFiles();
            }
            else if (e.Control && e.KeyCode == Keys.A && !(_logBox.Focused || ActiveControl is TextBox))
            {
                e.SuppressKeyPress = true;
                if (!_isRunning) SetAllChecked(true);
            }
            else if (e.KeyCode == Keys.Delete && _listView.Focused)
            {
                e.SuppressKeyPress = true;
                if (!_isRunning) RemoveSelectedItems();
            }
            else if (e.KeyCode == Keys.F5)
            {
                e.SuppressKeyPress = true;
                if (!_isRunning) StartBatch();
            }
            else if (e.KeyCode == Keys.Escape && _isRunning)
            {
                e.SuppressKeyPress = true;
                RequestStop();
            }
        }

        private void BrowseFiles()
        {
            using (OpenFileDialog dlg = new OpenFileDialog())
            {
                dlg.Title = "Выберите документы или изображения";
                dlg.Multiselect = true;
                dlg.Filter =
                    "Все поддерживаемые|*.doc;*.docx;*.rtf;*.xls;*.xlsx;*.xlsm;*.xlsb;*.pdf;*.html;*.htm;*.txt;*.csv;*.json;*.xml;*.epub;*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.webp|" +
                    "Документы Word (*.doc;*.docx;*.rtf;*.xls;*.xlsx;*.xlsm;*.xlsb)|*.doc;*.docx;*.rtf;*.xls;*.xlsx;*.xlsm;*.xlsb|" +
                    "PDF (*.pdf)|*.pdf|" +
                    "Все файлы (*.*)|*.*";
                if (dlg.ShowDialog(this) == DialogResult.OK && dlg.FileNames.Length > 0)
                {
                    AddInputPaths(dlg.FileNames, false);
                }
            }
        }

        private void BrowseFolder()
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Выберите папку с файлами для обработки";
                if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrEmpty(dlg.SelectedPath))
                {
                    AddInputPaths(new[] { dlg.SelectedPath }, _chkRecursive.Checked);
                }
            }
        }

        private void BrowseOutputDir()
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Папка для сохранения результатов";
                if (!string.IsNullOrEmpty(_txtOutputDir.Text) && Directory.Exists(_txtOutputDir.Text))
                {
                    dlg.SelectedPath = _txtOutputDir.Text;
                }
                if (dlg.ShowDialog(this) == DialogResult.OK)
                {
                    _txtOutputDir.Text = dlg.SelectedPath;
                }
            }
        }

        private void AddInputPaths(IList<string> paths, bool recursive)
        {
            int skippedUnsup;
            int skippedGen;
            List<FileItem> scanned = FileScanner.ScanPaths(paths, recursive, true, out skippedUnsup, out skippedGen);
            int added = 0;

            _suppressItemCheck = true;
            _listView.ShowItemToolTips = true;
            _listView.BeginUpdate();
            try
            {
                for (int i = 0; i < scanned.Count; i++)
                {
                    FileItem fi = scanned[i];
                    if (!_pathSet.Add(fi.FullPath)) continue;
                    _items.Add(fi);
                    ListViewItem lvi = CreateListViewItem(fi);
                    _listView.Items.Add(lvi);
                    _lviByPath[fi.FullPath] = lvi;
                    added++;
                }
            }
            finally
            {
                _listView.EndUpdate();
                _suppressItemCheck = false;
            }

            RefreshCompatibilityIndicators();
            StartPdfAssessment(scanned);
            if (added > 0 || skippedUnsup > 0 || skippedGen > 0)
            {
                AppendLogLine(string.Format("Добавлено файлов: {0} (всего в списке: {1}, пропущено неподдерж.: {2}, готовых результатов: {3}).",
                    added, _items.Count, skippedUnsup, skippedGen));
            }
        }

        private void StartPdfAssessment(List<FileItem> scanned)
        {
            List<FileItem> pdfs = scanned.FindAll(delegate(FileItem f) { return f.Category == "pdf"; });
            if (pdfs.Count == 0) return;
            if (pdfs.Count > 20) AppendLogLine("Предварительно анализируются первые 20 PDF в пакете.");
            ThreadPool.QueueUserWorkItem(delegate
            {
                lock (_assessmentLock)
                {
                int limit = Math.Min(20, pdfs.Count);
                for (int i = 0; i < limit; i++)
                {
                    FileItem item = pdfs[i];
                    string result;
                    try
                    {
                        result = item.SizeBytes <= 0 || item.SizeBytes > 30L * 1024 * 1024
                            ? "Анализ пропущен: неизвестный размер или более 30 МБ"
                            : PdfEngine.AssessOfficePdf(item.FullPath);
                    }
                    catch (Exception ex) { result = "Анализ недоступен: " + ex.Message; }
                    if (IsDisposed || Disposing) return;
                    try
                    {
                        string summary = result;
                        BeginInvoke((MethodInvoker)delegate
                        {
                            ListViewItem row;
                            if (!_lviByPath.TryGetValue(item.FullPath, out row) || row.Tag != item) return;
                            item.PdfAssessment = summary;
                            row.ToolTipText = summary;
                            AppendLogLine("[АНАЛИЗ] " + item.Name + ": " + summary);
                        });
                    }
                    catch (InvalidOperationException) { return; }
                }
                }
            });
        }

        private ListViewItem CreateListViewItem(FileItem fi)
        {
            ListViewItem lvi = new ListViewItem(fi.Name);
            lvi.Checked = fi.Checked;
            lvi.Tag = fi;
            lvi.ToolTipText = fi.PdfAssessment ?? string.Empty;
            lvi.SubItems.Add(AppConstants.CategoryLabel(fi.Category));
            lvi.SubItems.Add(AppConstants.FormatSize(fi.SizeBytes));
            lvi.SubItems.Add(fi.Status);
            lvi.SubItems.Add(fi.DirectoryName);
            return lvi;
        }

        private void ResizeFileColumns()
        {
            if (_listView == null || _listView.Columns.Count < 5) return;
            int available = _listView.ClientSize.Width - SystemInformation.VerticalScrollBarWidth - 8;
            if (available < 360) return;

            int typeWidth;
            int sizeWidth;
            int statusWidth;
            int folderWidth;
            int minNameWidth;
            if (available < 620)
            {
                typeWidth = 62;
                sizeWidth = 72;
                statusWidth = 92;
                folderWidth = 78;
                minNameWidth = 150;
            }
            else
            {
                typeWidth = 76;
                sizeWidth = 84;
                statusWidth = 112;
                folderWidth = Math.Min(190, Math.Max(110, available / 5));
                minNameWidth = 180;
            }
            int nameWidth = Math.Max(minNameWidth, available - typeWidth - sizeWidth - statusWidth - folderWidth);
            _listView.Columns[0].Width = nameWidth;
            _listView.Columns[1].Width = typeWidth;
            _listView.Columns[2].Width = sizeWidth;
            _listView.Columns[3].Width = statusWidth;
            _listView.Columns[4].Width = folderWidth;
        }

        private void MoveSelectedItems(int delta)
        {
            if (_isRunning || _listView.SelectedIndices.Count == 0) return;
            List<int> indices = new List<int>();
            foreach (int idx in _listView.SelectedIndices) indices.Add(idx);
            indices.Sort();
            if (delta > 0) indices.Reverse();

            bool moved = false;
            for (int k = 0; k < indices.Count; k++)
            {
                int i = indices[k];
                int target = i + delta;
                if (target < 0 || target >= _items.Count) continue;
                FileItem tmp = _items[target];
                _items[target] = _items[i];
                _items[i] = tmp;
                moved = true;
            }
            if (!moved) return;

            HashSet<string> selectedPaths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (ListViewItem s in _listView.SelectedItems)
            {
                FileItem fi = s.Tag as FileItem;
                if (fi != null) selectedPaths.Add(fi.FullPath);
            }

            RebuildListView(selectedPaths);
            RefreshCompatibilityIndicators();
        }

        private void RebuildListView(HashSet<string> selectedPaths)
        {
            _suppressItemCheck = true;
            _listView.BeginUpdate();
            try
            {
                _listView.Items.Clear();
                _lviByPath.Clear();
                for (int i = 0; i < _items.Count; i++)
                {
                    FileItem fi = _items[i];
                    ListViewItem lvi = CreateListViewItem(fi);
                    if (selectedPaths != null && selectedPaths.Contains(fi.FullPath)) lvi.Selected = true;
                    _listView.Items.Add(lvi);
                    _lviByPath[fi.FullPath] = lvi;
                }
            }
            finally
            {
                _listView.EndUpdate();
                _suppressItemCheck = false;
            }
        }

        private void OnListItemChecked(object sender, ItemCheckedEventArgs e)
        {
            if (_suppressItemCheck) return;
            FileItem fi = e.Item.Tag as FileItem;
            if (fi != null) fi.Checked = e.Item.Checked;
            UpdateCountersAndBanner();
        }

        private void OnListDoubleClick(object sender, EventArgs e)
        {
            if (_listView.SelectedItems.Count == 0) return;
            FileItem fi = _listView.SelectedItems[0].Tag as FileItem;
            if (fi != null && !string.IsNullOrEmpty(fi.LastError))
            {
                MessageBox.Show(fi.LastError, "Ошибка файла: " + fi.Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private void SetAllChecked(bool check)
        {
            if (_isRunning) return;
            _suppressItemCheck = true;
            _listView.BeginUpdate();
            try
            {
                for (int i = 0; i < _listView.Items.Count; i++)
                {
                    ListViewItem lvi = _listView.Items[i];
                    lvi.Checked = check;
                    FileItem fi = lvi.Tag as FileItem;
                    if (fi != null) fi.Checked = check;
                }
            }
            finally
            {
                _listView.EndUpdate();
                _suppressItemCheck = false;
            }
            UpdateCountersAndBanner();
        }

        private void RemoveSelectedItems()
        {
            if (_isRunning || _listView.SelectedItems.Count == 0) return;
            HashSet<string> toRemove = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (ListViewItem lvi in _listView.SelectedItems)
            {
                FileItem fi = lvi.Tag as FileItem;
                if (fi != null) toRemove.Add(fi.FullPath);
            }
            for (int i = _items.Count - 1; i >= 0; i--)
            {
                if (toRemove.Contains(_items[i].FullPath))
                {
                    _pathSet.Remove(_items[i].FullPath);
                    _items.RemoveAt(i);
                }
            }
            RebuildListView(null);
            RefreshCompatibilityIndicators();
        }

        private void ClearAllItems()
        {
            if (_isRunning) return;
            _items.Clear();
            _pathSet.Clear();
            _lviByPath.Clear();
            _listView.Items.Clear();
            _lastStats = null;
            _btnRetryFailed.Enabled = false;
            _btnExportCsv.Enabled = false;
            UpdateCountersAndBanner();
        }

        private void RefreshCompatibilityIndicators()
        {
            _listView.BeginUpdate();
            try
            {
                for (int i = 0; i < _listView.Items.Count; i++)
                {
                    ListViewItem lvi = _listView.Items[i];
                    FileItem fi = lvi.Tag as FileItem;
                    if (fi == null) continue;
                    bool ok = AppConstants.IsCategorySupportedInMode(fi.Category, _currentMode);
                    if (ok)
                    {
                        if (fi.Status == "Не подходит") fi.Status = "Готов";
                        ApplyStatusColor(lvi, fi.Status);
                    }
                    else
                    {
                        fi.Status = "Не подходит";
                        lvi.ForeColor = _skipColor;
                    }
                    lvi.SubItems[3].Text = fi.Status;
                }
            }
            finally
            {
                _listView.EndUpdate();
            }
            UpdateCountersAndBanner();
        }

        private void UpdateCountersAndBanner()
        {
            int total = _items.Count;
            int checkedCount = 0;
            int compatibleChecked = 0;
            int pdfChecked = 0;
            int wordChecked = 0;
            int imageChecked = 0;
            int otherChecked = 0;
            long totalBytes = 0;

            for (int i = 0; i < _items.Count; i++)
            {
                FileItem fi = _items[i];
                if (!fi.Checked) continue;
                checkedCount++;
                totalBytes += fi.SizeBytes;
                if (AppConstants.IsCategorySupportedInMode(fi.Category, _currentMode)) compatibleChecked++;
                if (fi.Category == "pdf") pdfChecked++;
                else if (fi.Category == "word" || fi.Category == "excel") wordChecked++;
                else if (fi.Category == "image") imageChecked++;
                else otherChecked++;
            }

            if (total == 0)
            {
                _lblCounters.Text = "Добавьте документы перетаскиванием или кнопками «+ Файлы» / «+ Папка». Оригиналы сохраняются.";
                _bannerPanel.Visible = false;
                _suggestedMode = null;
                UpdateSizeEstimate();
                return;
            }

            _lblCounters.Text = string.Format("Всего: {0}  •  Отмечено: {1} ({2})  •  Подойдёт для «{3}»: {4}",
                total, checkedCount, AppConstants.FormatSize(totalBytes),
                AppConstants.ModeDisplayName(_currentMode), compatibleChecked);

            if (checkedCount > 0 && compatibleChecked == 0)
            {
                if (imageChecked > 0 && wordChecked == 0 && pdfChecked == 0 && otherChecked == 0)
                    _suggestedMode = "image-convert";
                else if (wordChecked > 0 && pdfChecked == 0 && imageChecked == 0 && otherChecked == 0)
                    _suggestedMode = "word";
                else if (pdfChecked > 0 && wordChecked == 0 && imageChecked == 0 && otherChecked == 0)
                    _suggestedMode = "pdf";
                else _suggestedMode = "md";

                _lblBannerText.Text = string.Format(
                    "Ни один из отмеченных файлов ({0}) не подходит для «{1}».",
                    checkedCount, AppConstants.ModeDisplayName(_currentMode));
                _btnBannerSwitch.Text = "→ " + AppConstants.ModeDisplayName(_suggestedMode);
                _bannerPanel.Visible = true;
            }
            else
            {
                _bannerPanel.Visible = false;
                _suggestedMode = null;
            }
            UpdateSizeEstimate();
        }

        private void UpdateSizeEstimate()
        {
            if (_lblEstHeadline == null || _numDpi == null) return;
            try
            {
                BatchOptions opts = ReadOptionsFromUiForEstimate();
                SizeEstimate est = SizeEstimator.EstimateBatch(_items, opts);
                _lblEstHeadline.Text = est.Headline;
                _lblEstDetail.Text = est.Detail;
                if (_lblEstInline != null)
                {
                    _lblEstInline.Text = "Прогноз: " + est.Headline;
                }
            }
            catch
            {
            }
        }

        private BatchOptions ReadOptionsFromUiForEstimate()
        {
            BatchOptions o = ReadOptionsFromUi();
            // Читаем ещё не подтверждённый Enter текст из NumericUpDown при быстром наборе
            int parsedInt;
            if (int.TryParse(_numDpi.Text.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out parsedInt) &&
                parsedInt >= 48 && parsedInt <= 600)
            {
                o.Dpi = parsedInt;
            }
            if (int.TryParse(_numQuality.Text.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out parsedInt) &&
                parsedInt >= 15 && parsedInt <= 95)
            {
                o.Quality = parsedInt;
            }
            if (int.TryParse(_numSplitEvery.Text.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out parsedInt) &&
                parsedInt >= 1 && parsedInt <= 1000)
            {
                o.SplitEvery = parsedInt;
            }
            double parsedDbl;
            string normI = (_numIntensity.Text ?? string.Empty).Trim().Replace(',', '.');
            if (double.TryParse(normI, NumberStyles.Float, CultureInfo.InvariantCulture, out parsedDbl) &&
                parsedDbl >= 0.0 && parsedDbl <= 1.0)
            {
                o.Intensity = parsedDbl;
            }
            string normR = (_numRotate.Text ?? string.Empty).Trim().Replace(',', '.');
            if (double.TryParse(normR, NumberStyles.Float, CultureInfo.InvariantCulture, out parsedDbl) &&
                parsedDbl >= 0.0 && parsedDbl <= 15.0)
            {
                o.MaxRotateDeg = parsedDbl;
            }
            return o;
        }

        private string GetImageResizeMode()
        {
            if (_cbImageResizeMode == null) return "none";
            switch (_cbImageResizeMode.SelectedIndex)
            {
                case 1: return "max_side";
                case 2: return "percent";
                case 3: return "width";
                case 4: return "height";
                default: return "none";
            }
        }

        private string GetSelectedWordMode()
        {
            if (_rbWordSimple.Checked) return "simple";
            if (_rbWordMerge.Checked) return "merge";
            if (_rbWordMergeScan.Checked) return "merge_scan";
            return "scan";
        }

        private BatchOptions ReadOptionsFromUi()
        {
            BatchOptions o = new BatchOptions();
            o.Mode = _currentMode;
            o.WordMode = GetSelectedWordMode();
            o.Dpi = (int)_numDpi.Value;
            o.Quality = (int)_numQuality.Value;
            o.Intensity = (double)_numIntensity.Value;
            o.Grayscale = _chkGrayscale.Checked;
            o.MaxRotateDeg = (double)_numRotate.Value;
            o.PageRange = _txtPages.Text.Trim();
            o.StampText = _txtStamp.Text.Trim();
            o.SplitEvery = (int)_numSplitEvery.Value;
            o.OcrLang = string.IsNullOrWhiteSpace(_txtOcrLang.Text) ? "rus+eng" : _txtOcrLang.Text.Trim();
            o.OcrDpi = (int)_numOcrDpi.Value;
            o.ForceOcr = _chkForceOcr.Checked;
            o.OutputDir = _txtOutputDir.Text.Trim();
            o.KeepTree = _chkKeepTree.Checked;
            o.NoOverwrite = _chkNoOverwrite.Checked;
            o.UseCache = _chkUseCache.Checked;
            o.Recursive = _chkRecursive.Checked;
            o.Threads = (int)_numThreads.Value;
            o.MergeName = _currentMode == "merge" ? _txtMergePdfName.Text.Trim() : _txtMergeName.Text.Trim();
            o.ImageFormat = _cbImageFormat != null && _cbImageFormat.SelectedIndex == 1 ? "png" : "jpeg";
            o.ImageQuality = _numImageQuality != null ? (int)_numImageQuality.Value : 85;
            int resizeValue = _numImageResizeValue != null ? (int)_numImageResizeValue.Value : 0;
            string resizeMode = GetImageResizeMode();
            o.ImageMaxSide = resizeMode == "max_side" && resizeValue > 0 ? resizeValue : 0;
            o.ImagePercent = resizeMode == "percent" && resizeValue > 0 && resizeValue <= 100 ? resizeValue : 0;
            o.ImageWidth = resizeMode == "width" && resizeValue > 0 ? resizeValue : 0;
            o.ImageHeight = resizeMode == "height" && resizeValue > 0 ? resizeValue : 0;
            o.ImageNameTemplate = _txtImageNameTemplate != null ? _txtImageNameTemplate.Text.Trim() : string.Empty;
            o.ImageStartNumber = _numImageStartNumber != null ? (int)_numImageStartNumber.Value : 1;
            o.ImageWatermarkText = _txtImageWatermark != null ? _txtImageWatermark.Text.Trim() : string.Empty;
            o.ImageWatermarkPosition = _cbImageWatermarkPos != null && _cbImageWatermarkPos.SelectedItem != null
                ? Convert.ToString(_cbImageWatermarkPos.SelectedItem) : "br";
            o.ImageWatermarkOpacity = _numImageWatermarkOpacity != null ? (int)_numImageWatermarkOpacity.Value : 60;
            return o;
        }

        private void StartBatch()
        {
            if (_isRunning) return;
            if (!RuntimeProfile.EnsureVerified())
            {
                MessageBox.Show("Ошибка целостности сборки (код E-SIG).", AppConstants.AppName,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
                return;
            }

            List<FileItem> snapshot = new List<FileItem>();
            int compat = 0;
            for (int i = 0; i < _items.Count; i++)
            {
                if (_items[i].Checked)
                {
                    snapshot.Add(_items[i]);
                    if (AppConstants.IsCategorySupportedInMode(_items[i].Category, _currentMode)) compat++;
                }
            }
            if (snapshot.Count == 0)
            {
                MessageBox.Show("Добавьте и отметьте галочкой хотя бы один файл.", AppConstants.AppName,
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            if (compat == 0)
            {
                MessageBox.Show("Среди отмеченных файлов нет подходящих для режима «" +
                    AppConstants.ModeDisplayName(_currentMode) + "». Переключите режим.",
                    AppConstants.AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            BatchOptions opts = ReadOptionsFromUi();
            SetRunningState(true);
            _btnPause.Enabled = false;
            _lblProgress.Text = "Проверка входов и назначения...";
            _cancelEvent = new ManualResetEvent(false);
            ManualResetEvent inspectionCancel = _cancelEvent;
            _workerThread = new Thread(delegate()
            {
                PreflightResult plan = null;
                Exception failure = null;
                try { plan = BatchPreflight.Inspect(snapshot, opts, delegate { return inspectionCancel.WaitOne(0); }); }
                catch (Exception ex) { failure = ex; }
                SafeUi(delegate
                {
                    bool cancelled = inspectionCancel.WaitOne(0);
                    if (_cancelEvent == inspectionCancel) _cancelEvent = null;
                    inspectionCancel.Dispose();
                    if (cancelled || failure is OperationCanceledException)
                    {
                        SetRunningState(false);
                        _lblProgress.Text = "Проверка отменена";
                        return;
                    }
                    if (failure != null || plan == null || plan.Errors.Count > 0)
                    {
                        SetRunningState(false);
                        string error = failure != null ? failure.Message : (plan == null ? "Проверка не выполнена" : string.Join("\n", plan.Errors.ToArray()));
                        AppendLogLine("[ОШИБКА] Preflight: " + error);
                        MessageBox.Show(error, "Нельзя запустить пакет", MessageBoxButtons.OK, MessageBoxIcon.Error);
                        return;
                    }
                    if (MessageBox.Show(plan.Summary() + "\nНачать обработку?", "Проверка перед запуском",
                            MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                    {
                        SetRunningState(false);
                        _lblProgress.Text = "Запуск отменён";
                        return;
                    }
                    StartApprovedBatch(snapshot, opts, compat);
                });
            });
            _workerThread.IsBackground = true;
            _workerThread.Start();
        }

        private void StartApprovedBatch(List<FileItem> snapshot, BatchOptions opts, int compat)
        {
            _lastOutputDir = !string.IsNullOrWhiteSpace(opts.OutputDir)
                ? opts.OutputDir
                : Path.GetDirectoryName(snapshot[0].FullPath);

            SaveCurrentSettings();
            SetRunningState(true);
            _progress.Value = 0;
            _progress.Maximum = Math.Max(1, compat);
            _lblProgress.Text = "Запуск...";
            AppendLogLine("------------------------------------------------------------------");
            AppendLogLine(string.Format("Старт: режим «{0}», файлов: {1}, потоков: {2}",
                AppConstants.ModeDisplayName(opts.Mode), compat,
                (opts.Mode == "word" || opts.Mode == "merge") ? 1 : opts.Threads));

            _cancelEvent = new ManualResetEvent(false);
            _pauseEvent = new ManualResetEvent(true);
            _isPaused = false;

            _workerThread = new Thread(delegate()
            {
                BatchStats stats = null;
                Exception fatal = null;
                try
                {
                    stats = BatchProcessor.RunBatch(
                        snapshot, opts, _cancelEvent, _pauseEvent,
                        delegate(string line) { EnqueueLog(line); },
                        delegate(int cur, int total, string label) { EnqueueProgress(cur, total, label); },
                        delegate(string path, string status) { EnqueueStatus(path, status); });
                }
                catch (Exception ex)
                {
                    fatal = ex;
                    EnqueueLog("[КРИТИЧЕСКАЯ ОШИБКА] " + ex.Message);
                }

                SafeUi(delegate
                {
                    FlushUiQueues();
                    SetRunningState(false);
                    if (_cancelEvent != null) { _cancelEvent.Dispose(); _cancelEvent = null; }
                    if (_pauseEvent != null) { _pauseEvent.Dispose(); _pauseEvent = null; }
                    _lastStats = stats;

                    if (stats != null)
                    {
                        _btnRetryFailed.Enabled = stats.FailedInputPaths.Count > 0;
                        _btnExportCsv.Enabled = stats.Records.Count > 0;
                        if (stats.OutputFiles.Count > 0)
                        {
                            string firstOut = stats.OutputFiles[0];
                            _lastOutputDir = Directory.Exists(firstOut) ? firstOut : Path.GetDirectoryName(firstOut);
                            _btnOpenOut.Enabled = Directory.Exists(_lastOutputDir);
                        }
                        _lblProgress.Text = string.Format("Готово: {0} | Ошибок: {1} | Время: {2}",
                            stats.Succeeded, stats.Failed, RuntimeProfile.FormatDuration(stats.ElapsedSeconds));
                    }
                    else if (fatal != null)
                    {
                        _lblProgress.Text = "Сбой обработки";
                    }
                });
            });
            _workerThread.IsBackground = true;
            _workerThread.Start();
        }

        private void TogglePause()
        {
            if (!_isRunning || _pauseEvent == null) return;
            _isPaused = !_isPaused;
            if (_isPaused)
            {
                _pauseEvent.Reset();
                _btnPause.Text = "▶ Продолжить";
                _lblProgress.Text = "На паузе...";
                AppendLogLine("[ПАУЗА] Обработка приостановлена пользователем.");
            }
            else
            {
                _pauseEvent.Set();
                _btnPause.Text = "⏸ Пауза";
                AppendLogLine("[ПРОДОЛЖЕНИЕ] Обработка возобновлена.");
            }
        }

        private void RequestStop()
        {
            if (!_isRunning) return;
            if (_pauseEvent != null) _pauseEvent.Set();
            if (_cancelEvent != null) _cancelEvent.Set();
            _btnStop.Enabled = false;
            _btnPause.Enabled = false;
            _lblProgress.Text = "Остановка после текущей страницы...";
            AppendLogLine("[СТОП] Запрошена отмена обработки...");
        }

        private void RetryFailedItems()
        {
            if (_isRunning || _lastStats == null || _lastStats.FailedInputPaths.Count == 0) return;
            HashSet<string> failed = new HashSet<string>(_lastStats.FailedInputPaths, StringComparer.OrdinalIgnoreCase);
            _suppressItemCheck = true;
            _listView.BeginUpdate();
            try
            {
                for (int i = 0; i < _listView.Items.Count; i++)
                {
                    ListViewItem lvi = _listView.Items[i];
                    FileItem fi = lvi.Tag as FileItem;
                    if (fi == null) continue;
                    bool isFail = failed.Contains(fi.FullPath);
                    lvi.Checked = isFail;
                    fi.Checked = isFail;
                    if (isFail)
                    {
                        fi.Status = "Повтор";
                        lvi.SubItems[3].Text = fi.Status;
                        lvi.ForeColor = _textPrimary;
                    }
                }
            }
            finally
            {
                _listView.EndUpdate();
                _suppressItemCheck = false;
            }
            UpdateCountersAndBanner();
            StartBatch();
        }

        private void ExportCsvReportDialog()
        {
            if (_lastStats == null || _lastStats.Records.Count == 0) return;
            using (SaveFileDialog dlg = new SaveFileDialog())
            {
                dlg.Title = "Сохранить отчёт обработки (Excel CSV)";
                dlg.Filter = "CSV (разделитель ';', UTF-8 BOM)|*.csv";
                dlg.FileName = string.Format("converter_report_{0:yyyyMMdd_HHmmss}.csv", DateTime.Now);
                if (!string.IsNullOrEmpty(_lastOutputDir) && Directory.Exists(_lastOutputDir))
                {
                    dlg.InitialDirectory = _lastOutputDir;
                }
                if (dlg.ShowDialog(this) == DialogResult.OK)
                {
                    try
                    {
                        BatchProcessor.WriteCsvReport(dlg.FileName, _lastStats);
                        AppendLogLine("[ОТЧЁТ] CSV сохранён: " + dlg.FileName);
                    }
                    catch (Exception ex)
                    {
                        MessageBox.Show("Не удалось сохранить CSV: " + ex.Message, AppConstants.AppName,
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                }
            }
        }

        private void SetRunningState(bool running)
        {
            _isRunning = running;
            _isPaused = false;
            _btnRun.Enabled = !running;
            _btnPause.Enabled = running;
            _btnPause.Text = "⏸ Пауза";
            _btnStop.Enabled = running;
            _btnAddFiles.Enabled = !running;
            _btnAddFolder.Enabled = !running;
            _btnMoveUp.Enabled = !running;
            _btnMoveDown.Enabled = !running;
            _btnCheckAll.Enabled = !running;
            _btnUncheckAll.Enabled = !running;
            _btnRemoveSelected.Enabled = !running;
            _btnClearAll.Enabled = !running;
            _settingsHost.Enabled = !running;
            if (running) _btnRetryFailed.Enabled = false;
            foreach (Button b in _modeButtons.Values) b.Enabled = !running;
        }

        private void OpenLastOutputFolder()
        {
            if (!string.IsNullOrEmpty(_lastOutputDir) && Directory.Exists(_lastOutputDir))
            {
                try { Process.Start("explorer.exe", _lastOutputDir); } catch { }
            }
        }

        private void OpenWebsite()
        {
            try
            {
                RuntimeProfile.RequireValid();
                Process.Start(RuntimeProfile.SiteUrl);
            }
            catch
            {
            }
        }

        private void UpdateSendToButtonState()
        {
            if (_btnSendTo == null || _btnSendTo.IsDisposed) return;
            string existingTarget;
            SendToStatus st = SendToHelper.GetStatus(Application.ExecutablePath, out existingTarget);
            if (st == SendToStatus.InstalledCurrent)
            {
                _btnSendTo.Text = "✓ Убрать из SendTo";
                _btnSendTo.BackColor = _surface;
                _btnSendTo.ForeColor = _okColor;
                _btnSendTo.FlatAppearance.BorderColor = _border;
                if (_headerTip != null)
                {
                    _headerTip.SetToolTip(_btnSendTo,
                        "Ярлык установлен в меню «Отправить» (ПКМ → Отправить → Converter Unified (Native)). Нажмите, чтобы удалить.");
                }
            }
            else if (st == SendToStatus.InstalledOtherPath)
            {
                _btnSendTo.Text = "Обновить SendTo";
                _btnSendTo.BackColor = _warnBg;
                _btnSendTo.ForeColor = _warnText;
                _btnSendTo.FlatAppearance.BorderColor = _warnBorder;
                if (_headerTip != null)
                {
                    _headerTip.SetToolTip(_btnSendTo,
                        "Ярлык SendTo указывает на другой файл: " + existingTarget + ". Нажмите, чтобы обновить на текущую версию.");
                }
            }
            else
            {
                _btnSendTo.Text = "Добавить в SendTo";
                _btnSendTo.BackColor = _accentTint;
                _btnSendTo.ForeColor = _accentDark;
                _btnSendTo.FlatAppearance.BorderColor = _accentBorder;
                if (_headerTip != null)
                {
                    _headerTip.SetToolTip(_btnSendTo,
                        "Добавить ярлык в меню Windows «Отправить» (ПКМ по файлу/папке → Отправить → Converter Unified (Native)).");
                }
            }
        }

        private void ToggleSendToShortcut()
        {
            try
            {
                string existingTarget;
                SendToStatus st = SendToHelper.GetStatus(Application.ExecutablePath, out existingTarget);
                if (st == SendToStatus.InstalledCurrent)
                {
                    string removedPath;
                    SendToHelper.Remove(out removedPath);
                    AppendLogLine("Ярлык удалён из меню «Отправить»: " + removedPath);
                }
                else if (st == SendToStatus.InstalledOtherPath)
                {
                    DialogResult dr = MessageBox.Show(
                        this,
                        "Ярлык в меню «Отправить» уже существует, но указывает на другой файл:\n" +
                        existingTarget + "\n\n" +
                        "Да — обновить ярлык на текущий .exe\n" +
                        "Нет — удалить ярлык из меню «Отправить»",
                        "Меню «Отправить» (SendTo)",
                        MessageBoxButtons.YesNoCancel,
                        MessageBoxIcon.Question);
                    if (dr == DialogResult.Cancel) return;
                    if (dr == DialogResult.Yes)
                    {
                        string linkPath = SendToHelper.Install(Application.ExecutablePath);
                        AppendLogLine("Ярлык SendTo обновлён на текущий файл: " + linkPath);
                    }
                    else
                    {
                        string removedPath;
                        SendToHelper.Remove(out removedPath);
                        AppendLogLine("Ярлык удалён из меню «Отправить»: " + removedPath);
                    }
                }
                else
                {
                    string linkPath = SendToHelper.Install(Application.ExecutablePath);
                    AppendLogLine("Ярлык добавлен в меню «Отправить»: " + linkPath);
                    MessageBox.Show(
                        this,
                        "Ярлык добавлен в меню «Отправить»!\n\n" +
                        "Теперь выделите любые файлы или папки в Проводнике → ПКМ → Отправить → Converter Unified (Native).",
                        "Меню «Отправить» (SendTo)",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Information);
                }
                UpdateSendToButtonState();
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "Ошибка SendTo: " + ex.Message, AppConstants.AppName,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void CheckForUpdates()
        {
            if (_btnUpdate == null || !_btnUpdate.Enabled) return;
            _btnUpdate.Enabled = false;
            _btnUpdate.Text = "Проверка…";
            ThreadPool.QueueUserWorkItem(delegate
            {
                try
                {
                    UpdateInfo update = Updater.FindLatest();
                    BeginInvoke((MethodInvoker)delegate
                    {
                        if (IsDisposed) return;
                        _btnUpdate.Enabled = true;
                        _btnUpdate.Text = "Обновиться";
                        if (update == null)
                        {
                            MessageBox.Show(this, "В GitHub Releases не найден опубликованный релиз Windows.", AppConstants.AppName,
                                MessageBoxButtons.OK, MessageBoxIcon.Information);
                            return;
                        }
                        Version current;
                        if (!Version.TryParse(AppConstants.Version, out current)) current = new Version(0, 0);
                        if (update.Version <= current)
                        {
                            MessageBox.Show(this, "Установлена последняя версия: " + AppConstants.Version + ".", AppConstants.AppName,
                                MessageBoxButtons.OK, MessageBoxIcon.Information);
                            return;
                        }
                        bool selfUpdate = Updater.SupportsSelfUpdate(Application.ExecutablePath);
                        bool hasVerifiedMsi = !string.IsNullOrEmpty(update.InstallerUrl)
                            && !string.IsNullOrEmpty(update.InstallerSha256);
                        string prompt = "Доступна новая версия " + update.Version + " (установлена " + AppConstants.Version + ").\n\n" +
                            (selfUpdate
                                ? "Скачать и установить обновление сейчас? Программа перезапустится."
                                : (hasVerifiedMsi
                                    ? "Скачать MSI, проверить SHA-256 и запустить установщик с подтверждением UAC? Если пакет не подписан, Windows может показать предупреждение «Неизвестный издатель»."
                                    : "В манифесте релиза нет ссылки и контрольной суммы MSI, поэтому обновление из программы невозможно.\nОткрыть страницу релизов для ручной загрузки?") );
                        DialogResult answer = MessageBox.Show(this, prompt,
                            AppConstants.AppName, MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                        if (answer != DialogResult.Yes) return;
                        if (!selfUpdate && !hasVerifiedMsi)
                        {
                            Updater.OpenDownloadPage(update);
                            return;
                        }
                        _btnUpdate.Enabled = false;
                        _btnUpdate.Text = "Загрузка…";
                        ThreadPool.QueueUserWorkItem(delegate
                        {
                            try
                            {
                                if (selfUpdate)
                                    Updater.DownloadAndInstall(update, Application.ExecutablePath);
                                else
                                    Updater.DownloadAndInstallMsi(update);
                                BeginInvoke((MethodInvoker)delegate { Close(); });
                            }
                            catch (Exception ex)
                            {
                                BeginInvoke((MethodInvoker)delegate
                                {
                                    if (IsDisposed) return;
                                    _btnUpdate.Enabled = true;
                                    _btnUpdate.Text = "Обновиться";
                                    MessageBox.Show(this, "Не удалось установить обновление: " + ex.Message, AppConstants.AppName,
                                        MessageBoxButtons.OK, MessageBoxIcon.Error);
                                });
                            }
                        });
                    });
                }
                catch (Exception ex)
                {
                    try
                    {
                        BeginInvoke((MethodInvoker)delegate
                        {
                            if (IsDisposed) return;
                            _btnUpdate.Enabled = true;
                            _btnUpdate.Text = "Обновиться";
                            MessageBox.Show(this, "Не удалось проверить обновления. Проверьте подключение к интернету.\n\n" + ex.Message,
                                AppConstants.AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        });
                    }
                    catch { }
                }
            });
        }

        private void ShowDiagnostics()
        {
            string report = BatchProcessor.BuildEnvironmentReport();
            MessageBox.Show(report, "Диагностика среды — " + AppConstants.AppName,
                MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void ShowUserGuide()
        {
            RuntimeProfile.RequireValid();
            UserGuideDialog.Show(this);
        }

        private void ShowAboutDialog()
        {
            RuntimeProfile.RequireValid();
            GuideDocument guide = null;
            try { guide = UserGuideContent.Load(); } catch { }
            string guideVersion = guide != null && !string.IsNullOrWhiteSpace(guide.guide_version)
                ? guide.guide_version : "—";
            string release = guide != null ? (guide.release_notes ?? string.Empty)
                : "Сведения об обновлении временно недоступны.";
            string next = guide != null ? (guide.next_steps ?? string.Empty)
                : "Проверьте целостность файлов программы.";
            if (release.Length > 360) release = release.Substring(0, 357) + "...";
            if (next.Length > 220) next = next.Substring(0, 217) + "...";

            using (Form dlg = new Form())
            {
                ToolTip aboutTip = new ToolTip();
                List<Font> aboutFonts = new List<Font>();
                dlg.Disposed += delegate
                {
                    aboutTip.Dispose();
                    for (int i = 0; i < aboutFonts.Count; i++) aboutFonts[i].Dispose();
                };
                dlg.Text = "О программе — " + AppConstants.AppName;
                dlg.AutoScaleDimensions = new SizeF(96F, 96F);
                dlg.AutoScaleMode = AutoScaleMode.Dpi;
                dlg.FormBorderStyle = FormBorderStyle.FixedDialog;
                dlg.MaximizeBox = false;
                dlg.MinimizeBox = false;
                dlg.StartPosition = FormStartPosition.CenterParent;
                dlg.BackColor = _surface;
                dlg.ForeColor = _textPrimary;
                Font dialogFont = new Font("Segoe UI", 9.0f);
                aboutFonts.Add(dialogFont);
                dlg.Font = dialogFont;
                dlg.ClientSize = new Size(560, 520);

                int topY = 14;
                if (_logoImage != null)
                {
                    PictureBox pb = new PictureBox();
                    pb.Image = _logoImage;
                    pb.SizeMode = PictureBoxSizeMode.Zoom;
                    pb.Size = new Size(136, 102);
                    pb.Location = new Point((dlg.ClientSize.Width - pb.Width) / 2, topY);
                    pb.BackColor = _surface;
                    pb.Cursor = Cursors.Hand;
                    pb.Click += delegate { OpenWebsite(); };
                    aboutTip.SetToolTip(pb, "Нажмите, чтобы перейти на " + RuntimeProfile.SiteUrl);
                    dlg.Controls.Add(pb);
                    topY += 108;
                }

                Label lblVer = new Label();
                lblVer.Text = string.Format("{0}  v{1} (Native .NET Framework 4.8)",
                    AppConstants.AppName, AppConstants.Version);
                Font versionFont = new Font("Segoe UI Semibold", 12.0f, FontStyle.Bold);
                aboutFonts.Add(versionFont);
                lblVer.Font = versionFont;
                lblVer.TextAlign = ContentAlignment.MiddleCenter;
                lblVer.SetBounds(16, topY, dlg.ClientSize.Width - 32, 25);
                dlg.Controls.Add(lblVer);
                topY += 28;

                Label lblOwner = new Label();
                lblOwner.Text = string.Format("Разработчик: {0}  •  Год: {1}  •  Инструкция v{2}",
                    RuntimeProfile.OwnerName, RuntimeProfile.ReleaseYear, guideVersion);
                lblOwner.ForeColor = _textMuted;
                Font ownerFont = new Font("Segoe UI", 8.5f);
                aboutFonts.Add(ownerFont);
                lblOwner.Font = ownerFont;
                lblOwner.TextAlign = ContentAlignment.MiddleCenter;
                lblOwner.SetBounds(16, topY, dlg.ClientSize.Width - 32, 20);
                dlg.Controls.Add(lblOwner);
                topY += 21;

                Label lblKey = new Label();
                lblKey.Text = "Ключ целостности: OK [" + RuntimeProfile.KeyFingerprint + "]";
                lblKey.ForeColor = _textMuted;
                Font keyFont = new Font("Segoe UI", 8.0f);
                aboutFonts.Add(keyFont);
                lblKey.Font = keyFont;
                lblKey.TextAlign = ContentAlignment.MiddleCenter;
                lblKey.SetBounds(16, topY, dlg.ClientSize.Width - 32, 18);
                dlg.Controls.Add(lblKey);
                topY += 20;

                LinkLabel lnk = new LinkLabel();
                lnk.Text = RuntimeProfile.SiteUrl;
                Font linkFont = new Font("Segoe UI Semibold", 9.5f, FontStyle.Bold);
                aboutFonts.Add(linkFont);
                lnk.Font = linkFont;
                lnk.LinkColor = _accent;
                lnk.TextAlign = ContentAlignment.MiddleCenter;
                lnk.SetBounds(16, topY, dlg.ClientSize.Width - 32, 20);
                lnk.LinkClicked += delegate { OpenWebsite(); };
                dlg.Controls.Add(lnk);
                topY += 29;

                Label lblUpdateTitle = new Label();
                lblUpdateTitle.Text = "Обновление";
                Font updateTitleFont = new Font("Segoe UI Semibold", 9.5f, FontStyle.Bold);
                aboutFonts.Add(updateTitleFont);
                lblUpdateTitle.Font = updateTitleFont;
                lblUpdateTitle.ForeColor = _textPrimary;
                lblUpdateTitle.SetBounds(28, topY, dlg.ClientSize.Width - 56, 19);
                dlg.Controls.Add(lblUpdateTitle);
                topY += 20;

                Label lblUpdate = new Label();
                lblUpdate.Text = release;
                Font updateFont = new Font("Segoe UI", 8.6f);
                aboutFonts.Add(updateFont);
                lblUpdate.Font = updateFont;
                lblUpdate.ForeColor = _textPrimary;
                lblUpdate.AutoSize = false;
                lblUpdate.TextAlign = ContentAlignment.TopLeft;
                lblUpdate.SetBounds(28, topY, dlg.ClientSize.Width - 56, 58);
                dlg.Controls.Add(lblUpdate);
                topY += 62;

                Label lblNextTitle = new Label();
                lblNextTitle.Text = "Дальше";
                Font nextTitleFont = new Font("Segoe UI Semibold", 9.5f, FontStyle.Bold);
                aboutFonts.Add(nextTitleFont);
                lblNextTitle.Font = nextTitleFont;
                lblNextTitle.ForeColor = _textPrimary;
                lblNextTitle.SetBounds(28, topY, dlg.ClientSize.Width - 56, 19);
                dlg.Controls.Add(lblNextTitle);
                topY += 20;

                Label lblNext = new Label();
                lblNext.Text = next;
                Font nextFont = new Font("Segoe UI", 8.6f);
                aboutFonts.Add(nextFont);
                lblNext.Font = nextFont;
                lblNext.ForeColor = _textPrimary;
                lblNext.AutoSize = false;
                lblNext.TextAlign = ContentAlignment.TopLeft;
                lblNext.SetBounds(28, topY, dlg.ClientSize.Width - 56, 42);
                dlg.Controls.Add(lblNext);

                Button btnGuide = MakeSmallButton("Инструкция", 112);
                aboutFonts.Add(btnGuide.Font);
                btnGuide.Location = new Point(16, dlg.ClientSize.Height - 40);
                btnGuide.Click += delegate { ShowUserGuide(); };
                dlg.Controls.Add(btnGuide);

                Button btnSite = MakeSmallButton("Открыть сайт", 120);
                aboutFonts.Add(btnSite.Font);
                btnSite.Location = new Point(dlg.ClientSize.Width - 232, dlg.ClientSize.Height - 40);
                btnSite.Click += delegate { OpenWebsite(); };
                dlg.Controls.Add(btnSite);

                Button btnOk = new RoundedButton();
                btnOk.Text = "Закрыть";
                btnOk.DialogResult = DialogResult.OK;
                btnOk.FlatStyle = FlatStyle.Flat;
                btnOk.FlatAppearance.BorderSize = 0;
                btnOk.BackColor = _accent;
                btnOk.ForeColor = _accentOn;
                btnOk.SetBounds(dlg.ClientSize.Width - 104, dlg.ClientSize.Height - 40, 88, 28);
                dlg.Controls.Add(btnOk);
                dlg.AcceptButton = btnOk;
                dlg.CancelButton = btnOk;
                RoundedUiTheme.Attach(dlg);
                RoundedWindowHelper.Attach(dlg);
                RoundedInputInstaller.Apply(dlg);
                dlg.ShowDialog(this);
            }
        }

        private void OnFormClosingHandler(object sender, FormClosingEventArgs e)
        {
            if (_isRunning)
            {
                DialogResult res = MessageBox.Show(
                    "Обработка ещё выполняется. Остановить и закрыть окно?",
                    AppConstants.AppName, MessageBoxButtons.YesNo, MessageBoxIcon.Question);
                if (res != DialogResult.Yes)
                {
                    e.Cancel = true;
                    return;
                }
                if (_pauseEvent != null) _pauseEvent.Set();
                if (_cancelEvent != null) _cancelEvent.Set();
            }
            try { SaveCurrentSettings(); } catch { }
            if (_uiFlushTimer != null)
            {
                _uiFlushTimer.Stop();
                _uiFlushTimer.Dispose();
                _uiFlushTimer = null;
            }
            if (_headerTip != null)
            {
                _headerTip.Dispose();
                _headerTip = null;
            }
            if (_estimateTip != null)
            {
                _estimateTip.Dispose();
                _estimateTip = null;
            }
            if (_logoImage != null)
            {
                if (_picLogo != null) _picLogo.Image = null;
                _logoImage.Dispose();
                _logoImage = null;
            }
        }

        private void EnqueueLog(string line)
        {
            string stamped = string.Format("[{0:HH:mm:ss}] {1}", DateTime.Now, line);
            lock (_uiQueueLock)
            {
                _pendingLogs.Add(stamped);
            }
        }

        private void EnqueueStatus(string path, string status)
        {
            lock (_uiQueueLock)
            {
                _pendingStatuses[path] = status;
            }
        }

        private void EnqueueProgress(int cur, int total, string label)
        {
            lock (_uiQueueLock)
            {
                _hasPendingProgress = true;
                _pendingProgCur = cur;
                _pendingProgTotal = total;
                _pendingProgLabel = label;
            }
        }

        private void AppendLogLine(string line)
        {
            EnqueueLog(line);
            FlushUiQueues();
        }

        private void SafeUi(Action action)
        {
            if (IsDisposed) return;
            if (InvokeRequired)
            {
                try { BeginInvoke(action); } catch { }
            }
            else
            {
                action();
            }
        }
    }
}
