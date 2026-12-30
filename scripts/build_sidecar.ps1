<#
.SYNOPSIS
  Build the PyInstaller --onedir FastAPI sidecar bundle for Tauri v2 desktop packaging.
.EXAMPLE
  .\scripts\build_sidecar.ps1
  .\scripts\build_sidecar.ps1 -PythonExe "C:\Path\To\python.exe" -ExtraPythonPath "C:\Path\To\pyinstaller_libs"
#>
param(
    [string]$PythonExe = "",
    [string]$ExtraPythonPath = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot "backend"
$PylibsDir = Join-Path $BackendDir ".pylibs"
$SidecarRoot = Join-Path $ProjectRoot "frontend\src-tauri\sidecar"
$OutDir = Join-Path $SidecarRoot "pr-review-backend"

if (-not $PythonExe) {
    $candidates = @(
        (Join-Path $BackendDir ".venv\Scripts\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
        "python"
    )
    foreach ($c in $candidates) {
        if ($c -eq "python" -or (Test-Path $c)) {
            $PythonExe = $c
            break
        }
    }
}

$pyPaths = @($BackendDir)
if (Test-Path $PylibsDir) {
    $pyPaths += @(
        $PylibsDir,
        (Join-Path $PylibsDir "win32"),
        (Join-Path $PylibsDir "win32\lib"),
        (Join-Path $PylibsDir "Pythonwin")
    ) | Where-Object { Test-Path $_ }
}
if ($ExtraPythonPath) {
    $pyPaths += $ExtraPythonPath
}
if ($env:PYTHONPATH) {
    $pyPaths += $env:PYTHONPATH
}
$env:PYTHONPATH = ($pyPaths -join ";")

Write-Host "[build_sidecar] Python: $PythonExe"
& $PythonExe -m PyInstaller --version | Out-Null

$BuildRoot = Join-Path $env:TEMP "prwb_pyinstaller_build"
$DistDir = Join-Path $BuildRoot "dist"
$WorkDir = Join-Path $BuildRoot "work"

Push-Location $BackendDir
try {
    & $PythonExe -m PyInstaller `
        --clean `
        --noconfirm `
        --distpath $DistDir `
        --workpath $WorkDir `
        "pr-review-backend.spec"
} finally {
    Pop-Location
}

$BuiltDir = Join-Path $DistDir "pr-review-backend"
$BuiltExe = Join-Path $BuiltDir "pr-review-backend.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "Expected --onedir sidecar executable not found: $BuiltExe"
}

if (Test-Path $OutDir) {
    Remove-Item -LiteralPath $OutDir -Recurse -Force
}
New-Item -ItemType Directory -Path $SidecarRoot -Force | Out-Null
Copy-Item -LiteralPath $BuiltDir -Destination $OutDir -Recurse -Force

$totalBytes = (Get-ChildItem -LiteralPath $OutDir -Recurse -File | Measure-Object -Property Length -Sum).Sum
$sizeMb = [Math]::Round($totalBytes / 1MB, 2)
Write-Host "[build_sidecar] Ready (--onedir): $OutDir ($sizeMb MB total)"
