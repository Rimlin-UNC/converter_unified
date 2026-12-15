<#
.SYNOPSIS
    Сборка нативного Windows-приложения Converter Unified (C# / .NET Framework 4.8).
    Не требует Python, Visual Studio или .NET SDK — компилируется встроенным в Windows csc.exe!

.EXAMPLE
    .\native\build-native.ps1
    Собирает единый автономный ~4.0 МБ файл dist\ConverterUnified-native.exe
    (автоматически скачивает pdfium.dll из официального wheel pypdfium2 и встраивает со сжатием Deflate).

.EXAMPLE
    .\native\build-native.ps1 -NoEmbed
    Собирает dist\native-portable\ (ConverterUnified-native.exe ~120 КБ + pdfium.dll ~7.5 МБ).

.EXAMPLE
    .\native\build-native.ps1 -SkipPdfium
    Собирает ультралёгкий ~120 КБ .exe (без pdfium.dll — Word -> обычный PDF и Markdown для DOCX/HTML/TXT/RTF/CSV/EPUB).
#>
[CmdletBinding()]
param(
    [string]$OutDir = "",
    [string]$ExeName = "ConverterUnified-native.exe",
    [string]$PdfiumPath = "",
    [switch]$DownloadPdfium,
    [switch]$EmbedPdfium,
    [switch]$NoEmbed,
    [switch]$SkipPdfium,
    [string]$IconPath = ""
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

function Write-CiError([string]$Message) {
    $flat = ($Message -replace "[\r\n]+", " | ")
    $sb = New-Object System.Text.StringBuilder
    foreach ($ch in $flat.ToCharArray()) {
        $code = [int]$ch
        if ($code -ge 32 -and $code -le 126) {
            [void]$sb.Append($ch)
        } else {
            [void]$sb.AppendFormat("\u{0:x4}", $code)
        }
    }
    $text = $sb.ToString()
    if ($text.Length -gt 900) { $text = $text.Substring(0, 900) }
    Write-Host "::error::$text"
}
trap {
    Write-CiError "$($_.Exception.Message) @ line $($_.InvocationInfo.ScriptLineNumber)"
    break
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
if ([string]::IsNullOrWhiteSpace($OutDir)) {
    $OutDir = Join-Path $RepoRoot "dist"
}
if (-not (Test-Path $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}
$OutDir = (Resolve-Path $OutDir).Path

# По умолчанию, если не указаны -SkipPdfium и -NoEmbed, скачиваем и встраиваем pdfium.dll
$doDownload = $DownloadPdfium.IsPresent -or (-not $SkipPdfium.IsPresent -and [string]::IsNullOrWhiteSpace($PdfiumPath))
$doEmbed = ($EmbedPdfium.IsPresent -or (-not $NoEmbed.IsPresent)) -and (-not $SkipPdfium.IsPresent)

# 1. Поиск встроенного компилятора C# (.NET Framework 4.x x64)
$cscCandidates = @(
    (Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
    (Join-Path $env:WINDIR "Microsoft.NET\Framework\v4.0.30319\csc.exe")
)
$csc = $null
foreach ($cand in $cscCandidates) {
    if (Test-Path $cand) {
        $csc = $cand
        break
    }
}
if (-not $csc) {
    throw "Компилятор .NET Framework 4.x (csc.exe) не найден в $env:WINDIR\Microsoft.NET."
}
Write-Host "Компилятор: $csc" -ForegroundColor Cyan

# 2. Получение pdfium.dll (если нужен)
$cacheDir = Join-Path $ScriptDir ".build-cache"
if (-not (Test-Path $cacheDir)) {
    New-Item -ItemType Directory -Path $cacheDir -Force | Out-Null
}
$resolvedPdfium = ""
if (-not $SkipPdfium.IsPresent) {
    if (-not [string]::IsNullOrWhiteSpace($PdfiumPath)) {
        if (-not (Test-Path $PdfiumPath)) {
            throw "Указанный pdfium.dll не найден: $PdfiumPath"
        }
        $resolvedPdfium = (Resolve-Path $PdfiumPath).Path
    }
    elseif (Test-Path (Join-Path $cacheDir "pdfium.dll")) {
        $resolvedPdfium = (Join-Path $cacheDir "pdfium.dll")
        Write-Host "Используется кэшированный pdfium.dll: $resolvedPdfium" -ForegroundColor Green
    }
    elseif ($doDownload) {
        Write-Host "Загрузка Google Chrome PDFium (win_amd64) с PyPI (pypdfium2)..." -ForegroundColor Cyan
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $meta = Invoke-RestMethod -Uri "https://pypi.org/pypi/pypdfium2/json" -TimeoutSec 60
        $wheelUrl = $null
        foreach ($u in $meta.urls) {
            if ($u.packagetype -eq "bdist_wheel" -and $u.filename -like "*win_amd64.whl") {
                $wheelUrl = $u.url
                break
            }
        }
        if (-not $wheelUrl) {
            throw "Не удалось найти win_amd64 wheel для pypdfium2 на PyPI."
        }
        $whlFile = Join-Path $cacheDir "pypdfium2_win_amd64.whl"
        Invoke-WebRequest -Uri $wheelUrl -OutFile $whlFile -UseBasicParsing -TimeoutSec 180
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [System.IO.Compression.ZipFile]::OpenRead($whlFile)
        try {
            $entry = $zip.Entries | Where-Object { $_.FullName -like "*pdfium.dll" } | Select-Object -First 1
            if (-not $entry) {
                throw "Файл pdfium.dll не найден внутри wheel $wheelUrl"
            }
            $dstDll = Join-Path $cacheDir "pdfium.dll"
            [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $dstDll, $true)
            $resolvedPdfium = $dstDll
        }
        finally {
            $zip.Dispose()
            Remove-Item $whlFile -Force -ErrorAction SilentlyContinue
        }
        $rawMb = [math]::Round((Get-Item $resolvedPdfium).Length / 1MB, 2)
        Write-Host "pdfium.dll загружен ($rawMb МБ raw): $resolvedPdfium" -ForegroundColor Green
    }
}

# 3. Сжатие pdfium.dll в Deflate-ресурс (если -EmbedPdfium) + эталонный SHA-256 для контроля целостности
$deflateRes = ""
$shaRes = ""
if (-not [string]::IsNullOrWhiteSpace($resolvedPdfium)) {
    $shaHex = (Get-FileHash -Algorithm SHA256 -LiteralPath $resolvedPdfium).Hash.ToLowerInvariant()
    $shaRes = Join-Path $cacheDir "pdfium.dll.sha256"
    Set-Content -LiteralPath $shaRes -Value $shaHex -Encoding ascii -NoNewline
    Write-Host "Эталонный SHA-256 pdfium.dll: $shaHex" -ForegroundColor Green
}
if ($doEmbed -and -not [string]::IsNullOrWhiteSpace($resolvedPdfium)) {
    Add-Type -AssemblyName System.IO.Compression
    $deflateRes = Join-Path $cacheDir "pdfium.dll.deflate"
    Write-Host "Сжатие pdfium.dll (Deflate Optimal) для встраивания в один .exe..." -ForegroundColor Cyan
    $srcBytes = [System.IO.File]::ReadAllBytes($resolvedPdfium)
    $fsOut = [System.IO.File]::Create($deflateRes)
    try {
        $ds = New-Object System.IO.Compression.DeflateStream($fsOut, [System.IO.Compression.CompressionLevel]::Optimal)
        try {
            $ds.Write($srcBytes, 0, $srcBytes.Length)
        }
        finally {
            $ds.Dispose()
        }
    }
    finally {
        $fsOut.Dispose()
    }
    $zipMb = [math]::Round((Get-Item $deflateRes).Length / 1MB, 2)
    Write-Host "Сжатый ресурс: $zipMb МБ" -ForegroundColor Green
}

# 4. Иконка (опционально)
if ([string]::IsNullOrWhiteSpace($IconPath)) {
    $defaultIco = Join-Path $RepoRoot "ConverterUnified.ico"
    if (Test-Path $defaultIco) {
        $IconPath = $defaultIco
    }
}

# 5. Компиляция C# (.NET Framework 4.8, строгий C# 5.0)
$targetDir = if ($NoEmbed.IsPresent -and -not $SkipPdfium.IsPresent) {
    $p = Join-Path $OutDir "native-portable"
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p -Force | Out-Null }
    $p
} else {
    $OutDir
}
$outExe = Join-Path $targetDir $ExeName

$csFiles = @(
    "AssemblyInfo.cs",
    "AppSupport.cs",
    "RuntimeProfile.cs",
    "RoundedControls.cs",
    "Models.cs",
    "PdfWriter.cs",
    "ScanEffects.cs",
    "PdfEngine.cs",
    "PdfOfficeExporter.cs",
    "SizeEstimator.cs",
    "WordInterop.cs",
    "ExcelInterop.cs",
    "WordProcessSupervisor.cs",
    "MarkdownConverters.cs",
    "ImageProcessor.cs",
    "BatchProcessor.cs",
    "BatchPreflight.cs",
    "MainForm.cs",
    "UserGuide.cs",
    "Updater.cs",
    "Program.cs"
) | ForEach-Object { Join-Path $ScriptDir $_ }

$cscArgs = @(
    "/nologo",
    "/target:winexe",
    "/platform:x64",
    "/optimize+",
    "/codepage:65001",
    "/utf8output",
    "/out:$outExe",
    "/r:System.dll",
    "/r:System.Core.dll",
    "/r:System.Drawing.dll",
    "/r:System.Windows.Forms.dll",
    "/r:System.IO.Compression.dll",
    "/r:System.IO.Compression.FileSystem.dll",
    "/r:System.Xml.dll",
    "/r:System.Xml.Linq.dll",
    "/r:System.Web.Extensions.dll"
)

$manifestPath = Join-Path $ScriptDir "app.manifest"
if (Test-Path $manifestPath) {
    $cscArgs += "/win32manifest:$manifestPath"
}
if (-not [string]::IsNullOrWhiteSpace($IconPath) -and (Test-Path $IconPath)) {
    $cscArgs += "/win32icon:$IconPath"
}
if (-not [string]::IsNullOrWhiteSpace($deflateRes) -and (Test-Path $deflateRes)) {
    $cscArgs += "/resource:$deflateRes,pdfium.dll.deflate"
}
if (-not [string]::IsNullOrWhiteSpace($shaRes) -and (Test-Path $shaRes)) {
    $cscArgs += "/resource:$shaRes,pdfium.dll.sha256"
}
$logoRes = Join-Path $RepoRoot "assets\brand_logo.png"
if (Test-Path $logoRes) {
    $cscArgs += "/resource:$logoRes,brand_logo.png"
}
$guideJsonRes = Join-Path $RepoRoot "docs\user_guide.json"
if (Test-Path $guideJsonRes) {
    $cscArgs += "/resource:$guideJsonRes,user_guide.json"
}
$guideImageDir = Join-Path $RepoRoot "assets\user_guide"
foreach ($guideImageName in @("guide_native_main.png", "guide_python_main.png")) {
    $guideImagePath = Join-Path $guideImageDir $guideImageName
    if (Test-Path $guideImagePath) {
        $cscArgs += "/resource:$guideImagePath,$guideImageName"
    }
}
$cscArgs += $csFiles

Write-Host "Компиляция -> $outExe ..." -ForegroundColor Cyan
$cscOut = (& $csc @cscArgs 2>&1 | Out-String)
if (-not [string]::IsNullOrWhiteSpace($cscOut)) {
    Write-Host $cscOut
}
if ($LASTEXITCODE -ne 0) {
    Write-CiError "csc.exe exit $LASTEXITCODE : $cscOut"
    throw "Ошибка компиляции csc.exe (код выхода: $LASTEXITCODE)."
}

if ($NoEmbed.IsPresent -and -not $SkipPdfium.IsPresent -and -not [string]::IsNullOrWhiteSpace($resolvedPdfium)) {
    Copy-Item $resolvedPdfium (Join-Path $targetDir "pdfium.dll") -Force
}

$exeSizeMb = [math]::Round((Get-Item $outExe).Length / 1MB, 2)
$exeSizeKb = [math]::Round((Get-Item $outExe).Length / 1KB, 1)
Write-Host ""
Write-Host "ГОТОВО: $outExe ($exeSizeMb МБ / $exeSizeKb КБ)" -ForegroundColor Green

# Быстрая проверка --version и --gui-smoke
$verOut = (& $outExe --version 2>&1 | Out-String).Trim()
Write-Host "  --version: $verOut"
$smokeOut = (& $outExe --gui-smoke 2>&1 | Out-String).Trim()
Write-Host "  --gui-smoke: $smokeOut"
if ($smokeOut -notmatch "GUI_SMOKE_OK") {
    Write-CiError "native --gui-smoke failed (exit $LASTEXITCODE): $smokeOut | ver=$verOut"
    throw "GUI smoke test не прошёл: $smokeOut"
}
