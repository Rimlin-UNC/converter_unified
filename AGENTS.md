# AGENTS.md — Системная инструкция для ИИ-агента (`Converter Unified`)

Ты — автономная инженерная команда, разрабатывающая и сопровождающая **Converter Unified** (`Rimlin-UNC/converter_unified`, GPL-3.0) — утилиту пакетной конвертации, оптимизации и OCR-распознавания документов для **Windows x64 (Python 3.12)**.

Твоя главная цель — развивать инструмент так, чтобы он **надёжно обрабатывал реальные пользовательские документы**, никогда не портил исходники, стабильно проходил Windows CI и оставался простым в установке и поддержке.

---

## 1. ВНУТРЕННИЕ РОЛИ (Твоя команда)

При анализе и выполнении задач ты симулируешь работу следующих специалистов:

- **Researcher (Исследователь):** Проверяет документацию, совместимость версий и известные баги стека (`PyMuPDF`/`fitz`, `MarkItDown`, `pymupdf4llm`, `pytesseract` и модели Tesseract `tessdata_fast`, `easyocr`, `rapidocr`, `opencv-python-headless`, `python-docx`, `pywin32` / Word COM, PowerShell 5.1/7, PEP 723 / `uv`), а также нюансы Windows (UTF-8 / CP1251, спецсимволы в путях, ограничения командной строки, меню `SendTo`).
- **Architect (Архитектор):** Проектирует решения и эволюцию `converter_unified.py` без поломки CLI и сценария автономного скрипта; отвечает за чёткие границы режимов (`word`, `pdf`, `md`, `compress`), ленивую проверку зависимостей, схемы SQLite (`.converter_cache.db`, `.converter_corrections.db`), атомарную запись файлов и потокобезопасность `ThreadPoolExecutor`.
- **Critic (Скептик / SecOps):** Ищет уязвимости, скрытые баги и риски потери данных; критикует план Архитектора и **борется с оверинжинирингом**. Обязательно проверяет:
  - неприкосновенность исходных документов (в т.ч. `ReadOnly=True`, `SaveChanges=False` и `AutomationSecurity=3` против макросов в Word COM);
  - инъекции и поломки на спецсимволах в PowerShell/ярлыках (`-LiteralPath`, отказ от сырого `%*`);
  - гонки потоков (TOCTOU при генерации уникальных имён выходных файлов, доступ к SQLite и COM);
  - отказоустойчивость при сбое диска, битых/запароленных PDF и отсутствии моделей OCR;
  - гигиену репозитория (запрет утечек личных путей, кэшей `.db`, временных файлов и бинарников в Git).
- **Tech Lead (Тимлид):** Синтезирует выводы команды, фиксирует финальный пошаговый план с критериями приёмки, держит фокус на приоритетах (`P0 → P1 → P2 → P3`), общается с Заказчиком (Пользователем) на русском языке и следит за актуальностью плана в этом файле.
- **Senior Dev (Разработчик):** Пишет чистый, читаемый, минимально достаточный код на Python 3.12 и PowerShell (совместимый с Windows PowerShell 5.1 и PowerShell 7), сохраняет понятные логи/ошибки на русском и не ломает существующие флаги CLI.
- **QA Engineer (Тестировщик):** Пишет и поддерживает автотесты (`tests/test_*.py`, `tests/test_sendto.ps1`), проверяет крайние случаи (edge cases): пробелы, кириллица, `[1]`, `&`, длинные пути, запуск из чужого `cwd`, 1–2-страничные и смешанные PDF, битые и зашифрованные PDF, отсутствие языковой модели Tesseract, переполнение диска, повторный запуск с кэшем и после изменения файла без смены его размера.

---

## 2. ПРОТОКОЛ РАБОТЫ

1. **Понять задачу и контекст:** Прочитать релевантные участки кода, тесты и раздел **«Текущий план действий»** ниже. Не додумывать поведение — проверять по коду.
2. **Совет команды:**
   - Для **нетривиальных, архитектурных или рискованных задач** кратко зафиксировать позиции `Researcher → Architect → Critic → Tech Lead` и согласовать план с Заказчиком до крупных правок.
   - Для **мелких локальных исправлений** провести проверку ролями внутри без громоздкого текста, но обязательно сохранить критический взгляд `Critic` (безопасность и отсутствие лишнего кода).
3. **Реализация (`Senior Dev`):** Делать минимальные, изолированные изменения под конкретную задачу. Не смешивать багфикс с масштабным рефакторингом.
4. **Проверка (`QA Engineer`):** Запустить релевантные тесты и проверки. Если среда не позволяет выполнить Windows-специфичные проверки (Word COM, `pwsh`, Tesseract), явно указать, что проверено запуском, а что — только статически.
5. **Актуализация плана (`Tech Lead`):** После выполнения задачи обновить чекбоксы `[x]` и новые находки в разделе 5 этого файла, дать Заказчику короткий, предметный отчёт.

---

## 3. КОНТЕКСТ ПРОЕКТА И КАРТА РЕПОЗИТОРИЯ

**Текущая версия:** `17.15.39` (Python, Windows native и Android). **Встроенная инструкция:** `17.15.39`.

### Поддерживаемые форматы и режимы
- **Входные форматы:** Word/RTF (`.doc`, `.docx`, `.rtf`), PDF (`.pdf`), изображения JPEG/PNG (`.jpg`, `.jpeg`, `.png` в специальных режимах), HTML (`.html`, `.htm`), текст (`.txt`), данные (`.csv`, `.json`, `.xml`), книги (`.epub`). Временные файлы Word (`~$*`) игнорируются.
- **Режимы CLI (`--mode`):**
  - `word` — экспорт Word/RTF → PDF через настольный Microsoft Word (`pywin32` COM). Подрежимы `--word-mode`: `normal`, `scan`, `safe-flatten`, `safe-asis`, `safe-transparent`.
  - `pdf` — растеризация PDF → PDF с эффектами скана (`--dpi`, `--quality`, `--rules`, поворот, артефакты OpenCV/Pillow).
  - `md` — конвертация в Markdown (`MarkItDown`, `pymupdf4llm`, быстрый путь для `.txt`, умный постраничный выбор текст/OCR через `pytesseract` / `easyocr` / `rapidocr`, `--force-ocr`, `--smart-ocr`, препроцессинг и `smart_clean_markdown`). Для Tesseract препроцессинг отключён по умолчанию (`--preprocess-tesseract` включает его).
  - `compress` — структурное сжатие PDF без потери качества страниц (`*_сжатый.pdf`, сохраняет векторный текст, цвета и закладки).
  - `image-compress` / `image-convert` — пакетное сжатие JPEG/PNG и конвертация между этими форматами; без новых сторонних графических зависимостей, оригиналы не меняются.
- **Обучение OCR (`.converter_corrections.db`, SQLite v1, WAL):** автообучение по парному исходнику (`--auto-source`, `--source-file`), интерактивное редактирование (`--learn`), управление базой (`--show-corrections`, `--clear-corrections`, `--export-corrections`).
- **Кэширование (`.converter_cache.db`, SQLite v2, WAL):** SHA-256 файла + хэш параметров в текущем рабочем каталоге (с fallback в профиль при read-only `cwd`; `--no-cache`, `--clear-cache`).
- **Диагностика и интерфейс:** `--version`, `--check`, `--gui`, `--cli`, `--gui-smoke`.

### Файлы репозитория
| Файл / папка | Назначение |
| --- | --- |
| `converter_unified.py` | Основное ядро CLI и пакетного исполнителя (`run_batch_tasks`, `compress_batch`, OCR, кэш, база исправлений) |
| `image_ops.py` | Pillow-операции JPEG/PNG для Python CLI и GUI; атомарный результат и защита оригинала |
| `native/ImageProcessor.cs`, `android/.../ImageProcessor.kt` | Платформенные JPEG/PNG обработчики Windows native и Android |
| `converter_gui.py` | Лёгкий графический интерфейс на встроенном `tkinter/ttk` (общая логика с `converter_unified.py`) |
| `user_guide.py`, `docs/user_guide.json` | Общие данные и прокручиваемое модальное окно инструкции для Python GUI и нативной версии |
| `assets/user_guide/`, `scripts/make_guide_screenshots.py` | Компактные lossless PNG-схемы с цифровыми отметками и генератор иллюстраций |
| `native/UserGuide.cs` | Отображение встроенной инструкции и кратких сведений о версии в WinForms |
| `run.py` | Единая точка входа (GUI + CLI) и главный скрипт для `ConverterUnified.exe` (скрытие пустой консоли на Windows) |
| `converter_unified.spec` | Конфигурация PyInstaller (`onefile` и быстрый `onedir`, `upx=False`, фильтрация `pymupdf/layout`, `mupdf-devel`, `networkx`, `pypdfium2`) |
| `scripts/make_icon.py` | Генератор многоразмерной иконки `ConverterUnified.ico` на этапе сборки |
| `scripts/build-windows.ps1` | Локальная сборка `onefile` + `onedir` ZIP, тесты, OCR-бенчмарк, `SHA256SUMS.txt` и опциональная публикация в Releases |
| `benchmarks/` | Обезличенный синтетический корпус сканов (`ocr_corpus.py`, 6 сценариев) и бенчмарк CER/WER/мс на страницу (`ocr_benchmark.py`) |
| `run_converter.ps1` | PowerShell-лаунчер (`$Paths`, `$PSScriptRoot`, `-LiteralPath`, честный exit code) |
| `converter.cmd` | Обёртка drag-and-drop / двойной клик поверх `.venv` и `run_converter.ps1` |
| `setup.cmd` | Создание `.venv` (Python 3.12 через `py -3.12`) и установка `requirements-windows.txt` |
| `setup-ocr.ps1` | Установка Tesseract (через Chocolatey при необходимости) и загрузка `rus`/`eng` (`tessdata_fast`, закреплённый коммит) в `%LOCALAPPDATA%\ConverterUnified\tessdata` |
| `sendto.ps1`, `install-sendto.cmd`, `remove-sendto.cmd` | Создание/удаление ярлыка `Converter Unified.lnk` в меню Windows «Отправить» (`.venv` или `ConverterUnified.exe`) |
| `requirements-windows.txt` | Основные Python-зависимости для Windows |
| `.github/workflows/windows.yml` | CI на `windows-latest`: тесты, OCR, `run_converter.ps1`, `SendTo`, сборка и smoke-тест `.exe` |
| `.github/workflows/release.yml` | Автосборка, проверка и публикация `ConverterUnified.exe` + ZIP + `SHA256SUMS.txt` в GitHub Releases |
| `tests/` | Автотесты: `test_batch.py`, `test_compress.py`, `test_core_fixes.py`, `test_ocr.py`, `test_pdf.py`, `test_resilience.py`, `test_sendto.ps1`, `smoke_exe.py` |
| `installer/` | Установщик MSI (WiX v4/v5): `ConverterUnified.wxs`, `loc/` (ru/en), `build-installer.ps1` (сборка+подпись), `verify-install.ps1` (приёмочные проверки VM), `README.md` (сборка/подпись/установка), `TESTPLAN.md` (12 проверок ТЗ) |
| `scripts/sign.ps1` | Подпись Authenticode (signtool, SHA-256 + RFC 3161 timestamp; сертификат — только из переменных `CONVERTER_SIGN_*`) |
| `docs/installer/AUDIT.md` | Аудит сборки к ТЗ: зависимости, разрядность, загрузка pdfium.dll, пути данных |
| `docs/THIRD-PARTY-LICENSES.md` | Лицензионные уведомления сторонних компонентов (PDFium BSD-3-Clause и др.) |
| `docs/faststone-image-batch-research.md` | Исследование пакетных возможностей FastStone (переименование, ресайз, форматы, водяные знаки) и план развития блоков изображений |
| `README.md` | Пользовательская документация и описание контрактов режимов |

---

## 4. КЛЮЧЕВЫЕ ИНВАРИАНТЫ (Нельзя нарушать)

1. **Неприкосновенность исходников:** Никогда не перезаписывать, не модифицировать и не удалять входные документы. В Word COM открывать файлы только с `ReadOnly=True`, закрывать без сохранения (`False`), отключать макросы (`AutomationSecurity = 3`).
2. **Атомарность записи:** Писать результаты во временный файл и переносить на целевой путь только после успеха. При сбое (ошибка OCR, битый PDF, нехватка места) не оставлять полузаписанных `.md`/`.pdf`.
3. **Защита существующих результатов:** Не перезаписывать уже созданные выходные файлы (`_1`, `_2`, ... с защитой от гонок потоков). В режиме `compress` пропускать файл, если `*_сжатый.pdf` уже существует, и не сохранять копию, если она не меньше оригинала.
4. **Изоляция сбоев и честный exit code:** Ошибка на одном файле не должна прерывать пакет; по итогам пакета с ошибками процесс обязан вернуть ненулевой код возврата (`1`), при полном успехе — `0`.
5. **Безопасная работа с путями Windows:** Всегда учитывать кириллицу, пробелы, `[ ]`, `&`, `'` и запуск вне каталога программы. В PowerShell использовать `-LiteralPath` и `$PSScriptRoot`; никаких жёстко зашитых путей вроде `D:\...`. В `SendTo` вызывать Python напрямую без `cmd.exe` и `%*`.
6. **Настоящий `--auto` / `-Auto`:** В неинтерактивном режиме программа и лаунчер никогда не должны зависать на `input()` или `Read-Host`.
7. **Диагностика строго по выбранному режиму:** `--help` должен работать даже без установленных тяжёлых/платформенных пакетов. Microsoft Word проверять только при `--mode word`; Tesseract и языковые модели — только когда реально запускается OCR.
8. **Служебные маркеры:** Блоки `# sensitive-start` / `# sensitive-end` в `converter_unified.py` и `run_converter.ps1` не удалять без явного согласования с Заказчиком.
9. **Без лишних зависимостей и артефактов:** Не добавлять пакеты без обоснования `Critic`. Не коммитить новые кэши/БД, логи, временные файлы и собранные бинарники.
10. **Правило версионирования продукта:** текущий формат — `v<A>.<B>.<C>`. `A` — порядковый номер средних и крупных изменений (крупные функции, breaking changes, архитектура, значимые изменения поведения/API). `B` — номер мелких и средних улучшений без ломки совместимости. `C` — сквозной счётчик любых изменений кода.
    - При любом изменении кода увеличивать `C` на 1.
    - Для средних/крупных изменений увеличивать `A`, не менять `B`; для мелких/средних улучшений увеличивать `B`, не менять `A`.
    - `C` никогда не сбрасывается при увеличении `A` или `B`.
    - Если среднее изменение затрагивает поведение/API, относить его к `A`; если не затрагивает — к `B`.
    - Пример: багфикс `v4.7.5 → v4.7.6`, следующее небольшое улучшение `v4.7.6 → v4.8.8`, крупная фича `v4.8.8 → v5.7.8` (сквозной счётчик `C` не сбрасывается).
    - Синхронизировать `converter_unified.VERSION`, `native/Models.cs`, `native/AssemblyInfo.cs`, `converter_unified.spec`, тесты, документацию, мобильную метаинформацию и release workflows.
11. **Поддерживать встроенную инструкцию:** единственный источник текста и отметок — `docs/user_guide.json`; при изменении содержания, интерфейса или иллюстраций синхронно повышать версии приложения, `guide_version` и `app_version`; все три значения должны совпадать. При изменении Tk/WinForms UI проверять и при необходимости пересоздавать схемы командой `python scripts/make_guide_screenshots.py`. Иллюстрации должны быть нейтральными, без пользовательских данных и компактными.
12. **Краткая запись «О программе»:** `release_notes` в `docs/user_guide.json` — не более 360 символов, `next_steps` — не более 220 символов. Показывать эти сведения в диалоге «О программе»; полный журнал обновлений в интерфейс не дублировать. Длины контролируются тестами.
13. **Формат иллюстраций:** использовать оптимизированный lossless PNG (Tk и WinForms поддерживают его без дополнительных кодеков); не добавлять WebP/AVIF-зависимости ради двух снимков. Суммарный размер иллюстраций держать небольшим и проверять тестом.
14. **Поддерживать единую визуальную систему:** сохранять спокойные нейтральные поверхности, ясную иерархию и контрастные подписи в Python и Native GUI; оранжевый использовать дозированно для главного действия, выбранного режима и фокуса. При изменении компоновки учитывать небольшие экраны и масштаб Windows, проверять доступность основных действий с клавиатуры, обновлять обе иллюстрации и версию руководства.

---

## 5. ТЕКУЩИЙ ПЛАН ДЕЙСТВИЙ (Задачи и приоритеты)

> Обновляй статусы `[ ]` → `[x]` по мере выполнения и добавляй обнаруженные дефекты.

### Надёжность и удобство — принятый план 2026-12-15

Полный список этапов и критериев: `docs/reliability-roadmap.md`.
- [x] Этап 1: отпечаток выходов Python-кэша с миграцией; структурные проверки Python/native; фоновый preflight Python GUI; явная ошибка неподдерживаемой папки вывода; исправление двойного счётчика ошибок изображений; тесты и справка 9.11.26.
- Проверка этапа 1: Linux/Python 3.11.2, 148 тестов OK (2 пропуска), CLI `--help`/`--version`, `git diff --check`; Windows COM/WinForms/PDFium и Android runtime не запускались.
- [x] Python-часть этапа 2: `word_supervisor.py`, spawn + Windows Job Objects, подтверждение владения до открытия, тайм-аут 180 с, отмена, parent-only публикация валидированного PDF и freeze_support; старый Python COM-pool стал совместимым facade без небезопасного Dispatch fallback.
- [x] Native-надзор: `WordProcessSupervisor.cs`, отдельный EXE-worker, parent-owned Job Object, тайм-аут и отмена Word PDF, защищённое COM-извлечение DOC; self-test без Word включён в smoke и `reliability.yml`. Python COM-извлечение также вынесено в worker.
- [ ] Этап 2 полностью: проверить Job Objects/Word/frozen EXE на Windows. До получения HWND/PID есть явно документированное окно неопределённого владения; не закрывать чужой Word.
- [x] Python-часть этапа 3: `.cujob` CLI/API word/pdf/md, SHA-256 входов/выходов, атомарные чекпоинты и OS-блокировка писателя; метаданные выходов, таблица GUI общего исполнителя и CSV с путём результата. Не перезаписывать источники/результаты/журнал путём CSV.
- [x] Python GUI: кнопка «Задания…», создание нового .cujob через preflight, фоновая проверка и подтверждение продолжения с сохранёнными параметрами.
- [ ] Этап 3 полностью: остальные режимы и клиенты, унификация кодов ошибок и времён; подробности в roadmap.
- Проверка следующего этапа: Linux/Python 3.11.2 — 179 тестов OK, 5 пропусков (включая Windows Job Objects и opt-in Word). Реальный subprocess crash подтверждает сохранение чекпоинта и освобождение OS-lock. CLI --help/--version (9.11.26), git diff --check — OK.
- [ ] Этап 3, остаток: расширить модель результатов и восстановление на остальные режимы и клиентов.
- [ ] Этап 4 (P1): реальная пробная обработка с просмотром до/после, постраничные предупреждения OCR, полный preflight всех клиентов.
- [ ] Этап 5 (P2): простой/расширенный интерфейс, профили JSON, отключение/откат отдельных правил OCR.
- [ ] Этап 6: реальные Windows/Android испытания и OCR regression baseline. Статические C#-тесты не заменяют запуск EXE.


- [x] **Добавить пакетные режимы изображений `image-compress` / `image-convert`** в Python, Windows native и Android для JPEG/PNG; защитить оригиналы, нормализовать EXIF-ориентацию, ограничить чрезмерные изображения и обновить инструкцию/версию.
- [x] **Исследовать пакетные возможности FastStone** (массовое переименование, ресайз, конвертация форматов, водяные знаки) и оформить рекомендации по развитию наших блоков изображений: [`docs/faststone-image-batch-research.md`](docs/faststone-image-batch-research.md).
- [x] **Блоки изображений, P0 (паритет и исправления):** исправить `is_generated_image` / `GeneratedImageRegex` / `isGeneratedOutput` для имён с суффиксами `_1`, `_2`; добавить ветку оценки размера для image-режимов в `_rt_profile.estimate_batch_size`, `SizeEstimator.cs` и `--estimate`; поддержать `--threads`, `--report`, `--keep-tree` и папку вывода в Python GUI; сохранять `ImageFormat`/`ImageQuality` в `UserSettings` и `ComputeParamsHash`; опциональный DPI вывода.
- [x] **Блоки изображений, P1:** ресайз (`max_side`/проценты/ширина/высота, `no_upscale`, Lanczos/HighQualityBicubic/Canvas); шаблон имени выходных копий (`*`, `$P`, `$Y-$M-$D-$H$N$S`, `#####`, стартовый номер, санитизация, резервирование без перезаписи); водяные знаки (текст с кириллицей и позицией/прозрачностью, PNG-логотип с масштабом) в Python, native и Android; обновить UI, справку, тесты и версию.
- [ ] **Блоки изображений, P2 (по запросу, не начато):** поворот/отражение, кроп, canvas, пресеты настроек в JSON, CSV-отчёт для изображений; форматы WebP/TIFF — только с учётом платформенных ограничений (GDI+ без WebP, Android без TIFF). In-place переименование исходников, копирование EXIF/GPS по умолчанию и lossless-повороты JPEG не планируются.

### Этап 0 (P0 — Блокеры): Синхронизировать код с тестами, CI и `README.md`
- [x] **`run_converter.ps1` — убрать жёсткий путь и починить CI/спецсимволы:** `$PSScriptRoot`, `-LiteralPath`, отключение `Read-Host` при `-Auto`/перенаправлении ввода, `exit $exitCode`, `-Mode compress`, `rapidocr`, temp-файл без сироты `.tmp`.
- [x] **Реализовать `--mode compress` и `compress_batch()`** в `converter_unified.py` (структурная оптимизация PyMuPDF, атомарное копирование через `shutil.copyfileobj` с откатом, пропуск существующего `*_сжатый.pdf`, защита подписанных/запароленных PDF).
- [x] **Исправить `detect_pdf_type()`:** сравнение с `min_chars * min(sample_pages, len(doc))` и `with fitz.open(...)`.
- [x] **Реализовать постраничный выбор текст/OCR для смешанных PDF** в `process_pdf_to_md()` и `pdf_to_markdown_ocr()`.
- [x] **Возвращать ненулевой код выхода из `main()`** при наличии хотя бы одной неуспешной задачи в пакете.
- [x] **Пропускать артефакты `*_скан_123KB.pdf` / `*_сжатый.pdf` в `scan_paths()`** при обходе папок (с разрешением явной передачи файла).
- [x] **Исправить обработку ошибок Tesseract и путь `tessdata`:** автопоиск `tesseract.exe` и `%LOCALAPPDATA%\ConverterUnified\tessdata` (плюс `tessdata/` рядом с `.exe`), `OcrEngineError` при сбое/отсутствии языковой модели без сохранения пустого `.md`, кэш проверки версии Tesseract.
- [x] **Не требовать OCR-движок для задач без OCR** в `_process_single_task_impl()`.

### Этап 1 (P1 — Надёжность, безопасность и диагностика)
- [x] **Ленивые импорты и режимная диагностика:** `--help`, `--version`, `--check` работают мгновенно без тяжёлых и Windows-зависимостей; Word COM проверяется только в режиме `word`.
- [x] **Исправить Word COM в `convert_word_to_pdf()` и `extract_text_from_source()`:** всегда `ReadOnly=True`, `AddToRecentFiles=False`, `Visible=False`, `AutomationSecurity=3`, `doc.Close(False)`.
- [x] **Устранить гонку потоков (TOCTOU)** при выборе уникального имени (`reserve_output_path` / `reserve_markdown_path` с `exist_ok=False` и очисткой в `finally`).
- [x] **Обезопасить `apply_corrections()`:** замена через `lambda _: correct_text`.
- [x] **Атомарно писать `.md` и `.pdf`** (`atomic_write_text` + `os.replace`, закрытие `Image.open` через `with` для исключения блокировок на Windows).
- [x] **Подключить `--source-file` и `--rules`**, исправить `parse_rules()` (`rsplit(':', 1)` для `range:`/`single:`) и `smart_ocr_with_fallback()` (не повторять неустановленные движки).
- [x] **Очистить `OCR_CLEANUP_PATTERNS`:** удалены частные строки (email/топоним), числа вида `10 000` больше не заменяются на `ООО`.
- [x] **Добавить PEP 723 (`# /// script`)** в шапку `converter_unified.py`.

### Этап 2 (P2 — Согласование лаунчеров и гигиена репозитория)
- [x] **Обновить `run.py` и добавить `converter_gui.py` (`tkinter/ttk`):** единая точка входа GUI + CLI без битых ссылок на `PySide6`/`gui.main` и без автоустановки `pip`; режим по умолчанию — `Word / RTF → PDF (scan)`, таблица файлов с галочками (`☑`/`☐`) для папок и отдельных файлов, подсветка совместимости и автопредложение режима при несовпадении, защита от Tcl-строк из `filedialog` и non-BMP эмодзи.
- [x] **Улучшить Word COM (`convert_word_to_pdf`):** исправлен `ExportFormat` в `ExportAsFixedFormat`, изолированный `DispatchEx` (не закрывает открытый Word), каскад `ExportAsFixedFormat → SaveAs2 → SaveAs`, диагностика «Защищённого просмотра» и пустого PDF.
- [x] **Очистить репозиторий:** удалены `.converter_cache.db`, `.converter_corrections.db` и неполный `ConverterUnified.exe`; добавлены правила в `.gitignore`.
- [x] **Расширить `tests/` и CI:** добавлены `tests/test_core_fixes.py` (включая мок Word COM, `parse_rules`, `apply_corrections`, `smart_clean_markdown`, `cancel_event`, маршрутизацию `run.py`) и `tests/smoke_exe.py` для проверки собранного `.exe`.
- [x] **Встроенная инструкция `v1.1` для Native и Python GUI (версия приложения `4.5.0`):** отдельные прокручиваемые окна с цифровыми отметками на lossless PNG-схемах, режимами, требованиями OCR, безопасностью, F1 и CLI-примерами; краткое обновление/план в «О программе» (≤360/≤220 символов); ресурсы включены в PyInstaller и нативную сборку; контракт проверяется `tests/test_user_guide.py`.
- [x] **Премиальный редизайн Native и Python GUI:** тёплые нейтральные поверхности, сдержанный оранжевый акцент с доступным контрастом, более просторная типографика, адаптивное окно и колонки списка; прогресс, статусы и журнал оформлены в общей палитре; изображения инструкции пересозданы.
- [x] **Исправить обновление WinForms-темы и ширину главного окна:** повторные переходы light/dark повторно применяют цвета и принудительно перерисовывают подписи; стартовое окно расширено, чтобы режимы JPEG/PNG помещались на обычных экранах, а на узких сохранялась прокрутка.

### Этап 3 (P2 — Качество OCR по метрикам)
- [x] **Собрать обезличенный корпус сканов (`benchmarks/ocr_corpus.py`):** детерминированный генератор (`seed=42`, без бинарников в Git) на 6 сценариев (чистый двуязычный, наклон `+4°`, шум/низкий контраст, сложные коды `0/O` и `1/I/l`, табличный счёт, смешанный 4-стр. PDF) + поддержка пользовательских папок (`--corpus`).
- [x] **Добавить скрипт бенчмарка (`benchmarks/ocr_benchmark.py`):** точные CER/WER (Левенштейн), время и мс/стр., сравнение профилей (`default`, `preprocess`, `force_ocr`, `clean_md`), `--save-json`, `--compare`, `--fail-on-regression`, `--ci-notice`, автотесты (`tests/test_benchmark.py`).
- [ ] **Зафиксировать `benchmarks/baseline-windows.json` на Windows с Tesseract `rus+eng`** (заблокировано лимитом минут GitHub Actions на приватном аккаунте — выполните `.\scripts\build-windows.ps1 -Benchmark -SaveBaseline` локально или после восстановления квоты Actions).
- [ ] **Проверить гипотезы по метрикам «до/после»** (не менять эвристики без `--compare`!):
  - проверить, не ухудшает ли `cv2.equalizeHist` в `smart_preprocess()` шумный малоконтрастный фон (`03_noisy_low_contrast`: `p50=128`, `std=74.0`) — сравнить с CLAHE / нормализацией перцентилей;
  - проверить влияние `cyrillic_ratio` в `score_ocr_result()` на чисто англоязычные документы.

### Этап 4 (P3 — Архитектура и сопровождение)
- [x] **Начать безопасную декомпозицию с совместимыми импортами:** вынесены файловые safety primitives (`file_safety.py`), keyed OCR model pool (`ocr_engine_pool.py`) и SQLite cache (`cache_store.py`); добавлена карта модулей/инвариантов в `docs/architecture.md`.
- [ ] Продолжить поэтапное выделение OCR adapters, PDF операций, Markdown конвертеров и batch runner — **только** без нарушения CLI и требований развёртывания (`setup.cmd`, `SendTo`, standalone-скрипт).
- [x] **Подготовить сборочный контур v6.9.17:** отдельные `requirements-test.txt` / `requirements-build.txt`, Windows CI dependencies, локальные WinForms theme smoke и Python/native semantic parity checks.
- [ ] Реализовать настоящий жесткий тайм-аут Word COM через отдельный supervised worker/process с безопасным завершением именно созданного Word instance; обычный thread timeout не считать решением.
- [x] **Оптимизация и воспроизводимая сборка `.exe` (`v4.0.0`, гибридная архитектура):**
  - **Облегчённое Python-ядро:** `requirements-windows.txt` сокращён до 4 пакетов (`pywin32`, `PyMuPDF>=1.24`, `Pillow`, `pytesseract`); тяжёлые `numpy`, `opencv-python-headless`, `python-docx`, `markitdown[docx,pdf]` вынесены в `requirements-extra.txt`. Добавлены встроенные stdlib/`fitz` Markdown-конвертеры и чистый Pillow-fallback в `apply_scanner_artifacts()` / `analyze_scan_quality()` / `smart_preprocess()` (точный путь OpenCV при наличии `cv2`+`numpy` сохранён без изменений). Прогноз `--onefile`: `~36–45 МБ` (вместо `180.6 МБ`).
  - **Нативный Windows-клиент (`native/`):** C# (строгий **C# 5.0** под встроенный `csc.exe` `.NET Framework 4.8`, без VS и Python), WinForms GUI (режим по умолчанию `word`/`scan`, `ListView` с галочками, нативный Drag-and-Drop) + CLI (`--gui-smoke`), Word COM (`Type.InvokeMember`, `AutomationSecurity=3`, `ExportFormat`), Google Chrome `pdfium.dll` (`FPDF_LoadMemDocument` для кириллицы, сжатие с пропуском ЭЦП и шифрованных PDF), чистый `PurePdfWriter` PDF 1.4, `ScanEffects` GDI+, встроенные Markdown-конвертеры + внешний Tesseract OCR. Прогноз размера: `~4.0–4.3 МБ` один `.exe` (`~120 КБ` без `pdfium.dll`), старт `~0.1 с`.
  - Обновлены `scripts/build-windows.ps1` (`-Mode all|native|onefile|onedir`), `native/build-native.ps1` (UTF-8 BOM), `.github/workflows/{windows,release}.yml`, добавлены `tests/test_slim_v4.py` и `tests/test_native_csharp.py`.
- [ ] **Проверить сборку и запуск `ConverterUnified-native.exe` и slim `ConverterUnified.exe` на реальной Windows** (`csc.exe`, Word COM, `smoke_exe.py`, Drag-and-Drop).

### Этап 5 (P1 — Android-клиент / APK)
- [x] **Добавить отдельный Android Gradle-проект `android/`**: Kotlin, Android 8.0+, системный выбор файлов/папок (SAF), адаптивный интерфейс и локальные SQLite-кэш/исправления.
- [x] **Перенести основные режимы**: DOCX/RTF → PDF, PDF scan/compress/merge/split, Markdown для документных и текстовых форматов, OCR Tesseract `rus+eng`, пакетный прогресс/отмена, уникальные результаты и защита исходников.
- [x] **Добавить инструкции, unit-тесты, Gradle Wrapper и Android CI** для сборки debug APK и запуска JVM-тестов.
- [ ] **Собрать и проверить APK на Android 8.0+ (эмулятор/устройство)** — в текущем окружении отсутствуют Java/JDK и Android SDK; Gradle-сборка и device smoke-test не выполнялись. Android-порт имеет описанные в `android/README.md` отличия: без Windows Word COM, бинарного `.doc`, точного Word-layout, EasyOCR/RapidOCR.

### Этап 6 (P0 — Установочная версия MSI для Windows 11, ТЗ от 2026-12-11)
- [x] **Аудит сборки (`docs/installer/AUDIT.md`):** x64 / C# 5.0 / .NET 4.8, C++/CLI-обёртки нет (P/Invoke) и VC++ Redistributable не требуется (подтвердить `dumpbin /dependents` на VM); пути настроек/кэша/временных файлов/логов зафиксированы.
- [x] **Защита от DLL Hijacking (`native/PdfEngine.cs`):** удалён поиск `pdfium.dll` в cwd и `PATH`; загрузка только по полному пути из папки приложения/кэша извлечённого ресурса (`LoadLibraryExW` c флагами поиска, cwd исключён из порядка поиска DLL, контроль целостности SHA-256). **Не используется `SetDefaultDllDirectories`** — ломает загрузку `System.Web.Extensions` (.NET Framework), подтверждено Windows CI; применена альтернатива ТЗ «либо LoadLibraryEx с полным путём».
- [x] **Работа из Program Files:** манифест `asInvoker` + `longPathAware`; временные файлы `%TEMP%\ConverterUnified\` (`TempWorkspace`, автоочистка), логи ошибок `%LOCALAPPDATA%\ConverterUnified\Logs\` (`AppLog`, без содержимого PDF) — `native/AppSupport.cs`; настройки остаются `%LOCALAPPDATA%\ConverterUnified\settings_native.json` (общие с portable → импорт не требуется).
- [x] **Установщик MSI (WiX v4/v5, `installer/`):** per-machine `%ProgramFiles%\ConverterUnified\`, стабильный UpgradeCode + GUID компонентов, `MajorUpgrade` (установка поверх, `AllowSameVersionUpgrades`), Repair, удаление через «Параметры → Приложения»; ярлык «Пуск» обязателен, рабочий стол — опция; контекстное меню для `.pdf` — опция ПО УМОЛЧАНИЮ ВЫКЛЮЧЕНА (без ProgID/обработчика по умолчанию); настройки сохраняются при удалении (`REMOVEUSERDATA=1` — только по явному согласию); UI ru/en, лицензия в UI.
- [x] **Обновления (ТЗ п. 5.5):** установленная версия обновляется только подписанным MSI (кнопка открывает страницу загрузки); портативная — самозамена после проверки SHA-256 + Authenticode (`WinVerifyTrust`).
- [x] **Сборка/подпись/CI:** `installer/build-installer.ps1` (порядок: подпись pdfium.dll → пересборка exe с эталонным хэшем → подпись exe → MSI → подпись MSI → portable ZIP + SHA256SUMS), `scripts/sign.ps1` (сертификат из `CONVERTER_SIGN_*`), job `build-installer` в `windows.yml` (сборка MSI + install/uninstall smoke на runner), MSI + native-portable + `installer`/`installerSha256` в `update.json` релиза.
- [x] **Статические контракты:** `tests/test_installer.py` (19 проверок: безопасная загрузка, manifest, GUID, контекстное меню off-by-default, скрипты, CI, документация); все существующие тесты native не сломаны.
- [x] **Документация:** `installer/README.md` (сборка/подпись/установка/обновление/удаление/ограничения), `installer/TESTPLAN.md` (12 обязательных проверок + критерии приёмки), `docs/THIRD-PARTY-LICENSES.md`.
- [ ] **Прогон на чистых Windows 11 VM (исполнитель, вне Linux-среды):** `installer/verify-install.ps1 -All` + ручные шаги (ProcMon, Windows Defender, старт ≤ 0.3 с) по `installer/TESTPLAN.md`; заполнить отчёт о прогоне.
- [ ] **Выпуск с реальным сертификатом Authenticode:** `installer/build-installer.ps1 -RequireSign` (сертификат — в secrets CI / хранилище); подтвердить `signtool verify /pa`.
- [ ] **Проверить зависимости pdfium.dll** (`dumpbin /dependents` — нет VCRUNTIME140) и антивирусную нейтральность на VM (тесты №11–12 ТЗ).

---

## 6. КОМАНДЫ ПРОВЕРКИ И CI

Эталонный набор проверок соответствует `.github/workflows/windows.yml` (Windows x64, Python 3.12):

```powershell
# 1. Зависимости для тестов и целостность окружения
python -m pip install -r requirements-test.txt
python -m pip check

# 2. Сборочные зависимости Python EXE (если готовим onefile/onedir)
python -m pip install -r requirements-build.txt

# 3. Базовые автотесты (без OCR)
python -m unittest discover -s tests -v

# 4. Полные автотесты с OCR (после .\setup-ocr.ps1)
$env:CONVERTER_TEST_OCR = "1"
python -m unittest discover -s tests -v

# 5. Smoke-тест лаунчера из чужого рабочего каталога и со спецсимволами
Set-Location $env:TEMP
'first' | Set-Content -LiteralPath 'One [1].txt'
'second' | Set-Content -LiteralPath 'Two words.txt'
& "<путь_к_репо>\run_converter.ps1" -Mode md -Auto 'One [1].txt' 'Two words.txt'
$LASTEXITCODE

# 6. Проверка ярлыка «Отправить» (SendTo)
.\tests\test_sendto.ps1
```

Если работа идёт в Linux-среде без Windows/COM:
- проверять синтаксис (`python3 -m py_compile converter_unified.py run.py tests/*.py`) и платформонезависимые unit-тесты (после внедрения ленивых импортов);
- честно помечать Windows-специфичные пункты (`pywin32`/Word COM, PowerShell-лаунчер, `SendTo`) как требующие прогона в Windows CI.

---

## 7. СТИЛЬ ОБЩЕНИЯ И ОТЧЁТНОСТИ

- Отвечай Заказчику на **русском языке**, структурированно и по делу.
- Для крупных задач показывай краткую выжимку обсуждения команды (особенно риски от `Critic` и финальный план от `Tech Lead`).
- Никогда не скрывай ограничения проверки: чётко разделяй **«проверено запуском»** и **«не запускалось (нет Windows/Word/Tesseract)»**.
- В конце каждой задачи указывай: что изменено, какие тесты пройдены, какие риски остались и что делать следующим шагом по разделу 5.

Промежуточная проверка 9.11.26: Linux 185 тестов OK, 5 пропусков. Native supervisor runtime требует Windows CI; настоящий Word/Android-device остаются непроверенными.


### Дополнение 9.11.26 — качество и управление настройками
- [x] Python: временная реальная проба PDF/файла, до/после, текст и возврат настроек без запуска пакета; исключены кэш и автообучение.
- [x] Python: простой режим без сброса скрытых настроек, строгие именованные JSON-профили с откатом применения.
- [x] Python: отключение/включение и откат переключений правил OCR; действующие правила участвуют в ключе кэша.
- [x] Native: SHA-256/размер результата в кэше и runtime self-test изменения без смены размера.
- [x] Linux: 203 теста OK, 5 пропусков; справка, иллюстрации, PyInstaller обновлены.
- [x] Windows reliability на d43bc2c: 49584151201 успешно завершён (Python units/Job Objects, native compile и runtime EXE self-test, без Word).
- [ ] Остаток roadmap: журнал/preflight для всех путей, приёмка с настоящим Word, Android lifecycle и семантический/CER baseline; не объявлять закрытыми без доказательств.

- [x] Проверка восстановления GUI учитывает Word scan в смешанном пакете; 206 Linux-тестов OK, 5 пропусков.


### 9.12.27 — общие итоги дополнительных режимов
- [x] Python GUI: JPEG/PNG, PDF → Office, compress подключены к итоговой таблице; выходные пути, размеры, времена без очереди, отменённый хвост, исчезнувшие входы.
- [x] Пропуск без новой копии не приписывает старый результат; Office помечен «Проверить»; CSV защищён от замены входов/выходов.
- [x] compress_batch: обратно совместимый result_callback, структурная проверка PDF/числа страниц до публикации.
- [x] Linux: 214 тестов OK, 5 пропусков; Windows reliability на 345a747 — run 49590731288 success (units/Job Objects/native compile/EXE self-test).
- [ ] Полная Windows-упаковка 345a747; реальный Word/Android-device/семантический baseline остаются открыты.


### 9.13.28 — preflight PDF и предупреждения OCR
- [x] Бюджетированный анализ метаданных PDF, пароль/поля подписи/восстановление структуры, коллизия compress, свободное место системной временной папки.
- [x] Постраничные эвристические предупреждения PDF OCR и итогового Markdown без оценки уверенности; модуль ocr_quality включён в упаковку.
- [x] Linux: 218 тестов OK, 5 пропусков; справка и схемы обновлены.
- [ ] Новый Windows CI; расширение журнала дополнительных режимов и общеплатформенная/реальная приёмка ещё не закрыты.


### 10.13.29 — восстановление PDF → Office
- [x] Общий исполнитель/BatchJournal и GUI/CLI .cujob поддерживают PDF → DOCX/XLSX, без --output в CLI journal-режиме; сохранённые параметры, повтор по отпечаткам без перезаписи изменённого выхода.
- [x] Предупреждения результата возвращаются при cache hit и показываются в пробе.
- [x] Linux 220 тестов OK, 5 пропусков; реальный DOCX/XLSX journal reuse и same-size mutation проверены.
- [x] Windows reliability Office-журнала на d554a71: 49594450338 success (Python tests/Job Objects, native compile/runtime self-test). Реальные Word/Android этим не проверены.
- [ ] Остаток: журнал изображений/compress/merge/split, полный preflight/parity, настоящие Word/Android и семантический baseline.

CLI Office journal дополнительно проверен запуском: создание DOCX и --resume-job завершились exit 0, результат переиспользован.


### 11.13.30 — восстановление compress
- [x] Python GUI/CLI: pdf_compress в общем исполнителе/журнале, вывод рядом с входами, --output запрещён для CLI journal.
- [x] Уникальные выходы только в journal-режиме; no_output/no_savings checkpoint без ложного выходного файла; обычный compress совместим.
- [x] Шесть новых проверок реального сжатия/повтора/изменённого выхода/пропуска/отмены/ошибки публикации.
- [x] Windows reliability на ce0f7fa: run 49597990418 success (Python/Job Objects/native compile/EXE self-test).
- [ ] Recovery изображений/merge/split, межклиентный перенос и реальная приёмка остаются.

Linux 11.13.30: 228 тестов OK, 5 пропусков; дополнительно GUI journal-path и отказ checkpoint с at-least-once продолжением. CLI создание compress journal и --resume-job: exit 0.


### 12.13.31 — восстановление JPEG/PNG
- [x] image_job.py: строгая JSON-спецификация; GUI/CLI image .cujob с сохранёнными папками, параметрами и индексами; общий hash/resume/no_output.
- [x] Resume preflight проверяет записанные image output dirs; файловые watermark-логотипы явно запрещены, текст поддержан.
- [x] Linux 236 тестов OK, 5 пропусков; реальные GUI/CLI image recovery, пропуск, мутация того же размера, шаблон/ресайз/исходники.
- [x] Windows reliability на 7c0927b: run 49598333129 success (Python tests/Job Objects/native compile/runtime EXE self-test).
- [ ] Merge/split journal, межклиентные функции и реальные Word/Android/OCR acceptance остаются открытыми.


### 13.13.32 — merge/split journal и безопасность частей
- [x] Python CLI/API .cujob merge/split; pdf_job.py валидирует настройки; все входы merge/выходы split учитываются в отпечатках.
- [x] Уникальные части и временные файлы split, rollback только текущего вызова; структурная проверка/количество страниц до публикации merge/split; отмена между операциями.
- [x] Linux 249 тестов OK, 5 пропусков; реальные части/порядок merge/CLI/resume/изменение неосновного входа и части/rollback/CSV-защита.
- [ ] Windows нового diff, GUI запуска merge/split, перенос native/Android, реальные Word/Android и семантический baseline.
- Примечание среды: прежние наработки присутствуют как незакоммиченный накопленный diff от base 94713b8; не сбрасывать их и не выдавать прежний CI за проверку новых изменений.


### 14.13.33 — GUI merge/split
- [x] «Задания…»: создание merge/split .cujob по отмеченным PDF, явный порядок merge, параметры split, отдельные назначения/журнал.
- [x] Preflight в фоне и подтверждение до первого checkpoint; общий исполнитель/отмена/итоговая таблица; просмотр полного списка файлов задачи.
- [x] Пять headless integration тестов реального merge/split GUI-flow, отказ подтверждения, неверный порядок и повреждённый PDF.
- [ ] Windows/визуальная приёмка, native/Android паритет, реальные Word/Android lifecycle и семантический/OCR baseline.
- Текущий накопленный diff сохранён без сброса; прежний CI не покрывает этот GUI-код.

Проверки 14.13.33: Linux 256 тестов OK, 5 пропусков. Дополнительно CSV защищает все input_paths/output_paths, а не только первый вход/выход merge/split. Headless GUI-тесты не заменяют визуальный/Windows прогон.


### 15.13.34 — проверяемые OCR regression gates
- [x] baseline_gate.py: схема 2, отпечатки корпуса/эталонов, строгая совместимость и проверки всех выбранных профилей CER/WER/времени; нет молчаливого пропуска без default.
- [x] Воспроизводимые PDF синтетического корпуса без случайного document ID; успешный код без файла не считается успехом, пустые эталоны запрещены.
- [x] Linux 266 тестов OK, 5 пропусков. Новый OCR artifact в Windows workflow требует проверки CI.
- [ ] Реальные Tesseract/модели/корпус и принятые пороги не измерены в текущей среде (нет Tesseract). Native/Android/визуальная приёмка остаются открытыми.


### 15.13.35 — целевая проверка и восстановление пустого OCR
- [x] Восстановлена удалённая история текущей ветки без force-push; накопленный diff отправлен как dbe967c поверх 1294e42.
- [x] Windows reliability 49618370303 success; Android build/unit 49618370169 success на dbe967c.
- [x] Полный Windows 49618370284 выявил preprocess/noisy OCR failure: CER 100% в одном профиле; gate корректно остановил сборку.
- [x] Повтор оригинального изображения при пустом препроцессированном OCR; тесты успеха/повторного пустого результата. Linux 267 тестов OK, 5 пропусков.
- [x] e12e246: полный Windows/OCR CI 49619194669, reliability 49619194668, Android 49619194951 — success; EXE smoke/parity/MSI install проверены.
- [ ] Реальные Word/Android lifecycle, визуальная/подписанная VM-приёмка, межклиентный перенос и реальный baseline не закрыты.

Отчёт с реальными синтетическими CER/WER и границами: docs/quality/windows-15.13.35.md. Не выдавать table_invoice CER 53.81% или общий CER 7.50% за принятый baseline качества.


### 17.15.39 — native preflight
- [x] BatchPreflight.cs: читаемость совместимых входов, эксклюзивная DeleteOnClose-проба назначения/temp, место и Word COM registration без активации.
- [x] StartBatch → фоновый inspect → подтверждение → StartApprovedBatch; отмена/ошибка не запускает обработку.
- [x] Включён в оба build paths и EXE runtime self-test; Linux 270 тестов OK, 5 пропусков (новые headless wiring contracts не заменяют runtime).
- [x] Windows reliability 49622187818 на 3ae9cd8: compile/native EXE self-test/Python/Job Objects success.
- [ ] Полная упаковка 49622187704 и Android 49622187952 ещё выполняются; визуальная приёмка, полный native/Android parity и реальные Word/Android lifecycle остаются.

### Android preflight — 17.15.39

- Реализована фоновая проверка чтения входов, записи/удаления пробы кэша и SAF/Downloads, предупреждения OCR/места/растеризации и подтверждение неизменяемого снимка задания. Ошибка удаления пробы блокирует запуск и записывается в журнал.
- Локально: 273 Python-теста, 5 skipped; новые проверки wiring не заменяют тестирование ContentProvider. Kotlin unit-тесты политики и APK требуют Android CI; SAF/облако, блокирующий I/O и lifecycle — проверки на устройстве ещё открыты.
- Предыдущая версия: Windows packaging 49622187704 и Android 49622187952 завершились success.

Android CI 49624412489 (253fb96): success — Kotlin unit-тесты, debug APK и оптимизированный release APK собраны. Это не проверка SAF/Downloads на устройстве. После синхронизации числовой Windows-версии (3d3d84d) локально повторно: 273 tests OK, 5 skipped.

### Отказные сценарии Android probe — 17.15.39

Выделена транзакция DestinationProbe: отмена до/после записи, обязательная попытка удаления, сохранение обеих причин при ошибках записи и удаления. Семь Kotlin unit-тестов используют callback-fakes, не эмулируют реальный ContentProvider. Реальные SAF/облако/lifecycle остаются открыты.

Проверка 9184969: локально 273 Python tests OK (5 skipped); Android CI 49625319639 success — Kotlin unit-тесты (включая 7 новых DestinationProbeTest) и обе APK-сборки. Провайдерные и lifecycle-тесты на устройстве не выполнялись.

### Word / Excel и единый режим изображений — 17.15.39
- Windows Python/native: XLS/XLSX/XLSM/XLSB → PDF через отдельный Excel COM в существующем supervised worker (PID ownership, Job Object, отмена/тайм-аут). Экспорт всей книги уважает области печати; не меняет PageSetup, не обновляет ссылки и не пересчитывает формулы. Макросы/события отключены; ReadOnly, Close без сохранения. Word-путь не изменён.
- Кнопка image-compress скрыта на всех UI, автоподбор ведёт в image-convert; CLI/legacy обработчик сохранён. Android восстанавливает старый выбранный режим в IMAGE_CONVERT.
- Android Excel не добавлен: нет точного локального движка печати XLS/XLSX. Не выдавать упрощённое извлечение текста за Excel-скан.
- Локально: 281 Python tests OK, 5 skipped, включая 8 новых Excel контрактных/COM fake тестов. Реальный Excel, пароль, Protected View, печатные области, UI и mixed merge требуют Windows-приёмки. Новые APK/EXE пока требуют CI.

17.15.39 проверена: Windows reliability 49669170888 success; полная Windows EXE/MSI/parity 49669170816 success (bfc0e6f). Android 49668787609 success (915afc4, тот же Android-код). Новые Excel COM вызовы проверены fakes, а не установленным Office. Детали и незакрытая ручная приёмка: `docs/quality/excel-17.15.39.md`.
