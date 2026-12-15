# FastStone: пакетная обработка изображений — исследование и рекомендации для Converter Unified

Дата: 2026-12-14. Статус: **P0 и P1 реализованы в версии 7.9.22** (Python, Windows native, Android): исправлен пропуск `_N`-результатов, добавлены прогноз размера изображений, ресайз, шаблон имени копии, текстовый/логотипный водяной знак, DPI, CLI-паритет и UI. P2 не начато.

Источники — официальные страницы FastStone и обзоры/руководства пользователей (список в конце документа). Версии на дату исследования: **FastStone Photo Resizer 4.5 (2025-12-29)**, **FastStone Image Viewer 8.5 (2026-06-24)**. Часть деталей (шкала качества JPEG, наличие вывода PDF в разных версиях) в источниках расходится — это отмечено отдельно.

---

## 1. Кратко: два продукта FastStone и их «пакетный» сценарий

| Продукт | Роль | Пакетные возможности |
| --- | --- | --- |
| **FastStone Image Viewer** | Просмотрщик/браузер/редактор | `Tools → Batch Convert Selected Images` (F3 / Ctrl+U) и `Batch Rename` (F4). Пакетная конвертация, переименование, ресайз, кроп, поворот, водяные знаки, текст, рамки. Чтение RAW (CR2/CR3/NEF/ARW/DNG и др.), HEIC/WEBP/JXL, PDF (просмотр). Есть lossless-повороты JPEG, email-вложения, контактные листы, слайдшоу. |
| **FastStone Photo Resizer** | Отдельная утилита «только пакетная обработка» | Две вкладки: **Batch Convert** и **Batch Rename**. Вход: JPEG, JPEG2000, PNG, GIF, BMP, TIFF, PCX, TGA, WMF, EMF, ICO, CUR, PPM, HEIC (через WIC в Win10/11), WEBP. Выход (официальная страница): JPEG, JPEG2000, PNG, GIF, BMP, TIFF; обзоры и справка также упоминают вывод **PDF**. Бесплатно для личного и учебного использования; для коммерческого применения требуется лицензия (условия — на сайте faststone.org). |

Общий принцип интерфейса (одинаков для обоих продуктов):
1. Слева — браузер папок, кнопками **Add / Add All** изображения переносятся в список **Input list** (справа).
2. Справа — **Output Format** (+ кнопка **Settings** для параметров формата), **Output Folder**, флажок **Rename** с шаблоном имени.
3. **Use Advanced Options** → кнопка **Advanced Options** с вкладками: *Resize, Rotate, Crop, Canvas, Color Depth, Adjustments, DPI, Text, Watermark, Border*. Вкладки независимы и комбинируются в один проход (например, ресайз + резкость + водяной знак + конвертация).
4. Флажки: **Keep original date/time attributes**, **Ask before overwrite**, **Display error messages**, **Use Uppercase for the extension**, (в Batch Rename) **Ext Case: No Change / lower / UPPER**.
5. Кнопка **Convert / Rename** → окно прогресса с колонками *Ratio (%)*, *Save (KB)*, *Quality* → итоговое окно со статистикой.
6. **Preview**: сравнение «до/после» рядом (синхронный зум/скролл) и предпросмотр переименования. **Save/Load options** — набор настроек сохраняется в файл (встречается расширение `.ccf`) и загружается для следующего пакета.
7. **Многопоточность** (в Image Viewer — с версии 6.8): несколько изображений обрабатываются одновременно.

Важные для заимствования принципы UX: единый список файлов, один проход применяет цепочку операций, обязательный предпросмотр, сохранение/загрузка профиля настроек, отчёт «сколько сэкономлено».

---

## 2. Массовое переименование

### 2.1. Два режима

- **Use Filename Template** — полная замена имени по шаблону.
- **Search and Replace** — замена подстрок в текущем имени (до 4 правил за проход), плюс отдельная строка **Ext** для замены расширения. В Batch Rename ещё меняется регистр расширения.

### 2.2. Синтаксис шаблона (FastStone Photo Resizer / Image Viewer)

| Токен | Значение |
| --- | --- |
| `#` | Один разряд порядкового номера. `#####` → `00001`. Стартовое число настраивается. |
| `*` | Исходное имя файла (без расширения). |
| `$P` | Имя родительской папки. |
| `$Y` | Год (4 цифры). |
| `$M` | Месяц (2 цифры). |
| `$D` | День (2 цифры). |
| `$H` | Час. |
| `$N` | Минуты. |
| `$S` | Секунды. |

Примеры из справки/обзоров:
- `Image #####` → `Image00001.jpg`
- `$P _ #####` → `Моя папка_00001.jpg`
- `$Y-$M-$D _ #####` → `2019-09-30_00001.jpg`
- `*_tn` → `исходное_имя_tn.jpg`

Детали, важные для поведения:
- Нумерация идёт **по порядку строк Input list**; список можно сортировать по имени/дате/размеру до запуска. Официальная справка прямо предупреждает: сортируйте список заранее, порядок важен.
- В Image Viewer 8.1+ при пакетном переименовании HEIC/HEIF по дате берётся EXIF **Date taken**, если он есть; иначе — дата файла.
- Список шаблонов можно редактировать и хранить свои (с версии 4.4).
- Есть **Renaming Preview**; отмены (Undo) после Rename нет — FastStone просит подтверждение.
- Параметры вокруг переименования: `Ext Case`, `Keep original date/time attributes`, `Ask before overwrite`, `Use Uppercase for the extension`.

### 2.3. Ограничения и типичные проблемы FastStone

- Нет отмены пакетного переименования; ошибочный шаблон применяется ко всему списку сразу.
- Нет плейсхолдеров EXIF (камера/модель/дата съёмки в шаблоне имени) — только дата/время как `$Y…$S` и (в 8.1+) дата съёмки для HEIC.
- При совпадении имён — диалог перезаписи либо перезапись (если «Ask before overwrite» снят); авто-суффиксов `_1` нет.
- Порядок нумерации зависит от порядка добавления файлов — источник ошибок, если список не отсортирован.

---

## 3. Изменение размера (Resize)

Вкладка **Resize** в Advanced Options (Photo Resizer и Image Viewer):

| Режим | Что задаётся |
| --- | --- |
| **In Pixels** | Ширина и/или высота в пикселях; стандартные размеры из списка; кнопка «поменять ширину/высоту местами под длинную сторону». |
| **In Print Size** | Размер в дюймах/сантиметрах (печатный формат) + DPI. |
| **In Percentage** | Масштаб в процентах. |
| **Resize based on one side** | Фиксируется одна сторона: ширина, высота, **длинная** или **короткая** сторона (удобно для смешанных портрет/ландшафт, когда все файлы должны получить одинаковую длинную сторону, например 1920 px). |

Дополнительные параметры:
- **Preserve Aspect Ratio** — сохранять пропорции. Если при этом пропорции не совпадают с заданным прямоугольником, FastStone вписывает изображение максимально возможного размера, не превышая заданные ширину и высоту.
- **Smart-Cropping** — результат точно W×H: изображение обрезается по центру/по правилам, если пропорции не совпадают.
- **Smart-Filling** — результат точно W×H: добавляются поля заданного цвета.
- **Do not resize if image is already smaller than requested size** — не увеличивать маленькие изображения.
- **Filter** — выбор алгоритма ресемплинга; в Image Viewer заявлено 11 алгоритмов (встречаются Bicubic, Lanczos 2/3 и др.).
- Отдельная вкладка **Canvas** меняет размер холста (в пикселях/процентах) и позволяет добавлять поля вокруг изображения.

Практические выводы FastStone/обзоров: для веба уменьшать «длинную сторону», а не только снижать качество JPEG; не увеличивать маленькие файлы; проверять сильные уменьшения на одном файле.

---

## 4. Конвертация форматов

### 4.1. Матрица «вход → выход»

- Вход (Photo Resizer 4.5): JPEG, JPEG2000, PNG, GIF, BMP, TIFF, PCX, TGA, WMF, EMF, ICO, CUR, PPM, HEIC (Windows WIC, Win10/11), WEBP.
- Выход: JPEG, JPEG2000, PNG, GIF, BMP, TIFF (официальная страница); обзоры и справка также называют **PDF** (в Image Viewer — пакетная конвертация в PDF, «multi-image merging to generate PDF»).
- Нет выбора «оставить исходное расширение»: конвертация выполняется в один выбранный выходной формат.
- HEIC/WEBP читаются, но не сохраняются (в Photo Resizer 4.5).

### 4.2. Параметры форматов (кнопка Settings)

**JPEG** (самый насыщенный набор):
- **Quality** — качество JPEG. В современных обзорах/туториалах шкала 1–100 (пример: 90), в старых — 1–10; в разных версиях шкала отличалась.
- **Use JPEG quality from the original file if possible** — брать качество/таблицы квантования исходного JPEG, чтобы не пережимать и не «раздувать» файл.
- **Photometric** — цветовое пространство: No change / RGB / GrayScale.
- **Color Subsampling** — прореживание цветности: Disabled (4:4:4) → Medium (4:2:2) → High (4:2:0); чем сильнее, тем меньше файл.
- **Smoothing** — сглаживание.
- **Optimize Huffman table** — оптимизация таблиц Хаффмана (меньше файл).
- **Progressive** — прогрессивное кодирование.
- **Keep EXIF / IPTC Data** — сохранять метаданные (по умолчанию у FastStone можно включить; для приватности лучше выключать).

**PNG**: число цветов/глубина, **Compression** (None … 1–8 … Max), **Filter**, **Interlaced**.
**TIFF**: сжатие (Uncompressed, LZW, ZIP, JPEG, PackBits, G3/G4 Fax), Photometric, Quality, DPI.
**GIF**: палитра/цвета, прозрачность, interlaced.
**BMP**: Uncompressed / RLE, глубина цвета.
**JPEG2000**: степень сжатия (Rate), Photometric.

---

## 5. Текст и водяные знаки

### 5.1. Вкладка Text (текстовый водяной знак)

- Текст в поле + выбор цвета; **Font** (шрифт и размер), **Position** (9 позиций: Top-Left/Center/Right, Center, Bottom-…), **XY Offset**, **Opacity**, **Shadow**, **Background** (подложка).
- **Insert Variable** — вставка переменных: имя файла, дата/время, **EXIF-метаданные** (в т.ч. EXIF DateTime — популярный сценарий «дата съёмки на фото»).

### 5.2. Вкладка Watermark (графический водяной знак)

- Выбор файла водяного знака (рекомендуется PNG с прозрачностью).
- **Position** (Top-Left, Top-Center, Top-Right, Center, Bottom-Left, Bottom-Center, Bottom-Right) или перетаскивание мышью на предпросмотре.
- **Opacity** (прозрачность), **Shadow**, **Background**, **XY Offset**, в некоторых сборках — скругление/рамка.
- Предпросмотр — до запуска пакета; важно проверять на портретных и мелких изображениях, чтобы водяной знак не обрезался и не был чрезмерным.

### 5.3. Border (рамки)

- Frame 1/2/3, Inner Frame (толщина/цвет), тень с параметрами Radius/Depth/Background/Shadow.

---

## 6. Прочие вкладки Advanced Options

| Вкладка | Возможности |
| --- | --- |
| **Rotate** | Отражение по горизонтали/вертикали, поворот на 90°, 180°, −90°. В Image Viewer — lossless-повороты JPEG (без перекодирования). |
| **Crop** | Обрезка в пикселях, печатных размерах или по соотношению сторон. |
| **Canvas** | Изменение/расширение холста (пиксели/проценты). |
| **Color Depth** | Уменьшение глубины цвета от 24 бит до 1 бита. |
| **Adjustments** | Яркость, контраст, гамма, оттенок, насыщенность, светлота, RGB, резкость, серый/негатив/сепия; флажок «применять до ресайза». |
| **DPI** | Установка DPI для печати (меняет метаданные печати, не пиксели). |
| **Text / Watermark / Border** | См. раздел 5. |

---

## 7. Что уже есть у нас (состояние репозитория на 7.9.21)

| Возможность | Python (`image_ops.py`, `converter_unified.py`, `converter_gui.py`) | Windows native (`ImageProcessor.cs`, `MainForm.cs`, `BatchProcessor.cs`) | Android (`ImageProcessor.kt`, `MainActivity.kt`) |
| --- | --- | --- | --- |
| Режимы | `image-compress`, `image-convert` | то же | `IMAGE_COMPRESS`, `IMAGE_CONVERT` |
| Форматы вход/выход | JPEG/JPG, PNG | JPEG/JPG, PNG | JPEG/JPG, PNG |
| Качество JPEG | 1–100 (по умолч. 85), `optimize=True`, `progressive=True` | 1–100 (по умолч. 85), GDI+ | 1–100 (по умолч. 85), `Bitmap.CompressFormat` |
| Сжатие «только если меньше» | да | да | да |
| Защита оригинала | временный файл + `os.replace`, `reserve_output_path`, имя `_сжатый`/`_jpg`/`_png` | временный файл + `AtomicFile.ReplaceFileUnique`, `noOverwrite=true`, те же суффиксы | временный файл, затем SAF-сохранение с уникальным именем |
| EXIF-ориентация | `ImageOps.exif_transpose` | `ApplyExifOrientation` | `ExifInterface` + матрица |
| Метаданные | EXIF/GPS не копируются; ICC сохраняется | EXIF/GPS не копируются (новый Bitmap) | EXIF/GPS не копируются |
| Лимит мегапикселей | 50 Мп | 40 Мп | 20 Мп |
| Выходная папка | CLI `-o/--output`; GUI — нет | поле «Папка», «Сохранять структуру подпапок», «Не перезаписывать» | SAF-дерево вывода |
| Потоки | CLI-цикл изображений последовательный (игнорирует `--threads`); GUI — один фоновый поток | для image-режимов `workerCount = 1` | один `newSingleThreadExecutor` |
| Отчёт CSV / прогноз размера | `--report` не работает для image-режимов (файл не создаётся); `--estimate` печатает `expected_bytes=0 min_bytes=0 max_bytes=<объём входа>` с подписью «JPEG/PNG: размер зависит от содержимого и формата»; `_rtp.estimate_batch_size` (используется GUI) возвращает «—» | CSV-отчёт работает для всего пакета; `SizeEstimator` не имеет ветки image (в GUI показывается подпись от Markdown-ветки) | нет |
| Ресайз / кроп / поворот / DPI | нет | нет | нет |
| Массовое переименование / шаблон имён | нет | нет | нет |
| Водяные знаки / текст | только штамп скана `apply_office_stamp()` для PDF/Word, не для изображений | `ScanEffects.DrawOfficeStamp` только для скана | нет |
| Изменение размера / настройки изображений в UI | качество + формат | качество + формат (не сохраняются в `UserSettings`!) | формат + качество (сохраняются в SharedPreferences) |

Дополнительно: `is_generated_image` (Python), `GeneratedImageRegex` (native) и `isGeneratedOutput` (Android) распознают только имена вида `photo_сжатый.jpg`, `photo_jpg.jpg`, `photo_png.png`. При коллизии имён `reserve_output_path` / `ReplaceFileUnique` / `DocumentIO.uniqueCaseInsensitive` создают `photo_сжатый_1.jpg`, `photo_jpg_2.jpeg` и т.п. — **такие файлы при повторном обходе папки не считаются результатами и снова попадают в пакет** (проверено: regex не матчит `_1`, `_2`). Это подтверждённый дефект, не гипотеза.

---

## 8. Анализ разрыва с FastStone

1. **Конвертация JPEG/PNG** — база у нас есть и сделана аккуратно (атомарность, защита исходников, EXIF-ориентация, лимиты). Нет тонких настроек JPEG (progressive/subsampling/keep quality) — но это скорее «приятно иметь», чем критично.
2. **Ресайз** — полностью отсутствует во всех трёх клиентах. Это самый частый сценарий FastStone («подготовить фото для сайта/почты»).
3. **Массовое переименование** — отсутствует. У FastStone это отдельная вкладка и/или шаблон имени при конвертации.
4. **Водяные знаки** — отсутствуют для изображений, хотя в проекте уже есть проверенный код наложения текстового штампа (`_rt_profile.apply_office_stamp`, `native/ScanEffects.DrawOfficeStamp`) и шрифтовой fallback.
5. **Форматы** — у нас только JPEG/PNG; FastStone читает/пишет TIFF, BMP, GIF, JP2, читает WebP/HEIC/RAW. Расширение форматов — отдельное решение с учётом платформ (см. ниже).
6. **UX пакета** — у FastStone есть preview, сохранение профиля настроек, понятный итог «экономия КБ/%». У нас preview нет, настройки изображений в native не сохраняются, прогноз размера для изображений сломан/отсутствует.
7. **Служебные дефекты** — см. раздел 7 (обнаружение созданных файлов с суффиксами `_1`, `_2`; прогноз размера; `--threads`/`--report` в CLI; сохранение настроек в native).

---

## 9. Рекомендации: что добавить в наши блоки

Ниже — предложения по приоритетам. Все они реализуемы **без новых зависимостей**: Python — Pillow (уже в `requirements-windows.txt`), Windows native — GDI+ (`System.Drawing`), Android — `Bitmap`/`Canvas`/`Paint`.

> **Инвариант, который нельзя нарушать (Critic):** исходные файлы не переименовываются и не изменяются. «Массовое переименование» у нас должно работать как **шаблон имени выходных копий** (флажок Rename у FastStone в режиме Convert), а не как in-place rename. Иначе это противоречит пункту 4.1 `AGENTS.md`.

### P0 — небольшие исправления и паритет (низкий риск)

1. **Починить определение созданных изображений с суффиксами.**
   - Python: `is_generated_image` → допускать `_(?:сжатый|jpg|png)(?:_\d+)?\.(?:jpg|jpeg|png)$`.
   - Native: `GeneratedImageRegex` — аналогично `_(сжатый|jpg|png)(_\d+)?\.(jpg|jpeg|png)$`.
   - Android: `DocumentIO.isGeneratedOutput` — тот же шаблон.
   - Тесты: `tests/test_images.py` (новые имена `photo_сжатый_1.jpg`, `photo_jpg_2.jpeg`, `photo_png_1.png`), статические контракты для native/Android.
2. **Прогноз размера для image-режимов.**
   - `_rt_profile.estimate_batch_size`: добавить ветку для `image-compress`/`image-convert` (для JPEG — оценка от входного объёма и качества, для PNG — «без потерь, экономия не гарантируется»); сейчас при передаче списка файлов возвращается «—» (именно эту функцию вызывает GUI).
   - `native/SizeEstimator.cs`: добавить ветку до Markdown-блока, иначе режим изображений показывает подпись «~2–5 КБ / стр. (UTF-8 .md)».
   - CLI `--estimate` в Python: сейчас выводит `expected_bytes=0 min_bytes=0 max_bytes=<вход> exact=0` и подпись «размер зависит от содержимого»; после появления оценки согласовать значения и подпись.
3. **Паритет CLI/GUI изображений.**
   - Python CLI: обрабатывать `--threads` (ThreadPoolExecutor/последовательный режим по умолчанию, как сейчас), поддержать `--report` для image-режимов, добавить `--keep-tree` (есть в native).
   - Python GUI: добавить поле «Папка сохранения (пусто = рядом)» — как в native.
   - Native: сохранять `ImageFormat`/`ImageQuality` в `UserSettings` (`SaveCurrentSettings`/загрузка из `settings_native.json`); в `ComputeParamsHash` они уже входят (`imgFmt`, `imgQ`), новые поля ресайза/шаблона/водяного знака добавить туда же после появления.
4. **DPI вывода** (небольшая, но частая просьба для печати): параметр `dpi` в `process_image` (Pillow `dpi=`), в native — `Bitmap.SetResolution`, в Android — пропустить (SAF не хранит DPI надёжно) или задокументировать ограничение.

### P1 — ядро паритета с FastStone

5. **Ресайз** (вкладка/блок «Размер»):
   - Режимы: `max_side` (длинная сторона), `percent`, `width`/`height` с сохранением пропорций, `no_upscale` (по умолчанию `true`).
   - Алгоритм: Pillow `Image.Resampling.LANCZOS`; GDI+ `InterpolationMode.HighQualityBicubic` + `PixelOffsetMode.HighQuality`; Android `Bitmap.createScaledBitmap(..., filter=true)` или Canvas с `Paint.FILTER_BITMAP_FLAG`.
   - Не делать в первой версии smart-crop/smart-fill/кроп — оставить на P2.
   - Расширить API без ломки: `process_image(..., resize=None)` где `resize = {"max_side": 1920, "percent": None, "width": None, "height": None, "no_upscale": True}`.
   - CLI: `--image-max-side`, `--image-percent`, `--image-width`, `--image-height`, `--image-no-upscale` (или один `--image-resize`).
   - Важно: при ресайзе EXIF-ориентацию применять **до** масштабирования (у нас уже так в Pillow/GDI+/Android).
6. **Шаблон имени выходных файлов** (аналог FastStone Rename, но для копий):
   - Токены: `*` (исходное имя без расширения), `$P` (родительская папка), `$Y $M $D $H $N $S`, `#`×N (последовательный номер с ведущими нулями), стартовый номер.
   - Источник даты: EXIF `DateTimeOriginal`, иначе mtime файла (как у FastStone 8.1+ для HEIC; для JPEG/PNG — тоже логично).
   - Санитизация под Windows: убрать `\ / : * ? " < > |` и управляющие символы, обрезать хвостовые точки/пробелы, ограничить длину (120 символов как в Android `safeStem`), пустое имя → `image`.
   - Порядок нумерации: детерминированная сортировка входа (по пути; опционально по дате EXIF), показать порядок в предпросмотре.
   - Коллизии: финальное имя резервировать через `reserve_output_path` / `AtomicFile.ReplaceFileUnique` / `DocumentIO.uniqueCaseInsensitive`, а не перезаписывать.
   - CLI: `--image-name-template "foto_$Y$M$D_#####"`, `--image-start-number 1`. В PowerShell `$` в строке нужно экранировать/заключать в одинарные кавычки — задокументировать.
   - Реализация: вынести в `image_ops.py` функцию `render_name_template(template, source, index, start, taken_at)` и тесты на неё (без GUI).
7. **Водяные знаки для изображений**:
   - Текстовый: текст, шрифт (с fallback и проверкой кириллицы), цвет, позиция (9 якорей), отступ (px или %), прозрачность 0–100%, опция тени/подложки.
   - Графический: PNG с альфа-каналом, масштаб относительно ширины изображения (например, `scale_pct=25`), позиция, прозрачность.
   - Встраивание в пайплайн после ресайза (чтобы водяной знак не уменьшался вместе с фото — как у FastStone, где watermark накладывается на выход).
   - Производительность: не держать лишние полноразмерные RGBA-копии дольше необходимого; лимит 50/40/20 Мп уже защищает; при ошибке — временный файл удаляется (у нас уже есть).
   - CLI: `--image-watermark-text "© Example"`, `--image-watermark-file logo.png`, `--image-watermark-position br`, `--image-watermark-opacity 60`, `--image-watermark-scale 25`.
   - Реализация Python: переиспользовать идеи `_rt_profile.apply_office_stamp` (загрузка шрифта, alpha-composite), но с произвольной позицией; для native — `Graphics.DrawString`/`DrawImage` с `Color.FromArgb(alpha, ...)`, `StringFormat`; Android — `Canvas.drawText`/`drawBitmap` с `Paint.setAlpha`.
8. **UI и сохранение настроек**:
   - В native группе «Изображения JPEG / PNG» добавить поля: размер (длинная сторона/%), шаблон имени, водяной знак (текст/файл), позиция/прозрачность; расширить `BatchOptions`, `ComputeParamsHash` и `UserSettings`.
   - В Python GUI — блок параметров изображений с теми же полями в `_render_mode_options` (сейчас там только формат и качество).
   - В Android — секция параметров в `renderModeOptions` и поля в `ConversionSettings`/SharedPreferences.
   - Сохранить обратную совместимость: при пустых/нулевых новых параметрах поведение идентично текущему.

### P2 — расширение возможностей (по мере спроса)

9. **Поворот/отражение, кроп, canvas** — элементарно в Pillow (`transpose`, `crop`), GDI+ и Android Canvas; полезно для фото перед печатью/вебом.
10. **Базовые коррекции**: grayscale (уже есть флаг для PDF — расширить на изображения), лёгкая резкость/автоконтраст — но только после появления метрик/тестов, чтобы не получить «непредсказуемую» обработку.
11. **Пресеты настроек** (аналог `.ccf` FastStone): сохранять выбранные параметры изображений в JSON-профиль (`--image-preset`), грузить в GUI/native. У native уже есть `UserSettings` — можно расширить.
12. **Форматы** (осознанно и по платформам):
    - WebP: Pillow поддерживает запись (проверено: Pillow 13, `features.check('webp') = True`); Android `Bitmap.CompressFormat.WEBP_LOSSY` (API 30+) / `WEBP`; GDI+ **не умеет** писать WebP без WIC-кодека, поэтому в native либо не делать, либо честно скрывать опцию, если кодировщик недоступен. Это ломает паритет платформ — решать Заказчику.
    - TIFF/BMP: Pillow и GDI+ умеют, Android — нет штатного энкодера; значит, либо только Python+native, либо отказ.
    - HEIC/RAW на вход — новые зависимости (pillow-heif/WIC/RAW-декодеры), не рекомендуется (Critic: рост размера сборки и риски лицензий).
13. **Lossless-повороты JPEG** (фича Image Viewer) — требует отдельного JPEG-трансформера (jpegtran-подобного), т.е. новой зависимости; **не делать** в текущей архитектуре.
14. **Отчёт CSV с колонками «экономия %», «байт до/после»** — уже есть инфраструктура `write_csv_report`; подключить для image-режимов в Python и убедиться, что native пишет те же поля (сейчас native CSV содержит «Экономия %», Python CSV — тоже; надо просто вызвать для изображений).

### P3 — сознательно не делаем

- In-place переименование исходников (нарушает инвариант неприкосновенности).
- Копирование EXIF/IPTC по умолчанию (приватность: GPS и пр. не переносим; можно опционально позже, но не в приоритете).
- Слайдшоу, контактные листы, рамки/тени/сепия/негатив, уменьшение глубины цвета, чтение RAW/PSD/HEIC — вне назначения нашего продукта (документы + базовая обработка изображений).

---

## 10. Технический эскиз (Python)

```python
# image_ops.py (расширение с сохранением текущих вызовов)
def process_image(
    path, mode="compress", output_format=None, quality=85,
    output_dir=None, cancel_event=None,
    *,
    resize=None,       # {"max_side": 1920, "percent": None, "width": None,
                       #  "height": None, "no_upscale": True}
    watermark=None,    # {"text": "© Example", "image": "logo.png",
                       #  "position": "br", "opacity": 60, "scale_pct": 25,
                       #  "margin_pct": 2, "color": "#FFFFFF", "shadow": True}
    name_template=None,  # "foto_$Y$M$D_#####"
    start_number=1,
    dpi=None,
):
    ...
```

Порядок операций: `open → exif_transpose → resize → watermark → save(temp) → atomic replace`.
Проверки: `mode`, `quality` 1–100, `opacity` 0–100, `position` из белого списка, `scale_pct` 1–100, `template` не пустой после санитизации; при любом исключении временный файл и зарезервированное имя удаляются (как сейчас).

Ожидаемый результат возвращаемого словаря расширить полями `output_name`, `resized_to`, `warnings` (необязательно), не ломая существующие ключи `output_path`, `input_bytes`, `output_bytes`, `saved_bytes`.

Оценка размера (P0-2): для JPEG — `expected ≈ input_bytes * f(quality)` с поправкой на ресайз (если `max_side` уменьшает пиксели, площадь масштабируется `(new_px / old_px)^~0.9`); для PNG — «без потерь; размер обычно 60–100% исходного». В `--estimate` и GUI подписях явно писать «оценка, зависит от содержимого».

---

## 11. Тесты, которые стоит добавить вместе с реализацией

- `tests/test_images.py`:
  - генерация имён `photo_сжатый_1.jpg` и подобных распознаётся `is_generated_image` и пропускается при повторном сканировании;
  - ресайз: длинная сторона, проценты, `no_upscale`, сохранение пропорций, EXIF-ориентация до ресайза;
  - водяной знак: изменение пикселей в заданном углу, прозрачность (0% — нет изменений, 100% — заметно), отсутствие падения на крошечных изображениях (<80 px), кириллица в тексте;
  - шаблон имени: `*`, `$P`, `$Y-$M-$D`, `#####` с ведущими нулями, стартовый номер, санитизация запрещённых символов, коллизии → `_1`;
  - атомарность: при ошибке не остаётся `.cu_image_*` и зарезервированных файлов;
  - `--threads`/`--report` в CLI.
- `tests/test_native_csharp.py` (статические контракты): поля новых параметров в `BatchOptions`, сохранение в `UserSettings`, ветка `SizeEstimator` для image-режимов, обновлённый `GeneratedImageRegex`.
- Android: JVM-тесты для `renderNameTemplate`/`isGeneratedOutput` (если логику вынести в чистые функции, как `FileSupport`), тест `ImageProcessor` на ресайз/водяной знак по возможности без устройства.
- При изменении UI — обновить `docs/user_guide.json`, пересоздать иллюстрации `python scripts/make_guide_screenshots.py`, поднять версию по правилу `v<A>.<B>.<C>` (любое изменение кода увеличивает `C`; новые пользовательские функции — увеличивают `A` или `B` по правилам `AGENTS.md`).

---

## 12. Риски и замечания Critic

- **Совместимость CLI/форматов:** новые флаги и токены шаблона должны быть опциональны; без них поведение обязано совпадать с текущим (тесты на регресс).
- **Безопасность путей:** шаблон имени не должен позволять выход за пределы `output_dir` (никаких `/`, `\`, `..` после подстановки); санитизация обязательна и покрыта тестами.
- **Неперезапись:** при шаблоне `*` без номера два файла из разных папок могут дать одинаковое имя — обязательна уникализация через существующие механизмы резервирования, без тихой перезаписи.
- **Память:** водяной знак и ресайз не должны обходить лимит мегапикселей; не создавать несколько полноразмерных копий одновременно.
- **Кроссплатформенный паритет:** WebP/TIFF поддерживаются не всеми движками (GDI+ без WebP, Android без TIFF) — либо платформенные ограничения явно описаны в справке, либо формат не добавляем.
- **Производительность:** включение потоков для image-режимов в native/Python — только после теста на память (несколько изображений по 40–50 Мп в параллель — это сотни МБ); разумный предел потоков для изображений — 2–4 или по числу CPU.
- **Ожидания пользователей:** не обещать «как FastStone» полностью: у нас другой фокус (документы + аккуратная базовая обработка) и жёсткое правило не изменять исходники.

---

## 13. Итоговый совет

1. Сначала закрыть **P0** (дефект с `_1/_2` результатами, прогноз размера, паритет потоков/отчёта/настроек) — это дёшево и улучшает уже существующие режимы.
2. Затем реализовать **ресайз и шаблон имени** (P1-5, P1-6) — это 80% пользы FastStone для наших пользователей: «уменьшить фото для веба/почты и дать понятные имена».
3. После — **водяные знаки** (P1-7), переиспользуя существующие наработки штампа.
4. Расширение форматов (WebP/TIFF) и кроп/повороты — только по явному запросу Заказчика и с учётом платформенных ограничений.
5. Каждый этап сопровождать тестами, обновлением `README.md`, `docs/user_guide.json` и версии по правилам `AGENTS.md`.

---

## Источники

- FastStone Photo Resizer — официальная страница: https://www.faststone.org/FSResizerDetail.htm
- FastStone Image Viewer — официальная страница (возможности и история версий): https://www.faststone.org/FSViewerDetail.htm
- FastStone Photo Resizer 4.5 — обзор и пошаговые инструкции (gHacks): https://www.ghacks.net/2016/06/17/faststone-photo-resizer-review/
- FastStone Photo Resizer — настройки форматов, вкладки Advanced Options, шаблоны переименования (Softaro): https://softaro.net/en/faststone-photo-resizer/
- Batch resize images using FastStone Image Viewer (режимы Resize, Smart-Crop/Smart-Fill, Preserve Aspect Ratio): https://aavtech.site/blog/batch-resize-images-using-faststone-image-viewer/
- How to Add a Watermark to Images on Windows 11 (FastStone Photo Resizer, Text/Watermark tabs): https://www.howtogeek.com/how-to-add-a-watermark-to-images-on-windows-11/
- How To Insert Watermark On Images In Batch Using FastStone Image Viewer: https://www.techentice.com/how-to-insert-watermark-on-images-in-batch-using-faststone-image-viewer/
- Image Batch Reprocessing Tutorial (FastStone Image Viewer, пошагово): https://www.miccatron.com/wp-content/uploads/2013/12/Image-Batch-Reprocessing-Tutorial.pdf
- FastStone Photo Resizer — WaterMark, Crop, Resize Images Usage Guide: https://www.amitbhawani.com/blog/faststone-photo-resizer-watermark-crop-resize-images-usage-guide/
- Массовая конвертация и переименование изображений (FastStone Photo Resizer, шаблоны `#`, `*`, `$P`, `$Y…$S`, Search and Replace): https://rugraphics.ru/photoshop/konvertaciya-i-pereimenovanie-izobrazheniy
- FastStone Photo resizer — resize — watermark — add text (вкладки, сохранение настроек в файл `.ccf`): https://howtoscomos.blogspot.com/2016/09/faststone-photo-resizer-resize.html
- FastStone Photo Resizer (портативная версия, описание возможностей): https://www.softpedia.com/get/PORTABLE-SOFTWARE/Multimedia/Graphics/Windows-Portable-Applications-Portable-FastStone-Photo-Resizer.shtml
- Сравнение IrfanView и FastStone при пакетном ресайзе JPEG (опция «Use JPEG quality from the original file»): https://raywoodcockslatest.wordpress.com/2017/02/16/jpg-resizing/
