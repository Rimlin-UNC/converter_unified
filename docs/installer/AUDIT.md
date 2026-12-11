# Аудит текущей сборки ConverterUnified-native (к ТЗ, п. 1)

Дата: 2026-12-11. База: ветка `arena/8940bb69-converter-unified`, версия `4.9.14`.

## 1. Состав и зависимости

| Компонент | Факт |
| --- | --- |
| Язык / платформа | C# 5.0, .NET Framework 4.8, WinForms; компиляция встроенным `csc.exe` (`%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe`) без Visual Studio |
| C++/CLI-обёртка | **Отсутствует.** Обращение к `pdfium.dll` — прямой P/Invoke из C# (`[DllImport("pdfium.dll")]`, ~25 функций FPDF_*), Word — COM-автоматизация через `Type.InvokeMember` |
| VC++ Redistributable | **Не требуется** (C++/CLI и нативного кода нет; сборка `pdfium.dll` из pypdfium2 не зависит от VCRUNTIME — проверить перед выпуском: `dumpbin /dependents pdfium.dll` или `Get-Item pdfium.dll` → вкладка «Зависимости») |
| Разрядность | **x64**: `PlatformTarget=x64`, `Prefer32Bit=false`, `pdfium.dll` — `win_amd64`; манифест `processorArchitecture="amd64"` |
| Зависимости ОС | WinForms, GDI+, `System.IO.Compression`, `System.Web.Extensions` (JSON), COM (`WScript.Shell` для SendTo), `kernel32`/`wintrust` — всё в составе Windows 10/11 |
| Опционально | Настольный Microsoft Word (режим `word`), `tesseract.exe` + модели (OCR) |
| Размер / старт | ~4.29 МБ единый `.exe` (или ~120 КБ + 7.5 МБ `pdfium.dll` портативно); старт ~0.1 с |

## 2. Способ загрузки pdfium.dll (до доработок — вектор DLL Hijacking)

До доработки `PdfEngine.FindOrExtractPdfium()` искал библиотеку в порядке:

1. рядом с `.exe` (доверенная папка — норма);
2. извлечение встроенного ресурса в `%LOCALAPPDATA%\ConverterUnified\native\<версия>\` (норма);
3. **текущий рабочий каталог** (`Environment.CurrentDirectory`) — **вектор подмены**;
4. **каталоги переменной `PATH`** — **вектор подмены**.

Дополнительно `SetDllDirectoryW(dir)` менял поиск DLL для всего процесса.

**Доработка (выполнена):** источники 3 и 4 удалены; загрузка только по полному
пути через `LoadLibraryExW(..., LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32)`;
текущий каталог исключён из порядка поиска DLL (`SetDllDirectoryW("")`); контроль
целостности SHA-256 (встроенный эталон `pdfium.dll.sha256`).

**Важная находка Windows CI:** глобальный `SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_APPLICATION_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32)`
(первоначальный вариант по ТЗ, п. 5.1) **не применён** — он ломает загрузку сборок
.NET Framework: `System.Web.Extensions` (JavaScriptSerializer) падает с
`FileLoadException: A procedure imported by ... could not be loaded` при старте GUI
(воспроизведено на `windows-latest`). ТЗ допускает альтернативу «либо `LoadLibraryEx`
с полным путём» — она и реализована: доверенные источники + полный путь + SHA-256 +
исключение cwd из поиска. Требование «pdfium.dll загружается только из папки
установки» подтверждается тестом №4 (`verify-install.ps1 -HijackTest`).

## 3. Пути данных (до/после доработок)

| Данные | Было | Стало |
| --- | --- | --- |
| Настройки | `%LOCALAPPDATA%\ConverterUnified\settings_native.json` (уже без привязки к хешу пути `.exe`) | без изменений; путь общий для портативной и установленной версий, поэтому **импорт настроек при первом запуске не требуется** — версии автоматически разделяют одни настройки |
| Кэш конвертации | `.converter_native_cache.json` в рабочем каталоге (фолбэк — `%LOCALAPPDATA%\ConverterUnified\`) | без изменений (рабочий каталог — каталог документов пользователя; в `Program Files` не пишется — фолбэк уже предусмотрен) |
| Кэш pdfium | `%LOCALAPPDATA%\ConverterUnified\native\<версия>\pdfium.dll` | без изменений + проверка SHA-256 перед загрузкой |
| Временные файлы | `%TEMP%\cu_w_*`, `%TEMP%\cu_merge_*`, `%TEMP%\cu_ocr_*`, `%TEMP%\*.update` | `%TEMP%\ConverterUnified\`; удаление при выходе (текущие файлы процесса) + очистка остатков > суток при старте |
| Логи | не писались (журнал только в GUI) | `%LOCALAPPDATA%\ConverterUnified\Logs\converter-ГГГГММДД.log` — только необработанные исключения; содержимое PDF и пути профиля не записываются |

## 4. Манифест и права

- До доработок: `trustInfo` отсутствовал (фактически asInvoker неявно).
- Стало: явный `requestedExecutionLevel level="asInvoker"` (ТЗ, п. 5.3), `longPathAware`,
  DPI `PerMonitorV2,PerMonitor` сохранён без изменений, `supportedOS` Windows 10/11.

## 5. Обновления (ТЗ, п. 5.5)

- Модуль `Updater.cs`: проверка нового релиза по HTTPS с проверкой SHA-256 (`update.json`).
- До доработок: самозамена `.exe` из GitHub Releases (в т.ч. с `runas` для Program Files).
- Стало:
  - **установленная версия** (путь в `%ProgramFiles%`) **не заменяет свои файлы** — кнопка
    «Обновиться» открывает страницу загрузки **подписанного установщика MSI**;
  - **портативная версия** сохраняет самозамену, но только после проверки подписи
    **Authenticode** (`WinVerifyTrust`) и SHA-256 загруженного файла — автообновление
    без подписи не допускается.

## 6. Что не менялось

- Логика конвертации (Word/PDF/Markdown/OCR), UI, чекбоксы, drag-and-drop, SendTo,
  встроенная инструкция, защита исходных файлов, контракты CLI — без изменений.
- Портативная сборка (единый `.exe` со встроенным pdfium) сохраняется как отдельный
  артефакт релиза.

## 7. Оставшиеся риски

1. `dumpbin /dependents pdfium.dll` — подтвердить отсутствие VCRUNTIME140.dll
   (прогон на чистой Windows 11 VM, тест №11 ТЗ).
2. Антивирусная репутация подписанных бинарников — проверка Windows Defender (тест №12).
3. Подписание требует реального сертификата (скрипты готовы, см. `installer/README.md`).
