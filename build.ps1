$ErrorActionPreference = "Stop"

$ProjectName = "MediaForge"
$DistName = "$ProjectName-Portable-x64"
$DistDir = "dist\$DistName"

Write-Host "Cleaning up previous builds..."
if (Test-Path "build") { Remove-Item "build" -Recurse -Force }
if (Test-Path $DistDir) { Remove-Item $DistDir -Recurse -Force }

Write-Host "Building $ProjectName with PyInstaller..."
# We use --noconfirm to overwrite, --noconsole to hide cmd window, 
# --add-data to bundle resources, and --name to name the exe.
.\venv\Scripts\pyinstaller.exe --noconfirm --noconsole --name $ProjectName --add-data "resources;resources" --icon "resources\icons\app_icon.ico" app.py

Write-Host "Preparing Release Folder Structure..."
# PyInstaller outputs to dist/$ProjectName
# We want our portable structure to be dist/$DistName
Rename-Item -Path "dist\$ProjectName" -NewName $DistName

Write-Host "Copying Dependencies & Assets..."
# Create portable bins
New-Item -ItemType Directory -Path "$DistDir\bin" -Force | Out-Null
Copy-Item "bin\yt-dlp.exe" -Destination "$DistDir\bin\" -Force
Copy-Item "bin\ffmpeg.exe" -Destination "$DistDir\bin\" -Force
Copy-Item "bin\ffprobe.exe" -Destination "$DistDir\bin\" -Force -ErrorAction SilentlyContinue

# Create empty portable data folders
New-Item -ItemType Directory -Path "$DistDir\data" -Force | Out-Null
New-Item -ItemType Directory -Path "$DistDir\data\downloads" -Force | Out-Null

# Copy Documentation & Licenses
Copy-Item "README.txt" -Destination "$DistDir\" -Force
Copy-Item "THIRD_PARTY_LICENSES.txt" -Destination "$DistDir\" -Force

Write-Host "Build Complete! Portable release is ready at: $PWD\$DistDir"
