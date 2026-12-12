# scripts/build-windows.ps1 — локальная сборка Windows-релиза Converter Unified.
#
# Собирает облегчённый одиночный ConverterUnified.exe (--onefile) и
# быструю портативную сборку ConverterUnified-portable-windows-x64.zip (--onedir),
# прогоняет автотесты и smoke-тест готовых .exe, считает SHA256SUMS.txt.
#
# Примеры:
#   .\scripts\build-windows.ps1
#   .\scripts\build-windows.ps1 -Mode native             # только ~4 МБ C# .exe (без Python!)
#   .\scripts\build-windows.ps1 -Mode onefile            # только облегчённый Python ~36-45 МБ .exe
#   .\scripts\build-windows.ps1 -Mode onedir -SkipTests
#   .\scripts\build-windows.ps1 -Benchmark -SaveBaseline
#   .\scripts\build-windows.ps1 -Benchmark -PublishTag v6.9.17

param(
    [ValidateSet('all', 'native', 'onefile', 'onedir')]
    [string]$Mode = 'all',
    [switch]$InstallDeps,
    [switch]$IncludeExtras,
    [switch]$SkipPdfium,
    [switch]$SkipTests,
    [switch]$SkipSmoke,
    [switch]$Benchmark,
    [switch]$SaveBaseline,
    [string]$OutDir = 'release_out',
    [string]$PublishTag = ''
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root

try {
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    if ($IncludeExtras) {
        $env:CONVERTER_INCLUDE_EXTRAS = '1'
    } else {
        $env:CONVERTER_INCLUDE_EXTRAS = '0'
    }

    $needsPython = ($Mode -ne 'native') -or (-not $SkipTests) -or (-not $SkipSmoke) -or $Benchmark -or $InstallDeps
    $py = $null
    if ($needsPython) {
        $venvPy = Join-Path $root '.venv\Scripts\python.exe'
        if (Test-Path -LiteralPath $venvPy -PathType Leaf) {
            $py = $venvPy
        } else {
            $py = 'python'
        }

        Write-Host "Python: $py" -ForegroundColor Cyan
        & $py --version
        if ($LASTEXITCODE -ne 0) {
            if ($Mode -eq 'native') {
                Write-Host 'Python не найден — пропускаем Python-тесты и собираем только нативный C# .exe.' -ForegroundColor Yellow
                $py = $null
            } else {
                throw 'Python не найден. Для сборки без Python используйте -Mode native.'
            }
        }
    }

    if ($py -and $InstallDeps) {
        $requirementsFile = 'requirements-test.txt'
        if ($Mode -in @('all', 'onefile', 'onedir')) {
            $requirementsFile = 'requirements-build.txt'
        }
        & $py -m pip install -r $requirementsFile
        if ($LASTEXITCODE -ne 0) { throw "pip install $requirementsFile failed" }
        if ($IncludeExtras) {
            & $py -m pip install -r requirements-extra.txt
            if ($LASTEXITCODE -ne 0) { throw 'pip install requirements-extra failed' }
        }
        & $py -m pip check
        if ($LASTEXITCODE -ne 0) { throw 'pip check failed' }
    } elseif ($py -and ($Mode -in @('all', 'onefile', 'onedir'))) {
        & $py -c 'import PyInstaller' 2>$null
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'Устанавливаем PyInstaller...' -ForegroundColor Yellow
            & $py -m pip install 'pyinstaller>=6.10'
            if ($LASTEXITCODE -ne 0) { throw 'pip install pyinstaller failed' }
        }
    }

    if ($py -and (-not $SkipTests)) {
        Write-Host "`n[1/4] Автотесты (unittest)..." -ForegroundColor Cyan
        & $py -m unittest discover -s tests -v
        if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed' }
    }

    $outPath = Join-Path $root $OutDir
    New-Item -ItemType Directory -Force -Path $outPath | Out-Null

    if ($py -and $Benchmark) {
        Write-Host "`n[2/4] Бенчмарк OCR (CER / WER / мс на страницу)..." -ForegroundColor Cyan
        $benchJson = Join-Path $outPath 'ocr-benchmark-windows.json'
        $benchArgs = @('benchmarks/ocr_benchmark.py', '--save-json', $benchJson)
        $baselinePath = Join-Path $root 'benchmarks\baseline-windows.json'
        if ((Test-Path -LiteralPath $baselinePath) -and (-not $SaveBaseline)) {
            $benchArgs += @('--compare', $baselinePath)
        }
        & $py @benchArgs
        if ($LASTEXITCODE -ne 0) { throw 'OCR benchmark failed' }
        if ($SaveBaseline) {
            Copy-Item -LiteralPath $benchJson -Destination $baselinePath -Force
            Write-Host "Эталон сохранён: $baselinePath" -ForegroundColor Green
        }
    }

    if (($Mode -in @('all', 'native')) -and (-not $SkipSmoke)) {
        Write-Host "`nПроверка темы WinForms (C# 5)..." -ForegroundColor Cyan
        $cscCandidates = @(
            (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'),
            (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
        )
        $csc = $cscCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (-not $csc) { throw 'Компилятор C# для WinForms theme smoke test не найден.' }
        $themeExe = Join-Path $env:TEMP ('NativeThemeSmoke-' + [guid]::NewGuid().ToString('N') + '.exe')
        try {
            & $csc /nologo /langversion:5 /target:exe "/out:$themeExe" /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll (Join-Path $root 'native\RoundedControls.cs') (Join-Path $root 'tests\NativeThemeSmoke.cs')
            if ($LASTEXITCODE -ne 0) { throw 'WinForms theme smoke test compilation failed' }
            & $themeExe
            if ($LASTEXITCODE -ne 0) { throw 'WinForms theme smoke test failed' }
        } finally {
            Remove-Item -LiteralPath $themeExe -Force -ErrorAction SilentlyContinue
        }
    }

    Write-Host "`n[3/4] Генерация иконки и сборка ($Mode)..." -ForegroundColor Cyan
    if ($py) {
        & $py scripts/make_icon.py ConverterUnified.ico
        if ($LASTEXITCODE -ne 0) { throw 'make_icon failed' }
    }

    if ($Mode -in @('all', 'native')) {
        Write-Host "`n  -> Нативный C# (.NET 4.8) .exe..." -ForegroundColor Cyan
        $nativeArgs = @{ OutDir = $outPath; ExeName = 'ConverterUnified-native.exe' }
        if ($SkipPdfium) { $nativeArgs['SkipPdfium'] = $true }
        & (Join-Path $root 'native\build-native.ps1') @nativeArgs
        if ($LASTEXITCODE -ne 0) { throw 'Native C# build failed' }
        if ($py -and (-not $SkipSmoke) -and (-not $SkipPdfium)) {
            & $py tests/smoke_exe.py (Join-Path $outPath 'ConverterUnified-native.exe')
            if ($LASTEXITCODE -ne 0) { throw 'Smoke test native failed' }
        }
    }

    if ($Mode -in @('all', 'onefile')) {
        $env:CONVERTER_BUILD_MODE = 'onefile'
        & $py -m PyInstaller --clean --noconfirm --distpath dist_onefile --workpath build_onefile converter_unified.spec
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller onefile failed' }
        if (-not $SkipSmoke) {
            & $py tests/smoke_exe.py dist_onefile/ConverterUnified.exe
            if ($LASTEXITCODE -ne 0) { throw 'Smoke test onefile failed' }
        }
        Copy-Item -LiteralPath 'dist_onefile\ConverterUnified.exe' -Destination $outPath -Force
    }

    if ($Mode -in @('all', 'onedir')) {
        $env:CONVERTER_BUILD_MODE = 'onedir'
        & $py -m PyInstaller --clean --noconfirm --distpath dist_onedir --workpath build_onedir converter_unified.spec
        if ($LASTEXITCODE -ne 0) { throw 'PyInstaller onedir failed' }
        if (-not $SkipSmoke) {
            & $py tests/smoke_exe.py dist_onedir/ConverterUnified/ConverterUnified.exe
            if ($LASTEXITCODE -ne 0) { throw 'Smoke test onedir failed' }
        }
        $portableDir = Join-Path $root 'dist_onedir\ConverterUnified'
        foreach ($f in 'setup-ocr.ps1','sendto.ps1','install-sendto.cmd','remove-sendto.cmd','README.md','LICENSE') {
            Copy-Item -LiteralPath (Join-Path $root $f) -Destination $portableDir -Force
        }
        $zipDest = Join-Path $outPath 'ConverterUnified-portable-windows-x64.zip'
        if (Test-Path -LiteralPath $zipDest) { Remove-Item -LiteralPath $zipDest -Force }
        Compress-Archive -Path $portableDir -DestinationPath $zipDest -Force
    }

    if (($Mode -eq 'all') -and (-not $SkipSmoke) -and (-not $SkipPdfium)) {
        Write-Host "`nСемантическая проверка Python/native CLI..." -ForegroundColor Cyan
        & $py tests/cli_parity.py (Join-Path $root 'dist_onefile\ConverterUnified.exe') (Join-Path $outPath 'ConverterUnified-native.exe')
        if ($LASTEXITCODE -ne 0) { throw 'Python/native CLI parity failed' }
    }

    Copy-Item -LiteralPath (Join-Path $root 'setup-ocr.ps1') -Destination $outPath -Force

    Write-Host "`n[4/4] Контрольные суммы SHA-256..." -ForegroundColor Cyan
    $sumFile = Join-Path $outPath 'SHA256SUMS.txt'
    if (Test-Path -LiteralPath $sumFile) { Remove-Item -LiteralPath $sumFile -Force }
    Get-ChildItem -LiteralPath $outPath -File | Sort-Object Name | ForEach-Object {
        $h = (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash.ToLower()
        "$h  $($_.Name)"
    } | Set-Content -LiteralPath $sumFile -Encoding ascii

    Get-ChildItem -LiteralPath $outPath -File | Format-Table Name, @{Label='MB';Expression={[math]::Round($_.Length/1MB,1)}} -AutoSize
    Get-Content -LiteralPath $sumFile

    if ($PublishTag) {
        Write-Host "`nПубликация в GitHub Release $PublishTag..." -ForegroundColor Cyan
        $assets = (Get-ChildItem -LiteralPath $outPath -File | Select-Object -ExpandProperty FullName)
        $exists = $false
        try {
            gh release view $PublishTag *> $null
            if ($LASTEXITCODE -eq 0) { $exists = $true }
        } catch {}
        if ($exists) {
            & gh release upload $PublishTag @assets --clobber
        } else {
            & gh release create $PublishTag --title "Converter Unified $PublishTag" --generate-notes @assets
        }
        if ($LASTEXITCODE -ne 0) { throw 'gh release failed' }
    }

    Write-Host "`nГотово! Артефакты в: $outPath" -ForegroundColor Green
} finally {
    Pop-Location
}
