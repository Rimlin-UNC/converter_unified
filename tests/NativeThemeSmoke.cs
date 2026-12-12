using System;
using System.Drawing;
using System.Windows.Forms;

namespace ConverterUnified
{
    /// <summary>Windows-only executable regression test for WinForms palette propagation.</summary>
    internal static class NativeThemeSmoke
    {
        [STAThread]
        private static int Main()
        {
            try
            {
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                RoundedUiTheme.SetMode("light");

                using (Form form = new Form())
                {
                    Label label = new Label
                    {
                        Text = "Theme sample",
                        ForeColor = SystemColors.ControlText,
                        Location = new Point(8, 8),
                        Size = new Size(140, 24)
                    };
                    TextBox input = new TextBox
                    {
                        Text = "editable",
                        ForeColor = SystemColors.WindowText,
                        Location = new Point(8, 36),
                        Size = new Size(140, 24)
                    };
                    Label disabled = new Label
                    {
                        Text = "Disabled sample",
                        Enabled = false,
                        ForeColor = SystemColors.GrayText,
                        Location = new Point(8, 64),
                        Size = new Size(140, 24)
                    };
                    ListView list = new ListView { Location = new Point(8, 92), Size = new Size(200, 70) };
                    ListViewItem item = new ListViewItem("Status") { ForeColor = SystemColors.ControlText };
                    item.SubItems.Add(new ListViewItem.ListViewSubItem(item, "Ready")
                    {
                        ForeColor = SystemColors.WindowText
                    });
                    list.Items.Add(item);
                    form.Controls.Add(label);
                    form.Controls.Add(input);
                    form.Controls.Add(disabled);
                    form.Controls.Add(list);
                    RoundedUiTheme.Attach(form);

                    AssertColor(label.ForeColor, RoundedUiTheme.Current.TextPrimary, "label initial");
                    AssertColor(input.ForeColor, RoundedUiTheme.Current.TextPrimary, "input initial");

                    RoundedUiTheme.SetMode("dark");
                    AssertColor(label.ForeColor, RoundedUiTheme.Current.TextPrimary, "label dark");
                    AssertColor(input.ForeColor, RoundedUiTheme.Current.TextPrimary, "input dark");
                    AssertColor(disabled.ForeColor, RoundedUiTheme.Current.DisabledText, "disabled dark");
                    AssertColor(item.ForeColor, RoundedUiTheme.Current.TextPrimary, "list item dark");
                    AssertColor(item.SubItems[1].ForeColor, RoundedUiTheme.Current.TextPrimary, "list subitem dark");

                    RoundedUiTheme.SetMode("light");
                    AssertColor(label.ForeColor, RoundedUiTheme.Current.TextPrimary, "label light");
                    AssertColor(input.ForeColor, RoundedUiTheme.Current.TextPrimary, "input light");
                    AssertColor(disabled.ForeColor, RoundedUiTheme.Current.DisabledText, "disabled light");
                    AssertColor(item.ForeColor, RoundedUiTheme.Current.TextPrimary, "list item light");
                    AssertColor(item.SubItems[1].ForeColor, RoundedUiTheme.Current.TextPrimary, "list subitem light");
                }

                Console.WriteLine("NATIVE_THEME_SMOKE_OK");
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("NATIVE_THEME_SMOKE_FAIL: " + ex);
                return 1;
            }
        }

        private static void AssertColor(Color actual, Color expected, string label)
        {
            if (actual.ToArgb() != expected.ToArgb())
            {
                throw new InvalidOperationException(
                    label + " color mismatch: actual=" + actual + ", expected=" + expected);
            }
        }
    }
}
