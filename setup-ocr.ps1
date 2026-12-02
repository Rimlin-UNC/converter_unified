# Optional Windows OCR setup. Run from an elevated PowerShell if installing Tesseract.
$ErrorActionPreference = 'Stop'
$exe = (Get-Command tesseract.exe -ErrorAction SilentlyContinue).Source
$standard = Join-Path $env:ProgramFiles 'Tesseract-OCR\tesseract.exe'
if (-not $exe -and !(Test-Path -LiteralPath $standard)) {
    if (!(Get-Command choco.exe -ErrorAction SilentlyContinue)) { throw 'Install Tesseract OCR or Chocolatey first, then run this script again.' }
    choco install tesseract -y --no-progress
    if ($LASTEXITCODE -ne 0) { throw 'Tesseract installation failed' }
}
if (-not $exe) { $exe = $standard }
& $exe --version
if ($LASTEXITCODE -ne 0) { throw 'Tesseract is not executable' }
# Use private language data without modifying an existing tessdata installation.
$data = Join-Path $env:LOCALAPPDATA 'ConverterUnified\tessdata'
New-Item -ItemType Directory -Force -Path $data | Out-Null
foreach ($lang in 'rus','eng') {
    $file = Join-Path $data "$lang.traineddata"
    $url = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/87416418657359cb625c412a48b6e1d6d41c29bd/$lang.traineddata"
    Invoke-WebRequest -UseBasicParsing $url -OutFile "$file.tmp"
    Move-Item -Force -LiteralPath "$file.tmp" -Destination $file
}
$env:TESSDATA_PREFIX = $data
& $exe --list-langs
if ($LASTEXITCODE -ne 0) { throw 'Cannot load language data' }
