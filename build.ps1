<#
.SYNOPSIS
    Builds MediaForge v2 portable Windows bundle via PyInstaller (--onedir --noconsole).
.PARAMETER Zip
    Create a release ZIP archive in dist/ (MediaForge-v<version>-Windows-x64-Portable.zip).
.PARAMETER Companion
    Also package the Manifest V3 companion extension into dist/MediaForge-Companion-Extension.zip.
.PARAMETER Version
    Override release version string for the ZIP filename (defaults to __version__ in src/mediaforge/__init__.py).
#>
[CmdletBinding()]
param(
    [switch]$Zip,
    [switch]$Companion,
    [string]$Version = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Root = $PSScriptRoot
$VenvPython = Join-Path $Root "venv\Scripts\python.exe"
if (Test-Path $VenvPython) {
    $Python = $VenvPython
}
else {
    $PythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $PythonCmd) {
        throw "Python executable not found (checked $VenvPython and PATH)."
    }
    $Python = $PythonCmd.Source
}

if ([string]::IsNullOrWhiteSpace($Version)) {
    $InitPy = Join-Path $Root "src\mediaforge\__init__.py"
    $Match = Select-String -Path $InitPy -Pattern '__version__\s*=\s*"([^"]+)"' | Select-Object -First 1
    $Version = if ($Match) { $Match.Matches[0].Groups[1].Value } else { "2.0.0" }
}

$SpecFile = Join-Path $Root "MediaForge.spec"
$BuildDir = Join-Path $Root "build"
$DistRoot = Join-Path $Root "dist"
$DistDir = Join-Path $DistRoot "MediaForge-Portable-x64"
$BinSrc = Join-Path $Root "bin"
$BinDst = Join-Path $DistDir "bin"

Write-Host "==> Cleaning previous build outputs..." -ForegroundColor Cyan
if (Test-Path $BuildDir) { Remove-Item -LiteralPath $BuildDir -Recurse -Force }
if (Test-Path $DistDir) { Remove-Item -LiteralPath $DistDir -Recurse -Force }

Write-Host "==> Running PyInstaller ($SpecFile) with $Python..." -ForegroundColor Cyan
Push-Location $Root
try {
    & $Python -m PyInstaller --noconfirm --clean $SpecFile
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller exited with code $LASTEXITCODE"
    }
}
finally {
    Pop-Location
}

$ExePath = Join-Path $DistDir "MediaForge.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected executable not found at $ExePath"
}

Write-Host "==> Bundling external binaries into $BinDst..." -ForegroundColor Cyan
New-Item -ItemType Directory -Path $BinDst -Force | Out-Null
foreach ($binName in @("yt-dlp.exe", "ffmpeg.exe", "ffprobe.exe")) {
    $srcFile = Join-Path $BinSrc $binName
    if (Test-Path $srcFile) {
        Copy-Item -LiteralPath $srcFile -Destination (Join-Path $BinDst $binName) -Force
        Write-Host "    Copied $binName"
    }
    elseif ($binName -ne "ffprobe.exe") {
        Write-Warning "Required binary missing from bin/: $binName (run scripts\fetch_binaries.ps1)"
    }
}

Write-Host "==> Enabling portable mode marker & copying licenses..." -ForegroundColor Cyan
New-Item -ItemType File -Path (Join-Path $DistDir ".portable") -Force | Out-Null
foreach ($doc in @("LICENSE", "THIRD_PARTY_LICENSES.txt")) {
    $docSrc = Join-Path $Root $doc
    if (Test-Path $docSrc) {
        Copy-Item -LiteralPath $docSrc -Destination (Join-Path $DistDir $doc) -Force
    }
}

$ZipPath = ""
if ($Zip) {
    $ZipName = "MediaForge-v$Version-Windows-x64-Portable.zip"
    $ZipPath = Join-Path $DistRoot $ZipName
    if (Test-Path $ZipPath) { Remove-Item -LiteralPath $ZipPath -Force }
    Write-Host "==> Creating portable archive $ZipPath..." -ForegroundColor Cyan
    Compress-Archive -Path $DistDir -DestinationPath $ZipPath -CompressionLevel Optimal
}

$CompanionZipPath = ""
if ($Companion) {
    $CompanionScript = Join-Path $Root "scripts\build_companion.ps1"
    if (-not (Test-Path $CompanionScript)) {
        throw "Companion build script not found at $CompanionScript"
    }
    $CompanionZipPath = Join-Path $DistRoot "MediaForge-Companion-Extension.zip"
    & $CompanionScript -OutputPath $CompanionZipPath
}

$ver = (Get-Item $ExePath).VersionInfo
Write-Host ""
Write-Host "Build succeeded!" -ForegroundColor Green
Write-Host "  Executable      : $ExePath"
Write-Host "  FileDescription : $($ver.FileDescription)"
Write-Host "  ProductName     : $($ver.ProductName)"
Write-Host "  FileVersion     : $($ver.FileVersion)"
if ($ZipPath) {
    Write-Host "  Archive         : $ZipPath"
}
if ($CompanionZipPath) {
    Write-Host "  Companion       : $CompanionZipPath"
}
