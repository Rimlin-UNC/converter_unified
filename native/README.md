# Converter Unified Native (Windows C# / .NET Framework 4.8)

Сверхлёгкая нативная Windows-реализация **Converter Unified v4.8.10** без Python, PyInstaller, OpenCV, NumPy и ONNX.

## Почему она весит ~4 МБ (или ~120 КБ без PDFium)

Операционная система Windows 10/11 уже включает `.NET Framework 4.8`, `WinForms`, `GDI+`, `System.IO.Compression` и `COM`.
Поэтому в `.exe` попадает только сам код приложения (~120 КБ) и (по желанию) движок рендеринга PDF из Google Chrome (`pdfium.dll`, 3.79 МБ в Deflate / 7.47 МБ распакованным):

| Вариант сборки | Размер на диске | Старт | Что внутри |
| --- | --- | --- | --- |
| Единый `.exe` (по умолчанию) | **~4.0–4.3 МБ** | **~0.1 с** | WinForms GUI + CLI + встроенный сжатый `pdfium.dll` |
| Портативная папка (`-NoEmbed`) | **~0.12 МБ + 7.5 МБ DLL** (~3.9 МБ в ZIP) | **~0.08 с** | Без распаковки при первом запуске |
| Без PDFium (`-SkipPdfium`) | **~0.12 МБ** | **~0.08 с** | Word → обычный PDF + Markdown (`.docx`, `.rtf`, `.doc`, `.html`, `.epub`, `.csv`, `.json`, `.xml`, `.txt`) |

## Сборка за 3 секунды (без Visual Studio и Python!)

Используется встроенный в Windows компилятор `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe` (строгий синтаксис **C# 5.0**):

```powershell
# 1) Единый автономный ~4 МБ .exe (автоматически скачает и встроит pdfium.dll)
.\native\build-native.ps1

# 2) Портативная папка (exe + pdfium.dll рядом)
.\native\build-native.ps1 -NoEmbed

# 3) Ультралёгкий ~120 КБ .exe без pdfium.dll
.\native\build-native.ps1 -SkipPdfium

# 4) С уже скачанным локальным pdfium.dll
.\native\build-native.ps1 -PdfiumPath C:\path\to\pdfium.dll -EmbedPdfium
```

Также доступна сборка через общий скрипт релиза:

```powershell
.\scripts\build-windows.ps1 -Mode native
.\scripts\build-windows.ps1 -Mode all   # native + slim Python onefile + onedir
```

## Возможности

- **Режим по умолчанию:** `Word → PDF с эффектом скана` (`.doc`, `.docx`, `.rtf` через изолированный Microsoft Word COM).
- **Все 6 режимов:** `word` (`scan` / `simple` / `merge` / `merge_scan`), `pdf` (эффект скана), `compress` (структурная оптимизация), `merge` и `split` (объединение/разделение PDF), `md` (встроенные конвертеры + внешний `tesseract.exe` OCR для сканов).
- **Нативный GUI:** встроенный `ListView` с галочками, **нативный Drag-and-Drop** файлов и папок в окно, поиск и фильтр по типам, контекстное меню, предложение переключения режима в 1 клик, кнопка ярлыка `SendTo`, диагностика среды, SHA-256 JSON-кэш.
- **Встроенная инструкция:** отдельное прокручиваемое окно, кнопка «Инструкция» и клавиша `F1`; содержит отмеченную иллюстрацию, описание режимов, настроек PDF/OCR, горячих клавиш и сохранения оригиналов. Версия инструкции — **1.1**.
- **Дизайн:** спокойный светлый интерфейс, ясная структура и оранжевый акцент для выбранного режима, оценки размера и главной кнопки; строки и элементы управления рассчитаны на комфортное чтение и нажатие.
- **Полная совместимость кириллицы:** PDF открываются через `FPDF_LoadMemDocument` из памяти, поэтому пробелы, русские буквы и `[1]` в путях работают без ограничений.
- **Гибридный CLI:** те же флаги (`--version`, `--help`, `--check`, `--gui-smoke`, `--auto --mode ...`), без чёрного окна консоли при запуске двойным кликом.
