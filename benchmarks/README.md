# Бенчмарк качества и скорости OCR (`benchmarks/`)

Инструменты для объективной оценки OCR (**CER**, **WER**, **время на страницу**) перед любыми изменениями `analyze_scan_quality`, `smart_preprocess`, `score_ocr_result`, `--smart-ocr`, `smart_clean_markdown` или автообучения.

## Встроенный обезличенный корпус (`ocr_corpus.py`)

Генерируется детерминированно (`seed=42`, без хранения бинарных PDF в Git) и включает 6 сценариев:

1. `01_clean_bilingual` — чистый двуязычный деловой скан (кириллица + латиница, даты, суммы `250 000 руб.`).
2. `02_skewed_4deg` — скан с наклоном `+4.0°` (проверяет `deskew_image`).
3. `03_noisy_low_contrast` — бледная шумная ксерокопия (градиент фона, размытие, шум, пыль).
4. `04_codes_ambiguous` — сложные символы (`0/O`, `1/I/l`), ИНН/КПП, e-mail, `ООО Север`, `10 000 руб.`.
5. `05_table_invoice` — табличный счёт с рамками, колонками и итогами.
6. `06_mixed_native_and_scan` — 4-страничный смешанный PDF (3 векторные текстовые страницы + 1 скан).

## Команды запуска

```powershell
# Полный прогон всех профилей на встроенном корпусе (нужен Tesseract + rus/eng)
python benchmarks/ocr_benchmark.py

# Сохранить эталонный замер «до изменений»
python benchmarks/ocr_benchmark.py --save-json before.json

# Сравнить «после изменений» с эталоном (и упасть при росте CER > 1.0 п.п.)
python benchmarks/ocr_benchmark.py --compare before.json --fail-on-regression 1.0

# Прогон на собственной папке с обезличенными сканами (пары doc.pdf + doc.txt)
python benchmarks/ocr_benchmark.py --corpus "D:\anonymized_scans"

# Сохранить синтетические PDF на диск для визуального осмотра
python benchmarks/ocr_corpus.py "D:\tmp_corpus"
```

## Профили сравнения

- `default` — авто-режим `process_pdf_to_md` (препроцессинг Tesseract выключен, смешанные PDF распознаются выборочно).
- `preprocess` — то же, но с `preprocess_tesseract=True`.
- `force_ocr` — принудительный OCR всех страниц (показывает выигрыш выборочного режима на смешанных PDF).
- `clean_md` — `default` + постобработка `smart_clean_markdown`.
