# Build AAVA for Windows (PyInstaller onedir + Inno Setup installer).
# Usage (from the repository root, in PowerShell):
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1
#   powershell -ExecutionPolicy Bypass -File installer\build.ps1 -SkipInstaller
param(
    [switch]$SkipInstaller,
    [switch]$SkipTests
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'Create the virtual environment first: py -3.11 -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt' }

if (-not $SkipTests) {
    Write-Host '== Running automated tests =='
    & $py -X utf8 -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed; build aborted.' }
}

Write-Host '== Reading version =='
$version = (& $py -c "import sys; sys.path.insert(0, '.'); import aava; print(aava.__version__)").Trim()
if (-not $version) { throw 'Could not read aava.__version__' }

Write-Host '== Generating icons =='
& $py scripts\generate_icon.py
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed.' }

Write-Host '== Building AAVA.exe with PyInstaller =='
& $py -m PyInstaller --noconfirm --clean installer\aava.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

$exe = Join-Path $root 'dist\AAVA\AAVA.exe'
if (-not (Test-Path $exe)) { throw "Missing build output: $exe" }
Write-Host "Built: $exe"

if (-not $SkipInstaller) {
    $isccCandidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
        "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 7\ISCC.exe",
        "${env:LOCALAPPDATA}\Programs\Inno Setup 7\ISCC.exe"
    )
    $iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) { Write-Warning 'Inno Setup (ISCC.exe) not found; skipping installer. Install Inno Setup 6 and rerun.'; exit 0 }
    Write-Host '== Building installer with Inno Setup =='
    & $iscc 'installer\AAVA.iss'
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup build failed.' }
    Write-Host "Installer: $root\installer\output\AAVA-Setup-$version.exe"
}
