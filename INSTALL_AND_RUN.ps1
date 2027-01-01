$ErrorActionPreference = "Stop"
$Source = Split-Path -Parent $MyInvocation.MyCommand.Path
$App = Join-Path $Source "NEXUS.py"
$Python = "D:\Python\python.exe"
if (!(Test-Path $Python)) {
    $Command = Get-Command python -ErrorAction SilentlyContinue
    if (!$Command) { throw "Python 3.11+ is required." }
    $Python = $Command.Source
}
$Required = @(
    (Join-Path $Source "engines\CoordsFinder\bin\coordsfinder.exe"),
    (Join-Path $Source "engines\CloudFinder\cf.py"),
    (Join-Path $Source "engines\CloudFinder\clouds.png"),
    (Join-Path $Source "engines\SeedMapper\seedmapper_engine.py"),
    (Join-Path $Source "engines\SeedMapper\native\build\nexus_seedmapper.dll")
)
foreach ($File in $Required) {
    if (!(Test-Path $File)) { throw "Bundled engine file missing: $File" }
}
& $Python -c "import PySide6, requests, PIL, numpy, cv2" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing NEXUS dependencies..." -ForegroundColor Cyan
    & $Python -m pip install -r (Join-Path $Source "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
}
Set-Location $Source
& $Python $App
exit $LASTEXITCODE
