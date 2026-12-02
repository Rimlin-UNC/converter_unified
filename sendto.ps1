param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$sendTo = [Environment]::GetFolderPath('SendTo', 'DoNotVerify')
if (-not $sendTo) { throw 'SendTo folder not found.' }
$link = Join-Path $sendTo 'Конвертер документов (Converter Unified).lnk'
if ($Remove) {
    if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link }
    Write-Host 'Пункт конвертера удалён из меню «Отправить».'
    return
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$script = Join-Path $PSScriptRoot 'converter_unified.py'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Сначала запустите setup.cmd.' }
if (!(Test-Path -LiteralPath $script -PathType Leaf)) { throw "Не найден $script" }
[IO.Directory]::CreateDirectory($sendTo) | Out-Null
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = $python
$shortcut.Arguments = '"' + $script + '"'
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.Description = 'Обработать выбранные файлы и папки'
$shortcut.Save()
Write-Host 'Готово: выделите файлы и папки → Отправить → Конвертер документов.'
