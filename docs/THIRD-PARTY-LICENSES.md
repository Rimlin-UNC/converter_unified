# Сторонние компоненты и лицензионные уведомления

Converter Unified распространяется по лицензии GPL-3.0 (см. файл `LICENSE` в корне
репозитория и в папке установки). Ниже — уведомления о сторонних компонентах,
которые входят в сборки продукта.

## 1. PDFium (Google Chrome PDF Engine)

**Входит в:** `ConverterUnified-native.exe` (встроенный сжатый ресурс
`pdfium.dll.deflate`), `pdfium.dll` в портативной папке и в папке установки
`%ProgramFiles%\ConverterUnified\`.

**Источник:** официальная сборка из wheel-пакета `pypdfium2` (PyPI), содержащая
бинарники проекта PDFium (https://pdfium.googlesource.com/pdfium/).

**Лицензия:** BSD-3-Clause. Полный текст:

```
Copyright 2014 PDFium Authors. All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

   * Redistributions of source code must retain the above copyright
notice, this list of conditions and the following disclaimer.
   * Redistributions in binary form must reproduce the above
copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the
distribution.
   * Neither the name of Google Inc. nor the names of its
contributors may be used to endorse or promote products derived from
this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

**Примечание о подписи:** `pdfium.dll` может быть подписана сертификатом
изготовителя продукта (дистрибуция модифицированной копии разрешена лицензией
BSD-3-Clause при сохранении уведомления). Независимо от подписи, целостность
`pdfium.dll` контролируется встроенным в `ConverterUnified-native.exe` эталонным
SHA-256 (ресурс `pdfium.dll.sha256`): библиотека с несовпадающей контрольной
суммой не загружается.

## 2. pypdfium2 (обёртка сборки/упаковки)

**Входит в:** только в процесс сборки (скрипт `native/build-native.ps1`
извлекает `pdfium.dll` из wheel-пакета). В дистрибутивы продукта код обёртки
не включается.

**Лицензия:** Apache-2.0 OR BSD-3-Clause (двойная). Тексты — в составе пакета
на PyPI: https://pypi.org/project/pypdfium2/

## 3. .NET Framework 4.8 / Windows Runtime

**Входит в:** не распространяется вместе с продуктом — входит в состав
Windows 10/11. Установщик проверяет наличие среды выполнения; Windows 11
поставляется с .NET Framework 4.8.1.

**Лицензия:** Microsoft .NET Framework EULA (проприетарная, часть ОС).

## 4. Microsoft Word (COM-автоматизация)

**Входит в:** не входит в продукт. Для режима `word` (экспорт Word/RTF → PDF)
требуется установленный настольный Microsoft Word; используется только его
COM-интерфейс.

## 5. Tesseract OCR (опционально)

**Входит в:** не входит в дистрибутив. Устанавливается пользователем отдельно
(`setup-ocr.ps1`), лицензия Apache-2.0; языковые модели `tessdata_fast`
(`rus`, `eng`) — Apache-2.0.

---

Если при выпуске подписанных сборок юридическая политика запрещает подписывать
`pdfium.dll` сертификатом изготовителя, оставьте файл без подписи — контроль
целостности по SHA-256 (п. 1) сохраняется.
