"""Loop a short clip into a long 1080p MP4 — CapCut-style fast path.

Strategy (same visual job, far less work):
  1. Normalize the source once to 1080p (short encode).
  2. Bake edge-out → edge-in into one loopable unit (short encode).
  3. Concat that unit with stream-copy to the target length (near-instant).

That matches: first copy edges out, middle copies edge in+out at the seams,
last copy edges in — without re-encoding the full multi-hour timeline.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

WIDTH = 1920
HEIGHT = 1080
DEFAULT_FADE = 0.75
DEFAULT_AUDIO_FADE = 6.0  # Long-tab music/Suno seam (seconds)
MIN_FADE = 0.15
MAX_FADE = 2.5  # Sync smooth-blend UI only
MAX_LONG_FADE = 12.0  # Long video: allow longer audio/video seams
WORKER_THREADS = max(2, min(6, (os.cpu_count() or 8) // 2))
NICE_DELTA = 12
IS_WIN = sys.platform == "win32"

APP_NAME = "Video Blender"
APP_VERSION = "1.0.17"  # single source of truth: UI badge, specs and build scripts read this
APP_META_ENCODER = f"{APP_NAME} {APP_VERSION}"

LOOP_MODES = ("blend", "pingpong")
DEFAULT_LOOP_MODE = "pingpong"


def branding_metadata_args(*, has_video: bool = True, has_audio: bool = True) -> list[str]:
    """Stamp exports as Video Blender (not raw FFmpeg/Lavf identity)."""
    args = [
        "-metadata",
        f"encoder={APP_META_ENCODER}",
        "-metadata",
        f"encoding_tool={APP_META_ENCODER}",
        "-metadata",
        f"software={APP_META_ENCODER}",
        "-metadata",
        f"comment=Created with {APP_NAME}",
        "-metadata",
        f"artist={APP_NAME}",
    ]
    if has_video:
        args += [
            "-metadata:s:v:0",
            f"encoder={APP_META_ENCODER}",
            "-metadata:s:v:0",
            "handler_name=Video Blender Video",
        ]
    if has_audio:
        args += [
            "-metadata:s:a:0",
            f"encoder={APP_META_ENCODER}",
            "-metadata:s:a:0",
            "handler_name=Video Blender Audio",
        ]
    return args


def normalize_loop_mode(raw: Any) -> str:
    mode = str(raw or DEFAULT_LOOP_MODE).strip().lower().replace("-", "").replace("_", "")
    if mode in {"pingpong", "pingpongloop", "boomerang"}:
        return "pingpong"
    if mode in {"blend", "edge", "edgeblend", "crossfade", "smooth"}:
        return "blend"
    return DEFAULT_LOOP_MODE

ProgressCb = Callable[[float, str], None]


def _subprocess_kwargs(**extra: Any) -> dict[str, Any]:
    """Windows GUI (pythonw) needs CREATE_NO_WINDOW or ffmpeg child processes hang."""
    kwargs: dict[str, Any] = dict(extra)
    if IS_WIN:
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        kwargs.setdefault("stdin", subprocess.DEVNULL)
    return kwargs


class BlenderError(Exception):
    pass


class CancelledError(BlenderError):
    """Raised when the user cancels a running blend job."""


@dataclass
class CancelToken:
    _event: threading.Event = field(default_factory=threading.Event, repr=False)
    _proc_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _proc: Optional[subprocess.Popen] = field(default=None, repr=False)

    def cancel(self) -> None:
        self._event.set()
        with self._proc_lock:
            proc = self._proc
        if proc and proc.poll() is None:
            try:
                if IS_WIN:
                    proc.terminate()
                else:
                    proc.send_signal(signal.SIGTERM)
            except OSError:
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self.cancelled:
            raise CancelledError("Cancelled by user")

    def attach(self, proc: subprocess.Popen) -> None:
        with self._proc_lock:
            self._proc = proc
        if self.cancelled:
            self.cancel()

    def detach(self, proc: subprocess.Popen) -> None:
        with self._proc_lock:
            if self._proc is proc:
                self._proc = None


@dataclass
class ProbeInfo:
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    video_codec: str
    audio_codec: Optional[str]


def _which_ffmpeg() -> str:
    from .paths import bundled_bin

    bundled = bundled_bin("ffmpeg")
    candidates: list[str] = []
    if bundled:
        candidates.append(str(bundled))
    candidates.extend(
        [
            "ffmpeg",
            "/opt/homebrew/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            "/Users/dizilance/bin/ffmpeg",
        ]
    )
    for candidate in candidates:
        path = shutil.which(candidate) if candidate == "ffmpeg" else candidate
        if path and os.path.isfile(path) and (IS_WIN or os.access(path, os.X_OK)):
            return path
    raise BlenderError("FFmpeg not found. Reinstall Video Blender or run: brew install ffmpeg")


def _which_ffprobe() -> str:
    from .paths import bundled_bin

    bundled = bundled_bin("ffprobe")
    candidates: list[str] = []
    if bundled:
        candidates.append(str(bundled))
    candidates.extend(
        [
            "ffprobe",
            "/opt/homebrew/bin/ffprobe",
            "/usr/local/bin/ffprobe",
            "/Users/dizilance/bin/ffprobe",
        ]
    )
    for candidate in candidates:
        path = shutil.which(candidate) if candidate == "ffprobe" else candidate
        if path and os.path.isfile(path) and (IS_WIN or os.access(path, os.X_OK)):
            return path
    raise BlenderError("ffprobe not found. Reinstall Video Blender or run: brew install ffmpeg")


def get_ffmpeg() -> str:
    return _which_ffmpeg()


def get_ffprobe() -> str:
    return _which_ffprobe()


# Lazily resolved so bundled paths work after freeze extract


def probe(path: str | Path) -> ProbeInfo:
    path = str(path)
    cmd = [
        get_ffprobe(),
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        path,
    ]
    try:
        raw = subprocess.check_output(cmd, text=True, **_subprocess_kwargs())
    except subprocess.CalledProcessError as exc:
        raise BlenderError(f"Could not read video: {path}") from exc

    data = json.loads(raw)
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video:
        raise BlenderError("No video stream found in the uploaded file.")

    duration = float(video.get("duration") or data.get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise BlenderError("Could not determine clip duration.")

    fps = _parse_fps(video.get("avg_frame_rate") or video.get("r_frame_rate") or "30/1")
    return ProbeInfo(
        duration=duration,
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        fps=fps,
        has_audio=audio is not None,
        video_codec=video.get("codec_name") or "unknown",
        audio_codec=(audio or {}).get("codec_name"),
    )


def _parse_fps(rate: str) -> float:
    if "/" in rate:
        a, b = rate.split("/", 1)
        try:
            num, den = float(a), float(b)
            return num / den if den else 30.0
        except ValueError:
            return 30.0
    try:
        return float(rate) or 30.0
    except ValueError:
        return 30.0


def choose_fade(clip_dur: float, requested: float = DEFAULT_FADE, *, ceiling: float | None = None) -> float:
    # Allow longer seams on Long (Suno); Sync still passes a low ceiling via choose_blend_fade.
    hard_cap = ceiling if ceiling is not None else max(MAX_FADE, MAX_LONG_FADE)
    max_fade = max(MIN_FADE, min(hard_cap, clip_dur * 0.35))
    fade = min(requested, max_fade)
    if clip_dur <= fade * 2.2:
        fade = max(MIN_FADE, clip_dur * 0.12)
    return round(fade, 3)


def choose_blend_fade(
    clip_dur: float,
    requested: float = DEFAULT_FADE,
    *,
    max_fade: float = MAX_FADE,
) -> float:
    """Fade for CapCut-style blend: needs room for middle between two fade windows."""
    fade = choose_fade(clip_dur, requested, ceiling=max_fade)
    fade = min(fade, max_fade)
    # middle = d - 2c must stay positive
    max_c = max(MIN_FADE, (clip_dur - 0.15) / 2.4)
    return round(min(fade, max_c), 3)


def copies_needed(clip_dur: float, target: float, fade: float = 0.0) -> int:
    """How many loopable units of length clip_dur are needed to cover target."""
    del fade  # seams are baked into each unit; timeline length is N * clip_dur
    if target <= clip_dur:
        return 1
    return max(1, int(math.ceil(target / clip_dur)))


def copies_needed_with_open(open_dur: float, unit_dur: float, target: float) -> int:
    """Units after a one-time cold-open so open + N*unit covers target."""
    if unit_dur <= 0.01:
        return 1
    if target <= open_dur + 0.05:
        return 0
    return max(1, int(math.ceil((target - open_dur) / unit_dur)))


def _estimate_bytes(target_seconds: float) -> int:
    # Single final file (+ tiny loopable). ~5 Mbps with margin.
    return int(target_seconds * 5_500_000 / 8 * 1.25)


def _ensure_disk_space(path: Path, needed: int) -> None:
    free = shutil.disk_usage(str(path)).free
    if free < needed:
        raise BlenderError(
            f"Not enough free disk space for this job. Need about {needed / (1024**3):.1f} GB free, "
            f"but only {free / (1024**3):.1f} GB is available. Free some space and try again."
        )


def _thread_args() -> list[str]:
    return [
        "-threads",
        str(WORKER_THREADS),
        "-filter_threads",
        str(WORKER_THREADS),
        "-filter_complex_threads",
        str(WORKER_THREADS),
    ]


def _encoder_args(has_audio: bool, *, soft: bool = False) -> list[str]:
    if soft:
        args = [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-force_key_frames",
            "0",
        ]
    else:
        args = [
            "-c:v",
            "h264_videotoolbox",
            "-b:v",
            "5M",
            "-allow_sw",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-force_key_frames",
            "0",
        ]
    if has_audio:
        args += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
    else:
        args += ["-an"]
    args += branding_metadata_args(has_video=True, has_audio=has_audio)
    return args


def _nice_worker() -> None:
    try:
        os.nice(NICE_DELTA)
    except OSError:
        pass


def _supports_videotoolbox() -> bool:
    if IS_WIN or sys.platform != "darwin":
        return False
    try:
        out = subprocess.check_output(
            [get_ffmpeg(), "-hide_banner", "-encoders"],
            text=True,
            stderr=subprocess.STDOUT,
            **_subprocess_kwargs(),
        )
        return "h264_videotoolbox" in out
    except Exception:
        return False


USE_VTB = _supports_videotoolbox()


def _prefer_soft_encoder() -> None:
    global USE_VTB
    USE_VTB = False


def _hwaccel_prefix(soft: bool) -> list[str]:
    if soft or not USE_VTB:
        return []
    return ["-hwaccel", "videotoolbox"]


def _run_ffmpeg(
    cmd: list[str],
    *,
    duration_hint: Optional[float] = None,
    on_progress: Optional[ProgressCb] = None,
    label: str = "Encoding",
    cancel: Optional[CancelToken] = None,
) -> None:
    if cancel:
        cancel.check()
    if "-threads" not in cmd:
        cmd = [cmd[0], *_thread_args(), *cmd[1:]]
    popen_kwargs = _subprocess_kwargs(
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    if not IS_WIN:
        popen_kwargs["preexec_fn"] = _nice_worker
    proc = subprocess.Popen(cmd, **popen_kwargs)
    if cancel:
        cancel.attach(proc)
    assert proc.stdout is not None
    time_re = re.compile(r"out_time_ms=(\d+)")
    time_alt = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")
    last_pct = -1.0
    tail: list[str] = []
    code = -1
    try:
        for line in proc.stdout:
            if cancel and cancel.cancelled:
                try:
                    proc.terminate()
                except OSError:
                    pass
                raise CancelledError("Cancelled by user")
            tail.append(line.rstrip())
            if len(tail) > 40:
                tail.pop(0)
            pct = None
            m = time_re.search(line)
            if m and duration_hint and duration_hint > 0:
                ms = int(m.group(1))
                pct = min(99.0, (ms / 1_000_000) / duration_hint * 100)
            else:
                m2 = time_alt.search(line)
                if m2 and duration_hint and duration_hint > 0:
                    h, mi, s = int(m2.group(1)), int(m2.group(2)), float(m2.group(3))
                    t = h * 3600 + mi * 60 + s
                    pct = min(99.0, t / duration_hint * 100)
            if pct is not None and on_progress and pct - last_pct >= 0.5:
                last_pct = pct
                on_progress(pct, label)
        code = proc.wait()
    finally:
        if cancel:
            cancel.detach(proc)
    if cancel and cancel.cancelled:
        raise CancelledError("Cancelled by user")
    if code != 0:
        detail = "\n".join(tail[-12:]) if tail else "no ffmpeg output"
        free = shutil.disk_usage(".").free
        hint = ""
        if free < 3 * 1024**3 or "Conversion failed" in detail:
            hint = f"\n\nDisk space now: {free / (1024**3):.1f} GB free."
        raise BlenderError(f"FFmpeg failed while {label.lower()} (exit {code}).\n{detail}{hint}")


def _run_ffmpeg_with_fallback(
    build_cmd,
    *,
    duration_hint: Optional[float] = None,
    on_progress: Optional[ProgressCb] = None,
    label: str = "Encoding",
    cancel: Optional[CancelToken] = None,
) -> None:
    soft = not USE_VTB
    try:
        _run_ffmpeg(
            build_cmd(soft),
            duration_hint=duration_hint,
            on_progress=on_progress,
            label=label,
            cancel=cancel,
        )
    except CancelledError:
        raise
    except BlenderError:
        if soft:
            raise
        if cancel:
            cancel.check()
        _prefer_soft_encoder()
        if on_progress:
            on_progress(1, f"{label} (software encoder)")
        _run_ffmpeg(
            build_cmd(True),
            duration_hint=duration_hint,
            on_progress=on_progress,
            label=label,
            cancel=cancel,
        )


def _scale_chain(
    label_in: str = "0:v",
    label_out: str = "vfull",
    *,
    mirror: bool = False,
) -> str:
    """1080p cover crop @ 30fps — single shared prep for all paths."""
    flip = "hflip," if mirror else ""
    return (
        f"[{label_in}]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},{flip}setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS[{label_out}]"
    )


def _fit_scaled(
    src: Path,
    dest: Path,
    target_seconds: float,
    has_audio: bool,
    on_progress: Optional[ProgressCb],
    cancel: Optional[CancelToken] = None,
) -> ProbeInfo:
    """One encode: scale to 1080p30 and trim to target (no loop needed)."""
    if cancel:
        cancel.check()
    if on_progress:
        on_progress(8, "Preparing 1080p clip")

    def build(soft: bool) -> list[str]:
        fc = _scale_chain()
        cmd = [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-progress",
            "pipe:1",
            "-nostats",
            *_hwaccel_prefix(soft),
            "-i",
            str(src),
            "-filter_complex",
            fc,
            "-map",
            "[vfull]",
            "-t",
            f"{target_seconds:.3f}",
        ]
        if has_audio:
            cmd += [
                "-map",
                "0:a:0?",
                "-af",
                "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
            ]
        return cmd + _encoder_args(has_audio, soft=soft) + [str(dest)]

    def wrapped(pct: float, label: str) -> None:
        if on_progress:
            on_progress(8 + (pct / 100) * 50, label)

    _run_ffmpeg_with_fallback(
        build,
        duration_hint=target_seconds,
        on_progress=wrapped,
        label="Preparing 1080p clip",
        cancel=cancel,
    )
    return probe(dest)


def _make_capcut_edge_blend(
    src: Path,
    unit_dest: Path,
    open_dest: Path,
    clip_dur: float,
    fade: float,
    has_audio: bool,
    on_progress: Optional[ProgressCb],
    cancel: Optional[CancelToken] = None,
    *,
    audio_fade: Optional[float] = None,
    max_fade: float = MAX_FADE,
    mirror: bool = False,
    label: str = "Building loop unit (smooth edge blend)",
) -> tuple[ProbeInfo, ProbeInfo]:
    """CapCut-style seamless blend parts (opacity crossfade, no slide).

    Writes:
      • open  — first C seconds (cold open so the export still starts at t=0)
      • unit  — middle (C → D−C) + crossfade(tail, head), length D−C

    Unit start and end both land on ~frame C, so stream-copy joins stay continuous.
    Final stitch: open + unit×N (see `_fast_concat` lead=).

    C is max(video fade, audio fade) so picture and sound share one seam length
    (keeps A/V locked while allowing a longer music blend for Suno beds).
    """
    if cancel:
        cancel.check()
    if on_progress:
        on_progress(8, label)

    d = clip_dur
    video_req = float(fade)
    audio_req = float(audio_fade) if audio_fade is not None else video_req
    # Shared structural seam — longer of the two so both joins feel natural
    c = choose_blend_fade(d, max(video_req, audio_req), max_fade=max_fade)
    mid0 = c
    mid1 = max(mid0 + 0.05, d - c)
    unit_hint = max(0.2, d - c)
    vprep = _scale_chain("0:v", "vfull", mirror=mirror)

    # open = 0..C | middle = C..D-C | tail = D-C..D | head = 0..C
    # xfade(tail,head) then concat(middle, xfade) → unit ends on head≈C
    # qsin acrossfade ≈ equal-power; smoother than tri for melodic Suno beds
    if has_audio:
        fc = (
            f"{vprep};"
            f"[vfull]split=4[vo][vm][vt][vh];"
            f"[vo]trim=0:{c:.3f},setpts=PTS-STARTPTS[vopen];"
            f"[vm]trim={mid0:.3f}:{mid1:.3f},setpts=PTS-STARTPTS[vmiddle];"
            f"[vt]trim={mid1:.3f}:{d:.3f},setpts=PTS-STARTPTS[vtail];"
            f"[vh]trim=0:{c:.3f},setpts=PTS-STARTPTS[vhead];"
            f"[vtail][vhead]xfade=transition=fade:duration={c:.3f}:offset=0[vfade];"
            f"[vmiddle][vfade]concat=n=2:v=1:a=0[vout];"
            f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"asetpts=PTS-STARTPTS,asplit=4[ao][am][at][ah];"
            f"[ao]atrim=0:{c:.3f},asetpts=PTS-STARTPTS[aopen];"
            f"[am]atrim={mid0:.3f}:{mid1:.3f},asetpts=PTS-STARTPTS[amiddle];"
            f"[at]atrim={mid1:.3f}:{d:.3f},asetpts=PTS-STARTPTS[atail];"
            f"[ah]atrim=0:{c:.3f},asetpts=PTS-STARTPTS[ahead];"
            f"[atail][ahead]acrossfade=d={c:.3f}:c1=qsin:c2=qsin[afade];"
            f"[amiddle][afade]concat=n=2:v=0:a=1[aout]"
        )
        # Two outputs from one encode
        def build(soft: bool) -> list[str]:
            return [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-progress",
                "pipe:1",
                "-nostats",
                *_hwaccel_prefix(soft),
                "-i",
                str(src),
                "-filter_complex",
                fc,
                "-map",
                "[vopen]",
                "-map",
                "[aopen]",
                *_encoder_args(True, soft=soft),
                str(open_dest),
                "-map",
                "[vout]",
                "-map",
                "[aout]",
                *_encoder_args(True, soft=soft),
                str(unit_dest),
            ]
    else:
        fc = (
            f"{vprep};"
            f"[vfull]split=4[vo][vm][vt][vh];"
            f"[vo]trim=0:{c:.3f},setpts=PTS-STARTPTS[vopen];"
            f"[vm]trim={mid0:.3f}:{mid1:.3f},setpts=PTS-STARTPTS[vmiddle];"
            f"[vt]trim={mid1:.3f}:{d:.3f},setpts=PTS-STARTPTS[vtail];"
            f"[vh]trim=0:{c:.3f},setpts=PTS-STARTPTS[vhead];"
            f"[vtail][vhead]xfade=transition=fade:duration={c:.3f}:offset=0[vfade];"
            f"[vmiddle][vfade]concat=n=2:v=1:a=0[vout]"
        )

        def build(soft: bool) -> list[str]:
            return [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-progress",
                "pipe:1",
                "-nostats",
                *_hwaccel_prefix(soft),
                "-i",
                str(src),
                "-filter_complex",
                fc,
                "-map",
                "[vopen]",
                *_encoder_args(False, soft=soft),
                str(open_dest),
                "-map",
                "[vout]",
                *_encoder_args(False, soft=soft),
                str(unit_dest),
            ]

    def wrapped(pct: float, _l: str) -> None:
        if on_progress:
            on_progress(8 + (pct / 100) * 52, label)

    _run_ffmpeg_with_fallback(
        build,
        duration_hint=unit_hint,
        on_progress=wrapped,
        label=label,
        cancel=cancel,
    )
    return probe(unit_dest), probe(open_dest)


def _make_classic_edge_loopable(
    src: Path,
    dest: Path,
    clip_dur: float,
    fade: float,
    has_audio: bool,
    on_progress: Optional[ProgressCb],
    cancel: Optional[CancelToken] = None,
    *,
    audio_fade: Optional[float] = None,
    open_dest: Optional[Path] = None,
) -> tuple[ProbeInfo, Path]:
    """Long path CapCut blend — returns (unit_info, open_path)."""
    open_path = open_dest or dest.with_name(dest.stem + "__open.mp4")
    unit_info, _open_info = _make_capcut_edge_blend(
        src,
        dest,
        open_path,
        clip_dur,
        fade,
        has_audio,
        on_progress,
        cancel=cancel,
        audio_fade=audio_fade,
        max_fade=MAX_LONG_FADE,
        mirror=False,
        label="Building loop unit (1080p + edge blend)",
    )
    return unit_info, open_path


def _make_blend_loopable(
    src: Path,
    dest: Path,
    clip_dur: float,
    fade: float,
    has_audio: bool,
    on_progress: Optional[ProgressCb],
    cancel: Optional[CancelToken] = None,
    *,
    mirror: bool = False,
    open_dest: Optional[Path] = None,
) -> tuple[ProbeInfo, Path]:
    """Sync CapCut blend — returns (unit_info, open_path)."""
    open_path = open_dest or dest.with_name(dest.stem + "__open.mp4")
    unit_info, _open_info = _make_capcut_edge_blend(
        src,
        dest,
        open_path,
        clip_dur,
        fade,
        has_audio,
        on_progress,
        cancel=cancel,
        mirror=mirror,
        label="Building loop unit (smooth edge blend)",
    )
    return unit_info, open_path


def _make_pingpong_loopable(
    src: Path,
    dest: Path,
    clip_dur: float,
    has_audio: bool,
    on_progress: Optional[ProgressCb],
    cancel: Optional[CancelToken] = None,
    *,
    mirror: bool = False,
) -> ProbeInfo:
    """1080p30 forward→reverse unit so joins land on matching frames."""
    if cancel:
        cancel.check()
    if on_progress:
        on_progress(8, "Building loop unit (ping-pong)")

    d = clip_dur
    vprep = _scale_chain("0:v", "vfull", mirror=mirror)
    # Drop duplicated turnaround frame so the apex isn't held twice
    if has_audio:
        fc = (
            f"{vprep};"
            f"[vfull]split=2[vf][vr];"
            f"[vf]setpts=PTS-STARTPTS[vfwd];"
            f"[vr]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[vrev];"
            f"[vfwd][vrev]concat=n=2:v=1:a=0[vout];"
            f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"asetpts=PTS-STARTPTS,asplit=2[af][ar];"
            f"[af]asetpts=PTS-STARTPTS[afwd];"
            f"[ar]areverse,atrim=start=0.033,asetpts=PTS-STARTPTS[arev];"
            f"[afwd][arev]concat=n=2:v=0:a=1[aout]"
        )
        maps = ["-map", "[vout]", "-map", "[aout]"]
    else:
        fc = (
            f"{vprep};"
            f"[vfull]split=2[vf][vr];"
            f"[vf]setpts=PTS-STARTPTS[vfwd];"
            f"[vr]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[vrev];"
            f"[vfwd][vrev]concat=n=2:v=1:a=0[vout]"
        )
        maps = ["-map", "[vout]"]

    def build(soft: bool) -> list[str]:
        return [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-progress",
            "pipe:1",
            "-nostats",
            *_hwaccel_prefix(soft),
            "-i",
            str(src),
            "-filter_complex",
            fc,
            *maps,
            *_encoder_args(has_audio, soft=soft),
            str(dest),
        ]

    def wrapped(pct: float, label: str) -> None:
        if on_progress:
            on_progress(8 + (pct / 100) * 52, label)

    _run_ffmpeg_with_fallback(
        build,
        duration_hint=max(0.5, d * 2 - 0.05),
        on_progress=wrapped,
        label="Building ping-pong unit",
        cancel=cancel,
    )
    return probe(dest)


def _make_loopable_one_pass(
    src: Path,
    dest: Path,
    clip_dur: float,
    fade: float,
    has_audio: bool,
    on_progress: Optional[ProgressCb],
    cancel: Optional[CancelToken] = None,
    loop_mode: str = DEFAULT_LOOP_MODE,
    *,
    mirror: bool = False,
    open_dest: Optional[Path] = None,
) -> tuple[ProbeInfo, Optional[Path]]:
    """Build loop parts. Returns (unit_probe, open_path|None).

    Blend mode also writes a cold-open file (first C seconds). Ping-pong has no open.
    """
    mode = normalize_loop_mode(loop_mode)
    if mode == "pingpong":
        info = _make_pingpong_loopable(
            src, dest, clip_dur, has_audio, on_progress, cancel=cancel, mirror=mirror
        )
        return info, None
    unit_info, open_path = _make_blend_loopable(
        src,
        dest,
        clip_dur,
        fade,
        has_audio,
        on_progress,
        cancel=cancel,
        mirror=mirror,
        open_dest=open_dest,
    )
    return unit_info, open_path


def _concat_path_line(path: Path) -> str:
    # ffmpeg concat demuxer: quote and escape single quotes
    text = str(path.resolve()).replace("'", r"'\''")
    return f"file '{text}'\n"


def mp4_has_faststart(path: Path) -> bool:
    """True when the moov atom appears before mdat (Finder/QuickTime can show frame 0)."""
    path = Path(path)
    if not path.is_file():
        return False
    with path.open("rb") as fh:
        head = fh.read(8_000_000)
    i = 0
    while i + 8 <= len(head):
        size = int.from_bytes(head[i : i + 4], "big")
        typ = head[i + 4 : i + 8]
        if size == 1 and i + 16 <= len(head):
            size = int.from_bytes(head[i + 8 : i + 16], "big")
            hdr = 16
        else:
            hdr = 8
        if size < hdr:
            break
        if typ == b"moov":
            return True
        if typ == b"mdat":
            return False
        i += size
    return False


def ensure_faststart(
    path: Path,
    *,
    has_audio: bool = True,
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
) -> None:
    """Remux so moov is at the front — fixes blank preview before Play."""
    path = Path(path)
    if not path.is_file():
        return
    if mp4_has_faststart(path):
        return
    if cancel:
        cancel.check()
    if on_progress:
        on_progress(97, "Optimizing for preview")

    tmp = path.with_name(path.stem + ".__fs__.mp4")
    cmd = [
        get_ffmpeg(),
        "-y",
        "-hide_banner",
        "-progress",
        "pipe:1",
        "-nostats",
        "-i",
        str(path),
        "-map",
        "0",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        *branding_metadata_args(has_video=True, has_audio=has_audio),
        str(tmp),
    ]
    try:
        _run_ffmpeg(
            cmd,
            duration_hint=4.0,
            on_progress=(
                (lambda pct, _l: on_progress(97 + pct * 0.02, "Optimizing for preview") if on_progress else None)
            ),
            label="Optimizing for preview",
            cancel=cancel,
        )
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def _fast_concat(
    loopable: Path,
    copies: int,
    target_seconds: float,
    dest: Path,
    work: Path,
    has_audio: bool,
    on_progress: Optional[ProgressCb],
    cancel: Optional[CancelToken] = None,
    *,
    lead: Optional[Path] = None,
) -> None:
    """Repeat the loopable unit with stream-copy — CapCut-like speed.

    Optional `lead` is prepended once (cold open for CapCut edge blend).
    """
    if cancel:
        cancel.check()
    if on_progress:
        on_progress(62, "Stitching long video (fast copy)")

    list_file = work / "concat.txt"
    with list_file.open("w", encoding="utf-8") as fh:
        if lead is not None and Path(lead).is_file():
            fh.write(_concat_path_line(Path(lead)))
        for _ in range(max(0, copies)):
            fh.write(_concat_path_line(loopable))

    def try_copy() -> None:
        # Plain stream-copy — original CapCut-speed Long stitch (no remux flags).
        cmd = [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-progress",
            "pipe:1",
            "-nostats",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-t",
            f"{target_seconds:.3f}",
            "-c",
            "copy",
            str(dest),
        ]
        _run_ffmpeg(
            cmd,
            duration_hint=min(8.0, target_seconds),
            on_progress=(
                (lambda pct, label: on_progress(62 + (pct / 100) * 30, "Stitching long video (fast copy)"))
                if on_progress
                else None
            ),
            label="Stitching long video (fast copy)",
            cancel=cancel,
        )

    try:
        try_copy()
    except CancelledError:
        raise
    except BlenderError:
        # Rare MP4 copy quirk — one VideoToolbox pass, still no multi-hour xfade
        if on_progress:
            on_progress(65, "Stitching long video (hardware encode)")

        def build(soft: bool) -> list[str]:
            return [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-progress",
                "pipe:1",
                "-nostats",
                *_hwaccel_prefix(soft),
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-t",
                f"{target_seconds:.3f}",
                *_encoder_args(has_audio, soft=soft),
                str(dest),
            ]

        def wrapped(pct: float, label: str) -> None:
            if on_progress:
                on_progress(65 + (pct / 100) * 28, label)

        _run_ffmpeg_with_fallback(
            build,
            duration_hint=target_seconds,
            on_progress=wrapped,
            label="Stitching long video",
            cancel=cancel,
        )


def blend_to_length(
    source: str | Path,
    output: str | Path,
    target_seconds: float,
    *,
    fade_seconds: float = DEFAULT_FADE,
    audio_fade_seconds: float = DEFAULT_AUDIO_FADE,
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
) -> dict:
    """
    Build a long-form 1080p MP4 by looping `source` to `target_seconds`.

    Original Long path only: classic forward edge blend → stream-copy concat.
    Ping-pong / overlays / watermark belong on Sync — never here.
    """
    source = Path(source)
    output = Path(output)
    if not source.is_file():
        raise BlenderError(f"Source not found: {source}")
    if target_seconds < 1:
        raise BlenderError("Target length must be at least 1 second.")
    if target_seconds > 6 * 3600:
        raise BlenderError("Target length max is 6 hours.")

    output.parent.mkdir(parents=True, exist_ok=True)
    info = probe(source)
    fade = choose_fade(info.duration, fade_seconds, ceiling=MAX_LONG_FADE)
    audio_fade = choose_fade(info.duration, audio_fade_seconds, ceiling=MAX_LONG_FADE)
    seam = choose_blend_fade(info.duration, max(fade, audio_fade), max_fade=MAX_LONG_FADE)

    if cancel:
        cancel.check()
    _ensure_disk_space(output.parent, _estimate_bytes(target_seconds))
    if on_progress:
        on_progress(1, "Analyzing clip")

    work_root = output.parent / ".work"
    work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="videoblender_", dir=str(work_root)) as tmp:
        work = Path(tmp)
        clip_dur = info.duration
        fade = choose_fade(clip_dur, fade_seconds, ceiling=MAX_LONG_FADE)
        audio_fade = choose_fade(clip_dur, audio_fade_seconds, ceiling=MAX_LONG_FADE)
        seam = choose_blend_fade(clip_dur, max(fade, audio_fade), max_fade=MAX_LONG_FADE)
        has_audio = info.has_audio

        if cancel:
            cancel.check()

        if target_seconds <= clip_dur + 0.05:
            _fit_scaled(source, output, target_seconds, has_audio, on_progress, cancel=cancel)
            n = 1
        else:
            loopable = work / "loopable.mp4"
            open_clip = work / "loopable__open.mp4"
            loop_info, open_path = _make_classic_edge_loopable(
                source,
                loopable,
                clip_dur,
                fade,
                has_audio,
                on_progress,
                cancel=cancel,
                audio_fade=audio_fade,
                open_dest=open_clip,
            )
            unit = loop_info.duration
            open_dur = probe(open_path).duration
            n = copies_needed_with_open(open_dur, unit, target_seconds)
            _fast_concat(
                loopable,
                n,
                target_seconds,
                output,
                work,
                has_audio,
                on_progress,
                cancel=cancel,
                lead=open_path,
            )

        if cancel:
            cancel.check()

    final = probe(output)
    if on_progress:
        on_progress(100, "Done")

    return {
        "output": str(output),
        "source_duration": round(info.duration, 3),
        "target_duration": target_seconds,
        "output_duration": round(final.duration, 3),
        "copies": n,
        "fade_seconds": seam,
        "audio_fade_seconds": seam,
        "width": final.width,
        "height": final.height,
        "fps": final.fps,
        "has_audio": final.has_audio,
        "engine": "fast-loop-onepass",
    }
