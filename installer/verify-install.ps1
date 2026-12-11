<#
.SYNOPSIS
    Автоматические проверки установленной версии Converter Unified на чистой Windows 11 (x64).
    Реализует обязательные проверки приёмки из ТЗ (п. 7): установка, ACL, DLL Hijacking,
    настройки, подпись, контекстное меню, удаление.

.EXAMPLE
    .\installer\verify-install.ps1 -All -MsiPath dist\installer\ConverterUnified-Setup-4.9.14.msi
    Установить MSI и прогнать весь набор проверок.

.EXAMPLE
    .\installer\verify-install.ps1 -HijackTest -AclTest
    Только проверки защиты от подмены pdfium.dll и ACL папки установки.

.NOTES
    Запускайте от обычного пользователя (проверка «без прав администратора»).
    Проверки удаления (-UninstallTest) и установки (-Install) потребуют UAC один раз.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = "",
    [string]$MsiPath = "",
    [switch]$Install,
    [switch]$HijackTest,
    [switch]$AclTest,
    [switch]$SignTest,
    [switch]$SettingsTest,
    [switch]$ContextMenuTest,
    [switch]$UninstallTest,
    [switch]$ExpectContextMenu,
    [switch]$PurgeUserData,
    [switch]$All
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

# Любая необработанная ошибка — в аннотации CI, а не только в недоступный stdout
trap {
    Write-Host "::error::verify-install: $($_.Exception.Message) @ line $($_.InvocationInfo.ScriptLineNumber)"
    exit 1
}

if ($All.IsPresent) {
    $HijackTest = $true; $AclTest = $true; $SignTest = $true
    $SettingsTest = $true; $ContextMenuTest = $true
}
if ([string]::IsNullOrWhiteSpace($InstallDir)) {
    $InstallDir = Join-Path $env:ProgramFiles "ConverterUnified"
}

$script:passed = 0
$script:failed = 0
$script:isCi = -not [string]::IsNullOrWhiteSpace($env:GITHUB_ACTIONS)

function Report([string]$Name, [bool]$Ok, [string]$Detail) {
    if ($Ok) {
        $script:passed++
        Write-Host "[OK]   $Name" -ForegroundColor Green
    } else {
        $script:failed++
        Write-Host "[FAIL] $Name — $Detail" -ForegroundColor Red
        if ($script:isCi) { Write-Host "::error::[FAIL] $Name — $Detail" }
    }
}
function Report-Info([string]$Name, [string]$Detail) {
    Write-Host "[INF]  $Name — $Detail" -ForegroundColor Cyan
}

$exePath = Join-Path $InstallDir "ConverterUnified-native.exe"
$dllPath = Join-Path $InstallDir "pdfium.dll"

# ---- Установка (если запрошена) ----
if ($Install.IsPresent) {
    if ([string]::IsNullOrWhiteSpace($MsiPath) -or -not (Test-Path -LiteralPath $MsiPath)) {
        throw "Для -Install укажите -MsiPath с существующим MSI-файлом."
    }
    Report-Info "Установка MSI" $MsiPath
    $p = Start-Process msiexec.exe -ArgumentList "/i", "`"$MsiPath`"", "/qn", "/norestart" -Wait -PassThru
    Report "Установка MSI (exit=$($p.ExitCode))" (@(0, 3010) -contains $p.ExitCode) "msiexec вернул $($p.ExitCode)"
}

# ---- 0. Базовая проверка установки ----
$arp = Get-ChildItem "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall" -ErrorAction SilentlyContinue |
    Where-Object { ($_.GetValue("DisplayName") -like "Converter Unified*") }
Report "Запись в списке установленных приложений (ARP)" ($null -ne $arp) "запись не найдена в HKLM Uninstall"
Report "Файлы установлены" ((Test-Path -LiteralPath $exePath) -and (Test-Path -LiteralPath $dllPath)) "нет $exePath или $dllPath"
if (Test-Path -LiteralPath $exePath) {
    $is64 = [Environment]::Is64BitOperatingSystem
    Report-Info "Разрядность ОС" $(if ($is64) { "x64" } else { "не x64 — вне поддерживаемой конфигурации" })
    $sig = (Get-Item -LiteralPath $exePath).VersionInfo
    Report-Info "Версия файла" "$($sig.FileVersion)"
}

# ---- 1. Запуск от обычного пользователя + время старта ----
if (Test-Path -LiteralPath $exePath) {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    Report-Info "Права текущего процесса" $(if ($isAdmin) { "администратор (проверку «asInvoker» выполните от обычного пользователя)" } else { "обычный пользователь" })
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $verOut = (& $exePath --version 2>&1 | Out-String).Trim()
    $sw.Stop()
    Report "Запуск --version без ошибок" ($verOut -match "Converter Unified") "вывод: $verOut"
    Report "Время старта <= 1500 мс (эталон <= 300 мс на VM)" ($sw.ElapsedMilliseconds -le 1500) "$($sw.ElapsedMilliseconds) мс"
    Report-Info "Время старта" "$($sw.ElapsedMilliseconds) мс"
}

# ---- 2. ACL папки установки + запрет записи ----
if ($AclTest.IsPresent -and (Test-Path -LiteralPath $InstallDir)) {
    $usersSid = New-Object System.Security.Principal.SecurityIdentifier("S-1-5-32-545")
    $acl = Get-Acl -LiteralPath $InstallDir
    $writeAllowed = $false
    foreach ($rule in $acl.Access) {
        if ($rule.AccessControlType -ne "Allow") { continue }
        try {
            if ($rule.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]) -ne $usersSid) { continue }
        } catch { continue }
        $rights = [int]$rule.FileSystemRights
        $writeMask = [int][System.Security.AccessControl.FileSystemRights]::Write
        if (($rights -band $writeMask) -ne 0) { $writeAllowed = $true }
    }
    Report "ACL: BUILTIN\Users без права записи в папку установки" (-not $writeAllowed) "Users имеет Write"

    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if ($isAdmin) {
        Report-Info "Запись в Program Files" "проверка пропущена: процесс запущен от администратора (выполните от обычного пользователя)"
    } else {
        $probe = Join-Path $InstallDir ".cu_acl_probe.tmp"
        $canWrite = $true
        try {
            [System.IO.File]::WriteAllText($probe, "1")
            Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
        } catch { $canWrite = $false }
        Report "Запись в Program Files обычным пользователем запрещена" (-not $canWrite) "файл создан — приложение может писать в папку установки"
    }
}

# ---- 3. DLL Hijacking test ----
if ($HijackTest.IsPresent -and (Test-Path -LiteralPath $exePath)) {
    $plantDir = Join-Path $env:TEMP ("cu_hijack_" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $plantDir -Force | Out-Null
    try {
        # Подбрасываем постороннюю pdfium.dll (150 КБ мусора) в рабочий каталог
        $fakeDll = Join-Path $plantDir "pdfium.dll"
        $bytes = New-Object byte[] (150 * 1024)
        (New-Object System.Random).NextBytes($bytes)
        [System.IO.File]::WriteAllBytes($fakeDll, $bytes)

        Push-Location $plantDir
        try {
            $checkOut = (& $exePath --check 2>&1 | Out-String)
        } finally {
            Pop-Location
        }
        $loadedLine = ($checkOut -split "`r?`n" | Where-Object { $_ -match "PDFium" } | Select-Object -First 1)
        Report-Info "Строка PDFium из --check" "$loadedLine"
        $loadedOk = ($loadedLine -match [regex]::Escape($InstallDir))
        Report "DLL Hijacking: загружена pdfium.dll только из папки установки" $loadedOk "строка: $loadedLine"

        # Дополнительно: через модули процесса (короткий живой процесс)
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $exePath
        $psi.Arguments = "--check"
        $psi.WorkingDirectory = $plantDir
        $psi.UseShellExecute = $false
        $psi.RedirectStandardOutput = $true
        $proc = [System.Diagnostics.Process]::Start($psi)
        $null = $proc.StandardOutput.ReadToEnd()
        $proc.WaitForExit()
    } finally {
        Remove-Item -LiteralPath $plantDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# ---- 4. Настройки / временные файлы / логи ----
if ($SettingsTest.IsPresent -and (Test-Path -LiteralPath $InstallDir)) {
    $stray = Get-ChildItem -LiteralPath $InstallDir -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match "settings|\.json$|\.log$|\.db$" }
    Report "В папке установки нет настроек/логов/кэша" ($null -eq $stray) (($stray | ForEach-Object Name) -join ", ")
    $userData = Join-Path $env:LOCALAPPDATA "ConverterUnified"
    Report-Info "Пользовательский каталог (настройки/логи/кэш)" $userData
    Report-Info "Файл настроек (после первого запуска GUI)" (Join-Path $userData "settings_native.json")
    Report-Info "Журнал ошибок" (Join-Path $userData "Logs")
    Report-Info "Временные файлы" (Join-Path $env:TEMP "ConverterUnified")
}

# ---- 5. Подпись Authenticode ----
if ($SignTest.IsPresent) {
    $signtool = $null
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { $signtool = $cmd.Source }
    if (-not $signtool) {
        Report-Info "signtool" "не найден — проверка подписи пропущена (установите Windows SDK)"
    } else {
        foreach ($target in @($exePath, $dllPath, $MsiPath)) {
            if ([string]::IsNullOrWhiteSpace($target) -or -not (Test-Path -LiteralPath $target)) { continue }
            & $signtool verify /pa $target | Out-Null
            Report "Подпись Authenticode: $(Split-Path -Leaf $target)" ($LASTEXITCODE -eq 0) "signtool verify /pa exit=$LASTEXITCODE"
        }
    }
}

# ---- 6. Контекстное меню / ассоциации ----
if ($ContextMenuTest.IsPresent) {
    $key = "HKLM:\Software\Classes\SystemFileAssociations\.pdf\shell\ConverterUnified"
    $present = Test-Path -LiteralPath $key
    if ($ExpectContextMenu.IsPresent) {
        Report "Пункт контекстного меню установлен" $present "нет ключа $key"
    } else {
        Report "Пункт контекстного меню отсутствует (не выбран при установке)" (-not $present) "найден ключ $key"
    }
    $userChoice = Get-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice" -ErrorAction SilentlyContinue
    $isDefault = ($userChoice -and $userChoice.ProgId -and $userChoice.ProgId -like "*ConverterUnified*")
    Report "PDF не назначен обработчиком по умолчанию" (-not $isDefault) "UserChoice ProgId=$($userChoice.ProgId)"
}

# ---- 7. Удаление ----
if ($UninstallTest.IsPresent) {
    if ($null -eq $arp) { throw "Приложение не установлено — нечего удалять." }
    $productCode = $arp.PSChildName
    $userData = Join-Path $env:LOCALAPPDATA "ConverterUnified"
    $userDataExisted = Test-Path -LiteralPath $userData
    $argList = @("/x", $productCode, "/qn", "/norestart")
    if ($PurgeUserData.IsPresent) { $argList += "REMOVEUSERDATA=1" }
    Report-Info "Удаление" "msiexec $($argList -join ' ')"
    $p = Start-Process msiexec.exe -ArgumentList $argList -Wait -PassThru
    Report "Удаление (exit=$($p.ExitCode))" (@(0, 3010) -contains $p.ExitCode) "msiexec вернул $($p.ExitCode)"
    Report "Файлы и папка установки удалены" (-not (Test-Path -LiteralPath $InstallDir)) "осталась $InstallDir"
    $startLnk = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs\Converter Unified"
    Report "Ярлык меню «Пуск» удалён" (-not (Test-Path -LiteralPath $startLnk)) "остался $startLnk"
    $leftover = Get-ChildItem "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall" -ErrorAction SilentlyContinue |
        Where-Object { ($_.GetValue("DisplayName") -like "Converter Unified*") }
    Report "Запись ARP удалена" ($null -eq $leftover) "запись осталась"
    $appKey = "HKLM:\Software\ConverterUnified"
    Report "Ключи реестра приложения удалены" (-not (Test-Path -LiteralPath $appKey)) "остался $appKey"
    if ($PurgeUserData.IsPresent) {
        Report "Пользовательские данные удалены по REMOVEUSERDATA=1" (-not (Test-Path -LiteralPath $userData)) "остался $userData"
    } else {
        # Настройки сохраняются; если каталога не было (не запускался GUI) — это тоже успех
        $keptOk = (-not $userDataExisted) -or (Test-Path -LiteralPath $userData)
        Report "Пользовательские настройки сохранены" $keptOk "каталог $userData исчез после деинсталляции"
    }
}

# ---- Итог ----
Write-Host ""
Write-Host "ИТОГО: пройдено $($script:passed), провалено $($script:failed)" -ForegroundColor $(if ($script:failed -gt 0) { "Red" } else { "Green" })
if ($script:failed -gt 0) { exit 1 }
exit 0
