# Builds dist\AutoTabSwitcher\ (GUI exe + native host exe + extension) with PyInstaller.
# Usage (from the project root):  powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

& $python scripts\generate_icons.py
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

& $python -m PyInstaller AutoTabSwitcher.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$dist = Join-Path $root "dist\AutoTabSwitcher"
$extensionTarget = Join-Path $dist "browser_extension"
if (Test-Path $extensionTarget) { Remove-Item $extensionTarget -Recurse -Force }
Copy-Item (Join-Path $root "browser_extension") $extensionTarget -Recurse

Write-Host ""
Write-Host "Build complete: $dist"
Write-Host "  AutoTabSwitcher.exe      - run this"
Write-Host "  AutoTabSwitcherHost.exe  - native messaging host (registered automatically on first run)"
Write-Host "  browser_extension\       - load this folder via chrome://extensions or edge://extensions"
