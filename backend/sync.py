"""Sync mode — loop short clips to a music bed with smooth seams + 4K badge."""

from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .blender import (
    WIDTH,
    BlenderError,
    CancelToken,
    ProgressCb,
    _concat_path_line,
    _encoder_args,
    _fast_concat,
    _hwaccel_prefix,
    _make_loopable_one_pass,
    _run_ffmpeg,
    _run_ffmpeg_with_fallback,
    _subprocess_kwargs,
    branding_metadata_args,
    choose_blend_fade,
    choose_fade,
    copies_needed,
    copies_needed_with_open,
    ensure_faststart,
    get_ffmpeg,
    get_ffprobe,
    probe,
)
@dataclass
class SyncClipSpec:
    path: Path
    loops: int = 1
    mute: bool = True


def _audio_duration(path: Path) -> float:
    cmd = [
        get_ffprobe(),
        "-v",
        "quiet",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        raw = subprocess.check_output(cmd, text=True, **_subprocess_kwargs()).strip()
        dur = float(raw)
    except (subprocess.CalledProcessError, ValueError) as exc:
        raise BlenderError("Could not read music duration.") from exc
    if dur <= 0:
        raise BlenderError("Music duration is invalid.")
    return dur


def _fit_music(music: Path, dest: Path, target: float, cancel: Optional[CancelToken]) -> None:
    """Loop or trim music to exactly `target` seconds (stereo AAC-ready WAV)."""
    if cancel:
        cancel.check()
    # aloop + atrim is reliable for seamless music beds
    cmd = [
        get_ffmpeg(),
        "-y",
        "-hide_banner",
        "-progress",
        "pipe:1",
        "-nostats",
        "-stream_loop",
        "-1",
        "-i",
        str(music),
        "-t",
        f"{target:.3f}",
        "-vn",
        "-af",
        "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
        "-c:a",
        "pcm_s16le",
        str(dest),
    ]
    _run_ffmpeg(cmd, duration_hint=min(target, 30.0), on_progress=None, label="Preparing music", cancel=cancel)


def _build_clip_audio_bed(
    clips: list[tuple[SyncClipSpec, float]],
    dest: Path,
    target: float,
    work: Path,
    cancel: Optional[CancelToken],
) -> bool:
    """
    Build a timeline of clip audio matching the video sequence.
    Muted clips → silence of the same length. Returns False if everything muted.
    """
    if all(c.mute for c, _ in clips):
        return False
    if cancel:
        cancel.check()

    parts: list[Path] = []
    for idx, (spec, unit_dur) in enumerate(clips):
        seg_dur = unit_dur * max(1, spec.loops)
        part = work / f"aclip_{idx}.wav"
        if spec.mute or not probe(spec.path).has_audio:
            cmd = [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-f",
                "lavfi",
                "-i",
                f"anullsrc=channel_layout=stereo:sample_rate=48000",
                "-t",
                f"{seg_dur:.3f}",
                "-c:a",
                "pcm_s16le",
                str(part),
            ]
            _run_ffmpeg(cmd, duration_hint=min(seg_dur, 8.0), label="Silence bed", cancel=cancel)
        else:
            cmd = [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-stream_loop",
                "-1",
                "-i",
                str(spec.path),
                "-t",
                f"{seg_dur:.3f}",
                "-vn",
                "-af",
                "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
                "-c:a",
                "pcm_s16le",
                str(part),
            ]
            _run_ffmpeg(cmd, duration_hint=min(seg_dur, 12.0), label="Clip audio", cancel=cancel)
        parts.append(part)

    list_file = work / "audio_concat.txt"
    with list_file.open("w", encoding="utf-8") as fh:
        for p in parts:
            fh.write(_concat_path_line(p))
    cmd = [
        get_ffmpeg(),
        "-y",
        "-hide_banner",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_file),
        "-t",
        f"{target:.3f}",
        "-c:a",
        "pcm_s16le",
        str(dest),
    ]
    _run_ffmpeg(cmd, duration_hint=min(target, 12.0), label="Merging clip audio", cancel=cancel)
    return True


def _overlay_badge(video: Path, badge: Path, dest: Path, duration: float, cancel: Optional[CancelToken]) -> None:
    if cancel:
        cancel.check()
    # ~10% of frame width, 24px inset from top-left
    fc = (
        f"[1:v]scale={int(WIDTH * 0.11)}:-1,format=rgba,colorchannelmixer=aa=0.92[logo];"
        f"[0:v][logo]overlay=24:24:format=auto[vout]"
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
            str(video),
            "-i",
            str(badge),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-an",
            *_encoder_args(False, soft=soft),
            "-t",
            f"{duration:.3f}",
            str(dest),
        ]

    _run_ffmpeg_with_fallback(
        build,
        duration_hint=min(duration, 20.0),
        on_progress=None,
        label="Adding 4K badge",
        cancel=cancel,
    )


def _mux_av(
    video: Path,
    music: Path,
    dest: Path,
    duration: float,
    clip_audio: Optional[Path],
    cancel: Optional[CancelToken],
    on_progress: Optional[ProgressCb],
) -> None:
    if cancel:
        cancel.check()
    if clip_audio and clip_audio.is_file():
        fc = (
            "[1:a]volume=1.0[a_music];"
            "[2:a]volume=0.35[a_clip];"
            "[a_music][a_clip]amix=inputs=2:duration=first:dropout_transition=0,volume=1.1[aout]"
        )
        cmd = [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-progress",
            "pipe:1",
            "-nostats",
            "-i",
            str(video),
            "-i",
            str(music),
            "-i",
            str(clip_audio),
            "-filter_complex",
            fc,
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-t",
            f"{duration:.3f}",
            "-movflags",
            "+faststart",
            *branding_metadata_args(has_video=True, has_audio=True),
            str(dest),
        ]
    else:
        cmd = [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-progress",
            "pipe:1",
            "-nostats",
            "-i",
            str(video),
            "-i",
            str(music),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-t",
            f"{duration:.3f}",
            "-movflags",
            "+faststart",
            *branding_metadata_args(has_video=True, has_audio=True),
            str(dest),
        ]

    def wrapped(pct: float, label: str) -> None:
        if on_progress:
            on_progress(88 + (pct / 100) * 10, "Muxing final video")

    _run_ffmpeg(cmd, duration_hint=min(duration, 20.0), on_progress=wrapped if on_progress else None, label="Muxing", cancel=cancel)


def sync_output_path(music: Path) -> Path:
    stem = re.sub(r"[^\w\s.\-()+=@#&]", "_", music.stem, flags=re.UNICODE).strip(" ._") or "sync"
    name = f"Sync_{stem}.mp4"
    dest = music.parent / name
    if not dest.exists():
        return dest
    n = 1
    while True:
        candidate = music.parent / f"Sync_{stem} ({n}).mp4"
        if not candidate.exists():
            return candidate
        n += 1


def sync_generate(
    clips: list[SyncClipSpec],
    music: Path,
    output: Path,
    *,
    fade_seconds: float = 1.25,
    loop_mode: str = "pingpong",
    mirror: bool = False,
    badge: bool = True,
    lower_thirds: Optional[list] = None,
    watermark: str = "",
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
) -> dict[str, Any]:
    from .blender import normalize_loop_mode
    from .overlays import (
        LowerThirdSpec,
        apply_overlays,
        burn_static_overlays,
        parse_lower_thirds,
        parse_watermark,
    )

    if not clips:
        raise BlenderError("Add at least one video clip.")
    if not music.is_file():
        raise BlenderError("Music track not found.")
    for c in clips:
        if not c.path.is_file():
            raise BlenderError(f"Clip missing: {c.path.name}")
        if c.loops < 1 or c.loops > 99:
            raise BlenderError("Loop count must be between 1 and 99.")

    mode = normalize_loop_mode(loop_mode)
    do_mirror = bool(mirror)
    wm = parse_watermark(watermark)
    if lower_thirds and lower_thirds and isinstance(lower_thirds[0], LowerThirdSpec):
        lt_specs: list[LowerThirdSpec] = list(lower_thirds)  # type: ignore[arg-type]
    else:
        lt_specs = parse_lower_thirds(lower_thirds)

    show_badge = bool(badge)
    need_static = show_badge or bool(wm)
    need_lt = bool(lt_specs)
    music_dur = _audio_duration(music)
    if on_progress:
        on_progress(3, "Analyzing clips & music")

    output.parent.mkdir(parents=True, exist_ok=True)
    work_root = output.parent / ".work_sync"
    work_root.mkdir(parents=True, exist_ok=True)

    overlay_meta: dict[str, Any] = {"badge": False, "lower_thirds": 0, "watermark": "", "scheduled": []}

    with tempfile.TemporaryDirectory(prefix="vbsync_", dir=str(work_root)) as tmp:
        work = Path(tmp)
        # (spec, unit_path, unit_dur, open_path|None)
        prepared: list[tuple[SyncClipSpec, Path, float, Optional[Path]]] = []

        for i, spec in enumerate(clips):
            if cancel:
                cancel.check()
            info = probe(spec.path)
            fade = choose_blend_fade(info.duration, fade_seconds) if mode == "blend" else 0.0
            unit = work / f"loopable_{i}.mp4"
            open_clip = work / f"loopable_open_{i}.mp4"
            # Visual loop unit is always video-only — clip audio handled separately
            def prog(pct: float, label: str, idx=i, n=len(clips)) -> None:
                if on_progress:
                    base = 6 + (idx / max(1, n)) * 36
                    on_progress(base + (pct / 100) * (36 / max(1, n)), f"Clip {idx + 1}/{n}: {label}")

            loop_info, open_path = _make_loopable_one_pass(
                spec.path,
                unit,
                info.duration,
                fade,
                False,
                prog,
                cancel=cancel,
                loop_mode=mode,
                mirror=do_mirror,
                open_dest=open_clip if mode == "blend" else None,
            )
            unit_path = unit
            unit_dur = loop_info.duration
            lead_path = open_path

            # Bake badge/watermark into short unit (+ open) → stream-copy forever
            if need_static:

                def stamp_prog(pct: float, label: str, idx=i, n=len(clips)) -> None:
                    if on_progress:
                        base = 42 + (idx / max(1, n)) * 6
                        on_progress(base + (pct / 100) * (6 / max(1, n)), f"Clip {idx + 1}/{n}: {label}")

                stamped = work / f"loopable_ov_{i}.mp4"
                static_meta = burn_static_overlays(
                    unit,
                    stamped,
                    badge=show_badge,
                    watermark=wm,
                    on_progress=stamp_prog,
                    cancel=cancel,
                    progress_base=0.0,
                    progress_span=100.0,
                )
                overlay_meta["badge"] = static_meta.get("badge", False)
                overlay_meta["watermark"] = static_meta.get("watermark", "")
                unit_path = stamped
                unit_dur = probe(stamped).duration
                if lead_path and lead_path.is_file():
                    stamped_open = work / f"loopable_open_ov_{i}.mp4"
                    burn_static_overlays(
                        lead_path,
                        stamped_open,
                        badge=show_badge,
                        watermark=wm,
                        on_progress=None,
                        cancel=cancel,
                        progress_base=0.0,
                        progress_span=100.0,
                    )
                    lead_path = stamped_open

            prepared.append((spec, unit_path, unit_dur, lead_path))

        # Target length
        if len(prepared) == 1:
            unit_dur = prepared[0][2]
            lead = prepared[0][3]
            target = music_dur
            open_dur = probe(lead).duration if lead and lead.is_file() else 0.0
            copies = (
                copies_needed_with_open(open_dur, unit_dur, target)
                if lead
                else copies_needed(unit_dur, target)
            )
            video_plain = work / "video_plain.mp4"
            if on_progress:
                on_progress(50, "Stitching clip to music length")
            _fast_concat(
                prepared[0][1],
                copies,
                target,
                video_plain,
                work,
                False,
                (lambda pct, label: on_progress(50 + (pct / 100) * 18, label) if on_progress else None),
                cancel=cancel,
                lead=lead,
            )
            # For single-clip unmuted audio bed length = target (music length)
            clip_audio_specs = [(SyncClipSpec(prepared[0][0].path, max(1, copies), prepared[0][0].mute), unit_dur)]
        else:
            # Multi: each clip plays `loops` times; music stretched to video total
            segs: list[Path] = []
            total = 0.0
            for i, (spec, unit, unit_dur, lead) in enumerate(prepared):
                seg = work / f"seg_{i}.mp4"
                seg_copies = max(1, spec.loops)
                open_dur = probe(lead).duration if lead and lead.is_file() else 0.0
                if lead:
                    # open once + (loops) units — approx loops worth of body
                    n_units = max(1, seg_copies)
                    seg_len = open_dur + unit_dur * n_units
                    _fast_concat(
                        unit,
                        n_units,
                        seg_len,
                        seg,
                        work,
                        False,
                        None,
                        cancel=cancel,
                        lead=lead,
                    )
                else:
                    seg_len = unit_dur * seg_copies
                    _fast_concat(
                        unit,
                        seg_copies,
                        seg_len,
                        seg,
                        work,
                        False,
                        None,
                        cancel=cancel,
                    )
                segs.append(seg)
                total += seg_len
            target = total
            list_file = work / "segs.txt"
            with list_file.open("w", encoding="utf-8") as fh:
                for s in segs:
                    fh.write(_concat_path_line(s))
            video_plain = work / "video_plain.mp4"
            if on_progress:
                on_progress(52, "Joining clip sequence")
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
                "-c",
                "copy",
                str(video_plain),
            ]
            _run_ffmpeg(cmd, duration_hint=min(8.0, target), label="Joining clips", cancel=cancel)
            clip_audio_specs = [(spec, unit_dur) for spec, _unit, unit_dur, _lead in prepared]

        music_wav = work / "music.wav"
        if on_progress:
            on_progress(68, "Fitting music length")
        _fit_music(music, music_wav, target, cancel)

        clip_wav = work / "clips_audio.wav"
        has_clip_audio = _build_clip_audio_bed(clip_audio_specs, clip_wav, target, work, cancel)

        video_for_mux = video_plain
        if need_lt:
            overlaid = work / "video_overlay.mp4"
            if on_progress:
                on_progress(78, "Burning lower thirds")
            lt_meta = apply_overlays(
                video_plain,
                overlaid,
                badge=False,
                lower_thirds=lt_specs,
                watermark="",
                on_progress=on_progress,
                cancel=cancel,
                progress_base=78.0,
                progress_span=8.0,
                label="Burning lower thirds",
            )
            overlay_meta["lower_thirds"] = lt_meta.get("lower_thirds", 0)
            overlay_meta["scheduled"] = lt_meta.get("scheduled", [])
            video_for_mux = overlaid

        if on_progress:
            on_progress(88, "Muxing final video")
        _mux_av(
            video_for_mux,
            music_wav,
            output,
            target,
            clip_wav if has_clip_audio else None,
            cancel,
            on_progress,
        )

    ensure_faststart(
        output,
        has_audio=True,
        on_progress=on_progress,
        cancel=cancel,
    )
    if on_progress:
        on_progress(100, "Done")

    final = probe(output)
    return {
        "output": str(output),
        "filename": output.name,
        "folder": str(output.parent),
        "duration": round(final.duration, 3),
        "width": final.width,
        "height": final.height,
        "clips": len(clips),
        "music_duration": round(music_dur, 3),
        "muted_clips": sum(1 for c in clips if c.mute),
        "loop_mode": mode,
        "fade_seconds": fade_seconds if mode == "blend" else 0.0,
        "mirror": do_mirror,
        "badge": overlay_meta.get("badge", False),
        "lower_thirds": overlay_meta.get("lower_thirds", 0),
        "watermark": overlay_meta.get("watermark", ""),
        "lower_third_schedule": overlay_meta.get("scheduled", []),
    }
