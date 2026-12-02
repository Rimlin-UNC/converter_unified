$ErrorActionPreference = 'Stop'
$root = $env:GITHUB_WORKSPACE
$python = Join-Path $root '.venv\Scripts\python.exe'
python -m venv --system-site-packages "$root\.venv"
if ($LASTEXITCODE) { throw 'venv failed' }
$link = Join-Path ([Environment]::GetFolderPath('SendTo', 'DoNotVerify')) 'Конвертер документов (Converter Unified).lnk'
try {
    & "$root\sendto.ps1"
    $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    if ($sc.TargetPath -ne $python -or $sc.WorkingDirectory -ne $root) { throw 'Wrong shortcut target' }
    $base = Join-Path $env:RUNNER_TEMP 'Меню [1]'
    $a = New-Item -Type Directory -Path "$base\A\Nested" -Force
    $b = New-Item -Type Directory -Path "$base\B" -Force
    $one = "$base\One & Two.txt"
    $inside = (Join-Path $a.FullName Inside.txt)
    $other = (Join-Path $b.FullName Other.txt)
    foreach ($path in $one,$inside,$other) { 'source' | Set-Content -LiteralPath $path }
    foreach ($selection in @(,@($one); ,@((Join-Path $base 'A'), $b.FullName, $one, $inside))) {
        $info = New-Object Diagnostics.ProcessStartInfo
        $info.FileName = $sc.TargetPath
        $info.WorkingDirectory = $sc.WorkingDirectory
        $info.UseShellExecute = $false
        $info.Arguments = $sc.Arguments + ' --auto --mode md ' + (($selection | ForEach-Object { '"' + $_ + '"' }) -join ' ')
        $proc = [Diagnostics.Process]::Start($info)
        if (!$proc.WaitForExit(90000) -or $proc.ExitCode -ne 0) { throw 'Conversion failed' }
    }
    foreach ($path in $one,$inside,$other) {
        if (!(Test-Path -LiteralPath ([IO.Path]::ChangeExtension($path,'md')))) { throw "Missing output for $path" }
    }
} catch {
    Write-Host "::error::$($_.Exception.Message) ($($_.InvocationInfo.ScriptLineNumber))"
    throw
} finally { & "$root\sendto.ps1" -Remove }
if (Test-Path -LiteralPath $link) { throw 'Shortcut not removed' }
