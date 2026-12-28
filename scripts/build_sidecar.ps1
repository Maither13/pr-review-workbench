<#
.SYNOPSIS
  Build the standalone FastAPI sidecar executable for Tauri v2 desktop packaging.
.EXAMPLE
  .\scripts\build_sidecar.ps1
  .\scripts\build_sidecar.ps1 -PythonExe "C:\Path\To\python.exe"
#>
param(
    [string]$PythonExe = "",
    [string]$TargetTriple = "x86_64-pc-windows-msvc",
    [string]$ExtraPythonPath = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot "backend"
$PylibsDir = Join-Path $BackendDir ".pylibs"
$BinariesDir = Join-Path $ProjectRoot "frontend\src-tauri\binaries"
$OutExe = Join-Path $BinariesDir "pr-review-backend-$TargetTriple.exe"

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

$BuiltExe = Join-Path $DistDir "pr-review-backend.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "Expected sidecar binary not found: $BuiltExe"
}

New-Item -ItemType Directory -Path $BinariesDir -Force | Out-Null
Copy-Item -LiteralPath $BuiltExe -Destination $OutExe -Force
$sizeMb = [Math]::Round((Get-Item $OutExe).Length / 1MB, 2)
Write-Host "[build_sidecar] Ready: $OutExe ($sizeMb MB)"
