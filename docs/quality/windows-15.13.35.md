# Проверка Windows/Android 15.13.35 — 2026-12-15

Проверенный коммит: `e12e246` текущей ветки `arena/3368a373-converter-unified`.
Это отчёт о CI и синтетическом корпусе, **не полная ручная приёмка продукта**.

## Успешные прогоны

- [Windows converter 49619194669](https://github.com/Rimlin-UNC/converter_unified/actions/runs/49619194669): тесты с установленным Tesseract, OCR benchmark, лаунчер из чужого cwd, SendTo; onefile/onedir, native C# и MSBuild, smoke всех EXE, semantic CLI parity; unsigned MSI, установка и acceptance-скрипт на runner.
- [Native/Python reliability 49619194668](https://github.com/Rimlin-UNC/converter_unified/actions/runs/49619194668): Python tests/Windows Job Objects, native compile и выполнение supervisor EXE self-test без Word.
- [Android 49619194951](https://github.com/Rimlin-UNC/converter_unified/actions/runs/49619194951): unit tests, debug APK и оптимизированный unsigned release APK. Публикация релиза намеренно не выполнялась.
- Локально Linux: 267 тестов OK, 5 пропусков; pip check и git diff --check без ошибок.

Windows-артефакты доступны на странице прогона:
`converter-unified-windows-15.13.35`, `converter-unified-installer-15.13.35`, `ocr-quality-report`.
Они ограничены сроком хранения CI; это не опубликованный релиз и не подписанный выпуск.

## Измерения реального OCR на синтетике

Источник чисел — аннотации реального Windows-прогона, не unit-тесты с mock OCR.
Корпус генератора по умолчанию: seed=42, 6 документов/9 страниц, DPI=300,
Tesseract rus+eng. Полный JSON схемы 2 сохранён как артефакт `ocr-quality-report`.

| Профиль | micro CER | micro WER | Секунд всего | мс/страницу |
|---|---:|---:|---:|---:|
| default | 7.50% | 13.70% | 3.69 | 410 |
| preprocess | 7.50% | 13.70% | 4.57 | 508 |
| force_ocr | 7.50% | 13.33% | 5.01 | 556 |
| clean_md | 7.50% | 13.70% | 3.67 | 408 |

CER по документам (в этом прогоне одинаков для перечисленных профилей):

| Сценарий | CER |
|---|---:|
| clean_bilingual | 0.00% |
| skewed_4deg | 2.03% |
| noisy_low_contrast | 2.76% |
| codes_ambiguous | 3.65% |
| table_invoice | 53.81% |
| mixed_native_and_scan | 0.65% |

**Таблица остаётся слабым сценарием.** Зелёный CI означает успешное выполнение
конвертаций и проверок, но не принятую точность таблиц или OCR. Другие профили
могут использовать текстовый слой; именно force_ocr принудительно вызывает OCR.
Это кандидат для review, не автоматически принятый baseline реальных документов.
Пороги абсолютного качества не выдумывались и не подгонялись под эти значения.
Версию бинарника Tesseract нужно брать из шага setup-ocr.ps1; модели этот скрипт
загружает из закреплённого tessdata_fast commit. Полный JSON не удалось скачать
в Linux-среду из-за сетевых ограничений blob-хранилища, числа сверены через API
аннотаций GitHub. Для принятия baseline нужны сохранение JSON, review ошибок,
версий бинарника/моделей и измерение на согласованном реальном корпусе.

## Найденный и исправленный дефект

Первый полный Windows-прогон на dbe967c ([49618370284](https://github.com/Rimlin-UNC/converter_unified/actions/runs/49618370284)) был остановлен новым OCR gate:
preprocess потерял весь текст noisy_low_contrast (CER 100%, общий CER 19.78%).
Теперь пустой результат после препроцессинга повторяется на исходном изображении.
Если повтор тоже пуст, ошибка остаётся. Регрессионные проверки не ослаблены.

## Открытые границы

- Настоящий Word: Protected View, зависание активации/экспорта, пользовательские документы и принудительное завершение родителя.
- Android lifecycle на устройстве: SAF, фон, пересоздание Activity, убийство процесса, память/большие PDF и потеря доступа.
- Визуальная Windows/Tk/WinForms-приёмка: DPI, High Contrast, клавиатура, длинные пути/ошибки.
- Подписанный установщик и чистые VM/антивирусные проверки — не заменены unsigned MSI на CI runner.
- Новые Python GUI/journal/profile/trial-сценарии не считаются перенесёнными в native/Android. Актуальная матрица — reliability-roadmap.md.
