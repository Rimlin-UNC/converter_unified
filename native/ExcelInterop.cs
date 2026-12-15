using System;
using System.IO;
using System.Reflection;

namespace ConverterUnified
{
    // Called only by the supervised worker, never in the GUI process.
    internal static class ExcelInterop
    {
        internal static object Call(object target, string method, params object[] args)
        {
            return target.GetType().InvokeMember(method, BindingFlags.InvokeMethod, null, target, args);
        }

        internal static void Export(string source, string destination, Action<object> claim)
        {
            if (claim == null) throw new InvalidOperationException("Excel requires supervised ownership");
            object app = null, books = null, book = null, scratch = null;
            try
            {
                Type type = Type.GetTypeFromProgID("Excel.Application");
                if (type == null) throw new InvalidOperationException("Настольный Microsoft Excel не установлен.");
                app = Activator.CreateInstance(type);
                try { claim(app); }
                catch { WordInterop.ReleaseCom(ref app); throw; } // Never Quit an unowned instance.
                WordInterop.SetProp(app, "Visible", false);
                WordInterop.SetProp(app, "DisplayAlerts", false);
                WordInterop.SetProp(app, "AutomationSecurity", 3);
                WordInterop.SetProp(app, "EnableEvents", false);
                WordInterop.SetProp(app, "AskToUpdateLinks", false);
                books = WordInterop.GetProp(app, "Workbooks");
                scratch = Call(books, "Add");
                WordInterop.SetProp(app, "Calculation", -4135);
                // Filename, UpdateLinks, ReadOnly, Format, Password, WriteResPassword,
                // IgnoreReadOnlyRecommended, Origin, Delimiter, Editable, Notify,
                // Converter, AddToMru. Explicit empty passwords prevent password prompts.
                book = Call(books, "Open", Path.GetFullPath(source), 0, true,
                    Type.Missing, "", "", true, Type.Missing, Type.Missing,
                    false, false, Type.Missing, false);
                // xlTypePDF, standard quality, no properties, respect print areas, all pages.
                Call(book, "ExportAsFixedFormat", 0, Path.GetFullPath(destination), 0,
                    false, false, Type.Missing, Type.Missing, false);
                if (!File.Exists(destination) || new FileInfo(destination).Length == 0)
                    throw new IOException("Microsoft Excel не создал PDF.");
            }
            finally
            {
                try
                {
                    if (book != null) { try { Call(book, "Close", false); } finally { WordInterop.ReleaseCom(ref book); } }
                }
                finally
                {
                    try
                    {
                        if (scratch != null) { try { Call(scratch, "Close", false); } finally { WordInterop.ReleaseCom(ref scratch); } }
                    }
                    finally
                    {
                        WordInterop.ReleaseCom(ref books);
                        if (app != null) { try { Call(app, "Quit"); } finally { WordInterop.ReleaseCom(ref app); } }
                    }
                }
            }
        }
    }
}
