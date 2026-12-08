# Builds dist\Jarvis\Jarvis.exe (PyInstaller, --onedir) from jarvis.spec.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

& $py -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) { & $py -m pip install pyinstaller }

& $py -m PyInstaller jarvis.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

$exe = Join-Path $PSScriptRoot "dist\Jarvis\Jarvis.exe"
Write-Host "Built: $exe"
& $exe --check-plugins
