param(
    [switch]$Remove,
    [switch]$Exe
)
$ErrorActionPreference = 'Stop'
$sendTo = [Environment]::GetFolderPath('SendTo', 'DoNotVerify')
if (-not $sendTo) { throw 'SendTo folder not found.' }
$link = Join-Path $sendTo 'Converter Unified.lnk'
if ($Remove) {
    if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link }
    Write-Host 'Пункт конвертера удалён из меню «Отправить».'
    return
}

$exePath = Join-Path $PSScriptRoot 'ConverterUnified.exe'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$script = Join-Path $PSScriptRoot 'converter_unified.py'

if ($Exe -or (!(Test-Path -LiteralPath $python -PathType Leaf) -and (Test-Path -LiteralPath $exePath -PathType Leaf))) {
    if (!(Test-Path -LiteralPath $exePath -PathType Leaf)) { throw "Не найден $exePath" }
    $targetPath = $exePath
    $arguments = ''
} else {
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Сначала запустите setup.cmd или положите ConverterUnified.exe рядом.' }
    if (!(Test-Path -LiteralPath $script -PathType Leaf)) { throw "Не найден $script" }
    $targetPath = $python
    $arguments = '"' + $script + '"'
}

[IO.Directory]::CreateDirectory($sendTo) | Out-Null
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = $targetPath
$shortcut.Arguments = $arguments
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.Description = 'Обработать выбранные файлы и папки'
$shortcut.Save()
Write-Host 'Готово: выделите файлы и папки → Отправить → Converter Unified.'
