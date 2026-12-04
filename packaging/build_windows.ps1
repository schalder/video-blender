$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$Version = if ($env:VERSION) { $env:VERSION } else { "1.0.1" }
$Dist = Join-Path $Root "dist"
$Zip = Join-Path $Dist "Video-Blender-$Version-windows-x64.zip"
$ExeOut = Join-Path $Dist "Video-Blender-$Version-windows-x64.exe"

if (-not (Test-Path ".venv")) {
  py -3 -m venv .venv
}
& .\.venv\Scripts\Activate.ps1
pip install -q -r requirements.txt pyinstaller pywin32

# Fetch Windows static ffmpeg/ffprobe
New-Item -ItemType Directory -Force -Path "packaging\bin" | Out-Null
$tag = "b6.0"
$base = "https://github.com/eugeneware/ffmpeg-static/releases/download/$tag"
Invoke-WebRequest -Uri "$base/ffmpeg-win32-x64" -OutFile "packaging\bin\ffmpeg.exe"
Invoke-WebRequest -Uri "$base/ffprobe-win32-x64" -OutFile "packaging\bin\ffprobe.exe"

Remove-Item -Recurse -Force -ErrorAction SilentlyContinue build, "dist\Video Blender", "dist\Video Blender.exe"
pyinstaller --noconfirm packaging\VideoBlender.spec

$AppDir = Join-Path $Dist "Video Blender"
if (-not (Test-Path $AppDir)) { throw "Missing $AppDir" }

$BuiltExe = Join-Path $AppDir "Video Blender.exe"
if (-not (Test-Path $BuiltExe)) { throw "Missing $BuiltExe" }

@"
Video Blender $Version

1. Unzip this folder anywhere (or use the standalone .exe from the release).
2. Run "Video Blender.exe".
3. Activate with your license key from:
   https://flagbattle.powerkits.net/dashboard.html#/video-blender
"@ | Set-Content -Path (Join-Path $AppDir "Read Me.txt")

# Standalone downloadable .exe (copy of the folder launcher — ships with sibling files in the zip).
# For admin "exe" link we also publish a renamed top-level copy of the onedir entrypoint
# plus a full zip. Prefer the zip for reliability; also build a true onefile below.
Copy-Item -Force $BuiltExe $ExeOut

if (Test-Path $Zip) { Remove-Item $Zip }
Compress-Archive -Path $AppDir -DestinationPath $Zip

# True single-file EXE for the admin download button (frontend + ffmpeg embedded)
Write-Host "Building onefile EXE…"
$OneFileName = "Video-Blender-$Version-windows-x64"
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue "build\onefile", "dist\$OneFileName.exe"
$Frontend = Join-Path $Root "frontend"
$Ffmpeg = Join-Path $Root "packaging\bin\ffmpeg.exe"
$Ffprobe = Join-Path $Root "packaging\bin\ffprobe.exe"
pyinstaller --noconfirm --clean --windowed --onefile `
  --name $OneFileName `
  --paths $Root `
  --add-data "$Frontend;frontend" `
  --add-binary "$Ffmpeg;bin" `
  --add-binary "$Ffprobe;bin" `
  --hidden-import uvicorn.logging `
  --hidden-import uvicorn.loops.auto `
  --hidden-import uvicorn.protocols.http.auto `
  --hidden-import uvicorn.protocols.websockets.auto `
  --hidden-import uvicorn.lifespan.on `
  --hidden-import certifi `
  --hidden-import webview `
  --hidden-import webview.platforms.edgechromium `
  --hidden-import webview.platforms.winforms `
  desktop\run_app.py

$OneFile = Join-Path $Dist "$OneFileName.exe"
if (-not (Test-Path $OneFile)) { throw "Missing onefile $OneFile" }
# Prefer the onefile as the published .exe asset
Copy-Item -Force $OneFile $ExeOut

Write-Host "Built: $Zip"
Write-Host "Built: $ExeOut"
Get-Item $Zip, $ExeOut | Format-List FullName, Length
