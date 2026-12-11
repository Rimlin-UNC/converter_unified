using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace ConverterUnified
{
    internal sealed class GuideDocument
    {
        public GuideDocument() { }
        public string guide_version { get; set; }
        public string app_version { get; set; }
        public string updated { get; set; }
        public string release_notes { get; set; }
        public string next_steps { get; set; }
        public string intro { get; set; }
        public GuideSection[] common_sections { get; set; }
        public Dictionary<string, GuideVariant> variants { get; set; }
    }

    internal sealed class GuideVariant
    {
        public GuideVariant() { }
        public string heading { get; set; }
        public string tagline { get; set; }
        public string screenshot { get; set; }
        public string caption { get; set; }
        public GuideCallout[] callouts { get; set; }
        public GuideSection[] sections { get; set; }
    }

    internal sealed class GuideSection
    {
        public GuideSection() { }
        public string title { get; set; }
        public string intro { get; set; }
        public string[] bullets { get; set; }
        public string[] steps { get; set; }
        public GuideItem[] items { get; set; }
        public string[] commands { get; set; }
        public string note { get; set; }
    }

    internal sealed class GuideItem
    {
        public GuideItem() { }
        public string title { get; set; }
        public string text { get; set; }
    }

    internal sealed class GuideCallout
    {
        public GuideCallout() { }
        public string number { get; set; }
        public string title { get; set; }
        public string text { get; set; }
    }

    internal static class UserGuideContent
    {
        private const string GuideResource = "user_guide.json";
        private const string NativeImageResource = "guide_native_main.png";
        private const string PythonImageResource = "guide_python_main.png";

        public static GuideDocument Load()
        {
            Assembly assembly = Assembly.GetExecutingAssembly();
            using (Stream stream = assembly.GetManifestResourceStream(GuideResource))
            {
                if (stream == null)
                {
                    throw new InvalidDataException("Не найден встроенный файл инструкции.");
                }
                using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
                {
                    JavaScriptSerializer serializer = new JavaScriptSerializer();
                    serializer.MaxJsonLength = 4 * 1024 * 1024;
                    GuideDocument guide = serializer.Deserialize<GuideDocument>(reader.ReadToEnd());
                    if (guide == null || string.IsNullOrWhiteSpace(guide.guide_version)
                        || !string.Equals(guide.guide_version, AppConstants.Version, StringComparison.Ordinal)
                        || !string.Equals(guide.app_version, AppConstants.Version, StringComparison.Ordinal)
                        || guide.variants == null || !guide.variants.ContainsKey("native"))
                    {
                        throw new InvalidDataException("Встроенная инструкция имеет неверную структуру.");
                    }
                    return guide;
                }
            }
        }

        public static Image LoadImage(string fileName)
        {
            string safeName = Path.GetFileName(fileName ?? string.Empty);
            if (!string.Equals(safeName, NativeImageResource, StringComparison.OrdinalIgnoreCase)
                && !string.Equals(safeName, PythonImageResource, StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidDataException("Неизвестная иллюстрация инструкции.");
            }

            Assembly assembly = Assembly.GetExecutingAssembly();
            using (Stream stream = assembly.GetManifestResourceStream(safeName))
            {
                if (stream == null) throw new InvalidDataException("Иллюстрация инструкции не найдена: " + safeName);
                using (Image source = Image.FromStream(stream))
                {
                    return new Bitmap(source);
                }
            }
        }
    }

    internal static class UserGuideDialog
    {
        private static Color BackgroundColor { get { return RoundedUiTheme.Current.WindowBackground; } }
        private static Color CardColor { get { return RoundedUiTheme.Current.Surface; } }
        private static Color PrimaryColor { get { return RoundedUiTheme.Current.TextPrimary; } }
        private static Color MutedColor { get { return RoundedUiTheme.Current.TextMuted; } }
        private static Color AccentColor { get { return RoundedUiTheme.Current.Accent; } }
        private static Color AccentOnColor { get { return RoundedUiTheme.Current.AccentOn; } }
        private static Color AccentTintColor { get { return RoundedUiTheme.Current.AccentTint; } }
        private static Color BorderColor { get { return RoundedUiTheme.Current.Border; } }

        public static void Show(IWin32Window owner)
        {
            GuideDocument guide;
            GuideVariant variant;
            try
            {
                guide = UserGuideContent.Load();
                variant = guide.variants["native"];
            }
            catch (Exception ex)
            {
                MessageBox.Show(owner, "Не удалось открыть инструкцию: " + ex.Message,
                    "Инструкция — " + AppConstants.AppName,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            Rectangle workArea = Screen.PrimaryScreen.WorkingArea;
            Control ownerControl = owner as Control;
            if (ownerControl != null)
            {
                try { workArea = Screen.FromControl(ownerControl).WorkingArea; }
                catch { }
            }
            int workWidthDip = CornerRadiusTokens.ToDip(ownerControl, workArea.Width);
            int workHeightDip = CornerRadiusTokens.ToDip(ownerControl, workArea.Height);
            int width = Math.Min(1080, Math.Max(600, workWidthDip - 40));
            int height = Math.Min(850, Math.Max(480, workHeightDip - 40));

            using (Form dlg = new Form())
            {
                dlg.Text = "Инструкция — " + AppConstants.AppName;
                dlg.AutoScaleDimensions = new SizeF(96F, 96F);
                dlg.AutoScaleMode = AutoScaleMode.Dpi;
                dlg.FormBorderStyle = FormBorderStyle.FixedDialog;
                dlg.MaximizeBox = false;
                dlg.MinimizeBox = false;
                dlg.StartPosition = FormStartPosition.CenterParent;
                dlg.BackColor = BackgroundColor;
                dlg.ForeColor = PrimaryColor;
                dlg.Font = new Font("Segoe UI", 9.0f, FontStyle.Regular);
                dlg.ClientSize = new Size(width, height);
                dlg.KeyPreview = true;

                Font headingFont = new Font("Segoe UI Semibold", 18.0f, FontStyle.Bold);
                Font sectionFont = new Font("Segoe UI Semibold", 13.0f, FontStyle.Bold);
                Font subheadFont = new Font("Segoe UI Semibold", 9.5f, FontStyle.Bold);
                Font bodyFont = new Font("Segoe UI", 9.0f, FontStyle.Regular);
                Font smallFont = new Font("Segoe UI", 8.2f, FontStyle.Regular);
                Font commandFont = new Font("Consolas", 8.5f, FontStyle.Regular);
                List<Font> fonts = new List<Font> { headingFont, sectionFont, subheadFont, bodyFont, smallFont, commandFont };
                List<Image> images = new List<Image>();
                dlg.FormClosed += delegate
                {
                    for (int i = 0; i < images.Count; i++) images[i].Dispose();
                    for (int i = 0; i < fonts.Count; i++) fonts[i].Dispose();
                };

                RoundedPanel header = new RoundedPanel();
                header.Dock = DockStyle.Top;
                header.Height = 105;
                header.BackColor = CardColor;
                header.BorderThickness = 0;
                header.Padding = new Padding(24, 13, 24, 10);
                header.Paint += delegate(object s, PaintEventArgs e)
                {
                    using (Pen p = new Pen(BorderColor))
                    {
                        e.Graphics.DrawLine(p, 0, header.Height - 1, header.Width, header.Height - 1);
                    }
                };

                Label title = new Label();
                title.Text = "Инструкция по работе";
                title.Font = headingFont;
                title.ForeColor = PrimaryColor;
                title.AutoSize = true;
                title.Location = new Point(24, 11);
                header.Controls.Add(title);

                Label variantTitle = new Label();
                variantTitle.Text = variant.heading ?? "Нативная версия для Windows";
                variantTitle.Font = subheadFont;
                variantTitle.ForeColor = AccentColor;
                variantTitle.AutoSize = true;
                variantTitle.Location = new Point(26, 47);
                header.Controls.Add(variantTitle);

                Label version = new Label();
                version.Text = string.Format("Инструкция v{0}  ·  Программа v{1}  ·  {2}",
                    guide.guide_version, AppConstants.Version, guide.updated ?? string.Empty);
                version.Font = smallFont;
                version.ForeColor = MutedColor;
                version.AutoSize = true;
                version.Location = new Point(26, 69);
                header.Controls.Add(version);
                dlg.Controls.Add(header);

                RoundedPanel footer = new RoundedPanel();
                footer.Dock = DockStyle.Bottom;
                footer.Height = 58;
                footer.BackColor = BackgroundColor;
                footer.BorderThickness = 0;
                Label footerHelp = new Label();
                footerHelp.Text = "F1 — открыть инструкцию  ·  Esc — закрыть";
                footerHelp.Font = smallFont;
                footerHelp.ForeColor = MutedColor;
                footerHelp.AutoSize = true;
                footerHelp.Location = new Point(20, 19);
                footer.Controls.Add(footerHelp);
                Button close = new RoundedButton();
                close.Text = "Закрыть";
                close.DialogResult = DialogResult.OK;
                close.FlatStyle = FlatStyle.Flat;
                close.FlatAppearance.BorderSize = 0;
                close.BackColor = AccentColor;
                close.ForeColor = AccentOnColor;
                close.Font = subheadFont;
                close.SetBounds(width - 112, 10, 88, 32);
                footer.Controls.Add(close);
                dlg.AcceptButton = close;
                dlg.CancelButton = close;
                dlg.Controls.Add(footer);

                RoundedPanel scrollHost = new RoundedPanel();
                scrollHost.Dock = DockStyle.Fill;
                scrollHost.AutoScroll = true;
                scrollHost.BackColor = BackgroundColor;
                scrollHost.BorderThickness = 0;
                scrollHost.Padding = new Padding(4);
                dlg.Controls.Add(scrollHost);
                dlg.Controls.SetChildIndex(header, 0);
                dlg.Controls.SetChildIndex(footer, 1);
                dlg.Controls.SetChildIndex(scrollHost, 2);

                int cardWidth = Math.Max(620, width - 64 - SystemInformation.VerticalScrollBarWidth);
                RoundedPanel content = new RoundedPanel();
                content.Location = Point.Empty;
                content.Size = new Size(cardWidth + 32, 1);
                content.BackColor = BackgroundColor;
                content.BorderThickness = 0;
                scrollHost.Controls.Add(content);

                int y = 16;
                Panel overview = BuildOverviewCard(variant, cardWidth, headingFont, subheadFont,
                    bodyFont, smallFont, images);
                overview.Location = new Point(16, y);
                content.Controls.Add(overview);
                y += overview.Height + 12;

                GuideSection[] variantSections = variant.sections ?? new GuideSection[0];
                for (int i = 0; i < variantSections.Length; i++)
                {
                    Panel card = BuildSectionCard(variantSections[i], cardWidth, sectionFont,
                        subheadFont, bodyFont, smallFont, commandFont);
                    card.Location = new Point(16, y);
                    content.Controls.Add(card);
                    y += card.Height + 12;
                }

                GuideSection[] commonSections = guide.common_sections ?? new GuideSection[0];
                for (int i = 0; i < commonSections.Length; i++)
                {
                    Panel card = BuildSectionCard(commonSections[i], cardWidth, sectionFont,
                        subheadFont, bodyFont, smallFont, commandFont);
                    card.Location = new Point(16, y);
                    content.Controls.Add(card);
                    y += card.Height + 12;
                }
                content.Size = new Size(cardWidth + 32, y + 24);
                scrollHost.AutoScrollMinSize = new Size(content.Width, content.Height + 24);
                dlg.Shown += delegate
                {
                    content.PerformLayout();
                    scrollHost.PerformLayout();
                    scrollHost.AutoScrollMinSize = new Size(content.Width, content.Bottom + 24);
                    scrollHost.PerformLayout();
                    scrollHost.AutoScrollPosition = Point.Empty;
                };
                RoundedUiTheme.Attach(dlg);
                RoundedWindowHelper.Attach(dlg);
                RoundedInputInstaller.Apply(dlg);
                dlg.KeyDown += delegate(object sender, KeyEventArgs e)
                {
                    if (e.KeyCode == Keys.Escape)
                    {
                        e.SuppressKeyPress = true;
                        dlg.Close();
                    }
                };
                dlg.ShowDialog(owner);
            }
        }

        private static Panel BuildOverviewCard(GuideVariant variant, int width, Font headingFont,
            Font subheadFont, Font bodyFont, Font smallFont, List<Image> images)
        {
            Panel card = MakeCard(width);
            int y = 16;
            y = AddText(card, variant.heading ?? "Инструкция", headingFont, PrimaryColor, width - 36, 18, y, 5);
            if (!string.IsNullOrWhiteSpace(variant.tagline))
                y = AddText(card, variant.tagline, subheadFont, MutedColor, width - 36, 18, y, 8);

            if (!string.IsNullOrWhiteSpace(variant.screenshot))
            {
                try
                {
                    Image image = UserGuideContent.LoadImage(variant.screenshot);
                    images.Add(image);
                    PictureBox picture = new PictureBox();
                    picture.Image = image;
                    picture.SizeMode = PictureBoxSizeMode.Zoom;
                    int imageWidth = width - 36;
                    int imageHeight = Math.Max(320, (int)Math.Round((double)image.Height * imageWidth / image.Width));
                    picture.SetBounds(18, y, imageWidth, imageHeight);
                    picture.BackColor = BackgroundColor;
                    card.Controls.Add(picture);
                    y += imageHeight + 7;
                }
                catch (Exception ex)
                {
                    y = AddText(card, "Иллюстрация недоступна: " + ex.Message, smallFont,
                        MutedColor, width - 36, 18, y, 6);
                }
            }
            if (!string.IsNullOrWhiteSpace(variant.caption))
                y = AddText(card, variant.caption, smallFont, MutedColor, width - 36, 18, y, 7);

            GuideCallout[] callouts = variant.callouts ?? new GuideCallout[0];
            for (int i = 0; i < callouts.Length; i++)
            {
                GuideCallout callout = callouts[i];
                string text = string.Format("{0}  {1} — {2}",
                    callout.number ?? (i + 1).ToString(), callout.title ?? string.Empty, callout.text ?? string.Empty);
                y = AddText(card, text, bodyFont, PrimaryColor, width - 36, 18, y, 5);
            }
            card.Height = y + 15;
            return card;
        }

        private static Panel BuildSectionCard(GuideSection section, int width, Font sectionFont,
            Font subheadFont, Font bodyFont, Font smallFont, Font commandFont)
        {
            Panel card = MakeCard(width);
            int y = 16;
            y = AddText(card, section.title ?? "", sectionFont, PrimaryColor, width - 36, 18, y, 7);
            if (!string.IsNullOrWhiteSpace(section.intro))
                y = AddText(card, section.intro, bodyFont, MutedColor, width - 36, 18, y, 7);

            string[] steps = section.steps ?? new string[0];
            for (int i = 0; i < steps.Length; i++)
                y = AddText(card, string.Format("{0}.  {1}", i + 1, steps[i]), bodyFont,
                    PrimaryColor, width - 36, 18, y, 4);

            string[] bullets = section.bullets ?? new string[0];
            for (int i = 0; i < bullets.Length; i++)
                y = AddText(card, "•  " + bullets[i], bodyFont, PrimaryColor,
                    width - 36, 18, y, 4);

            GuideItem[] items = section.items ?? new GuideItem[0];
            for (int i = 0; i < items.Length; i++)
            {
                string itemText = string.Format("•  {0}: {1}", items[i].title ?? string.Empty,
                    items[i].text ?? string.Empty);
                y = AddText(card, itemText, bodyFont, PrimaryColor, width - 36, 18, y, 5);
            }

            string[] commands = section.commands ?? new string[0];
            if (commands.Length > 0)
            {
                string joined = string.Join(Environment.NewLine, commands);
                y = AddText(card, joined, commandFont, PrimaryColor,
                    width - 58, 29, y + 4, 8, RoundedUiTheme.Current.InputSurface);
            }

            if (!string.IsNullOrWhiteSpace(section.note))
            {
                y = AddText(card, "ПОДСКАЗКА", subheadFont, AccentColor,
                    width - 58, 29, y + 5, 2, AccentTintColor);
                y = AddText(card, section.note, bodyFont, PrimaryColor,
                    width - 58, 29, y, 7, AccentTintColor);
            }
            card.Height = y + 15;
            return card;
        }

        private static Panel MakeCard(int width)
        {
            RoundedCard card = new RoundedCard();
            card.Width = width;
            card.Height = 80;
            card.BackColor = CardColor;
            card.BorderColor = BorderColor;
            card.BorderThickness = 1;
            card.Padding = new Padding(1);
            return card;
        }

        private static int AddText(Panel panel, string text, Font font, Color color,
            int width, int left, int top, int bottomGap, Color? backColor = null)
        {
            if (text == null) text = string.Empty;
            Label label = new Label();
            label.Text = text;
            label.Font = font;
            label.ForeColor = color;
            label.BackColor = backColor.HasValue ? backColor.Value : CardColor;
            label.TextAlign = ContentAlignment.TopLeft;
            label.UseMnemonic = false;
            label.AutoEllipsis = false;
            label.AutoSize = true;
            label.MaximumSize = new Size(Math.Max(50, width), 0);
            Size measured = label.GetPreferredSize(new Size(Math.Max(50, width), 0));
            int height = Math.Max(font.Height + 2, measured.Height + 4);
            label.AutoSize = false;
            label.SetBounds(left, top, width, height);
            panel.Controls.Add(label);
            return top + height + bottomGap;
        }
    }
}
