# Установочная версия Converter Unified (MSI, Windows 11 x64)

Установщик **`ConverterUnified-Setup-<версия>.msi`** — per-machine установка
`ConverterUnified-native.exe` + `pdfium.dll` в `%ProgramFiles%\ConverterUnified\`
с интеграцией в Windows 10/11. Технология: **WiX Toolset v4/v5** (MSI, x64).

Ключевые свойства:

- повышение прав UAC **один раз при установке**; повседневный запуск — от обычного
  пользователя (`asInvoker`), без записи в `Program Files`;
- `pdfium.dll` загружается **только из папки установки** (защита от DLL Hijacking
  + контроль целостности SHA-256);
- ярлык в меню «Пуск» — всегда; ярлык на рабочем столе — опция (по умолчанию включена);
- пункт контекстного меню для `.pdf` — опция, **по умолчанию выключена**; приложение
  никогда не назначается обработчиком PDF по умолчанию;
- установка «поверх» предыдущей версии (major upgrade), восстановление (Repair),
  удаление через «Параметры → Приложения»; пользовательские настройки сохраняются;
- русский и английский интерфейс установщика (отдельные MSI).

---

## 1. Требования к машине сборки

1. Windows 10/11 x64 (или windows-latest в GitHub Actions).
2. .NET Framework 4.8 (встроен в Windows — для `csc.exe`).
3. **WiX Toolset v5 (закреплён 5.0.2)**: `dotnet tool install --global wix --version 5.0.2`
   (нужен .NET SDK 6+; новые WiX v6/v7 намеренно не используются — EULA-гейт ломает
   неконтекстный CI); расширения `WixToolset.UI.wixext/5.0.2` и `WixToolset.Util.wixext/5.0.2`
   ставятся скриптом автоматически.
4. Python 3.x — только для генерации иконки (`scripts/make_icon.py`), можно
   указать готовую `-IconPath`.
5. Windows SDK (Sign Tool) — только для подписи.

## 2. Сборка

```powershell
# Обычная сборка (без подписи — для разработки/CI)
.\installer\build-installer.ps1

# Выпускная сборка с обязательной подписью
.\installer\build-installer.ps1 -RequireSign

# Только русский установщик
.\installer\build-installer.ps1 -Cultures ru-RU
```

Скрипт выполняет: сборку `ConverterUnified-native.exe` + `pdfium.dll`
(`native\build-native.ps1 -NoEmbed`) → подпись `pdfium.dll` → пересборку `.exe`
(встроенный эталонный SHA-256 подписанного `pdfium.dll`) → подпись `.exe` →
сборку MSI по культурам → подпись MSI → портативный ZIP + `SHA256SUMS.txt`.

Артефакты (каталог `dist\installer\`):

| Файл | Назначение |
| --- | --- |
| `ConverterUnified-Setup-<версия>.msi` | Установщик, русский интерфейс (основной) |
| `ConverterUnified-Setup-<версия>-en.msi` | Установщик, английский интерфейс |
| `ConverterUnified-native-portable-<версия>.zip` | Портативная папка (exe + pdfium.dll + лицензии) |
| `SHA256SUMS.txt` | Контрольные суммы SHA-256 |
| `license.rtf` | Лицензия для страницы установщика (генерируется из `LICENSE`) |

Портативная сборка-одиночка (`ConverterUnified-native.exe` со встроенным pdfium)
по-прежнему собирается и публикуется отдельно через `scripts\build-windows.ps1 -Mode native`
и `.github/workflows/release.yml` — как до установочной версии.

## 3. Подписание (Authenticode)

Сертификат **нигде не хранится в репозитории**. Настройка через переменные окружения:

```powershell
# Вариант A: сертификат в хранилище CurrentUser\My (рекомендуется для CI с HSM/token)
$env:CONVERTER_SIGN_THUMBPRINT = "<SHA1-отпечаток сертификата>"

# Вариант B: PFX-файл (пароль — только из защищённого хранилища секретов CI)
$env:CONVERTER_SIGN_PFX = "C:\secure\codesign.pfx"
$env:CONVERTER_SIGN_PFX_PASSWORD = "<пароль>"

.\installer\build-installer.ps1 -RequireSign
```

Подписываются: `ConverterUnified-native.exe`, `pdfium.dll` (разрешено BSD-3-Clause —
см. `docs/THIRD-PARTY-LICENSES.md`), оба MSI. Используются SHA-256 + RFC 3161
timestamp (`http://timestamp.digicert.com`), проверка `signtool verify /pa`
выполняется сразу после подписи.

Ручная подпись отдельных файлов:

```powershell
.\scripts\sign.ps1 -Paths dist\installer\*.msi -Required
```

Если политика запрещает подписывать `pdfium.dll` — допустимо подписать только
`.exe` и MSI; целостность `pdfium.dll` контролируется встроенным SHA-256.

## 4. Установка / обновление / удаление

**Установка:** запустить MSI → UAC → выбрать компоненты → готово. Ярлык в меню
«Пуск» создаётся всегда. В «Параметры → Приложения» появляется запись
«Converter Unified» с возможностью «Изменить» (добавить опции позже) и «Удалить».

**Командная строка:**

```powershell
# Тихая установка
msiexec /i ConverterUnified-Setup-4.9.14.msi /qn /norestart

# Тихая установка с контекстным меню
msiexec /i ConverterUnified-Setup-4.9.14.msi /qn ADDLOCAL=MainFeature,DesktopShortcutFeature,ContextMenuFeature

# Удаление (настройки сохраняются)
msiexec /x {ProductCode} /qn

# Удаление вместе с пользовательскими настройками (явное согласие пользователя!)
msiexec /x {ProductCode} /qn REMOVEUSERDATA=1
```

**Обновление N → N+1:** просто запустить новый MSI того же `UpgradeCode` — старая
версия удаляется автоматически (major upgrade), настройки в `%LOCALAPPDATA%`
сохраняются, ярлыки не дублируются. Повторная установка той же версии также
поддерживается (repair/reinstall).

**Обновление из портативной версии:** установить MSI; настройки общие
(`%LOCALAPPDATA%\ConverterUnified\settings_native.json`), перенос не требуется.
Портативные файлы можно удалить вручную после проверки.

**Кнопка «Обновиться» в приложении:**
- портативная сборка — самозамена `.exe` после проверки SHA-256 и подписи Authenticode;
- установленная сборка — скачивание MSI и сверка SHA-256 с HTTPS-манифестом,
  затем подтверждение UAC и штатный запуск Windows Installer (`msiexec`). MSI
  выполняет major upgrade и сохраняет пользовательские настройки;
- сертификат для выпуска не обязателен. Если MSI не подписан, Windows может
  показать предупреждение «Неизвестный издатель»; проверка SHA-256 выявляет
  повреждение файла, но не заменяет Authenticode-подпись.

## 5. Пути данных установленной версии

| Данные | Путь | Удаление |
| --- | --- | --- |
| Приложение | `%ProgramFiles%\ConverterUnified\` (Users — только чтение) | при деинсталляции |
| Настройки | `%LOCALAPPDATA%\ConverterUnified\settings_native.json` | сохраняются; `REMOVEUSERDATA=1` — удаляются |
| Логи ошибок | `%LOCALAPPDATA%\ConverterUnified\Logs\` | аналогично настройкам |
| Кэш конвертации | `%LOCALAPPDATA%\ConverterUnified\.converter_native_cache.json` (или рядом с документами) | аналогично |
| Временные файлы | `%TEMP%\ConverterUnified\` | очищаются автоматически |

## 6. Известные ограничения

1. **Windows 11: пункт контекстного меню** классический (реестр
   `SystemFileAssociations\.pdf\shell`) — отображается в «Показать дополнительные
   параметры». Вывод в верхний уровень контекстного меню Windows 11 требует sparse
   package (MSIX/Identity) и не реализуется намеренно (ТЗ: не обходить выбор пользователя).
2. **REMOVEUSERDATA=1** удаляет данные профиля учётной записи, выполняющей
   деинсталляцию (в обычном сценарии UAC — это профиль самого пользователя).
   В многопользовательских средах настройки других профилей не удаляются.
3. **ARM64 не поддерживается** (только x64; ARM64 — после отдельного тестирования).
4. **Windows 10 x64** поддерживается (та же MSI), но основной целевой ОС является
   Windows 11; официальный прогон — на Windows 11.
5. Интерфейс установщика — русский (`-Cultures ru-RU`) и английский (`en-US`),
   локализация Windows не переключает язык автоматически (язык определяется MSI).
6. Автообновление в фоне не реализовано — проверка запускается только по кнопке.
   MSI из HTTPS-манифеста проверяется по SHA-256; без Authenticode Windows может
   показать предупреждение «Неизвестный издатель» перед установкой.
7. Проверка «чистоты» `pdfium.dll` от Microsoft Defender SmartScreen может
   срабатывать на новых подписях до набора репутации — норма для новых релизов.

## 7. Проверка и приёмка

Ручной чек-лист: [`TESTPLAN.md`](TESTPLAN.md). Автоматизация для VM:

```powershell
# Установка + полный набор проверок (от обычного пользователя, с UAC для msiexec)
.\installer\verify-install.ps1 -All -Install -MsiPath dist\installer\ConverterUnified-Setup-4.9.14.msi

# Удаление с проверкой сохранения настроек
.\installer\verify-install.ps1 -UninstallTest

# Удаление вместе с настройками
.\installer\verify-install.ps1 -UninstallTest -PurgeUserData
```
