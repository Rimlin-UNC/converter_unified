# run_converter.ps1  —  v2.4.2
#
# Лаунчер для converter_unified.py.
# Базируется на v2.4.1. Исправлено:
#   * Все позиционные аргументы идут через $args (не через [string]$Path)
#   * try/finally с обязательным pause — окно не закроется при краше
#   * Корректная обработка нескольких файлов разных форматов
#
# Использование:
#   .\run_converter.ps1 "D:\Документы"
#   .\run_converter.ps1 "file1.docx" "file2.pdf" "file3.txt"
#   .\run_converter.ps1 "D:\Документы" -Mode md
#   .\run_converter.ps1 "D:\Документы" -Auto

param(
    [switch]$Auto,
    [string]$Mode = "",
    [string]$WordMode = "",
    [int]$Dpi = 0,
    [int]$Quality = 0,
    [switch]$Grayscale,
    [string]$OcrLang = "",
    [string]$OcrEngine = "",
    [switch]$DebugArgs
)

# ============================================================
# Кодировка UTF-8
# ============================================================
$chcpPath = Join-Path $env:SystemRoot "System32\chcp.com"
if (Test-Path $chcpPath) {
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
    Write-Host "args.Count: $($args.Count)"
    $i = 0
    foreach ($a in $args) {
        Write-Host "   args[$i] = '$a'"
        $i++
    }
    Write-Host "==============================" -ForegroundColor Yellow
    Write-Host ""
}

$ErrorActionPreference = "Continue"

# ============================================================
# ОСНОВНОЙ КОД — В TRY/FINALLY
# ============================================================
try {
    # sensitive-start
    $pythonScript = "D:\printer\converter_unified.py"
    # sensitive-end

    # ============================================================
    # СБОР ПУТЕЙ ИЗ $args
    # ============================================================
    $execPolicyValues = @('Bypass', 'Restricted', 'AllSigned',
                          'RemoteSigned', 'Unrestricted', 'Undefined')
    $flagsWithValue = @(
        'File', 'Command', 'Mode', 'WordMode', 'Dpi', 'Quality',
        'OcrLang', 'OcrEngine', 'ExecutionPolicy', 'WindowStyle'
    )

    $rawPaths = @()

    # 1) Из $args (все позиционные аргументы)
    if ($args -and $args.Count -gt 0) {
        foreach ($a in $args) {
            $s = "$a".Trim()
            if (-not $s) { continue }
            if ($s.StartsWith('-')) { continue }
            if ($execPolicyValues -contains $s) { continue }
            $rawPaths += $s
        }
    }

    # 2) Из env:CONVERTER_PATHS (fallback)
    if ($rawPaths.Count -eq 0 -and $env:CONVERTER_PATHS) {
        foreach ($p in ($env:CONVERTER_PATHS -split '\|')) {
            if ($p -and "$p".Trim() -ne '') {
                $rawPaths += "$p".Trim()
            }
        }
    }

    # 3) Из GetCommandLineArgs (крайний fallback)
    if ($rawPaths.Count -eq 0) {
        try {
            $clArgs = [Environment]::GetCommandLineArgs()
            for ($i = 1; $i -lt $clArgs.Count; $i++) {
                $a = $clArgs[$i]
                if ($a -match '^-(\w+)$') {
                    $fn = $Matches[1]
                    if ($flagsWithValue -contains $fn) { $i++ }
                    continue
                }
                if ($execPolicyValues -contains $a) { continue }
                if ($a -and "$a".Trim() -ne '') { $rawPaths += $a }
            }
        } catch {}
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
                if (Test-Path $first) { return @{ Cmd = $first } }
            }
        } catch {}
        return $null
    }

    Write-Host ""
    Write-Host "🔍 Поиск Python..." -ForegroundColor Cyan
    $py = Find-PythonCommand

    if (-not $py) {
        Write-Host "❌ Python не найден." -ForegroundColor Red
        Write-Host "   Установите Python 3.10+ и добавьте в PATH." -ForegroundColor Yellow
        throw "Python not found"
    }

    $pythonCmd = $py.Cmd
    $pyVersion = & $pythonCmd --version 2>&1
    Write-Host "✅ Найден: $pyVersion" -ForegroundColor Green

    if (-not (Test-Path $pythonScript)) {
        Write-Host "❌ Python-скрипт не найден: $pythonScript" -ForegroundColor Red
        throw "Python script not found"
    }

    # ============================================================
    # Интерактивный ввод пути (если аргументы не пришли)
    # ============================================================
    if ($cleanPaths.Count -eq 0) {
        Write-Host ""
        Write-Host "============================================================" -ForegroundColor Cyan
        Write-Host "🖨️  КОНВЕРТЕР ДОКУМЕНТОВ  (PDF / Markdown)" -ForegroundColor Cyan
        Write-Host "============================================================" -ForegroundColor Cyan
        Write-Host ""
        Write-Host "ℹ️  Аргументы не получены." -ForegroundColor DarkYellow
        Write-Host "   Если вы запускали через SendTo — добавьте %* в ярлык." -ForegroundColor DarkYellow
        Write-Host ""
        $userPath = Read-Host "📂 Введите путь к папке или файлу (Enter для текущей папки)"
        if (-not $userPath) { $userPath = "." }
        $cleanPaths = @("$userPath".Trim('"').Trim("'"))
    }

    # Проверка существования + отчёт
    $validPaths = @()
    foreach ($p in $cleanPaths) {
        if (Test-Path $p) {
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
    $listFile = [System.IO.Path]::GetTempFileName() + ".txt"
    # sensitive-end
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllLines($listFile, $validPaths, $utf8NoBom)

    # ============================================================
    # Аргументы Python
    # ============================================================
    $pyArgs = @($pythonScript, "--filelist", $listFile)

    if ($Mode -and $Mode -in @('word', 'pdf', 'md')) {
        $pyArgs += @("--mode", $Mode)
    }
    if ($WordMode -and $WordMode -in @('normal','scan','safe-flatten','safe-asis','safe-transparent')) {
        $pyArgs += @("--word-mode", $WordMode)
    }
    if ($Dpi -gt 0)     { $pyArgs += @("--dpi", "$Dpi") }
    if ($Quality -gt 0) { $pyArgs += @("--quality", "$Quality") }
    if ($Grayscale)     { $pyArgs += "--grayscale" }
    if ($OcrLang)       { $pyArgs += @("--ocr-lang", $OcrLang) }
    if ($OcrEngine -and $OcrEngine -in @('tesseract','easyocr','paddleocr')) {
        $pyArgs += @("--ocr-engine", $OcrEngine)
    }
    if ($Auto)          { $pyArgs += "--auto" }

    Write-Host ""
    Write-Host "🚀 Запуск конвертера..." -ForegroundColor Cyan
    Write-Host ""

    # ============================================================
    # Запуск Python
    # ============================================================
    try {
        $env:PYTHONIOENCODING = "utf-8"
        $env:PYTHONUTF8 = "1"

        & $pythonCmd @pyArgs
        $exitCode = $LASTEXITCODE

        if ($exitCode -ne 0) {
            Write-Host ""
            Write-Host "⚠️  Конвертер завершился с кодом: $exitCode" -ForegroundColor Yellow
        } else {
            Write-Host ""
            Write-Host "✅ Конвертер завершил работу успешно." -ForegroundColor Green
        }
    } catch {
        Write-Host ""
        Write-Host "❌ Ошибка при запуске Python-скрипта:" -ForegroundColor Red
        Write-Host "   $_" -ForegroundColor Red
    }

    # Уборка
    Start-Sleep -Milliseconds 500
    if (Test-Path $listFile) {
        Remove-Item $listFile -Force -ErrorAction SilentlyContinue
    }

} catch {
    Write-Host ""
    Write-Host "❌ Ошибка в лаунчере:" -ForegroundColor Red
    Write-Host "   $_" -ForegroundColor Red
    Write-Host ""
    Write-Host "Стек:" -ForegroundColor DarkGray
    Write-Host "   $($_.ScriptStackTrace)" -ForegroundColor DarkGray
} finally {
    Write-Host ""
    Write-Host "Нажмите Enter для выхода..." -ForegroundColor Cyan
    try { $null = Read-Host } catch {}
}