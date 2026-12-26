<#
.SYNOPSIS
    Downloads latest yt-dlp.exe and FFmpeg essentials (ffmpeg.exe, ffprobe.exe) into local bin/.
.DESCRIPTION
    Helper script for local development and CI builds. Binaries are gitignored and never committed.
.PARAMETER Force
    Overwrite existing binaries in bin/ even if already present.
.PARAMETER TargetDir
    Target directory for downloaded executables. Defaults to <repo_root>\bin.
#>
[CmdletBinding()]
param(
    [switch]$Force,
    [string]$TargetDir = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
if ([string]::IsNullOrWhiteSpace($TargetDir)) {
    $TargetDir = Join-Path $RepoRoot "bin"
}
New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null

$YtDlpUrl = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"
$FfmpegZipUrl = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

$YtDlpDest = Join-Path $TargetDir "yt-dlp.exe"
$FfmpegDest = Join-Path $TargetDir "ffmpeg.exe"
$FfprobeDest = Join-Path $TargetDir "ffprobe.exe"

# --- 1. yt-dlp.exe ---
$DownloadHeaders = @{ "User-Agent" = "MediaForge-Build/2.0" }
if (-not [string]::IsNullOrWhiteSpace($env:GITHUB_TOKEN)) {
    $DownloadHeaders["Authorization"] = "Bearer $env:GITHUB_TOKEN"
}

if ($Force -or -not (Test-Path $YtDlpDest)) {
    Write-Host "[fetch_binaries] Downloading latest yt-dlp.exe..."
    $TempYtDlp = "$YtDlpDest.download"
    try {
        Invoke-WebRequest -Uri $YtDlpUrl -Headers $DownloadHeaders -OutFile $TempYtDlp -UseBasicParsing
        Move-Item -Path $TempYtDlp -Destination $YtDlpDest -Force
    } finally {
        if (Test-Path $TempYtDlp) { Remove-Item $TempYtDlp -Force -ErrorAction SilentlyContinue }
    }
} else {
    Write-Host "[fetch_binaries] yt-dlp.exe already exists (use -Force to update)."
}

# --- 2. ffmpeg.exe & ffprobe.exe (gyan.dev essentials) ---
if ($Force -or -not (Test-Path $FfmpegDest) -or -not (Test-Path $FfprobeDest)) {
    Write-Host "[fetch_binaries] Downloading FFmpeg release essentials..."
    $TempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("mf_ffmpeg_" + [Guid]::NewGuid().ToString("N"))
    $ZipPath = Join-Path $TempRoot "ffmpeg-essentials.zip"
    $ExtractDir = Join-Path $TempRoot "extracted"
    New-Item -ItemType Directory -Path $ExtractDir -Force | Out-Null

    try {
        Invoke-WebRequest -Uri $FfmpegZipUrl -OutFile $ZipPath -UseBasicParsing
        Write-Host "[fetch_binaries] Extracting ffmpeg.exe and ffprobe.exe..."
        Expand-Archive -Path $ZipPath -DestinationPath $ExtractDir -Force

        $FoundFfmpeg = Get-ChildItem -Path $ExtractDir -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
        $FoundFfprobe = Get-ChildItem -Path $ExtractDir -Recurse -Filter "ffprobe.exe" | Select-Object -First 1

        if (-not $FoundFfmpeg) {
            throw "ffmpeg.exe not found inside downloaded archive."
        }
        Copy-Item -Path $FoundFfmpeg.FullName -Destination $FfmpegDest -Force

        if ($FoundFfprobe) {
            Copy-Item -Path $FoundFfprobe.FullName -Destination $FfprobeDest -Force
        }
    } finally {
        if (Test-Path $TempRoot) { Remove-Item -Path $TempRoot -Recurse -Force -ErrorAction SilentlyContinue }
    }
} else {
    Write-Host "[fetch_binaries] ffmpeg.exe and ffprobe.exe already exist (use -Force to update)."
}

# --- 3. Verification ---
Write-Host "[fetch_binaries] Verifying binaries in $TargetDir..."
$YtVer = (& $YtDlpDest --version) | Select-Object -First 1
$FfVer = (& $FfmpegDest -version) | Select-Object -First 1
Write-Host "  yt-dlp : $YtVer"
Write-Host "  ffmpeg : $FfVer"
if (Test-Path $FfprobeDest) {
    $FpVer = (& $FfprobeDest -version) | Select-Object -First 1
    Write-Host "  ffprobe: $FpVer"
}
Write-Host "[fetch_binaries] Done."
