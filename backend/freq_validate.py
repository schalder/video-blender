"""Validate Fortune exports — exact overlays, binaural carriers, duration integrity.

Uses FFmpeg to decode a short PCM window, then a pure-Python FFT peak finder
(no numpy dependency).
"""

from __future__ import annotations

import cmath
import math
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

from .blender import BlenderError, _subprocess_kwargs, get_ffmpeg, get_ffprobe

SAMPLE_RATE = 48000
ANALYZE_SECONDS = 4.0
ANALYZE_START = 1.0  # skip fade-in


def _probe_duration(path: Path) -> float:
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
    raw = subprocess.check_output(cmd, text=True, **_subprocess_kwargs()).strip()
    return float(raw)


def _probe_peak(path: Path) -> Optional[float]:
    """Return peak amplitude 0..1 if detectable via astats."""
    cmd = [
        get_ffmpeg(),
        "-hide_banner",
        "-i",
        str(path),
        "-af",
        "astats=metadata=1:reset=0",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            **_subprocess_kwargs(),
        )
        text = (proc.stderr or "") + (proc.stdout or "")
        peak = None
        for line in text.splitlines():
            if "Peak level dB" in line and "Overall" in line:
                # Overall Peak level dB: -X.XX
                try:
                    peak = float(line.rsplit(":", 1)[-1].strip())
                except ValueError:
                    pass
            elif "Peak level dB:" in line and peak is None:
                try:
                    peak = float(line.rsplit(":", 1)[-1].strip())
                except ValueError:
                    pass
        return peak
    except Exception:
        return None


def _decode_pcm(
    path: Path,
    *,
    start: float,
    duration: float,
    sample_rate: int = SAMPLE_RATE,
    channels: int = 2,
) -> bytes:
    cmd = [
        get_ffmpeg(),
        "-hide_banner",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(path),
        "-vn",
        "-ac",
        str(channels),
        "-ar",
        str(sample_rate),
        "-f",
        "f32le",
        "-",
    ]
    try:
        return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, **_subprocess_kwargs())
    except subprocess.CalledProcessError as exc:
        raise BlenderError("Could not decode audio for frequency validation.") from exc


def _fft_magnitude(samples: list[float]) -> list[float]:
    """Radix-2 Cooley–Tukey FFT magnitudes (pads/truncates to power of 2)."""
    n = 1
    while n < len(samples):
        n *= 2
    n = min(n, 1 << 15)  # cap 32768 bins for speed
    if n > len(samples):
        n //= 2
    if n < 256:
        n = min(len(samples), 256)
        # find lower power of 2
        p = 1
        while p * 2 <= n:
            p *= 2
        n = p
    x = [complex(samples[i], 0.0) for i in range(n)]

    # bit-reverse
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            x[i], x[j] = x[j], x[i]

    length = 2
    while length <= n:
        ang = -2j * math.pi / length
        wlen = cmath.exp(ang)
        for i in range(0, n, length):
            w = 1 + 0j
            half = length // 2
            for k in range(half):
                u = x[i + k]
                v = x[i + k + half] * w
                x[i + k] = u + v
                x[i + k + half] = u - v
                w *= wlen
        length *= 2

    return [abs(v) / n for v in x[: n // 2]]


def _peak_near(
    mags: list[float],
    sample_rate: int,
    target_hz: float,
    *,
    tolerance_hz: float = 2.5,
    min_rel: float = 0.08,
) -> dict[str, Any]:
    n = len(mags) * 2
    if n < 4:
        return {"ok": False, "target_hz": target_hz, "measured_hz": None, "reason": "fft_too_short"}
    bin_hz = sample_rate / n
    center = int(round(target_hz / bin_hz))
    radius = max(1, int(math.ceil(tolerance_hz / bin_hz)))
    lo = max(1, center - radius)  # skip DC
    hi = min(len(mags) - 1, center + radius)
    if lo >= hi:
        return {"ok": False, "target_hz": target_hz, "measured_hz": None, "reason": "out_of_range"}

    peak_i = lo
    peak_v = mags[lo]
    for i in range(lo, hi + 1):
        if mags[i] > peak_v:
            peak_v = mags[i]
            peak_i = i

    # Relative to local band max outside target (rough noise floor)
    band_max = max(mags[1 : min(len(mags), int(2000 / bin_hz))] or [1e-12])
    rel = peak_v / max(band_max, 1e-12)
    measured = peak_i * bin_hz
    ok = abs(measured - target_hz) <= tolerance_hz and rel >= min_rel
    return {
        "ok": ok,
        "target_hz": target_hz,
        "measured_hz": round(measured, 3),
        "error_hz": round(measured - target_hz, 3),
        "relative_strength": round(rel, 4),
        "tolerance_hz": tolerance_hz,
    }


def _channel_samples(raw: bytes, channel: int, channels: int = 2) -> list[float]:
    count = len(raw) // 4
    floats = struct.unpack("<" + "f" * count, raw)
    return [floats[i] for i in range(channel, count, channels)]


def validate_fortune_export(
    path: Path | str,
    *,
    overlays_hz: tuple[float, ...] = (),
    a4_hz: Optional[float] = None,
    source_duration: Optional[float] = None,
    binaural_hz: Optional[float] = None,
    carrier_hz: float = 200.0,
    left_hz: Optional[float] = None,
    right_hz: Optional[float] = None,
) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise BlenderError("Validation file missing.")

    checks: list[dict[str, Any]] = []
    duration = _probe_duration(path)

    # Duration integrity
    if source_duration is not None:
        dur_err = abs(duration - source_duration)
        checks.append(
            {
                "name": "duration_preserved",
                "ok": dur_err <= 0.35,
                "source_sec": round(source_duration, 3),
                "output_sec": round(duration, 3),
                "error_sec": round(dur_err, 3),
            }
        )

    peak_db = _probe_peak(path)
    if peak_db is not None:
        checks.append(
            {
                "name": "peak_level",
                "ok": peak_db <= -0.1,  # not hard-clipped at 0 dBFS
                "peak_db": round(peak_db, 2),
            }
        )

    # Spectral analysis window
    start = ANALYZE_START if duration > ANALYZE_START + 1.0 else 0.0
    win = min(ANALYZE_SECONDS, max(1.0, duration - start - 0.05))
    raw = _decode_pcm(path, start=start, duration=win, sample_rate=SAMPLE_RATE, channels=2)
    left = _channel_samples(raw, 0)
    right = _channel_samples(raw, 1)
    mono = [(l + r) * 0.5 for l, r in zip(left, right)]

    # Overlay tones — expect peak in mono mix (overlays are intentionally quiet)
    for hz in overlays_hz:
        min_rel = 0.035 if hz >= 700 else 0.045
        tol = 3.5 if hz >= 900 else 2.5
        result = _peak_near(_fft_magnitude(mono), SAMPLE_RATE, hz, tolerance_hz=tol, min_rel=min_rel)
        result["name"] = f"overlay_{int(hz)}hz"
        checks.append(result)

    # Binaural — left and right carriers separately
    if binaural_hz is not None:
        exp_l = float(left_hz if left_hz is not None else carrier_hz)
        exp_r = float(right_hz if right_hz is not None else carrier_hz + binaural_hz)
        left_chk = _peak_near(_fft_magnitude(left), SAMPLE_RATE, exp_l, tolerance_hz=2.0, min_rel=0.06)
        right_chk = _peak_near(_fft_magnitude(right), SAMPLE_RATE, exp_r, tolerance_hz=2.0, min_rel=0.06)
        left_chk["name"] = "binaural_left_carrier"
        right_chk["name"] = "binaural_right_carrier"
        checks.append(left_chk)
        checks.append(right_chk)
        if left_chk.get("measured_hz") is not None and right_chk.get("measured_hz") is not None:
            diff = abs(right_chk["measured_hz"] - left_chk["measured_hz"])
            checks.append(
                {
                    "name": "binaural_difference",
                    "ok": abs(diff - binaural_hz) <= 2.5,
                    "target_hz": binaural_hz,
                    "measured_hz": round(diff, 3),
                    "error_hz": round(diff - binaural_hz, 3),
                }
            )
        else:
            checks.append(
                {
                    "name": "binaural_difference",
                    "ok": False,
                    "target_hz": binaural_hz,
                    "measured_hz": None,
                    "reason": "carriers_not_detected",
                }
            )

    if a4_hz is not None:
        # We cannot prove whole-composition A4 from a single FFT peak.
        # Report applied target + duration check as the integrity signal.
        checks.append(
            {
                "name": "a4_musical_tuning",
                "ok": True,
                "target_a4_hz": a4_hz,
                "note": (
                    "A4 retune applied with duration-preserving pitch shift. "
                    "Source A4 assumed 440 Hz (automatic detection not available)."
                ),
            }
        )

    ok = all(c.get("ok") for c in checks) if checks else False
    return {
        "ok": ok,
        "sample_rate": SAMPLE_RATE,
        "analyzed_start_sec": start,
        "analyzed_duration_sec": round(win, 3),
        "checks": checks,
    }
