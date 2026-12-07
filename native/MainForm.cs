using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace ConverterUnified
{
    internal sealed class BufferedListView : ListView
    {
        public BufferedListView()
        {
            DoubleBuffered = true;
            SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint, true);
            UpdateStyles();
        }
    }

    internal sealed class MainForm : Form
    {
        private readonly List<FileItem> _allItems = new List<FileItem>();
        private readonly Dictionary<string, FileItem> _itemByPath =
            new Dictionary<string, FileItem>(StringComparer.OrdinalIgnoreCase);
        private bool _suppressItemCheck;
        private bool _isRunning;
        private ManualResetEvent _cancelEvent;

        private ComboBox _cmbMode;
        private ComboBox _cmbWordMode;
        private Label _lblWordMode;
        private NumericUpDown _numDpi;
        private NumericUpDown _numQuality;
        private TrackBar _trkIntensity;
        private Label _lblIntensityVal;
        private CheckBox _chkGrayscale;
        private NumericUpDown _numRotate;
        private TextBox _txtOcrLang;
        private NumericUpDown _numOcrDpi;
        private CheckBox _chkForceOcr;
        private TextBox _txtOutputDir;
        private CheckBox _chkRecursive;
        private CheckBox _chkNoCache;

        private Panel _pnlScanParams;
        private Panel _pnlOcrParams;

        private TextBox _txtSearch;
        private ComboBox _cmbFilter;
        private BufferedListView _listFiles;
        private Label _lblCounters;
        private Label _lblDropHint;

        private Button _btnAddFiles;
        private Button _btnAddFolder;
        private Button _btnClear;
        private Button _btnStart;
        private Button _btnCancel;
        private Button _btnCheckEnv;
        private Button _btnSendTo;
        private ProgressBar _progress;
        private Label _lblProgress;
        private TextBox _txtLog;

        private sealed class ChoiceItem
        {
            public string Value { get; private set; }
            public string Label { get; private set; }

            public ChoiceItem(string value, string label)
            {
                Value = value;
                Label = label;
            }

            public override string ToString()
            {
                return Label;
            }
        }

        public MainForm(IEnumerable<string> initialPaths)
        {
            BuildUi();
            UpdateModeControls();
            UpdateSendToButtonText();
            if (initialPaths != null)
            {
                List<string> init = new List<string>(initialPaths);
                if (init.Count > 0)
                {
                    AddInputPaths(init, false);
                }
            }
        }

        private void BuildUi()
        {
            Text = string.Format("{0} v{1} — Нативная версия", AppConstants.AppName, AppConstants.Version);
            Size = new Size(1020, 720);
            MinimumSize = new Size(860, 580);
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            BackColor = Color.FromArgb(244, 246, 250);
            AllowDrop = true;
            DragEnter += OnFormDragEnter;
            DragDrop += OnFormDragDrop;
            FormClosing += OnMainFormClosing;

            TryLoadFormIcon();

            // Верхняя панель заголовка
            Panel header = new Panel();
            header.Width = 1004;
            header.Height = 52;
            header.Dock = DockStyle.Top;
            header.BackColor = Color.FromArgb(24, 39, 68);
            header.Padding = new Padding(14, 8, 14, 8);

            Label lblTitle = new Label();
            lblTitle.Text = string.Format("{0} v{1}", AppConstants.AppName, AppConstants.Version);
            lblTitle.ForeColor = Color.White;
            lblTitle.Font = new Font("Segoe UI Semibold", 13f, FontStyle.Bold);
            lblTitle.AutoSize = true;
            lblTitle.Location = new Point(14, 12);
            header.Controls.Add(lblTitle);

            Label lblSub = new Label();
            lblSub.Text = "Нативный Windows .NET • По умолчанию: Word -> PDF с эффектом скана";
            lblSub.ForeColor = Color.FromArgb(190, 208, 236);
            lblSub.Font = new Font("Segoe UI", 9f);
            lblSub.AutoSize = true;
            lblSub.Location = new Point(265, 17);
            header.Controls.Add(lblSub);

            _btnSendTo = new Button();
            _btnSendTo.FlatStyle = FlatStyle.Flat;
            _btnSendTo.FlatAppearance.BorderColor = Color.FromArgb(88, 118, 168);
            _btnSendTo.ForeColor = Color.White;
            _btnSendTo.BackColor = Color.FromArgb(36, 58, 96);
            _btnSendTo.Size = new Size(148, 30);
            _btnSendTo.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnSendTo.Location = new Point(header.Width - 306, 11);
            _btnSendTo.Click += delegate { ToggleSendToShortcut(); };
            header.Controls.Add(_btnSendTo);

            _btnCheckEnv = new Button();
            _btnCheckEnv.Text = "Проверка среды";
            _btnCheckEnv.FlatStyle = FlatStyle.Flat;
            _btnCheckEnv.FlatAppearance.BorderColor = Color.FromArgb(88, 118, 168);
            _btnCheckEnv.ForeColor = Color.White;
            _btnCheckEnv.BackColor = Color.FromArgb(36, 58, 96);
            _btnCheckEnv.Size = new Size(138, 30);
            _btnCheckEnv.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnCheckEnv.Location = new Point(header.Width - 150, 11);
            _btnCheckEnv.Click += delegate { ShowEnvironmentCheck(); };
            header.Controls.Add(_btnCheckEnv);

            // Панель режима и параметров
            GroupBox grpMode = new GroupBox();
            grpMode.Text = "Режим и параметры";
            grpMode.Width = 1004;
            grpMode.Height = 148;
            grpMode.Dock = DockStyle.Top;
            grpMode.Padding = new Padding(10, 6, 10, 6);
            grpMode.BackColor = Color.White;

            Label lblMode = new Label();
            lblMode.Text = "Режим:";
            lblMode.AutoSize = true;
            lblMode.Location = new Point(14, 28);
            grpMode.Controls.Add(lblMode);

            _cmbMode = new ComboBox();
            _cmbMode.DropDownStyle = ComboBoxStyle.DropDownList;
            _cmbMode.Location = new Point(74, 24);
            _cmbMode.Size = new Size(275, 26);
            _cmbMode.Items.Add(new ChoiceItem("word", "Word -> PDF (документы .doc/.docx/.rtf)"));
            _cmbMode.Items.Add(new ChoiceItem("pdf", "PDF -> PDF (эффект скана)"));
            _cmbMode.Items.Add(new ChoiceItem("compress", "Сжатие PDF (без потерь)"));
            _cmbMode.Items.Add(new ChoiceItem("md", "Документы -> Markdown (+ OCR)"));
            _cmbMode.SelectedIndex = 0; // По умолчанию: Word -> PDF
            _cmbMode.SelectedIndexChanged += delegate
            {
                UpdateModeControls();
                RefreshListView();
            };
            grpMode.Controls.Add(_cmbMode);

            _lblWordMode = new Label();
            _lblWordMode.Text = "Действие Word:";
            _lblWordMode.AutoSize = true;
            _lblWordMode.Location = new Point(368, 28);
            grpMode.Controls.Add(_lblWordMode);

            _cmbWordMode = new ComboBox();
            _cmbWordMode.DropDownStyle = ComboBoxStyle.DropDownList;
            _cmbWordMode.Location = new Point(478, 24);
            _cmbWordMode.Size = new Size(265, 26);
            _cmbWordMode.Items.Add(new ChoiceItem("scan", "PDF с эффектом скана (по умолчанию)"));
            _cmbWordMode.Items.Add(new ChoiceItem("simple", "Обычный PDF (векторный текст)"));
            _cmbWordMode.Items.Add(new ChoiceItem("merge_scan", "Объединить в один PDF (скан)"));
            _cmbWordMode.Items.Add(new ChoiceItem("merge", "Объединить в один PDF (вектор)"));
            _cmbWordMode.SelectedIndex = 0; // По умолчанию: scan
            _cmbWordMode.SelectedIndexChanged += delegate { UpdateModeControls(); };
            grpMode.Controls.Add(_cmbWordMode);

            // Подпанель параметров скана
            _pnlScanParams = new Panel();
            _pnlScanParams.Location = new Point(12, 58);
            _pnlScanParams.Size = new Size(960, 40);
            _pnlScanParams.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;

            Label lblDpi = new Label();
            lblDpi.Text = "DPI:";
            lblDpi.AutoSize = true;
            lblDpi.Location = new Point(2, 10);
            _pnlScanParams.Controls.Add(lblDpi);

            _numDpi = new NumericUpDown();
            _numDpi.Minimum = 72;
            _numDpi.Maximum = 400;
            _numDpi.Increment = 25;
            _numDpi.Value = AppConstants.DefaultDpi;
            _numDpi.Location = new Point(38, 7);
            _numDpi.Size = new Size(64, 24);
            _pnlScanParams.Controls.Add(_numDpi);

            Label lblQual = new Label();
            lblQual.Text = "JPEG %:";
            lblQual.AutoSize = true;
            lblQual.Location = new Point(116, 10);
            _pnlScanParams.Controls.Add(lblQual);

            _numQuality = new NumericUpDown();
            _numQuality.Minimum = 15;
            _numQuality.Maximum = 95;
            _numQuality.Increment = 5;
            _numQuality.Value = AppConstants.DefaultQuality;
            _numQuality.Location = new Point(176, 7);
            _numQuality.Size = new Size(58, 24);
            _pnlScanParams.Controls.Add(_numQuality);

            Label lblInt = new Label();
            lblInt.Text = "Эффект скана:";
            lblInt.AutoSize = true;
            lblInt.Location = new Point(250, 10);
            _pnlScanParams.Controls.Add(lblInt);

            _trkIntensity = new TrackBar();
            _trkIntensity.Minimum = 0;
            _trkIntensity.Maximum = 100;
            _trkIntensity.TickFrequency = 10;
            _trkIntensity.Value = (int)Math.Round(AppConstants.DefaultIntensity * 100);
            _trkIntensity.Location = new Point(348, 3);
            _trkIntensity.Size = new Size(150, 32);
            _trkIntensity.ValueChanged += delegate
            {
                if (_lblIntensityVal != null)
                {
                    _lblIntensityVal.Text = string.Format("{0:0.00}", _trkIntensity.Value / 100.0);
                }
            };
            _pnlScanParams.Controls.Add(_trkIntensity);

            _lblIntensityVal = new Label();
            _lblIntensityVal.Text = string.Format("{0:0.00}", AppConstants.DefaultIntensity);
            _lblIntensityVal.AutoSize = true;
            _lblIntensityVal.Location = new Point(502, 10);
            _pnlScanParams.Controls.Add(_lblIntensityVal);

            _chkGrayscale = new CheckBox();
            _chkGrayscale.Text = "Ч/Б (оттенки серого)";
            _chkGrayscale.Checked = true;
            _chkGrayscale.AutoSize = true;
            _chkGrayscale.Location = new Point(555, 9);
            _pnlScanParams.Controls.Add(_chkGrayscale);

            Label lblRot = new Label();
            lblRot.Text = "Поворот ±°:";
            lblRot.AutoSize = true;
            lblRot.Location = new Point(724, 10);
            _pnlScanParams.Controls.Add(lblRot);

            _numRotate = new NumericUpDown();
            _numRotate.DecimalPlaces = 1;
            _numRotate.Increment = 0.2m;
            _numRotate.Minimum = 0m;
            _numRotate.Maximum = 5m;
            _numRotate.Value = 0m;
            _numRotate.Location = new Point(808, 7);
            _numRotate.Size = new Size(58, 24);
            _pnlScanParams.Controls.Add(_numRotate);
            grpMode.Controls.Add(_pnlScanParams);

            // Подпанель параметров OCR / Markdown
            _pnlOcrParams = new Panel();
            _pnlOcrParams.Location = new Point(12, 58);
            _pnlOcrParams.Size = new Size(960, 40);
            _pnlOcrParams.Visible = false;

            Label lblLang = new Label();
            lblLang.Text = "Язык OCR:";
            lblLang.AutoSize = true;
            lblLang.Location = new Point(2, 10);
            _pnlOcrParams.Controls.Add(lblLang);

            _txtOcrLang = new TextBox();
            _txtOcrLang.Text = AppConstants.DefaultOcrLang;
            _txtOcrLang.Location = new Point(78, 7);
            _txtOcrLang.Size = new Size(110, 24);
            _pnlOcrParams.Controls.Add(_txtOcrLang);

            Label lblOcrDpi = new Label();
            lblOcrDpi.Text = "OCR DPI:";
            lblOcrDpi.AutoSize = true;
            lblOcrDpi.Location = new Point(208, 10);
            _pnlOcrParams.Controls.Add(lblOcrDpi);

            _numOcrDpi = new NumericUpDown();
            _numOcrDpi.Minimum = 150;
            _numOcrDpi.Maximum = 600;
            _numOcrDpi.Increment = 50;
            _numOcrDpi.Value = AppConstants.DefaultOcrDpi;
            _numOcrDpi.Location = new Point(272, 7);
            _numOcrDpi.Size = new Size(64, 24);
            _pnlOcrParams.Controls.Add(_numOcrDpi);

            _chkForceOcr = new CheckBox();
            _chkForceOcr.Text = "Принудительный OCR для всех PDF";
            _chkForceOcr.AutoSize = true;
            _chkForceOcr.Location = new Point(358, 9);
            _pnlOcrParams.Controls.Add(_chkForceOcr);
            grpMode.Controls.Add(_pnlOcrParams);

            // Строка папки сохранения и флагов
            Label lblOut = new Label();
            lblOut.Text = "Папка результата:";
            lblOut.AutoSize = true;
            lblOut.Location = new Point(14, 109);
            grpMode.Controls.Add(lblOut);

            _txtOutputDir = new TextBox();
            _txtOutputDir.Location = new Point(140, 106);
            _txtOutputDir.Size = new Size(572, 24);
            _txtOutputDir.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            grpMode.Controls.Add(_txtOutputDir);

            Button btnBrowseOut = new Button();
            btnBrowseOut.Text = "Обзор...";
            btnBrowseOut.Location = new Point(720, 105);
            btnBrowseOut.Size = new Size(80, 26);
            btnBrowseOut.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            btnBrowseOut.Click += delegate { PickOutputDir(); };
            grpMode.Controls.Add(btnBrowseOut);

            _chkRecursive = new CheckBox();
            _chkRecursive.Text = "Подпапки";
            _chkRecursive.AutoSize = true;
            _chkRecursive.Location = new Point(812, 108);
            _chkRecursive.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            grpMode.Controls.Add(_chkRecursive);

            _chkNoCache = new CheckBox();
            _chkNoCache.Text = "Без кэша";
            _chkNoCache.AutoSize = true;
            _chkNoCache.Location = new Point(906, 108);
            _chkNoCache.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            grpMode.Controls.Add(_chkNoCache);

            // Панель кнопок файлов + фильтры
            Panel toolbar = new Panel();
            toolbar.Dock = DockStyle.Top;
            toolbar.Height = 76;
            toolbar.Padding = new Padding(10, 6, 10, 4);

            _btnAddFiles = new Button();
            _btnAddFiles.Text = "+ Файлы";
            _btnAddFiles.BackColor = Color.FromArgb(37, 99, 235);
            _btnAddFiles.ForeColor = Color.White;
            _btnAddFiles.FlatStyle = FlatStyle.Flat;
            _btnAddFiles.FlatAppearance.BorderSize = 0;
            _btnAddFiles.Location = new Point(12, 8);
            _btnAddFiles.Size = new Size(106, 30);
            _btnAddFiles.Click += delegate { PickFiles(); };
            toolbar.Controls.Add(_btnAddFiles);

            _btnAddFolder = new Button();
            _btnAddFolder.Text = "+ Папка";
            _btnAddFolder.BackColor = Color.FromArgb(51, 65, 85);
            _btnAddFolder.ForeColor = Color.White;
            _btnAddFolder.FlatStyle = FlatStyle.Flat;
            _btnAddFolder.FlatAppearance.BorderSize = 0;
            _btnAddFolder.Location = new Point(126, 8);
            _btnAddFolder.Size = new Size(100, 30);
            _btnAddFolder.Click += delegate { PickFolder(); };
            toolbar.Controls.Add(_btnAddFolder);

            _btnClear = new Button();
            _btnClear.Text = "Очистить";
            _btnClear.Location = new Point(234, 8);
            _btnClear.Size = new Size(92, 30);
            _btnClear.Click += delegate
            {
                _allItems.Clear();
                _itemByPath.Clear();
                RefreshListView();
            };
            toolbar.Controls.Add(_btnClear);

            _lblDropHint = new Label();
            _lblDropHint.Text = "Перетащите файлы или папки мышью прямо в окно";
            _lblDropHint.ForeColor = Color.FromArgb(100, 116, 139);
            _lblDropHint.AutoSize = true;
            _lblDropHint.Location = new Point(342, 15);
            toolbar.Controls.Add(_lblDropHint);

            // Вторая строка: галочки + поиск + фильтр
            Button btnSelAll = new Button();
            btnSelAll.Text = "Выбрать все";
            btnSelAll.Location = new Point(12, 44);
            btnSelAll.Size = new Size(102, 25);
            btnSelAll.Click += delegate { SetVisibleChecked(true, false); };
            toolbar.Controls.Add(btnSelAll);

            Button btnSelNone = new Button();
            btnSelNone.Text = "Снять все";
            btnSelNone.Location = new Point(120, 44);
            btnSelNone.Size = new Size(88, 25);
            btnSelNone.Click += delegate { SetVisibleChecked(false, false); };
            toolbar.Controls.Add(btnSelNone);

            Button btnSelCompat = new Button();
            btnSelCompat.Text = "Только подходящие";
            btnSelCompat.Location = new Point(214, 44);
            btnSelCompat.Size = new Size(146, 25);
            btnSelCompat.Click += delegate { SetVisibleChecked(true, true); };
            toolbar.Controls.Add(btnSelCompat);

            Button btnRemoveChecked = new Button();
            btnRemoveChecked.Text = "Удалить отмеч.";
            btnRemoveChecked.Location = new Point(366, 44);
            btnRemoveChecked.Size = new Size(118, 25);
            btnRemoveChecked.Click += delegate { RemoveCheckedItems(); };
            toolbar.Controls.Add(btnRemoveChecked);

            Label lblSearch = new Label();
            lblSearch.Text = "Поиск:";
            lblSearch.AutoSize = true;
            lblSearch.Location = new Point(510, 49);
            toolbar.Controls.Add(lblSearch);

            _txtSearch = new TextBox();
            _txtSearch.Location = new Point(560, 45);
            _txtSearch.Size = new Size(170, 24);
            _txtSearch.TextChanged += delegate { RefreshListView(); };
            toolbar.Controls.Add(_txtSearch);

            _cmbFilter = new ComboBox();
            _cmbFilter.DropDownStyle = ComboBoxStyle.DropDownList;
            _cmbFilter.Location = new Point(738, 45);
            _cmbFilter.Size = new Size(125, 24);
            _cmbFilter.Items.Add(new ChoiceItem("all", "Все типы"));
            _cmbFilter.Items.Add(new ChoiceItem("word", "Word"));
            _cmbFilter.Items.Add(new ChoiceItem("pdf", "PDF"));
            _cmbFilter.Items.Add(new ChoiceItem("html", "HTML"));
            _cmbFilter.Items.Add(new ChoiceItem("text", "Текст"));
            _cmbFilter.Items.Add(new ChoiceItem("data", "Данные"));
            _cmbFilter.Items.Add(new ChoiceItem("epub", "EPUB"));
            _cmbFilter.SelectedIndex = 0;
            _cmbFilter.SelectedIndexChanged += delegate { RefreshListView(); };
            toolbar.Controls.Add(_cmbFilter);

            _lblCounters = new Label();
            _lblCounters.AutoSize = true;
            _lblCounters.Location = new Point(872, 49);
            _lblCounters.ForeColor = Color.FromArgb(30, 41, 59);
            _lblCounters.Font = new Font("Segoe UI Semibold", 9f);
            toolbar.Controls.Add(_lblCounters);

            // Разделитель: список файлов (сверху) и журнал (снизу)
            SplitContainer split = new SplitContainer();
            split.Size = new Size(1004, 380);
            split.Orientation = Orientation.Horizontal;
            split.Panel1MinSize = 60;
            split.Panel2MinSize = 40;
            split.SplitterDistance = 240;
            split.Dock = DockStyle.Fill;
            split.Panel1.Padding = new Padding(12, 2, 12, 4);
            split.Panel2.Padding = new Padding(12, 2, 12, 4);
            Load += delegate
            {
                int avail = split.Height - split.Panel2MinSize - split.SplitterWidth;
                if (avail > split.Panel1MinSize)
                {
                    int target = (int)(split.Height * 0.65);
                    split.SplitterDistance = Math.Max(split.Panel1MinSize, Math.Min(avail, target));
                }
            };

            _listFiles = new BufferedListView();
            _listFiles.Dock = DockStyle.Fill;
            _listFiles.View = View.Details;
            _listFiles.CheckBoxes = true;
            _listFiles.FullRowSelect = true;
            _listFiles.GridLines = true;
            _listFiles.Columns.Add("Файл", 310);
            _listFiles.Columns.Add("Тип", 82);
            _listFiles.Columns.Add("Размер", 92, HorizontalAlignment.Right);
            _listFiles.Columns.Add("Папка", 310);
            _listFiles.Columns.Add("Статус", 150);
            _listFiles.ItemChecked += OnListItemChecked;
            _listFiles.ContextMenuStrip = BuildListContextMenu();
            split.Panel1.Controls.Add(_listFiles);

            _txtLog = new TextBox();
            _txtLog.Dock = DockStyle.Fill;
            _txtLog.Multiline = true;
            _txtLog.ReadOnly = true;
            _txtLog.ScrollBars = ScrollBars.Vertical;
            _txtLog.Font = new Font("Consolas", 9.2f);
            _txtLog.BackColor = Color.FromArgb(15, 23, 42);
            _txtLog.ForeColor = Color.FromArgb(226, 232, 240);
            split.Panel2.Controls.Add(_txtLog);

            // Нижняя панель прогресса и запуска
            Panel footer = new Panel();
            footer.Width = 1004;
            footer.Height = 62;
            footer.Dock = DockStyle.Bottom;
            footer.BackColor = Color.White;
            footer.Padding = new Padding(12, 10, 12, 10);

            _progress = new ProgressBar();
            _progress.Location = new Point(12, 12);
            _progress.Size = new Size(712, 20);
            _progress.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            footer.Controls.Add(_progress);

            _lblProgress = new Label();
            _lblProgress.Text = "Готов к работе. Выберите файлы или папку.";
            _lblProgress.Location = new Point(12, 36);
            _lblProgress.Size = new Size(712, 18);
            _lblProgress.ForeColor = Color.FromArgb(71, 85, 105);
            _lblProgress.Anchor = AnchorStyles.Top | AnchorStyles.Left | AnchorStyles.Right;
            footer.Controls.Add(_lblProgress);

            _btnCancel = new Button();
            _btnCancel.Text = "Отмена";
            _btnCancel.Enabled = false;
            _btnCancel.Location = new Point(footer.Width - 266, 13);
            _btnCancel.Size = new Size(96, 36);
            _btnCancel.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnCancel.Click += delegate { RequestCancel(); };
            footer.Controls.Add(_btnCancel);

            _btnStart = new Button();
            _btnStart.Text = "Запустить";
            _btnStart.BackColor = Color.FromArgb(22, 163, 74);
            _btnStart.ForeColor = Color.White;
            _btnStart.Font = new Font("Segoe UI Semibold", 10f, FontStyle.Bold);
            _btnStart.FlatStyle = FlatStyle.Flat;
            _btnStart.FlatAppearance.BorderSize = 0;
            _btnStart.Location = new Point(footer.Width - 162, 13);
            _btnStart.Size = new Size(150, 36);
            _btnStart.Anchor = AnchorStyles.Top | AnchorStyles.Right;
            _btnStart.Click += delegate { StartConversion(); };
            footer.Controls.Add(_btnStart);

            // Порядок добавления важен для Dock layout
            Controls.Add(split);
            Controls.Add(toolbar);
            Controls.Add(grpMode);
            Controls.Add(footer);
            Controls.Add(header);

            AppendLog(string.Format("{0} v{1} (Native Windows x64) готов.", AppConstants.AppName, AppConstants.Version));
            AppendLog("Режим по умолчанию: Word -> PDF с эффектом скана.");
            RefreshListView();
        }

        private void TryLoadFormIcon()
        {
            try
            {
                Icon associated = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                if (associated != null) Icon = associated;
            }
            catch
            {
            }
        }

        private ContextMenuStrip BuildListContextMenu()
        {
            ContextMenuStrip menu = new ContextMenuStrip();
            menu.Items.Add("Отметить / снять выделенные", null, delegate
            {
                foreach (ListViewItem lvi in _listFiles.SelectedItems)
                {
                    lvi.Checked = !lvi.Checked;
                }
            });
            menu.Items.Add("Открыть папку файла", null, delegate
            {
                if (_listFiles.SelectedItems.Count == 0) return;
                FileItem fi = _listFiles.SelectedItems[0].Tag as FileItem;
                if (fi != null && File.Exists(fi.FullPath))
                {
                    Process.Start("explorer.exe", "/select,\"" + fi.FullPath + "\"");
                }
            });
            menu.Items.Add("Убрать из списка", null, delegate
            {
                List<string> toRemove = new List<string>();
                foreach (ListViewItem lvi in _listFiles.SelectedItems)
                {
                    FileItem fi = lvi.Tag as FileItem;
                    if (fi != null) toRemove.Add(fi.FullPath);
                }
                for (int i = 0; i < toRemove.Count; i++)
                {
                    FileItem rem;
                    if (_itemByPath.TryGetValue(toRemove[i], out rem))
                    {
                        _itemByPath.Remove(toRemove[i]);
                        _allItems.Remove(rem);
                    }
                }
                RefreshListView();
            });
            return menu;
        }

        private string SelectedMode()
        {
            ChoiceItem c = _cmbMode.SelectedItem as ChoiceItem;
            return c != null ? c.Value : AppConstants.DefaultMode;
        }

        private string SelectedWordMode()
        {
            ChoiceItem c = _cmbWordMode.SelectedItem as ChoiceItem;
            return c != null ? c.Value : AppConstants.DefaultWordMode;
        }

        private void SelectModeByValue(string modeValue)
        {
            for (int i = 0; i < _cmbMode.Items.Count; i++)
            {
                ChoiceItem c = _cmbMode.Items[i] as ChoiceItem;
                if (c != null && c.Value == modeValue)
                {
                    _cmbMode.SelectedIndex = i;
                    return;
                }
            }
        }

        private void UpdateModeControls()
        {
            string mode = SelectedMode();
            string wm = SelectedWordMode();
            bool isWord = mode == "word";
            _lblWordMode.Visible = isWord;
            _cmbWordMode.Visible = isWord;

            bool needsScan = mode == "pdf" || (isWord && (wm == "scan" || wm == "merge_scan"));
            _pnlScanParams.Visible = needsScan;
            _pnlOcrParams.Visible = mode == "md";
        }

        private void OnFormDragEnter(object sender, DragEventArgs e)
        {
            if (e.Data != null && e.Data.GetDataPresent(DataFormats.FileDrop))
            {
                e.Effect = DragDropEffects.Copy;
            }
        }

        private void OnFormDragDrop(object sender, DragEventArgs e)
        {
            if (_isRunning) return;
            string[] dropped = e.Data != null ? e.Data.GetData(DataFormats.FileDrop) as string[] : null;
            if (dropped != null && dropped.Length > 0)
            {
                AddInputPaths(dropped, true);
            }
        }

        private void PickFiles()
        {
            using (OpenFileDialog dlg = new OpenFileDialog())
            {
                dlg.Title = "Выберите файлы для конвертации";
                dlg.Multiselect = true;
                dlg.Filter =
                    "Все поддерживаемые|*.doc;*.docx;*.rtf;*.pdf;*.html;*.htm;*.txt;*.csv;*.json;*.xml;*.epub|" +
                    "Документы Word (*.doc;*.docx;*.rtf)|*.doc;*.docx;*.rtf|" +
                    "PDF файлы (*.pdf)|*.pdf|" +
                    "Все файлы (*.*)|*.*";
                if (dlg.ShowDialog(this) == DialogResult.OK && dlg.FileNames.Length > 0)
                {
                    AddInputPaths(dlg.FileNames, true);
                }
            }
        }

        private void PickFolder()
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Выберите папку с документами";
                if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrEmpty(dlg.SelectedPath))
                {
                    AddInputPaths(new string[] { dlg.SelectedPath }, true);
                }
            }
        }

        private void PickOutputDir()
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Папка для сохранения результатов (пусто = рядом с исходным файлом)";
                if (dlg.ShowDialog(this) == DialogResult.OK)
                {
                    _txtOutputDir.Text = dlg.SelectedPath;
                }
            }
        }

        private void AddInputPaths(IEnumerable<string> paths, bool promptOnMismatch)
        {
            int skippedUnsup;
            int skippedGen;
            List<FileItem> scanned = FileScanner.ScanPaths(
                paths, _chkRecursive.Checked, true, out skippedUnsup, out skippedGen);

            string mode = SelectedMode();
            int added = 0;
            int addedCompat = 0;
            List<FileItem> newlyAdded = new List<FileItem>();

            for (int i = 0; i < scanned.Count; i++)
            {
                FileItem item = scanned[i];
                if (_itemByPath.ContainsKey(item.FullPath)) continue;
                bool compat = AppConstants.IsCategorySupportedInMode(item.Category, mode);
                item.Checked = compat;
                item.Status = compat ? "Готов" : "Другой режим";
                _allItems.Add(item);
                _itemByPath[item.FullPath] = item;
                newlyAdded.Add(item);
                added++;
                if (compat) addedCompat++;
            }

            RefreshListView();
            AppendLog(string.Format("Добавлено файлов: {0} (пропущено служебных: {1}, неподдерж.: {2}).",
                added, skippedGen, skippedUnsup));

            if (promptOnMismatch && added > 0 && addedCompat == 0)
            {
                string suggested = AppConstants.SuggestModeForCategories(newlyAdded);
                if (!string.IsNullOrEmpty(suggested) && suggested != mode)
                {
                    DialogResult dr = MessageBox.Show(
                        this,
                        string.Format(
                            "Добавленные файлы ({0} шт.) не подходят для текущего режима «{1}».\n\n" +
                            "Переключить на режим «{2}» и отметить эти файлы?",
                            added, AppConstants.ModeDisplayName(mode), AppConstants.ModeDisplayName(suggested)),
                        "Переключить режим?",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Question);
                    if (dr == DialogResult.Yes)
                    {
                        SelectModeByValue(suggested);
                        for (int i = 0; i < newlyAdded.Count; i++)
                        {
                            if (AppConstants.IsCategorySupportedInMode(newlyAdded[i].Category, suggested))
                            {
                                newlyAdded[i].Checked = true;
                                newlyAdded[i].Status = "Готов";
                            }
                        }
                        RefreshListView();
                    }
                }
            }
        }

        private void RefreshListView()
        {
            string mode = SelectedMode();
            string query = (_txtSearch.Text ?? string.Empty).Trim();
            ChoiceItem fltChoice = _cmbFilter.SelectedItem as ChoiceItem;
            string filterCat = fltChoice != null ? fltChoice.Value : "all";

            _suppressItemCheck = true;
            _listFiles.BeginUpdate();
            try
            {
                _listFiles.Items.Clear();
                int checkedCount = 0;
                int compatCount = 0;

                for (int i = 0; i < _allItems.Count; i++)
                {
                    FileItem fi = _allItems[i];
                    bool compat = AppConstants.IsCategorySupportedInMode(fi.Category, mode);
                    if (compat) compatCount++;
                    if (fi.Checked && compat) checkedCount++;

                    if (filterCat != "all" && fi.Category != filterCat) continue;
                    if (query.Length > 0 &&
                        fi.Name.IndexOf(query, StringComparison.OrdinalIgnoreCase) < 0 &&
                        fi.DirectoryName.IndexOf(query, StringComparison.OrdinalIgnoreCase) < 0)
                    {
                        continue;
                    }

                    ListViewItem lvi = new ListViewItem(fi.Name);
                    lvi.Checked = fi.Checked;
                    lvi.Tag = fi;
                    lvi.SubItems.Add(AppConstants.CategoryLabel(fi.Category));
                    lvi.SubItems.Add(AppConstants.FormatSize(fi.SizeBytes));
                    lvi.SubItems.Add(fi.DirectoryName);
                    string displayStatus = fi.Status;
                    if (!compat && (displayStatus == "Готов" || displayStatus == "Другой режим"))
                    {
                        displayStatus = "Не для режима";
                    }
                    else if (compat && displayStatus == "Другой режим")
                    {
                        displayStatus = "Готов";
                    }
                    lvi.SubItems.Add(displayStatus);
                    if (!compat)
                    {
                        lvi.ForeColor = Color.FromArgb(148, 163, 184);
                    }
                    _listFiles.Items.Add(lvi);
                }

                _lblCounters.Text = string.Format("Всего: {0} | Подходят: {1} | К запуску: {2}",
                    _allItems.Count, compatCount, checkedCount);
            }
            finally
            {
                _listFiles.EndUpdate();
                _suppressItemCheck = false;
            }
        }

        private void OnListItemChecked(object sender, ItemCheckedEventArgs e)
        {
            if (_suppressItemCheck) return;
            FileItem fi = e.Item.Tag as FileItem;
            if (fi != null) fi.Checked = e.Item.Checked;
            UpdateCountersOnly();
        }

        private void UpdateCountersOnly()
        {
            string mode = SelectedMode();
            int checkedCount = 0;
            int compatCount = 0;
            for (int i = 0; i < _allItems.Count; i++)
            {
                bool compat = AppConstants.IsCategorySupportedInMode(_allItems[i].Category, mode);
                if (compat) compatCount++;
                if (_allItems[i].Checked && compat) checkedCount++;
            }
            _lblCounters.Text = string.Format("Всего: {0} | Подходят: {1} | К запуску: {2}",
                _allItems.Count, compatCount, checkedCount);
        }

        private void SetVisibleChecked(bool checkValue, bool onlyCompatible)
        {
            string mode = SelectedMode();
            _suppressItemCheck = true;
            try
            {
                foreach (ListViewItem lvi in _listFiles.Items)
                {
                    FileItem fi = lvi.Tag as FileItem;
                    if (fi == null) continue;
                    bool val = onlyCompatible
                        ? AppConstants.IsCategorySupportedInMode(fi.Category, mode)
                        : checkValue;
                    fi.Checked = val;
                    lvi.Checked = val;
                }
            }
            finally
            {
                _suppressItemCheck = false;
            }
            UpdateCountersOnly();
        }

        private void RemoveCheckedItems()
        {
            for (int i = _allItems.Count - 1; i >= 0; i--)
            {
                if (_allItems[i].Checked)
                {
                    _itemByPath.Remove(_allItems[i].FullPath);
                    _allItems.RemoveAt(i);
                }
            }
            RefreshListView();
        }

        private void StartConversion()
        {
            if (_isRunning) return;
            if (_allItems.Count == 0)
            {
                MessageBox.Show(this, "Сначала добавьте файлы или папку.", AppConstants.AppName,
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            string mode = SelectedMode();
            int ready = 0;
            for (int i = 0; i < _allItems.Count; i++)
            {
                if (_allItems[i].Checked && AppConstants.IsCategorySupportedInMode(_allItems[i].Category, mode))
                {
                    ready++;
                }
            }

            if (ready == 0)
            {
                string suggested = AppConstants.SuggestModeForCategories(_allItems);
                if (!string.IsNullOrEmpty(suggested) && suggested != mode)
                {
                    DialogResult dr = MessageBox.Show(
                        this,
                        string.Format(
                            "Нет отмеченных файлов для режима «{0}».\n\nПереключить на «{1}» и запустить?",
                            AppConstants.ModeDisplayName(mode), AppConstants.ModeDisplayName(suggested)),
                        "Нет подходящих файлов",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Question);
                    if (dr == DialogResult.Yes)
                    {
                        SelectModeByValue(suggested);
                        SetVisibleChecked(true, true);
                        mode = suggested;
                    }
                    else
                    {
                        return;
                    }
                }
                else
                {
                    MessageBox.Show(this, "Отметьте галочками хотя бы один подходящий файл.",
                        AppConstants.AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
            }

            BatchOptions opts = new BatchOptions();
            opts.Mode = mode;
            opts.WordMode = SelectedWordMode();
            opts.Dpi = (int)_numDpi.Value;
            opts.Quality = (int)_numQuality.Value;
            opts.Intensity = _trkIntensity.Value / 100.0;
            opts.Grayscale = _chkGrayscale.Checked;
            opts.MaxRotateDeg = (double)_numRotate.Value;
            opts.OcrDpi = (int)_numOcrDpi.Value;
            opts.OcrLang = string.IsNullOrWhiteSpace(_txtOcrLang.Text) ? AppConstants.DefaultOcrLang : _txtOcrLang.Text.Trim();
            opts.ForceOcr = _chkForceOcr.Checked;
            opts.OutputDir = (_txtOutputDir.Text ?? string.Empty).Trim();
            opts.UseCache = !_chkNoCache.Checked;
            opts.Recursive = _chkRecursive.Checked;

            List<FileItem> snapshot = new List<FileItem>(_allItems);
            _cancelEvent = new ManualResetEvent(false);
            SetRunningState(true);
            _progress.Value = 0;
            _progress.Maximum = Math.Max(1, snapshot.Count);
            AppendLog("----------------------------------------------------------");
            AppendLog("Старт: " + AppConstants.ModeDisplayName(opts.Mode));

            Thread worker = new Thread(delegate()
            {
                BatchStats stats = null;
                try
                {
                    stats = BatchProcessor.RunBatch(
                        snapshot,
                        opts,
                        _cancelEvent,
                        delegate(string line) { AppendLogThreadSafe(line); },
                        delegate(int cur, int total, string label) { UpdateProgressThreadSafe(cur, total, label); },
                        delegate(string path, string st) { UpdateItemStatusThreadSafe(path, st); });
                }
                catch (Exception ex)
                {
                    AppendLogThreadSafe("[КРИТИЧЕСКАЯ ОШИБКА] " + ex.Message);
                }
                finally
                {
                    FinishRunThreadSafe(stats);
                }
            });
            worker.SetApartmentState(ApartmentState.STA);
            worker.IsBackground = true;
            worker.Start();
        }

        private void RequestCancel()
        {
            if (_cancelEvent != null)
            {
                _cancelEvent.Set();
                _lblProgress.Text = "Останавливаем обработку...";
            }
        }

        private void SetRunningState(bool running)
        {
            _isRunning = running;
            _btnStart.Enabled = !running;
            _btnCancel.Enabled = running;
            _btnAddFiles.Enabled = !running;
            _btnAddFolder.Enabled = !running;
            _btnClear.Enabled = !running;
            _cmbMode.Enabled = !running;
            _cmbWordMode.Enabled = !running;
        }

        private void AppendLog(string message)
        {
            string line = string.Format("[{0:HH:mm:ss}] {1}{2}", DateTime.Now, message, Environment.NewLine);
            _txtLog.AppendText(line);
        }

        private void AppendLogThreadSafe(string message)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try
            {
                BeginInvoke((Action)delegate { if (!IsDisposed) AppendLog(message); });
            }
            catch
            {
            }
        }

        private void UpdateProgressThreadSafe(int current, int total, string label)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try
            {
                BeginInvoke((Action)delegate
                {
                    if (IsDisposed) return;
                    _progress.Maximum = Math.Max(1, total);
                    _progress.Value = Math.Max(0, Math.Min(_progress.Maximum, current));
                    _lblProgress.Text = string.Format("{0}/{1}: {2}", current, total, label);
                });
            }
            catch
            {
            }
        }

        private void UpdateItemStatusThreadSafe(string fullPath, string status)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try
            {
                BeginInvoke((Action)delegate
                {
                    if (IsDisposed) return;
                    FileItem fi;
                    if (_itemByPath.TryGetValue(fullPath, out fi)) fi.Status = status;
                    foreach (ListViewItem lvi in _listFiles.Items)
                    {
                        FileItem tag = lvi.Tag as FileItem;
                        if (tag != null && string.Equals(tag.FullPath, fullPath, StringComparison.OrdinalIgnoreCase))
                        {
                            lvi.SubItems[4].Text = status;
                            break;
                        }
                    }
                });
            }
            catch
            {
            }
        }

        private void FinishRunThreadSafe(BatchStats stats)
        {
            if (IsDisposed || !IsHandleCreated) return;
            try
            {
                BeginInvoke((Action)delegate
                {
                    if (IsDisposed) return;
                    SetRunningState(false);
                    if (_cancelEvent != null)
                    {
                        _cancelEvent.Dispose();
                        _cancelEvent = null;
                    }
                    if (stats != null)
                    {
                        _lblProgress.Text = string.Format(
                            "Готово: {0} (из кэша: {1}), пропущено: {2}, ошибок: {3}",
                            stats.Succeeded, stats.FromCache, stats.Skipped, stats.Failed);
                    }
                });
            }
            catch
            {
            }
        }

        private void ShowEnvironmentCheck()
        {
            string report = BatchProcessor.BuildEnvironmentReport();
            AppendLog(report);
            MessageBox.Show(this, report, "Проверка среды", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private static string GetSendToLinkPath()
        {
            string sendTo = Environment.GetFolderPath(Environment.SpecialFolder.SendTo);
            return Path.Combine(sendTo, "Converter Unified (Native).lnk");
        }

        private void UpdateSendToButtonText()
        {
            bool exists = File.Exists(GetSendToLinkPath());
            _btnSendTo.Text = exists ? "Убрать из SendTo" : "Добавить в SendTo";
        }

        private void ToggleSendToShortcut()
        {
            string linkPath = GetSendToLinkPath();
            try
            {
                if (File.Exists(linkPath))
                {
                    File.Delete(linkPath);
                    AppendLog("Ярлык удалён из меню «Отправить»: " + linkPath);
                }
                else
                {
                    Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                    if (shellType == null)
                    {
                        throw new InvalidOperationException("WScript.Shell недоступен.");
                    }
                    object shell = Activator.CreateInstance(shellType);
                    object shortcut = null;
                    try
                    {
                        shortcut = shellType.InvokeMember(
                            "CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { linkPath });
                        Type scType = shortcut.GetType();
                        scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut,
                            new object[] { Application.ExecutablePath });
                        scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut,
                            new object[] { AppDomain.CurrentDomain.BaseDirectory });
                        scType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut,
                            new object[] { "Converter Unified (Native)" });
                        scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
                    }
                    finally
                    {
                        if (shortcut != null && Marshal.IsComObject(shortcut)) Marshal.FinalReleaseComObject(shortcut);
                        if (shell != null && Marshal.IsComObject(shell)) Marshal.FinalReleaseComObject(shell);
                    }
                    AppendLog("Ярлык добавлен в меню «Отправить»: " + linkPath);
                }
                UpdateSendToButtonText();
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "Ошибка SendTo: " + ex.Message, AppConstants.AppName,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void OnMainFormClosing(object sender, FormClosingEventArgs e)
        {
            if (_isRunning)
            {
                DialogResult dr = MessageBox.Show(
                    this, "Идёт обработка файлов. Остановить и закрыть?",
                    AppConstants.AppName, MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
                if (dr != DialogResult.Yes)
                {
                    e.Cancel = true;
                    return;
                }
                RequestCancel();
            }
        }
    }
}
