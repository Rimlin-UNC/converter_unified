# run_converter.ps1  —  v2.5.0
#
# Лаунчер для converter_unified.py.
#   * Все позиционные аргументы идут через $Paths (корректно с пробелами и [1])
#   * -LiteralPath для всех файловых проверок
#   * try/finally с паузой только в интерактивном режиме и честным кодом возврата
#
# Использование:
#   .\run_converter.ps1 "D:\Документы"
#   .\run_converter.ps1 "file1.docx" "file2 [1].pdf" "file3.txt"
#   .\run_converter.ps1 "D:\Документы" -Mode md
#   .\run_converter.ps1 "D:\Документы" -Mode compress -Auto

[CmdletBinding(PositionalBinding=$false)]
param(
    [Parameter(Position=0, ValueFromRemainingArguments=$true)]
    [string[]]$Paths,
    [switch]$Auto,
    [string]$Mode = "",
    [string]$WordMode = "",
    [int]$Dpi = 0,
    [int]$Quality = 0,
    [switch]$Grayscale,
    [string]$OcrLang = "",
    [string]$OcrEngine = "",
    [int]$Threads = 0,
    [switch]$ForceOcr,
    [switch]$NoCache,
    [string]$ImageFormat = "",
    [int]$ImageQuality = 0,
    [int]$ImageMaxSide = 0,
    [switch]$DebugArgs
)

# ============================================================
# Кодировка UTF-8
# ============================================================
$chcpPath = Join-Path $env:SystemRoot "System32\chcp.com"
if (Test-Path -LiteralPath $chcpPath) {
    & $chcpPath 65001 | Out-Null
} else {
    & cmd.exe /c "chcp 65001 > nul" 2>$null | Out-Null
}
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
    [Console]::InputEncoding  = New-Object System.Text.UTF8Encoding $false
    $OutputEncoding = New-Object System.Text.UTF8Encoding $false
    $PSDefaultParameterValues['Out-File:Encoding'] = 'utf8'
} catch {}
if ($PSVersionTable.PSVersion.Major -ge 7) {
    try { $PSStyle.OutputRendering = 'Host' } catch {}
}

# ============================================================
# ДИАГНОСТИКА (если -DebugArgs)
# ============================================================
if ($DebugArgs) {
    Write-Host "=== ДИАГНОСТИКА АРГУМЕНТОВ ===" -ForegroundColor Yellow
    Write-Host "PSCommandPath: $PSCommandPath"
    Write-Host "CommandLine: $([Environment]::CommandLine)"
    Write-Host "Paths.Count: $($Paths.Count)"
    $i = 0
    foreach ($a in $Paths) {
        Write-Host "   Paths[$i] = '$a'"
        $i++
    }
    Write-Host "==============================" -ForegroundColor Yellow
    Write-Host ""
}

$exitCode = 1
$listFile = $null
$ErrorActionPreference = "Continue"

# ============================================================
# ОСНОВНОЙ КОД — В TRY/FINALLY
# ============================================================
try {
    # sensitive-start
    $pythonScript = Join-Path $PSScriptRoot "converter_unified.py"
    # sensitive-end

    # ============================================================
    # СБОР ПУТЕЙ ИЗ $Paths
    # ============================================================
    $rawPaths = @()
    if ($Paths) { $rawPaths = $Paths }

    # Fallback из env:CONVERTER_PATHS
    if ($rawPaths.Count -eq 0 -and $env:CONVERTER_PATHS) {
        foreach ($p in ($env:CONVERTER_PATHS -split '\|')) {
            if ($p -and "$p".Trim() -ne '') {
                $rawPaths += "$p".Trim()
            }
        }
    }

    # Очистка
    $cleanPaths = @()
    foreach ($p in $rawPaths) {
        $c = "$p".Trim().Trim('"').Trim("'")
        if ($c -and $c -ne '') { $cleanPaths += $c }
    }

    # ============================================================
    # Автоопределение Python
    # ============================================================
    function Find-PythonCommand {
        $venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
        if (Test-Path -LiteralPath $venvPy -PathType Leaf) {
            return @{ Cmd = $venvPy }
        }
        foreach ($cmd in @('python', 'python3', 'py')) {
            try {
                $ver = & $cmd --version 2>&1
                if ($LASTEXITCODE -eq 0 -and "$ver" -match 'Python') {
                    return @{ Cmd = $cmd }
                }
            } catch {}
        }
        $searchPaths = @(
            "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe",
            "$env:ProgramFiles\Python*\python.exe",
            "${env:ProgramFiles(x86)}\Python*\python.exe",
            "C:\Python*\python.exe"
        )
        foreach ($pattern in $searchPaths) {
            $found = Get-ChildItem $pattern -ErrorAction SilentlyContinue |
                     Sort-Object Name -Descending | Select-Object -First 1
            if ($found) { return @{ Cmd = $found.FullName } }
        }
        try {
            $where = & where.exe python 2>$null
            if ($where) {
                $first = ("$where" -split "`n")[0].Trim()
                if (Test-Path -LiteralPath $first) { return @{ Cmd = $first } }
            }
        } catch {}
        return $null
    }

    Write-Host ""
    Write-Host "🔍 Поиск Python..." -ForegroundColor Cyan
    $py = Find-PythonCommand

    if (-not $py) {
        Write-Host "❌ Python не найден." -ForegroundColor Red
        Write-Host "   Установите Python 3.10+ или запустите setup.cmd." -ForegroundColor Yellow
        throw "Python not found"
    }

    $pythonCmd = $py.Cmd
    $pyVersion = & $pythonCmd --version 2>&1
    Write-Host "✅ Найден: $pyVersion" -ForegroundColor Green

    if (-not (Test-Path -LiteralPath $pythonScript -PathType Leaf)) {
        Write-Host "❌ Python-скрипт не найден: $pythonScript" -ForegroundColor Red
        throw "Python script not found"
    }

    # ============================================================
    # Интерактивный ввод пути (если аргументы не пришли)
    # ============================================================
    if ($Auto -and $cleanPaths.Count -eq 0) {
        throw "Укажите файл или папку для -Auto"
    }
    if ($cleanPaths.Count -eq 0) {
        Write-Host ""
        Write-Host "============================================================" -ForegroundColor Cyan
        Write-Host "🖨️  КОНВЕРТЕР ДОКУМЕНТОВ  (PDF / Markdown)" -ForegroundColor Cyan
        Write-Host "============================================================" -ForegroundColor Cyan
        Write-Host ""
        $userPath = Read-Host "📂 Введите путь к папке или файлу (Enter для текущей папки)"
        if (-not $userPath) { $userPath = "." }
        $cleanPaths = @("$userPath".Trim('"').Trim("'"))
    }

    # Проверка существования + отчёт (строго -LiteralPath для имён с [1])
    $validPaths = @()
    foreach ($p in $cleanPaths) {
        if (Test-Path -LiteralPath $p) {
            $validPaths += $p
        } else {
            Write-Host "⚠️  Путь не существует: $p" -ForegroundColor Yellow
        }
    }

    if ($validPaths.Count -eq 0) {
        Write-Host "❌ Нет валидных путей для обработки." -ForegroundColor Red
        throw "No valid paths"
    }

    Write-Host ""
    Write-Host "📂 Получено путей: $($validPaths.Count)" -ForegroundColor Green
    if ($validPaths.Count -le 10) {
        foreach ($p in $validPaths) {
            Write-Host "   • $p" -ForegroundColor Gray
        }
    } else {
        for ($i = 0; $i -lt 5; $i++) {
            Write-Host "   • $($validPaths[$i])" -ForegroundColor Gray
        }
        Write-Host "   • ... и ещё $($validPaths.Count - 5)" -ForegroundColor Gray
    }

    # ============================================================
    # Временный файл со списком путей (UTF-8 без BOM)
    # ============================================================
    # sensitive-start
    $listFile = [System.IO.Path]::GetTempFileName()
    # sensitive-end
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllLines($listFile, $validPaths, $utf8NoBom)

    # ============================================================
    # Аргументы Python
    # ============================================================
    $pyArgs = @($pythonScript, "--filelist", $listFile)

    if ($Mode) {
        if ($Mode -notin @('word', 'pdf', 'md', 'compress', 'pdfdocx', 'pdfxlsx', 'image-compress', 'image-convert')) {
            throw "Неизвестный режим -Mode '$Mode' (ожидается: word, pdf, md, compress, pdfdocx, pdfxlsx, image-compress, image-convert)"
        }
        $pyArgs += @("--mode", $Mode)
    }
    if ($WordMode) {
        if ($WordMode -notin @('normal','scan','safe-flatten','safe-asis','safe-transparent')) {
            throw "Неизвестный подрежим -WordMode '$WordMode'"
        }
        $pyArgs += @("--word-mode", $WordMode)
    }
    if ($Dpi -gt 0)     { $pyArgs += @("--dpi", "$Dpi") }
    if ($Quality -gt 0) { $pyArgs += @("--quality", "$Quality") }
    if ($Grayscale)     { $pyArgs += "--grayscale" }
    if ($ForceOcr)      { $pyArgs += "--force-ocr" }
    if ($NoCache)       { $pyArgs += "--no-cache" }
    if ($Threads -gt 0) { $pyArgs += @("--threads", "$Threads") }
    if ($ImageFormat) {
        if ($ImageFormat -notin @('jpeg', 'png')) {
            throw "Неизвестный формат -ImageFormat '$ImageFormat' (ожидается: jpeg, png)"
        }
        $pyArgs += @("--image-format", $ImageFormat)
    }
    if ($ImageQuality -gt 0)  { $pyArgs += @("--image-quality", "$ImageQuality") }
    if ($ImageMaxSide -gt 0)  { $pyArgs += @("--image-max-side", "$ImageMaxSide") }
    if ($OcrLang)       { $pyArgs += @("--ocr-lang", $OcrLang) }
    if ($OcrEngine) {
        if ($OcrEngine -notin @('tesseract','easyocr','rapidocr')) {
            throw "Неизвестный движок -OcrEngine '$OcrEngine' (ожидается: tesseract, easyocr, rapidocr)"
        }
        $pyArgs += @("--ocr-engine", $OcrEngine)
    }
    if ($Auto)          { $pyArgs += "--auto" }

    Write-Host ""
    Write-Host "🚀 Запуск конвертера..." -ForegroundColor Cyan
    Write-Host ""

    # ============================================================
    # Запуск Python
    # ============================================================
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONUTF8 = "1"

    & $pythonCmd @pyArgs
    $exitCode = if ($null -ne $LASTEXITCODE) { [int]$LASTEXITCODE } else { 1 }

    if ($exitCode -ne 0) {
        Write-Host ""
        Write-Host "⚠️  Конвертер завершился с кодом: $exitCode" -ForegroundColor Yellow
    } else {
        Write-Host ""
        Write-Host "✅ Конвертер завершил работу успешно." -ForegroundColor Green
    }

} catch {
    $exitCode = 1
    Write-Host ""
    Write-Host "❌ Ошибка в лаунчере:" -ForegroundColor Red
    Write-Host "   $_" -ForegroundColor Red
    Write-Host ""
    Write-Host "Стек:" -ForegroundColor DarkGray
    Write-Host "   $($_.ScriptStackTrace)" -ForegroundColor DarkGray
} finally {
    if ($listFile -and (Test-Path -LiteralPath $listFile)) {
        Remove-Item -LiteralPath $listFile -Force -ErrorAction SilentlyContinue
    }
    $isRedirected = $false; try { $isRedirected = [Console]::IsInputRedirected } catch {}
    if (-not $Auto -and -not $isRedirected) {
        Write-Host ""
        Write-Host "Нажмите Enter для выхода..." -ForegroundColor Cyan
        try { $null = Read-Host } catch {}
    }
}
exit $exitCode
