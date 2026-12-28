<#
.SYNOPSIS
    Packages the MediaForge Companion Manifest V3 browser extension into a ZIP archive.
.PARAMETER OutputPath
    Destination path for the ZIP archive (defaults to dist/MediaForge-Companion-Extension.zip).
#>
[CmdletBinding()]
param(
    [string]$OutputPath = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$CompanionDir = Join-Path $Root "companion"
$ManifestPath = Join-Path $CompanionDir "manifest.json"

if (-not (Test-Path $ManifestPath)) {
    throw "Companion manifest not found at $ManifestPath"
}

if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $DistRoot = Join-Path $Root "dist"
    New-Item -ItemType Directory -Path $DistRoot -Force | Out-Null
    $OutputPath = Join-Path $DistRoot "MediaForge-Companion-Extension.zip"
}
else {
    $ParentDir = Split-Path -Parent $OutputPath
    if ($ParentDir -and -not (Test-Path $ParentDir)) {
        New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null
    }
}

if (Test-Path $OutputPath) {
    Remove-Item -LiteralPath $OutputPath -Force
}

Write-Host "==> Packaging MediaForge Companion from $CompanionDir..." -ForegroundColor Cyan

# Package contents with manifest.json at archive root (required for Chrome/Firefox packaging)
$Items = Get-ChildItem -LiteralPath $CompanionDir -Exclude "README.md"
Compress-Archive -Path $Items.FullName -DestinationPath $OutputPath -CompressionLevel Optimal

Write-Host "Companion extension packaged: $OutputPath" -ForegroundColor Green
