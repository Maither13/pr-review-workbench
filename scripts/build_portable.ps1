<#
.SYNOPSIS
  Build a zero-registry, self-contained Portable Windows folder & ZIP archive for PR Review Workbench.
  All backend data, encrypted settings, demo_repo and WebView2 cache stay inside the portable folder.
.EXAMPLE
  .\scripts\build_portable.ps1
  .\scripts\build_portable.ps1 -OutDir "E:\Apps\PR-Review-Workbench"
#>
param(
    [string]$Version = "0.3.0",
    [string]$OutDir = "",
    [string]$CargoTargetDir = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $ProjectRoot "frontend"
$SidecarSrc = Join-Path $FrontendDir "src-tauri\sidecar\pr-review-backend"

if (-not (Test-Path (Join-Path $SidecarSrc "pr-review-backend.exe"))) {
    throw "Missing --onedir sidecar at $SidecarSrc. Run .\scripts\build_sidecar.ps1 first."
}

if (-not $CargoTargetDir) {
    $CargoTargetDir = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $env:LOCALAPPDATA "prwb-tauri-target" }
}
$env:CARGO_TARGET_DIR = $CargoTargetDir

Push-Location $FrontendDir
try {
    pnpm tauri build --no-bundle
    if ($LASTEXITCODE -ne 0) {
        throw "pnpm tauri build --no-bundle failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

$BuiltExe = Join-Path $CargoTargetDir "release\pr-review-workbench.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "Expected Tauri release executable not found: $BuiltExe"
}

$ReleaseRoot = if ($OutDir) { $OutDir } else { Join-Path $ProjectRoot "release-portable" }
$AppDir = Join-Path $ReleaseRoot "PR-Review-Workbench-$Version-portable"
$ZipPath = Join-Path $ReleaseRoot "PR-Review-Workbench-$Version-win-x64-portable.zip"

if (Test-Path $AppDir) {
    Remove-Item -LiteralPath $AppDir -Recurse -Force
}
New-Item -ItemType Directory -Path (Join-Path $AppDir "sidecar") -Force | Out-Null

Copy-Item -LiteralPath $BuiltExe -Destination (Join-Path $AppDir "PR Review Workbench.exe") -Force
Copy-Item -LiteralPath $SidecarSrc -Destination (Join-Path $AppDir "sidecar\pr-review-backend") -Recurse -Force
Set-Content -LiteralPath (Join-Path $AppDir "portable.flag") -Value "portable=true" -Encoding Ascii

$readmeText = @"
PR Review Workbench v$Version (绿色便携版)
==========================================

1. 直接双击「PR Review Workbench.exe」即可使用，无需安装、不写 Windows 注册表。
2. 所有运行数据（SQLite 数据库、DPAPI 加密设置、WebView2 缓存、演示仓库与日志）均保存在本目录下的 data\ 与 evals\ 中，不污染 C 盘 AppData。
3. 移动位置：直接剪切整个文件夹到任意盘符即可。
4. 彻底卸载：关闭程序后直接删除整个文件夹，零残留。
"@
Set-Content -LiteralPath (Join-Path $AppDir "使用说明.txt") -Value $readmeText -Encoding UTF8

if (Test-Path $ZipPath) {
    Remove-Item -LiteralPath $ZipPath -Force
}
Compress-Archive -Path $AppDir -DestinationPath $ZipPath -CompressionLevel Optimal

$zipMb = [Math]::Round((Get-Item $ZipPath).Length / 1MB, 2)
Write-Host "[build_portable] Folder ready: $AppDir"
Write-Host "[build_portable] ZIP ready:    $ZipPath ($zipMb MB)"
