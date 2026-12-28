<#
.SYNOPSIS
    Packages the MediaForge Manifest V3 browser extension into a clean ZIP archive.
.PARAMETER Target
    Browser target: "chromium" (default, zero Chrome warnings), "firefox" (uses manifest.firefox.json), or "all".
.PARAMETER OutputPath
    Optional custom output path (valid when Target is "chromium" or "firefox").
#>
[CmdletBinding()]
param(
    [ValidateSet("chromium", "firefox", "all")]
    [string]$Target = "chromium",
    [string]$OutputPath = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$CompanionDir = Join-Path $Root "companion"
$DistRoot = Join-Path $Root "dist"
New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null

function Build-Package {
    param(
        [string]$BrowserTarget,
        [string]$DestinationZip
    )

    $ManifestSource = if ($BrowserTarget -eq "firefox") {
        Join-Path $CompanionDir "manifest.firefox.json"
    }
    else {
        Join-Path $CompanionDir "manifest.json"
    }

    if (-not (Test-Path $ManifestSource)) {
        throw "Manifest not found at $ManifestSource"
    }

    $ParentDir = Split-Path -Parent $DestinationZip
    if ($ParentDir -and -not (Test-Path $ParentDir)) {
        New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null
    }
    if (Test-Path $DestinationZip) {
        Remove-Item -LiteralPath $DestinationZip -Force
    }

    $StageDir = Join-Path ([System.IO.Path]::GetTempPath()) ("mf_companion_" + $BrowserTarget + "_" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $StageDir -Force | Out-Null
    try {
        foreach ($item in Get-ChildItem -LiteralPath $CompanionDir -Exclude "README.md", "manifest.json", "manifest.firefox.json") {
            Copy-Item -LiteralPath $item.FullName -Destination (Join-Path $StageDir $item.Name) -Recurse -Force
        }
        Copy-Item -LiteralPath $ManifestSource -Destination (Join-Path $StageDir "manifest.json") -Force

        Write-Host "==> Packaging MediaForge Companion ($BrowserTarget)..." -ForegroundColor Cyan
        $StageItems = Get-ChildItem -LiteralPath $StageDir
        Compress-Archive -Path $StageItems.FullName -DestinationPath $DestinationZip -CompressionLevel Optimal
        Write-Host "Companion extension packaged: $DestinationZip" -ForegroundColor Green
    }
    finally {
        if (Test-Path $StageDir) {
            Remove-Item -LiteralPath $StageDir -Recurse -Force
        }
    }
}

if ($Target -eq "all") {
    Build-Package -BrowserTarget "chromium" -DestinationZip (Join-Path $DistRoot "MediaForge-Companion-Extension.zip")
    Build-Package -BrowserTarget "firefox" -DestinationZip (Join-Path $DistRoot "MediaForge-Companion-Firefox.zip")
}
elseif ($Target -eq "firefox") {
    $Dest = if ([string]::IsNullOrWhiteSpace($OutputPath)) { Join-Path $DistRoot "MediaForge-Companion-Firefox.zip" } else { $OutputPath }
    Build-Package -BrowserTarget "firefox" -DestinationZip $Dest
}
else {
    $Dest = if ([string]::IsNullOrWhiteSpace($OutputPath)) { Join-Path $DistRoot "MediaForge-Companion-Extension.zip" } else { $OutputPath }
    Build-Package -BrowserTarget "chromium" -DestinationZip $Dest
}
