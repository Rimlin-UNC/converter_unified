"""Excel PDF export inside the existing supervised Office worker only.

No recalculation, link updates, macros or changes to print areas/page setup.
"""
from pathlib import Path

EXCEL_EXTENSIONS = frozenset({'.xls', '.xlsx', '.xlsm', '.xlsb'})


def export_excel_pdf(client, source, output, claim):
    if claim is None:
        raise RuntimeError('Excel export requires supervised process ownership')
    app = book = scratch = None
    try:
        app = client.DispatchEx('Excel.Application')
        try:
            claim(app)
        except BaseException:
            app = None  # Never Quit an unowned Office instance.
            raise
        app.Visible = False
        app.DisplayAlerts = False
        app.AutomationSecurity = 3
        app.EnableEvents = False
        app.AskToUpdateLinks = False
        scratch = app.Workbooks.Add()
        app.Calculation = -4135  # xlCalculationManual; do not recalculate external formulas.
        book = app.Workbooks.Open(
            Filename=str(Path(source).resolve()), UpdateLinks=0, ReadOnly=True,
            Password='', WriteResPassword='', IgnoreReadOnlyRecommended=True,
            Notify=False, AddToMru=False,
        )
        book.ExportAsFixedFormat(
            Type=0, Filename=str(Path(output).resolve()), Quality=0,
            IncludeDocProperties=False, IgnorePrintAreas=False, OpenAfterPublish=False,
        )
        if not Path(output).is_file() or Path(output).stat().st_size == 0:
            raise RuntimeError('Microsoft Excel не создал PDF')
        return True
    finally:
        try:
            if book is not None:
                book.Close(SaveChanges=False)
        finally:
            try:
                if scratch is not None:
                    scratch.Close(SaveChanges=False)
            finally:
                if app is not None:
                    app.Quit()
