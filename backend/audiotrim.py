"""Tune tab helpers: waveform peaks + build a trimmed WAV from kept sections."""

from __future__ import annotations

import array
import json
import subprocess
from pathlib import Path
from typing import Any, Optional

from .blender import (
    BlenderError,
    CancelToken,
    ProgressCb,
    _subprocess_kwargs,
    get_ffmpeg,
)

MIN_SEGMENT = 0.3  # seconds — shortest section we will keep
CUT_FADE = 0.25  # seconds — fade / crossfade at edited edges when enabled
PEAK_RATE = 2000  # Hz mono decode for waveform drawing only
EDGE_EPS = 0.02


def parse_segments(raw: str, duration: float) -> Optional[list[tuple[float, float]]]:
    """Parse JSON `[[start,end],...]` (kept sections, seconds).

    Returns None when the list is empty or covers the whole track (no trim needed).
    """
    text = (raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BlenderError("Trim sections are not valid JSON.") from exc
    if not isinstance(data, list) or not data:
        return None

    segs: list[tuple[float, float]] = []
    for item in data:
        try:
            start, end = float(item[0]), float(item[1])
        except (TypeError, ValueError, IndexError) as exc:
            raise BlenderError("Each trim section must be [start, end] seconds.") from exc
        start = max(0.0, min(start, duration))
        end = max(0.0, min(end, duration))
        if end - start < 1e-3:
            continue
        segs.append((start, end))

    if not segs:
        raise BlenderError("Nothing left to keep after trimming.")

    segs.sort()
    merged: list[tuple[float, float]] = [segs[0]]
    for start, end in segs[1:]:
        last_s, last_e = merged[-1]
        if start <= last_e + 1e-3:  # overlapping or contiguous → one section
            merged[-1] = (last_s, max(last_e, end))
        else:
            merged.append((start, end))

    for start, end in merged:
        if end - start < MIN_SEGMENT:
            raise BlenderError(f"Each kept section must be at least {MIN_SEGMENT:g}s long.")

    if len(merged) == 1 and merged[0][0] <= EDGE_EPS and merged[0][1] >= duration - EDGE_EPS:
        return None
    return merged


def _join_fade(segs: list[tuple[float, float]]) -> float:
    shortest = min(e - s for s, e in segs)
    return max(0.02, min(CUT_FADE, shortest * 0.5))


def trimmed_length(segs: list[tuple[float, float]], fades: bool) -> float:
    total = sum(e - s for s, e in segs)
    if fades and len(segs) > 1:
        total -= (len(segs) - 1) * _join_fade(segs)
    return max(0.0, total)


def build_trimmed_wav(
    source: Path,
    segs: list[tuple[float, float]],
    dest: Path,
    *,
    duration: float,
    fades: bool,
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
) -> float:
    """Render kept sections to a 48 kHz stereo 24-bit WAV. Returns output length."""
    from .tuner import _run_progress  # local import: tuner imports blender only

    n = len(segs)
    base = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    join_d = _join_fade(segs) if n > 1 else 0.0

    def seg_chain(i: int) -> str:
        s, e = segs[i]
        chain = f"atrim=start={s:.6f}:end={e:.6f},asetpts=PTS-STARTPTS"
        if fades:
            f_in = i == 0 and s > EDGE_EPS
            f_out = i == n - 1 and e < duration - EDGE_EPS
            fd = max(0.02, min(CUT_FADE, (e - s) * 0.5))
            if f_in:
                chain += f",afade=t=in:st=0:d={fd:.4f}:curve=qsin"
            if f_out:
                chain += f",afade=t=out:st={max(0.0, (e - s) - fd):.4f}:d={fd:.4f}:curve=qsin"
        return chain

    parts: list[str] = []
    if n == 1:
        parts.append(f"[0:a]{base},{seg_chain(0)}[s0]")
        parts.append("[s0]anull[out]")
    else:
        outs = "".join(f"[r{i}]" for i in range(n))
        parts.append(f"[0:a]{base},asplit={n}{outs}")
        for i in range(n):
            parts.append(f"[r{i}]{seg_chain(i)}[s{i}]")
        if fades:
            prev = "[s0]"
            for i in range(1, n):
                label = "[out]" if i == n - 1 else f"[x{i}]"
                parts.append(
                    f"{prev}[s{i}]acrossfade=d={join_d:.4f}:c1=qsin:c2=qsin{label}"
                )
                prev = label
        else:
            ins = "".join(f"[s{i}]" for i in range(n))
            parts.append(f"{ins}concat=n={n}:v=0:a=1[out]")

    out_len = trimmed_length(segs, fades)
    cmd = [
        get_ffmpeg(),
        "-y",
        "-hide_banner",
        "-progress",
        "pipe:1",
        "-nostats",
        "-i",
        str(source),
        "-vn",
        "-filter_complex",
        ";".join(parts),
        "-map",
        "[out]",
        "-c:a",
        "pcm_s24le",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(dest),
    ]
    _run_progress(
        cmd,
        duration=max(0.5, out_len),
        on_progress=on_progress,
        label="Trimming music",
        cancel=cancel,
    )
    return out_len


def waveform_peaks(path: Path, duration: float, bins: int = 1200) -> list[float]:
    """Low-rate decode → per-bin peak (0..1) for drawing the timeline."""
    bins = max(100, min(4000, int(bins)))
    cmd = [
        get_ffmpeg(),
        "-v",
        "error",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(PEAK_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            **_subprocess_kwargs(),
        )
    except OSError as exc:
        raise BlenderError("Could not read audio for the waveform.") from exc
    if proc.returncode != 0 or not proc.stdout:
        raise BlenderError("Could not read audio for the waveform.")

    samples = array.array("h")
    raw = proc.stdout
    samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
    total = len(samples)
    if total == 0:
        return [0.0] * bins

    peaks: list[float] = []
    for i in range(bins):
        a = int(i * total / bins)
        b = max(a + 1, int((i + 1) * total / bins))
        chunk = samples[a:b]
        hi = max(chunk)
        lo = min(chunk)
        peaks.append(float(max(hi, -lo)))
    top = max(peaks) or 1.0
    return [round(p / top, 3) for p in peaks]


def trim_summary(
    segs: list[tuple[float, float]],
    *,
    source_duration: float,
    kept_duration: float,
    fades: bool,
) -> dict[str, Any]:
    return {
        "sections": [[round(s, 3), round(e, 3)] for s, e in segs],
        "source_duration": round(source_duration, 3),
        "kept_duration": round(kept_duration, 3),
        "fades": bool(fades),
    }
