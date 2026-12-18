param(
    [switch]$RebuildWeb
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $ProjectRoot "frontend"
$BackendDir = Join-Path $ProjectRoot "backend"
$BundleDir = Join-Path $ProjectRoot "hf_space_bundle"

Write-Host "=== BORU -> Hugging Face Spaces (Free Gradio SDK + FastAPI) Packager ===" -ForegroundColor Cyan

if ($RebuildWeb -or -not (Test-Path (Join-Path $FrontendDir "dist\index.html"))) {
    Write-Host "[1/4] Building Expo Mobile Web PWA (frontend/dist)..." -ForegroundColor Yellow
    Push-Location $FrontendDir
    try {
        $env:EXPO_NO_TELEMETRY = "1"
        $env:EXPO_HOME = (Join-Path $FrontendDir ".expo")
        node ./node_modules/expo/bin/cli export --platform web
        if ($LASTEXITCODE -ne 0) { throw "Expo web export failed." }
        node ./scripts/patch-web-pwa.js
        if ($LASTEXITCODE -ne 0) { throw "patch-web-pwa.js failed." }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[1/4] Reusing existing frontend/dist (pass -RebuildWeb to rebuild)." -ForegroundColor Green
}

Write-Host "[2/4] Cleaning old hf_space_bundle..." -ForegroundColor Yellow
if (Test-Path $BundleDir) {
    # Preserve .git if user already initialized HF remote inside hf_space_bundle
    Get-ChildItem -Path $BundleDir -Force | Where-Object { $_.Name -ne ".git" } | Remove-Item -Recurse -Force
} else {
    New-Item -ItemType Directory -Path $BundleDir | Out-Null
}

Write-Host "[3/4] Copying clean backend (no .env/.venv) and frontend/dist..." -ForegroundColor Yellow
$TargetBackend = Join-Path $BundleDir "backend"
$null = robocopy $BackendDir $TargetBackend /E /XD ".venv" "venv" "__pycache__" "tests" "tts_cache" ".pytest_cache" /XF ".env" ".env.*" "*.pyc" "*.db-wal" "*.db-shm" "*.db-journal" "user_*.m4a" "user_*.webm"
if ($LASTEXITCODE -ge 8) { throw "robocopy backend failed with exit code $LASTEXITCODE" }

$TargetDist = Join-Path $BundleDir "frontend\dist"
$null = robocopy (Join-Path $FrontendDir "dist") $TargetDist /E
if ($LASTEXITCODE -ge 8) { throw "robocopy frontend/dist failed with exit code $LASTEXITCODE" }

Write-Host "[4/4] Writing HF Gradio-SDK entrypoint (pure UTF-8 without BOM + LF line endings)..." -ForegroundColor Yellow

$Utf8NoBom = New-Object System.Text.UTF8Encoding $false
function Write-UnixTextFile([string]$Path, [string]$Content) {
    $unixContent = $Content.Replace("`r`n", "`n").TrimEnd("`n") + "`n"
    [System.IO.File]::WriteAllText($Path, $unixContent, $Utf8NoBom)
}

# Root requirements.txt read automatically by Hugging Face Spaces (Gradio SDK)
$ReqText = [System.IO.File]::ReadAllText((Join-Path $BackendDir "requirements.txt"))
Write-UnixTextFile (Join-Path $BundleDir "requirements.txt") $ReqText

# System apt packages installed automatically by Hugging Face Spaces
$PackagesContent = @"
ffmpeg
libsndfile1
cmake
build-essential
"@
Write-UnixTextFile (Join-Path $BundleDir "packages.txt") $PackagesContent

# Root server.py executed by Hugging Face Spaces (avoids /app/app.py shadowing backend/app/ package!)
# Disables Gradio 5 SSR Node server (which steals port 7861) and auto-picks the free HF port (7860/7861)
$ServerPyContent = @"
import os
import socket
import sys
import uvicorn

# Disable Gradio 5 SSR Node server BEFORE importing gradio so it never collides on port 7861
os.environ["GRADIO_SSR_MODE"] = "False"

try:
    import spaces

    @spaces.GPU(duration=1)
    def boru_gpu_healthcheck(text: str = "ok") -> str:
        return text or "ok"
except Exception:
    spaces = None

    def boru_gpu_healthcheck(text: str = "ok") -> str:
        return text or "ok"

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")

# Writable cache dirs on Hugging Face Spaces
os.environ.setdefault("HF_HOME", "/tmp/hf_cache")
os.environ.setdefault("XDG_CACHE_HOME", "/tmp/cache")
os.makedirs(os.environ["HF_HOME"], exist_ok=True)
os.makedirs(os.environ["XDG_CACHE_HOME"], exist_ok=True)

# Switch working directory to backend/ so ./uploads and ./data resolve cleanly
os.chdir(BACKEND_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from main import app as fastapi_app  # noqa: E402

app = fastapi_app
try:
    import gradio as gr

    _demo = gr.Interface(fn=boru_gpu_healthcheck, inputs="text", outputs="text", title="BORU Status")
    app = gr.mount_gradio_app(fastapi_app, _demo, path="/gradio", ssr_mode=False)
except Exception as gr_err:
    print(f"[BORU] Gradio mount skipped: {gr_err}")


def _is_port_free(port_num: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port_num))
            return True
        except OSError:
            return False


if __name__ == "__main__":
    env_port = os.environ.get("PORT")
    env_gradio_port = os.environ.get("GRADIO_SERVER_PORT")
    candidates = []
    for p in (env_port, "7860", env_gradio_port, "7861"):
        if p and str(p).isdigit():
            val = int(p)
            if val not in candidates:
                candidates.append(val)

    chosen_port = 7860
    for cand in candidates:
        if _is_port_free(cand):
            chosen_port = cand
            break

    print(
        f"[BORU] Startup ports: PORT={env_port} GRADIO_SERVER_PORT={env_gradio_port} -> binding 0.0.0.0:{chosen_port}",
        flush=True,
    )
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=chosen_port,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
"@
Write-UnixTextFile (Join-Path $BundleDir "server.py") $ServerPyContent

$SakuraEmoji = [char]::ConvertFromUtf32(0x1F338)
$ReadmeContent = @"
---
title: Boru
emoji: $SakuraEmoji
colorFrom: pink
colorTo: blue
sdk: gradio
sdk_version: 5.29.0
python_version: 3.11
app_file: server.py
pinned: false
short_description: learn japanese
---

# BORU - Japanese 3D AI Speaking Companion (Mobile Web PWA)

Open this app on Safari (iPhone) or Chrome (Android) and select Add to Home Screen for the full-screen experience.
"@
Write-UnixTextFile (Join-Path $BundleDir "README.md") $ReadmeContent

$GitAttributesContent = @"
*.vrm filter=lfs diff=lfs merge=lfs -text
*.mp4 filter=lfs diff=lfs merge=lfs -text
*.mov filter=lfs diff=lfs merge=lfs -text
*.db filter=lfs diff=lfs merge=lfs -text
*.sqlite filter=lfs diff=lfs merge=lfs -text
*.sqlite3 filter=lfs diff=lfs merge=lfs -text
*.mp3 filter=lfs diff=lfs merge=lfs -text
*.wav filter=lfs diff=lfs merge=lfs -text
*.m4a filter=lfs diff=lfs merge=lfs -text
*.png filter=lfs diff=lfs merge=lfs -text
*.jpg filter=lfs diff=lfs merge=lfs -text
*.jpeg filter=lfs diff=lfs merge=lfs -text
*.glb filter=lfs diff=lfs merge=lfs -text
*.bin filter=lfs diff=lfs merge=lfs -text
*.onnx filter=lfs diff=lfs merge=lfs -text
"@
Write-UnixTextFile (Join-Path $BundleDir ".gitattributes") $GitAttributesContent

$GitIgnoreContent = @"
.env
**/.env
**/.env.*
.venv/
__pycache__/
*.pyc
*.db-wal
*.db-shm
*.db-journal
node_modules/
"@
Write-UnixTextFile (Join-Path $BundleDir ".gitignore") $GitIgnoreContent

# Double-check NO .env leaked into bundle
$leakedEnv = Get-ChildItem -Path $BundleDir -Filter ".env*" -Recurse -Force -ErrorAction SilentlyContinue
if ($leakedEnv) {
    $leakedEnv | Remove-Item -Force
    Write-Host "Removed accidental .env files from bundle." -ForegroundColor Yellow
}

$totalMB = [math]::Round(((Get-ChildItem $BundleDir -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Write-Host ""
Write-Host "READY! Free Gradio-SDK HF Space bundle created at: $BundleDir ($totalMB MB)" -ForegroundColor Green
Write-Host "Zero .env secrets included. Git LFS configured for .vrm/.mp4/.db/images/audio." -ForegroundColor Green
