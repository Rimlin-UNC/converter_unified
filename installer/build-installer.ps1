<#
.SYNOPSIS
    Сборка установочной версии Converter Unified: MSI (WiX Toolset v4/v5, per-machine, x64)
    + портативная папка native-portable + контрольные суммы. Опционально — подпись Authenticode.

.EXAMPLE
    .\installer\build-installer.ps1
    Полная сборка без подписи (требуется WiX v4/v5: dotnet tool install --global wix).

.EXAMPLE
    .\installer\build-installer.ps1 -RequireSign
    Сборка с обязательной подписью (сертификат берётся из переменных CONVERTER_SIGN_*).

.DESCRIPTION
    Порядок (важно для контроля целостности pdfium.dll):
      1) получить pdfium.dll (скачивание через native\build-native.ps1);
      2) подписать pdfium.dll (если включена подпись) — ДО сборки .exe;
      3) собрать ConverterUnified-native.exe (встроенный эталонный SHA-256 подписанный pdfium.dll);
      4) подписать .exe;
      5) упаковать MSI (внутрь попадают уже подписанные файлы);
      6) подписать MSI; собрать портативный ZIP и SHA256SUMS.txt.
#>
[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$OutDir = "",
    [string]$IconPath = "",
    [string[]]$Cultures = @("ru-RU", "en-US"),
    [switch]$SkipSign,
    [switch]$RequireSign
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

function Write-CiError([string]$Message) {
    $flat = ($Message -replace "[\r\n]+", " | ")
    if ($flat.Length -gt 900) { $flat = $flat.Substring(0, 900) }
    Write-Host "::error::$flat"
}
trap {
    Write-CiError "$($_.Exception.Message) @ line $($_.InvocationInfo.ScriptLineNumber)"
    break
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $OutDir = Join-Path $RepoRoot "dist\installer"
}
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
$OutDir = (Resolve-Path $OutDir).Path

# ---- 1. Версия из native/AssemblyInfo.cs ----
if ([string]::IsNullOrWhiteSpace($Version)) {
    $asmInfo = Get-Content -LiteralPath (Join-Path $RepoRoot "native\AssemblyInfo.cs") -Raw -Encoding UTF8
    if ($asmInfo -notmatch 'AssemblyFileVersion\("([0-9]+\.[0-9]+\.[0-9]+(\.[0-9]+)?)"\)') {
        throw "Не удалось определить версию из native/AssemblyInfo.cs."
    }
    $Version = $Matches[1]
}
$verParts = @($Version.Split('.'))
if ($verParts.Count -eq 3) { $Version = "$Version.0"; $verParts = @($Version.Split('.')) }
$verShort = "{0}.{1}.{2}" -f $verParts[0], $verParts[1], $verParts[2]
Write-Host "Версия: $Version (короткая: $verShort)" -ForegroundColor Cyan

# ---- 2. Иконка ----
if ([string]::IsNullOrWhiteSpace($IconPath)) {
    $defaultIco = Join-Path $RepoRoot "ConverterUnified.ico"
    if (-not (Test-Path -LiteralPath $defaultIco)) {
        foreach ($py in @("python", "py", "python3")) {
            $pyCmd = Get-Command $py -ErrorAction SilentlyContinue
            if (-not $pyCmd) { continue }
            & $pyCmd.Source (Join-Path $RepoRoot "scripts\make_icon.py") $defaultIco
            if (Test-Path -LiteralPath $defaultIco) { break }
        }
    }
    $IconPath = $defaultIco
}
if (-not (Test-Path -LiteralPath $IconPath)) {
    throw "Иконка не найдена: $IconPath. Установите Python и выполните scripts\make_icon.py, либо укажите -IconPath."
}
$IconPath = (Resolve-Path $IconPath).Path
Write-Host "Иконка: $IconPath" -ForegroundColor Cyan

# ---- 3. Сборка портативной native-сборки (exe + pdfium.dll) ----
Write-Host "Сборка ConverterUnified-native.exe + pdfium.dll ..." -ForegroundColor Cyan
$nativeOut = Join-Path $RepoRoot "dist\native-msi"
& (Join-Path $RepoRoot "native\build-native.ps1") -NoEmbed -OutDir $nativeOut -IconPath $IconPath
$stageDir = Join-Path $nativeOut "native-portable"
$stageExe = Join-Path $stageDir "ConverterUnified-native.exe"
$stageDll = Join-Path $stageDir "pdfium.dll"
if (-not (Test-Path -LiteralPath $stageExe)) { throw "Не собран ConverterUnified-native.exe: $stageExe" }
if (-not (Test-Path -LiteralPath $stageDll)) { throw "Не найден pdfium.dll: $stageDll" }

# ---- 4. Подпись Authenticode ----
# ВАЖНО: pdfium.dll подписывается ДО компоновки .exe, т.к. в .exe встраивается эталонный
# SHA-256 именно того файла pdfium.dll, который будет установлен (контроль целостности).
# После подписи DLL .exe пересобирается и только затем подписывается сам.
if (-not $SkipSign.IsPresent) {
    $signScript = Join-Path $RepoRoot "scripts\sign.ps1"
    & $signScript -Paths @($stageDll) -Description "PDFium for Converter Unified" -Required:$RequireSign.IsPresent
    if ($LASTEXITCODE -eq 0) {
        # DLL подписана — подменяем кэш build-native.ps1 подписанным файлом и пересобираем .exe,
        # чтобы встроенный эталонный SHA-256 соответствовал установленному pdfium.dll.
        $cacheDll = Join-Path $RepoRoot "native\.build-cache\pdfium.dll"
        New-Item -ItemType Directory -Path (Split-Path -Parent $cacheDll) -Force | Out-Null
        Copy-Item -LiteralPath $stageDll -Destination $cacheDll -Force
        & (Join-Path $RepoRoot "native\build-native.ps1") -NoEmbed -OutDir $nativeOut -IconPath $IconPath
    }
    & $signScript -Paths @($stageExe) -Description "Converter Unified" -Required:$RequireSign.IsPresent
}

# ---- 5. Комплект файлов для MSI ----
$licenseSrc = Join-Path $RepoRoot "LICENSE"
$thirdSrc = Join-Path $RepoRoot "docs\THIRD-PARTY-LICENSES.md"
Copy-Item -LiteralPath $licenseSrc -Destination (Join-Path $stageDir "LICENSE") -Force
Copy-Item -LiteralPath $thirdSrc -Destination (Join-Path $stageDir "THIRD-PARTY-LICENSES.txt") -Force

# ---- 6. Лицензионный RTF для страницы установщика (генерируется из LICENSE) ----
function ConvertTo-Rtf([string]$Text) {
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append("{\rtf1\ansi\ansicpg1251\deff0{\fonttbl{\f0 Segoe UI;}}")
    [void]$sb.Append("`n\f0\fs18 ")
    foreach ($ch in $Text.ToCharArray()) {
        $code = [int]$ch
        if ($ch -eq '\') { [void]$sb.Append("\\") }
        elseif ($ch -eq '{') { [void]$sb.Append("\{") }
        elseif ($ch -eq '}') { [void]$sb.Append("\}") }
        elseif ($code -eq 13) { }
        elseif ($code -eq 10) { [void]$sb.Append("\par`n") }
        elseif ($code -eq 9) { [void]$sb.Append("\tab ") }
        elseif ($code -ge 32 -and $code -le 126) { [void]$sb.Append($ch) }
        else { [void]$sb.Append("\u" + $code + "?") }
    }
    [void]$sb.Append("}")
    return $sb.ToString()
}
$rtfPath = Join-Path $OutDir "license.rtf"
$licenseText = Get-Content -LiteralPath $licenseSrc -Raw -Encoding UTF8
[System.IO.File]::WriteAllText($rtfPath, (ConvertTo-Rtf $licenseText), (New-Object System.Text.UTF8Encoding($false)))
Write-Host "Лицензионный RTF: $rtfPath" -ForegroundColor Cyan

# ---- 7. WiX Toolset v4/v5 (пин 5.0.2: более новые WiX v6/v7 имеют EULA-гейт и ломают CI) ----
function Resolve-WixExe {
    $cmd = Get-Command wix -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $userTool = Join-Path $env:USERPROFILE ".dotnet\tools\wix.exe"
    if (Test-Path -LiteralPath $userTool) { return $userTool }
    $dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
    if ($dotnet) {
        Write-Host "wix не найден — устанавливаю через dotnet tool (pinned 5.0.2) ..." -ForegroundColor Cyan
        & $dotnet.Source tool install --global wix --version 5.0.2 2>&1 | Out-Null
        if (Test-Path -LiteralPath $userTool) {
            # Обновляем PATH текущего процесса: dotnet tool install не обновляет его на лету
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
            return $userTool
        }
    }
    throw "WiX Toolset v5 (5.0.2) не найден. Установите: dotnet tool install --global wix --version 5.0.2 (либо добавьте wix.exe в PATH)."
}
$wix = Resolve-WixExe
Write-Host "WiX: $wix" -ForegroundColor Cyan
& $wix extension add -g WixToolset.UI.wixext/5.0.2 2>&1 | Out-Null
& $wix extension add -g WixToolset.Util.wixext/5.0.2 2>&1 | Out-Null

# ---- 8. Сборка MSI по культурам ----
$cultureMap = @{ "ru-RU" = "1049"; "en-US" = "1033" }
$wxsPath = Join-Path $ScriptDir "ConverterUnified.wxs"
$msiFiles = @()
foreach ($culture in $Cultures) {
    if (-not $cultureMap.ContainsKey($culture)) {
        throw "Неподдерживаемая культура установщика: $culture (доступны ru-RU, en-US)."
    }
    $suffix = ""
    if ($culture -ne "ru-RU") { $suffix = "-" + ($culture.Split('-'))[0] }
    $msiName = "ConverterUnified-Setup-$verShort$suffix.msi"
    $msiPath = Join-Path $OutDir $msiName
    $locFile = Join-Path $ScriptDir "loc\$culture.wxl"
    Write-Host "Сборка MSI ($culture) -> $msiName ..." -ForegroundColor Cyan
    $wixArgs = @(
        "build", $wxsPath,
        "-arch", "x64",
        "-culture", $culture,
        "-loc", $locFile,
        "-ext", "WixToolset.UI.wixext/5.0.2",
        "-ext", "WixToolset.Util.wixext/5.0.2",
        "-d", "AppVersion=$Version",
        "-d", "SourceDir=$stageDir",
        "-d", "IconPath=$IconPath",
        "-d", "LicenseRtf=$rtfPath",
        "-d", "CultureId=$($cultureMap[$culture])",
        "-o", $msiPath
    )
    $wixOut = & $wix @wixArgs 2>&1 | Out-String
    Write-Host $wixOut
    if ($LASTEXITCODE -ne 0) {
        Write-CiError "wix build failed (code $LASTEXITCODE) for ${culture}: $wixOut"
        throw "wix build завершился с ошибкой (код $LASTEXITCODE) для культуры $culture."
    }
    $msiFiles += $msiPath
}

# ---- 9. Подпись MSI ----
if (-not $SkipSign.IsPresent) {
    $signScript = Join-Path $RepoRoot "scripts\sign.ps1"
    if ($RequireSign.IsPresent) {
        & $signScript -Paths $msiFiles -Description "Converter Unified Installer" -Required
    } else {
        & $signScript -Paths $msiFiles -Description "Converter Unified Installer"
    }
}

# ---- 10. Портативный ZIP + контрольные суммы ----
$zipPath = Join-Path $OutDir "ConverterUnified-native-portable-$verShort.zip"
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
Compress-Archive -Path (Join-Path $stageDir "*") -DestinationPath $zipPath -Force
Write-Host "Портативная сборка: $zipPath" -ForegroundColor Green

$sumsPath = Join-Path $OutDir "SHA256SUMS.txt"
Get-ChildItem -LiteralPath $OutDir -File |
    Where-Object { $_.Name -ne "SHA256SUMS.txt" -and $_.Name -ne "license.rtf" } |
    Sort-Object Name |
    ForEach-Object {
        $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash.ToLower()
        "$h  $($_.Name)"
    } | Set-Content -LiteralPath $sumsPath -Encoding ascii

Write-Host ""
Write-Host "ГОТОВО. Артефакты в $OutDir :" -ForegroundColor Green
Get-ChildItem -LiteralPath $OutDir -File | Format-Table Name, Length -AutoSize
Get-Content -LiteralPath $sumsPath

# Явный код выхода: успех. Иначе $LASTEXITCODE «унаследуется» от последнего
# дочернего вызова (например sign.ps1 с кодом 2 = «подпись пропущена») и собьёт CI.
exit 0
