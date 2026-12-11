<#
.SYNOPSIS
    Подпись Authenticode (signtool) для файлов Converter Unified.
    Сертификат берётся ТОЛЬКО из переменных окружения — пароли и файлы сертификатов
    никогда не хранятся в репозитории и не передаются в командной строке логов.

    Коды выхода:
      0 — файлы подписаны;
      2 — подпись пропущена (сертификат не настроен; только без -Required).

.EXAMPLE
    $env:CONVERTER_SIGN_THUMBPRINT = "ABC123..."   # сертификат в хранилище CurrentUser\My
    .\scripts\sign.ps1 -Paths dist\installer\*.msi -Required

.EXAMPLE
    $env:CONVERTER_SIGN_PFX = "C:\secure\cert.pfx"
    $env:CONVERTER_SIGN_PFX_PASSWORD = "..."       # только из защищённого хранилища секретов CI
    .\scripts\sign.ps1 -Paths dist\app.exe,dist\pdfium.dll
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string[]]$Paths,
    [string]$Thumbprint = $env:CONVERTER_SIGN_THUMBPRINT,
    [string]$PfxPath = $env:CONVERTER_SIGN_PFX,
    [string]$PfxPassword = $env:CONVERTER_SIGN_PFX_PASSWORD,
    [string]$Description = "Converter Unified",
    [string]$DescriptionUrl = "https://github.com/Rimlin-UNC/converter_unified",
    [string]$TimestampUrl = "http://timestamp.digicert.com",
    [switch]$Required
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

function Resolve-SignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $kitsRoot = Join-Path ${env:ProgramFiles(x86)} "Windows Kits\10\bin"
    if (Test-Path -LiteralPath $kitsRoot) {
        $candidates = Get-ChildItem -LiteralPath $kitsRoot -Directory -Filter "10.*" -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending
        foreach ($dir in $candidates) {
            $tool = Join-Path $dir.FullName "x64\signtool.exe"
            if (Test-Path -LiteralPath $tool) { return $tool }
        }
    }
    return $null
}

$hasCert = -not [string]::IsNullOrWhiteSpace($Thumbprint) -or -not [string]::IsNullOrWhiteSpace($PfxPath)
if (-not $hasCert) {
    $msg = "Сертификат подписи не настроен (CONVERTER_SIGN_THUMBPRINT или CONVERTER_SIGN_PFX). Подпись пропущена."
    if ($Required) {
        throw "$msg Для выпуска обязательно настройте сертификат (см. installer/README.md)."
    }
    Write-Warning $msg
    exit 2
}

$signtool = Resolve-SignTool
if (-not $signtool) {
    throw "signtool.exe не найден. Установите Windows SDK (Sign Tool for Windows)."
}

# Сборка файлов (поддерживаются маски)
$resolved = @()
foreach ($p in $Paths) {
    $items = Get-Item -Path $p -ErrorAction SilentlyContinue
    foreach ($item in $items) { $resolved += $item.FullName }
}
if ($resolved.Count -eq 0) {
    throw "sign.ps1: не найдено ни одного файла для подписи: $($Paths -join ', ')"
}

# Аргументы сертификата (пароль не попадает в логи: передаётся аргументом без эха)
$certArgSets = @()
if (-not [string]::IsNullOrWhiteSpace($PfxPath)) {
    if (-not (Test-Path -LiteralPath $PfxPath)) { throw "PFX-сертификат не найден: $PfxPath" }
    $one = @("/f", $PfxPath)
    if (-not [string]::IsNullOrWhiteSpace($PfxPassword)) {
        $one += @("/p", $PfxPassword)
    }
    $certArgSets = @($one)
} else {
    # Отпечаток ищем в LocalMachine\My, затем в CurrentUser\My (сертификат Заказчика может быть в любом).
    $certArgSets = @(
        @("/sha1", $Thumbprint, "/sm"),
        @("/sha1", $Thumbprint, "/s", "My")
    )
}

foreach ($file in $resolved) {
    Write-Host "Подпись: $file" -ForegroundColor Cyan
    $signed = $false
    foreach ($certArgs in $certArgSets) {
        $signArgs = @(
            "sign",
            "/fd", "SHA256",
            "/td", "SHA256",
            "/tr", $TimestampUrl,
            "/d", $Description,
            "/du", $DescriptionUrl
        ) + $certArgs + @($file)
        & $signtool @signArgs
        if ($LASTEXITCODE -eq 0) { $signed = $true; break }
        Write-Host "signtool (хранилище $($certArgs -join ' ')): код $LASTEXITCODE — пробую следующее хранилище." -ForegroundColor Yellow
    }
    if (-not $signed) {
        throw "signtool sign завершился с ошибкой во всех хранилищах: $file (отпечаток $($Thumbprint.Substring(0, [Math]::Min(8, $Thumbprint.Length)))...)"
    }
    & $signtool verify /pa /all $file
    if ($LASTEXITCODE -ne 0) {
        throw "signtool verify /pa не прошёл: $file"
    }
}

Write-Host "Подписано файлов: $($resolved.Count)" -ForegroundColor Green
exit 0
