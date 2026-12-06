"""Local Video Blender API — pick/upload a clip, export Long_ beside it."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from .blender import APP_VERSION, BlenderError, CancelToken, CancelledError, blend_to_length, probe
from .tuner import _probe_duration, list_presets, tune_music, tuned_output_path
from .audiotrim import (
    build_trimmed_wav,
    parse_segments,
    trim_summary,
    waveform_peaks,
)
from .sync import SyncClipSpec, sync_generate, sync_output_path
from . import license as license_mod
from .paths import data_dir, frontend_dir, resource_root

ROOT = resource_root()
DATA = data_dir()
FRONTEND = frontend_dir()
DATA.mkdir(parents=True, exist_ok=True)
UPLOADS = DATA / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
MUSIC_UPLOADS = DATA / "music"
MUSIC_UPLOADS.mkdir(parents=True, exist_ok=True)
SYNC_UPLOADS = DATA / "sync"
SYNC_UPLOADS.mkdir(parents=True, exist_ok=True)

ALLOWED_EXT = {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi"}
ALLOWED_AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma", ".aiff", ".aif"}
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"

jobs: dict[str, dict[str, Any]] = {}
jobs_lock = threading.Lock()

# clip_id -> absolute source path on disk (no duplicate copy)
clips: dict[str, Path] = {}
# track_id -> absolute music path
tracks: dict[str, Path] = {}
# sync_clip_id -> path
sync_clips: dict[str, Path] = {}
# sync music track id -> path
sync_music: dict[str, Path] = {}
# latest selection for Finder buttons
session: dict[str, Optional[Path]] = {
    "input": None,
    "output": None,
    "music_input": None,
    "music_output": None,
    "sync_input": None,
    "sync_output": None,
}

app = FastAPI(title="Video Blender", version=APP_VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class _NoCacheStaticMiddleware(BaseHTTPMiddleware):
    """Avoid stale UI during local/dev reloads (HTML/JS/CSS)."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        path = request.url.path
        if path == "/" or path.endswith((".html", ".js", ".css")):
            response.headers["Cache-Control"] = "no-store, max-age=0"
        return response


app.add_middleware(_NoCacheStaticMiddleware)


def _set_job(job_id: str, **fields: Any) -> None:
    with jobs_lock:
        job = jobs.setdefault(job_id, {})
        job.update(fields)


def _get_job(job_id: str) -> dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        return dict(job)


def _safe_stem(name: str) -> str:
    stem = Path(name).stem.strip() or "video"
    stem = stem.replace("/", "-").replace("\\", "-").replace("\0", "")
    stem = re.sub(r"[^\w\s.\-()+=@#&]", "_", stem, flags=re.UNICODE)
    stem = re.sub(r"\s+", " ", stem).strip(" ._") or "video"
    return stem


def _long_output_path(source: Path) -> Path:
    """Save next to source as Long_<originalStem>.mp4"""
    stem = _safe_stem(source.name)
    if stem.lower().startswith("long_"):
        out_name = f"{stem}.mp4"
    else:
        out_name = f"Long_{stem}.mp4"
    dest = source.parent / out_name
    if not dest.exists():
        return dest
    n = 1
    while True:
        candidate = source.parent / f"{Path(out_name).stem} ({n}).mp4"
        if not candidate.exists():
            return candidate
        n += 1


def _reveal_in_finder(path: Path) -> None:
    """Reveal file in Finder (Mac) or Explorer (Windows)."""
    if not path.exists():
        raise HTTPException(404, f"File not found: {path}")
    try:
        if IS_MAC:
            subprocess.run(["open", "-R", str(path)], check=True)
        elif IS_WIN:
            subprocess.run(["explorer", "/select,", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path.parent)], check=False)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise HTTPException(500, f"Could not reveal file: {exc}") from exc


def _open_file(path: Path) -> None:
    """Open file with the default OS app."""
    if not path.is_file():
        raise HTTPException(404, f"File not found: {path}")
    try:
        if IS_MAC:
            subprocess.run(["open", str(path)], check=True)
        elif IS_WIN:
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise HTTPException(500, f"Could not open file: {exc}") from exc


def _validate_video_path(path: Path) -> Path:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise HTTPException(400, f"Selected path is not a file: {path}")
    if path.suffix.lower() not in ALLOWED_EXT:
        raise HTTPException(400, f"Unsupported format. Use: {', '.join(sorted(ALLOWED_EXT))}")
    return path


def _pick_video_path_mac() -> Path:
    script = """
set theFile to choose file with prompt "Choose a video clip for Video Blender" of type {"public.movie", "public.mpeg-4", "com.apple.quicktime-movie", "mpg", "mp4", "mov", "m4v", "mkv", "avi", "webm"}
return POSIX path of theFile
"""
    try:
        proc = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise HTTPException(500, f"Could not open file picker: {exc}") from exc

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        if "User canceled" in err or "User cancelled" in err or proc.returncode == 1:
            raise HTTPException(400, "File selection cancelled")
        raise HTTPException(500, err or "File picker failed")

    raw = (proc.stdout or "").strip()
    if not raw:
        raise HTTPException(400, "File selection cancelled")
    return _validate_video_path(Path(raw))


def _pick_video_path_windows() -> Path:
    """PowerShell OpenFileDialog — works without tkinter."""
    ps = r"""
Add-Type -AssemblyName System.Windows.Forms | Out-Null
$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Title = 'Choose a video clip for Video Blender'
$dlg.Filter = 'Video|*.mp4;*.mov;*.mkv;*.m4v;*.webm;*.avi|All files|*.*'
$dlg.Multiselect = $false
if ($dlg.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 1 }
$dlg.FileName
"""
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-STA",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                ps,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise HTTPException(500, f"Could not open file picker: {exc}") from exc

    if proc.returncode != 0:
        raise HTTPException(400, "File selection cancelled")
    raw = (proc.stdout or "").strip().splitlines()
    path_str = next((line.strip() for line in reversed(raw) if line.strip()), "")
    if not path_str:
        raise HTTPException(400, "File selection cancelled")
    return _validate_video_path(Path(path_str))


def _pick_video_path_tk() -> Path:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    path_str = filedialog.askopenfilename(
        title="Choose a video clip for Video Blender",
        filetypes=[
            ("Video", "*.mp4 *.mov *.mkv *.m4v *.webm *.avi"),
            ("All files", "*.*"),
        ],
    )
    root.destroy()
    if not path_str:
        raise HTTPException(400, "File selection cancelled")
    return _validate_video_path(Path(path_str))


def _pick_video_path() -> Path:
    """Native OS file chooser — prefer no-copy path when possible."""
    if IS_MAC:
        return _pick_video_path_mac()
    if IS_WIN:
        try:
            return _pick_video_path_windows()
        except HTTPException:
            raise
        except Exception:  # noqa: BLE001
            pass
    try:
        return _pick_video_path_tk()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            501,
            "Native file picker unavailable. Drag and drop a video onto the app, or use Choose clip.",
        ) from exc


def _register_clip(path: Path) -> dict[str, Any]:
    try:
        info = probe(path)
    except BlenderError as exc:
        raise HTTPException(400, str(exc)) from exc

    clip_id = uuid.uuid4().hex[:12]
    clips[clip_id] = path
    session["input"] = path
    return {
        "clip_id": clip_id,
        "filename": path.name,
        "path": str(path),
        "folder": str(path.parent),
        "duration": round(info.duration, 3),
        "width": info.width,
        "height": info.height,
        "fps": round(info.fps, 3),
        "has_audio": info.has_audio,
        "video_codec": info.video_codec,
    }


def _resolve_clip(clip_id: str) -> Path:
    path = clips.get(clip_id)
    if path is None or not path.is_file():
        raise HTTPException(404, "Clip not found. Choose a file again.")
    return path


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": "Video Blender"}


@app.get("/api/version")
def app_version() -> dict[str, str]:
    return {"version": APP_VERSION, "app": "Video Blender"}


@app.get("/api/license")
def license_status() -> dict[str, Any]:
    return license_mod.status()


class LicenseActivateBody(BaseModel):
    key: str


@app.post("/api/license/activate")
def license_activate(body: LicenseActivateBody) -> dict[str, Any]:
    result = license_mod.activate(body.key)
    if not result.get("ok"):
        raise HTTPException(400, result.get("message") or "Activation failed")
    return result


@app.post("/api/license/clear")
def license_clear() -> dict[str, Any]:
    license_mod.clear_license()
    return {"ok": True, **license_mod.status()}


@app.post("/api/pick-clip")
async def pick_clip() -> dict[str, Any]:
    """Native file chooser — uses the file in place when possible."""
    path = _pick_video_path()
    return _register_clip(path)


@app.post("/api/upload-clip")
async def upload_clip(file: UploadFile = File(...)) -> dict[str, Any]:
    """Accept a dropped / selected video file (works in browser and on Windows)."""
    name = Path(file.filename or "clip.mp4").name
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_EXT:
        raise HTTPException(400, f"Unsupported format. Use: {', '.join(sorted(ALLOWED_EXT))}")

    dest = UPLOADS / f"{uuid.uuid4().hex[:10]}_{name}"
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(500, f"Could not save upload: {exc}") from exc
    finally:
        await file.close()

    try:
        return _register_clip(dest)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise


def _parse_length(raw: str) -> float:
    raw = (raw or "").strip().lower().replace(" ", "")
    if not raw:
        raise ValueError("Enter a target length")
    if ":" in raw:
        parts = raw.split(":")
        if len(parts) == 2:
            m, s = parts
            return int(m) * 60 + float(s)
        if len(parts) == 3:
            h, m, s = parts
            return int(h) * 3600 + int(m) * 60 + float(s)
        raise ValueError("Use mm:ss or hh:mm:ss")
    if raw.endswith("h"):
        return float(raw[:-1]) * 3600
    if raw.endswith("m"):
        return float(raw[:-1]) * 60
    if raw.endswith("s"):
        return float(raw[:-1])
    return float(raw)


@app.post("/api/create")
async def create(
    clip_id: str = Form(...),
    length: str = Form(...),
    fade: float = Form(0.75),
    audio_fade: float = Form(6.0),
) -> dict[str, Any]:
    lic = license_mod.require_licensed()
    if not lic.get("licensed"):
        raise HTTPException(
            403,
            lic.get("message") or "Activate a Video Blender license to create long videos.",
        )

    source = _resolve_clip(clip_id)

    try:
        target = _parse_length(length)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    if target < 1:
        raise HTTPException(400, "Target length must be at least 1 second")
    if not (0.15 <= fade <= 12.0):
        raise HTTPException(400, "Edge blend must be between 0.15 and 12 seconds")
    if not (0.15 <= audio_fade <= 12.0):
        raise HTTPException(400, "Audio seam must be between 0.15 and 12 seconds")

    job_id = uuid.uuid4().hex[:12]
    out_path = _long_output_path(source)
    cancel = CancelToken()
    session["input"] = source
    _set_job(
        job_id,
        status="running",
        progress=0,
        message="Starting",
        output=None,
        output_path=None,
        download_name=out_path.name,
        source_name=source.name,
        source_path=str(source),
        error=None,
        result=None,
        cancel=cancel,
    )

    def worker() -> None:
        # os.nice exists only on Unix — on Windows AttributeError killed the
        # worker thread and left the UI stuck at 0% "Starting" forever.
        if hasattr(os, "nice"):
            try:
                os.nice(10)
            except OSError:
                pass
        try:

            def on_progress(pct: float, message: str) -> None:
                if cancel.cancelled:
                    return
                _set_job(job_id, progress=round(pct, 1), message=message, status="running")

            result = blend_to_length(
                source,
                out_path,
                target,
                fade_seconds=fade,
                audio_fade_seconds=audio_fade,
                on_progress=on_progress,
                cancel=cancel,
            )
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(
                    job_id,
                    status="cancelled",
                    message="Cancelled",
                    error=None,
                    output=None,
                    output_path=None,
                    result=None,
                )
                return
            result = dict(result)
            result["filename"] = out_path.name
            result["folder"] = str(out_path.parent)
            session["output"] = out_path
            _set_job(
                job_id,
                status="done",
                progress=100,
                message="Done",
                output=out_path.name,
                output_path=str(out_path),
                download_name=out_path.name,
                result=result,
            )
        except CancelledError:
            out_path.unlink(missing_ok=True)
            _set_job(
                job_id,
                status="cancelled",
                message="Cancelled",
                error=None,
                output=None,
                output_path=None,
                result=None,
            )
        except BlenderError as exc:
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None)
            else:
                _set_job(job_id, status="error", message=str(exc), error=str(exc))
        except Exception as exc:  # noqa: BLE001
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None)
            else:
                _set_job(job_id, status="error", message="Unexpected error", error=str(exc))

    threading.Thread(target=worker, daemon=True, name=f"blend-{job_id}").start()
    return {"job_id": job_id, "output_name": out_path.name, "output_path": str(out_path)}


@app.post("/api/cancel/{job_id}")
async def cancel_job(job_id: str) -> dict[str, Any]:
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(404, "Job not found")
        if job.get("status") != "running":
            return {"job_id": job_id, "status": job.get("status"), "cancelled": False}
        token = job.get("cancel")
        job["status"] = "cancelled"
        job["message"] = "Cancelling…"
    if isinstance(token, CancelToken):
        token.cancel()
    return {"job_id": job_id, "status": "cancelled", "cancelled": True}


@app.get("/api/job/{job_id}")
async def job_status(job_id: str) -> dict[str, Any]:
    job = _get_job(job_id)
    job.pop("cancel", None)
    return job


@app.get("/api/download/{job_id}")
async def download(job_id: str, inline: Optional[int] = 0) -> FileResponse:
    job = _get_job(job_id)
    if job.get("status") != "done":
        raise HTTPException(400, "Export not ready")
    raw = job.get("output_path")
    if not raw:
        raise HTTPException(404, "File missing")
    path = Path(raw)
    if not path.is_file():
        raise HTTPException(404, "File missing")
    download_name = job.get("download_name") or path.name
    if inline:
        safe = download_name.replace('"', "")
        return FileResponse(
            path,
            media_type="video/mp4",
            headers={
                "Content-Disposition": f'inline; filename="{safe}"',
                "Accept-Ranges": "bytes",
                "Cache-Control": "no-store",
            },
        )
    return FileResponse(path, media_type="video/mp4", filename=download_name)


@app.get("/api/clip/{clip_id}")
async def clip_preview(clip_id: str) -> FileResponse:
    path = _resolve_clip(clip_id)
    # Keep Content-Disposition simple — WebView2/Edge can fail preview when the
    # filename has unusual characters. Range support comes from FileResponse.
    safe_name = re.sub(r"[^\w.\-]+", "_", path.name) or "clip.mp4"
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=safe_name,
        content_disposition_type="inline",
        headers={
            "Accept-Ranges": "bytes",
            "Cache-Control": "no-store",
        },
    )


def _session_key(kind: str) -> str:
    mapping = {
        "input": "input",
        "output": "output",
        "music-input": "music_input",
        "music_output": "music_output",
        "music-output": "music_output",
        "sync-input": "sync_input",
        "sync-output": "sync_output",
    }
    key = mapping.get(kind)
    if not key:
        raise HTTPException(400, "Use input, output, music-input, music-output, sync-input, or sync-output")
    return key


class SyncClipIn(BaseModel):
    clip_id: str
    loops: int = 1
    mute: bool = True


class LowerThirdIn(BaseModel):
    style: str = "nebula_slide"
    text: str = ""


class SyncBody(BaseModel):
    music_id: str
    clips: list[SyncClipIn]
    fade: float = 1.25
    loop_mode: str = "pingpong"
    mirror: bool = False
    badge: bool = True
    lower_thirds: list[LowerThirdIn] = []
    watermark: str = ""


@app.post("/api/sync/upload-clip")
async def sync_upload_clip(file: UploadFile = File(...)) -> dict[str, Any]:
    name = Path(file.filename or "clip.mp4").name
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_EXT:
        raise HTTPException(400, f"Unsupported video. Use: {', '.join(sorted(ALLOWED_EXT))}")
    dest = SYNC_UPLOADS / f"{uuid.uuid4().hex[:10]}_{name}"
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(500, f"Could not save upload: {exc}") from exc
    finally:
        await file.close()
    try:
        info = probe(dest)
    except BlenderError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(exc)) from exc
    clip_id = uuid.uuid4().hex[:12]
    sync_clips[clip_id] = dest
    session["sync_input"] = dest
    return {
        "clip_id": clip_id,
        "filename": dest.name,
        "duration": round(info.duration, 3),
        "width": info.width,
        "height": info.height,
        "has_audio": info.has_audio,
    }


@app.post("/api/sync/upload-music")
async def sync_upload_music(file: UploadFile = File(...)) -> dict[str, Any]:
    name = Path(file.filename or "music.mp3").name
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_AUDIO_EXT:
        raise HTTPException(400, f"Unsupported audio. Use: {', '.join(sorted(ALLOWED_AUDIO_EXT))}")
    dest = SYNC_UPLOADS / f"{uuid.uuid4().hex[:10]}_{name}"
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(500, f"Could not save upload: {exc}") from exc
    finally:
        await file.close()
    try:
        from .tuner import _probe_duration

        duration = _probe_duration(dest)
    except BlenderError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(exc)) from exc
    music_id = uuid.uuid4().hex[:12]
    sync_music[music_id] = dest
    return {"music_id": music_id, "filename": dest.name, "duration": round(duration, 3)}


@app.get("/api/sync/clip/{clip_id}")
async def sync_clip_preview(clip_id: str) -> FileResponse:
    path = sync_clips.get(clip_id)
    if path is None or not path.is_file():
        raise HTTPException(404, "Clip not found")
    safe = re.sub(r"[^\w.\-]+", "_", path.name) or "clip.mp4"
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=safe,
        content_disposition_type="inline",
        headers={"Accept-Ranges": "bytes", "Cache-Control": "no-store"},
    )


@app.post("/api/sync/generate")
async def sync_generate_job(body: SyncBody) -> dict[str, Any]:
    lic = license_mod.require_licensed()
    if not lic.get("licensed"):
        raise HTTPException(403, lic.get("message") or "Activate a license to use Sync mode.")
    music_path = sync_music.get(body.music_id)
    if music_path is None or not music_path.is_file():
        raise HTTPException(404, "Music not found. Upload again.")
    if not body.clips:
        raise HTTPException(400, "Add at least one video clip.")
    if not (0.15 <= body.fade <= 3.0):
        raise HTTPException(400, "Fade must be between 0.15 and 3 seconds")

    specs: list[SyncClipSpec] = []
    for item in body.clips:
        path = sync_clips.get(item.clip_id)
        if path is None or not path.is_file():
            raise HTTPException(404, f"Clip missing: {item.clip_id}")
        specs.append(SyncClipSpec(path=path, loops=max(1, min(99, int(item.loops))), mute=bool(item.mute)))

    out_path = sync_output_path(music_path)
    job_id = uuid.uuid4().hex[:12]
    cancel = CancelToken()
    session["sync_input"] = specs[0].path
    # Clear previous export path until this job finishes so Finder buttons
    # cannot open a stale sync video mid-run.
    session["sync_output"] = None
    _set_job(
        job_id,
        status="running",
        progress=0,
        message="Starting",
        output=None,
        output_path=None,
        download_name=out_path.name,
        source_name=music_path.name,
        source_path=str(music_path),
        error=None,
        result=None,
        cancel=cancel,
        kind="sync",
    )

    def worker() -> None:
        if hasattr(os, "nice"):
            try:
                os.nice(10)
            except OSError:
                pass
        try:

            def on_progress(pct: float, message: str) -> None:
                if cancel.cancelled:
                    return
                _set_job(job_id, progress=round(pct, 1), message=message, status="running")

            lt_payload = [{"style": lt.style, "text": lt.text} for lt in body.lower_thirds]
            result = sync_generate(
                specs,
                music_path,
                out_path,
                fade_seconds=body.fade,
                loop_mode=body.loop_mode,
                mirror=bool(body.mirror),
                badge=bool(body.badge),
                lower_thirds=lt_payload,
                watermark=body.watermark or "",
                on_progress=on_progress,
                cancel=cancel,
            )
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None, output_path=None, result=None)
                return
            session["sync_output"] = out_path
            _set_job(
                job_id,
                status="done",
                progress=100,
                message="Done",
                output=out_path.name,
                output_path=str(out_path),
                download_name=out_path.name,
                result=result,
            )
        except CancelledError:
            out_path.unlink(missing_ok=True)
            _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None, output_path=None, result=None)
        except BlenderError as exc:
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None)
            else:
                _set_job(job_id, status="error", message=str(exc), error=str(exc))
        except Exception as exc:  # noqa: BLE001
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None)
            else:
                _set_job(job_id, status="error", message="Unexpected error", error=str(exc))

    threading.Thread(target=worker, daemon=True, name=f"sync-{job_id}").start()
    return {"job_id": job_id, "output_name": out_path.name, "output_path": str(out_path)}


@app.get("/api/overlays/styles")
def overlay_styles() -> dict[str, Any]:
    from .overlays import list_lower_third_styles

    return {"lower_thirds": list_lower_third_styles(), "badge_default": True}


@app.get("/api/tune/presets")
def tune_presets() -> dict[str, Any]:
    return {"presets": list_presets(), "referenceHz": 440}


@app.post("/api/upload-music")
async def upload_music(file: UploadFile = File(...)) -> dict[str, Any]:
    name = Path(file.filename or "music.mp3").name
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_AUDIO_EXT:
        raise HTTPException(400, f"Unsupported audio. Use: {', '.join(sorted(ALLOWED_AUDIO_EXT))}")

    dest = MUSIC_UPLOADS / f"{uuid.uuid4().hex[:10]}_{name}"
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
    except OSError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(500, f"Could not save upload: {exc}") from exc
    finally:
        await file.close()

    try:
        from .tuner import _probe_duration

        duration = _probe_duration(dest)
    except BlenderError as exc:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, str(exc)) from exc

    track_id = uuid.uuid4().hex[:12]
    tracks[track_id] = dest
    session["music_input"] = dest
    return {
        "track_id": track_id,
        "filename": dest.name,
        "path": str(dest),
        "folder": str(dest.parent),
        "duration": round(duration, 3),
    }


peaks_cache: dict[str, dict[str, Any]] = {}


@app.get("/api/music/{track_id}/peaks")
def music_peaks(track_id: str, bins: int = 1200) -> dict[str, Any]:
    """Waveform peaks for the Tune trim timeline (sync def → runs in a worker thread)."""
    path = tracks.get(track_id)
    if path is None or not path.is_file():
        raise HTTPException(404, "Track not found. Upload again.")
    key = f"{track_id}:{bins}"
    cached = peaks_cache.get(key)
    if cached:
        return cached
    try:
        duration = _probe_duration(path)
        peaks = waveform_peaks(path, duration, bins)
    except BlenderError as exc:
        raise HTTPException(400, str(exc)) from exc
    data = {"duration": round(duration, 3), "peaks": peaks}
    peaks_cache[key] = data
    return data


@app.get("/api/music/{track_id}")
async def music_preview(track_id: str) -> FileResponse:
    path = tracks.get(track_id)
    if path is None or not path.is_file():
        raise HTTPException(404, "Track not found. Upload again.")
    suffix = path.suffix.lower()
    media = {
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
    }.get(suffix, "application/octet-stream")
    safe_name = re.sub(r"[^\w.\-]+", "_", path.name) or "music"
    return FileResponse(
        path,
        media_type=media,
        filename=safe_name,
        content_disposition_type="inline",
        headers={"Accept-Ranges": "bytes", "Cache-Control": "no-store"},
    )


@app.post("/api/tune")
async def tune(
    track_id: str = Form(...),
    preset: str = Form(""),
    custom: str = Form(""),
    overlay_db: str = Form(""),
    segments: str = Form(""),
    fade_cuts: str = Form(""),
) -> dict[str, Any]:
    lic = license_mod.require_licensed()
    if not lic.get("licensed"):
        raise HTTPException(
            403,
            lic.get("message") or "Activate a Video Blender license to tune music.",
        )

    source = tracks.get(track_id)
    if source is None or not source.is_file():
        raise HTTPException(404, "Track not found. Upload again.")

    # Optional trim: kept sections of the source (seconds). None = whole track.
    trim_segs = None
    source_len = 0.0
    use_cut_fades = (fade_cuts or "").strip().lower() in {"1", "true", "yes", "on"}
    if (segments or "").strip():
        try:
            source_len = _probe_duration(source)
            trim_segs = parse_segments(segments, source_len)
        except BlenderError as exc:
            raise HTTPException(400, str(exc)) from exc

    preset_id = (preset or "").strip() or None
    custom_raw = (custom or "").strip() or None
    if not preset_id and not custom_raw:
        raise HTTPException(400, "Choose a preset or enter a custom frequency.")

    tone_db: float | None = None
    if (overlay_db or "").strip():
        try:
            tone_db = float(overlay_db.strip())
        except ValueError as exc:
            raise HTTPException(400, "overlay_db must be a number (dB).") from exc
        if not (-48.0 <= tone_db <= -18.0):
            raise HTTPException(400, "overlay_db must be between -48 and -18 dB.")

    tag = preset_id or re.sub(r"\s+", "", custom_raw or "custom")[:40]
    out_path = tuned_output_path(source, tag)
    job_id = uuid.uuid4().hex[:12]
    cancel = CancelToken()
    session["music_input"] = source
    _set_job(
        job_id,
        status="running",
        progress=0,
        message="Starting",
        output=None,
        output_path=None,
        download_name=out_path.name,
        source_name=source.name,
        source_path=str(source),
        error=None,
        result=None,
        cancel=cancel,
        kind="tune",
    )

    def worker() -> None:
        if hasattr(os, "nice"):
            try:
                os.nice(10)
            except OSError:
                pass
        trim_dir: Optional[str] = None
        try:

            def on_progress(pct: float, message: str) -> None:
                if cancel.cancelled:
                    return
                _set_job(job_id, progress=round(pct, 1), message=message, status="running")

            tune_source = source
            tune_progress = on_progress
            trim_info = None
            if trim_segs:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                trim_dir = tempfile.mkdtemp(prefix="vbtrim_", dir=str(out_path.parent))
                trimmed_wav = Path(trim_dir) / "trimmed.wav"
                kept_len = build_trimmed_wav(
                    source,
                    trim_segs,
                    trimmed_wav,
                    duration=source_len,
                    fades=use_cut_fades,
                    on_progress=lambda pct, _l: on_progress(pct * 0.12, "Trimming music"),
                    cancel=cancel,
                )
                trim_info = trim_summary(
                    trim_segs,
                    source_duration=source_len,
                    kept_duration=kept_len,
                    fades=use_cut_fades,
                )
                tune_source = trimmed_wav

                def tune_progress(pct: float, message: str) -> None:
                    on_progress(12 + pct * 0.88, message)

            result = tune_music(
                tune_source,
                out_path,
                preset_id=preset_id,
                custom=custom_raw,
                overlay_db=tone_db,
                on_progress=tune_progress,
                cancel=cancel,
            )
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(
                    job_id,
                    status="cancelled",
                    message="Cancelled",
                    error=None,
                    output=None,
                    output_path=None,
                    result=None,
                )
                return
            result = dict(result)
            if trim_info:
                result["trim"] = trim_info
            session["music_output"] = out_path
            _set_job(
                job_id,
                status="done",
                progress=100,
                message="Done",
                output=out_path.name,
                output_path=str(out_path),
                download_name=out_path.name,
                result=result,
            )
        except CancelledError:
            out_path.unlink(missing_ok=True)
            _set_job(
                job_id,
                status="cancelled",
                message="Cancelled",
                error=None,
                output=None,
                output_path=None,
                result=None,
            )
        except BlenderError as exc:
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None)
            else:
                _set_job(job_id, status="error", message=str(exc), error=str(exc))
        except Exception as exc:  # noqa: BLE001
            if cancel.cancelled:
                out_path.unlink(missing_ok=True)
                _set_job(job_id, status="cancelled", message="Cancelled", error=None, output=None)
            else:
                _set_job(job_id, status="error", message="Unexpected error", error=str(exc))
        finally:
            if trim_dir:
                shutil.rmtree(trim_dir, ignore_errors=True)

    threading.Thread(target=worker, daemon=True, name=f"tune-{job_id}").start()
    return {"job_id": job_id, "output_name": out_path.name, "output_path": str(out_path)}


class SessionClearBody(BaseModel):
    keys: Optional[list[str]] = None


@app.post("/api/session/clear")
async def clear_session_paths(body: SessionClearBody | None = None) -> dict[str, Any]:
    """Clear Finder path bookmarks (used by Reset so next job owns the buttons)."""
    allowed = {"input", "output", "music_input", "music_output", "sync_input", "sync_output"}
    keys = (body.keys if body else None)
    if keys is None:
        targets = ["sync_input", "sync_output"]
    else:
        targets = [str(k) for k in keys if str(k) in allowed]
    cleared: list[str] = []
    for key in targets:
        if key in session:
            session[key] = None
            cleared.append(key)
    return {"cleared": cleared}


@app.post("/api/reveal/{kind}")
async def reveal(kind: str) -> dict[str, str]:
    """Reveal input/output (video or music) in Finder / Explorer."""
    if kind.startswith("input") and "music" not in kind:
        key = "input"
    elif kind.startswith("output") and "music" not in kind:
        key = "output"
    else:
        key = _session_key(kind)
    path = session.get(key)
    if path is None:
        raise HTTPException(404, f"No {key.replace('_', ' ')} file yet")
    _reveal_in_finder(Path(path))
    return {"revealed": str(path), "kind": kind}


@app.post("/api/open-file/{kind}")
async def open_media_file(kind: str) -> dict[str, str]:
    """Open input/output with the default OS app."""
    if kind in {"input", "output"}:
        key = kind
    else:
        key = _session_key(kind)
    path = session.get(key)
    if path is None:
        raise HTTPException(404, f"No {key.replace('_', ' ')} file yet")
    _open_file(Path(path))
    return {"opened": str(path), "kind": kind}


# Back-compat aliases used by older UI
@app.post("/api/open-folder/{kind}")
async def open_folder(kind: str) -> dict[str, str]:
    mapped = {"input": "input", "output": "output", "uploads": "input", "outputs": "output"}.get(kind)
    if not mapped:
        raise HTTPException(400, "Use input or output")
    return await reveal(mapped)


app.mount("/", StaticFiles(directory=str(FRONTEND), html=True), name="frontend")
