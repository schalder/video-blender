"""Fortune frequency engine — accurate 3-mode processing.

Modes (never interchangeable):
  A) Musical A4 tuning (432 / 444 only) — pitch-shift, preserve duration/BPM
  B) Exact sine overlays (528 / 777 / 888 / 963 / 1111) — music unchanged
  C) True stereo binaural beats — L/R carriers, never mono-summed

Legacy Healing / Meditation / Sleep / Regeneration presets are NOT handled here.
"""

from __future__ import annotations

import math
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .blender import (
    BlenderError,
    CancelToken,
    ProgressCb,
    _subprocess_kwargs,
    branding_metadata_args,
    get_ffmpeg,
)
from .freq_validate import validate_fortune_export
from .tuner import (
    A440,
    _atempo_chain,
    _probe_duration,
    _run_progress,
)

SAMPLE_RATE = 48000
DEFAULT_OVERLAY_DB = -33.0  # ~ -30 to -36 dB comfortable range
DEFAULT_BINAURAL_DB = -34.0
CARRIER_HZ = 200.0
FADE_SEC = 0.6


def db_to_amp(db: float) -> float:
    return 10.0 ** (float(db) / 20.0)


@dataclass(frozen=True)
class FortuneSpec:
    """Processing blueprint for one Fortune preset."""

    mode: str  # overlay | multi_overlay | combined | binaural
    mode_label: str
    a4_hz: Optional[float] = None
    overlays_hz: tuple[float, ...] = ()
    overlay_db: float = DEFAULT_OVERLAY_DB
    binaural_hz: Optional[float] = None
    carrier_hz: float = CARRIER_HZ
    binaural_db: float = DEFAULT_BINAURAL_DB


# Exact configs for the 8 Fortune presets (ids match TunePreset.id)
FORTUNE_SPECS: dict[str, FortuneSpec] = {
    "1111": FortuneSpec(
        mode="overlay",
        mode_label="Exact Tone Overlay",
        overlays_hz=(1111.0,),
    ),
    "777": FortuneSpec(
        mode="overlay",
        mode_label="Exact Tone Overlay",
        overlays_hz=(777.0,),
    ),
    "888": FortuneSpec(
        mode="overlay",
        mode_label="Exact Tone Overlay",
        overlays_hz=(888.0,),
    ),
    "528+888": FortuneSpec(
        mode="multi_overlay",
        mode_label="Multi-Frequency Overlay",
        overlays_hz=(528.0, 888.0),
    ),
    "963": FortuneSpec(
        mode="overlay",
        mode_label="Exact Tone Overlay",
        overlays_hz=(963.0,),
    ),
    "888+28+432": FortuneSpec(
        mode="combined",
        mode_label="A4 Tuning + Overlay + Binaural",
        a4_hz=432.0,
        overlays_hz=(888.0,),
        binaural_hz=28.0,
    ),
    "444+888": FortuneSpec(
        mode="combined",
        mode_label="A4 Tuning + Overlay",
        a4_hz=444.0,
        overlays_hz=(888.0,),
    ),
    "gamma40": FortuneSpec(
        mode="binaural",
        mode_label="Binaural Beat",
        binaural_hz=40.0,
    ),
}


def get_fortune_spec(preset_id: str) -> Optional[FortuneSpec]:
    return FORTUNE_SPECS.get(preset_id)


def is_fortune_preset(preset_id: Optional[str]) -> bool:
    return bool(preset_id and preset_id in FORTUNE_SPECS)


def _a4_pitch_filter(target_a4: float, source_a4: float = A440, sample_rate: int = SAMPLE_RATE) -> str:
    """High-quality-ish concert retune via asetrate + atempo (duration preserved).

    Rubber Band is not available in the bundled FFmpeg build, so we use the
    resample-clock method which keeps BPM/duration identical after atempo restore.
    """
    ratio = float(target_a4) / float(source_a4)
    if abs(ratio - 1.0) < 1e-9:
        return f"aresample={sample_rate},aformat=sample_fmts=fltp:channel_layouts=stereo"
    new_rate = max(1000, int(round(sample_rate * ratio)))
    return (
        f"asetrate={new_rate},"
        f"aresample={sample_rate},"
        f"{_atempo_chain(1.0 / ratio)},"
        f"aformat=sample_fmts=fltp:channel_layouts=stereo"
    )


def _overlay_layers(
    tones: tuple[float, ...],
    duration: float,
    *,
    gain_db: float,
    sample_rate: int = SAMPLE_RATE,
) -> tuple[str, list[str]]:
    """Exact sine overlays with fades; independent equal share of gain budget."""
    if not tones:
        return "", []
    amp = db_to_amp(gain_db) / max(1, len(tones))
    fade_in = min(FADE_SEC, max(0.05, duration * 0.02))
    fade_out = fade_in
    out_st = max(0.0, duration - fade_out)
    chunks: list[str] = []
    labels: list[str] = []
    for i, hz in enumerate(tones):
        lab = f"fo{i}"
        chunks.append(
            f"sine=frequency={hz:.6f}:sample_rate={sample_rate}:duration={duration:.6f},"
            f"afade=t=in:st=0:d={fade_in:.4f},"
            f"afade=t=out:st={out_st:.4f}:d={fade_out:.4f},"
            f"volume={amp:.8f},"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo[{lab}]"
        )
        labels.append(lab)
    return ";".join(chunks), labels


def _binaural_layer(
    beat_hz: float,
    duration: float,
    *,
    carrier_hz: float = CARRIER_HZ,
    gain_db: float = DEFAULT_BINAURAL_DB,
    sample_rate: int = SAMPLE_RATE,
) -> tuple[str, str, float, float]:
    """True stereo binaural: left=carrier, right=carrier+beat."""
    left = float(carrier_hz)
    right = float(carrier_hz) + float(beat_hz)
    amp = db_to_amp(gain_db)
    fade_in = min(FADE_SEC, max(0.05, duration * 0.02))
    fade_out = fade_in
    out_st = max(0.0, duration - fade_out)
    fc = (
        f"sine=frequency={left:.6f}:sample_rate={sample_rate}:duration={duration:.6f}[fbl];"
        f"sine=frequency={right:.6f}:sample_rate={sample_rate}:duration={duration:.6f}[fbr];"
        f"[fbl][fbr]join=inputs=2:channel_layout=stereo,"
        f"afade=t=in:st=0:d={fade_in:.4f},"
        f"afade=t=out:st={out_st:.4f}:d={fade_out:.4f},"
        f"volume={amp:.8f},"
        f"aformat=sample_fmts=fltp:channel_layouts=stereo[fbin]"
    )
    return fc, "fbin", left, right


def _encode_args(path: Path) -> list[str]:
    if path.suffix.lower() == ".m4a":
        codec = ["-c:a", "aac", "-b:a", "192k"]
    elif path.suffix.lower() == ".wav":
        codec = ["-c:a", "pcm_s24le"]
    else:
        codec = ["-c:a", "libmp3lame", "-b:a", "192k"]
    return codec + branding_metadata_args(has_video=False, has_audio=True)


def tune_fortune(
    source: Path,
    output: Path,
    *,
    preset_id: str,
    label: str,
    overlay_db: Optional[float] = None,
    source_a4: float = A440,
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
    validate: bool = True,
) -> dict[str, Any]:
    """Process one Fortune preset with the accurate 3-mode engine."""
    spec = get_fortune_spec(preset_id)
    if spec is None:
        raise BlenderError(f"Not a Fortune preset: {preset_id}")

    source = Path(source)
    output = Path(output)
    if not source.is_file():
        raise BlenderError(f"Source not found: {source}")

    tone_db = float(overlay_db if overlay_db is not None else spec.overlay_db)
    # Clamp to safe listening range
    tone_db = max(-48.0, min(-18.0, tone_db))
    binaural_db = max(-48.0, min(-18.0, float(spec.binaural_db)))

    duration = _probe_duration(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = SAMPLE_RATE

    # A4 source: we assume 440 unless caller provides otherwise.
    # Reliable automatic detection is not available without extra pitch libs.
    tuning_assumed = True
    source_a4 = float(source_a4) if source_a4 else A440

    if on_progress:
        on_progress(3, "Analyzing audio")

    with tempfile.TemporaryDirectory(prefix="vbfortune_", dir=str(output.parent)) as tmp:
        work = Path(tmp)
        staged = work / "staged.wav"

        if on_progress:
            msg = "Applying A4 musical tuning" if spec.a4_hz else "Preparing original music"
            on_progress(8, msg)

        if spec.a4_hz:
            pitch_af = _a4_pitch_filter(spec.a4_hz, source_a4, sample_rate)
        else:
            pitch_af = f"aresample={sample_rate},aformat=sample_fmts=fltp:channel_layouts=stereo"

        cmd1 = [
            get_ffmpeg(),
            "-y",
            "-hide_banner",
            "-progress",
            "pipe:1",
            "-nostats",
            "-i",
            str(source),
            "-vn",
            "-af",
            pitch_af,
            "-c:a",
            "pcm_f32le",
            str(staged),
        ]
        _run_progress(
            cmd1,
            duration=duration,
            on_progress=(lambda pct, _l: on_progress(8 + pct * 0.4, "Preparing music") if on_progress else None),
            label="Preparing music",
            cancel=cancel,
        )

        has_layers = bool(spec.overlays_hz) or spec.binaural_hz is not None
        left_c = right_c = None

        if not has_layers:
            if on_progress:
                on_progress(70, "Exporting")
            cmd_out = [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-progress",
                "pipe:1",
                "-nostats",
                "-i",
                str(staged),
                "-af",
                "alimiter=limit=0.95:level=disabled",
                *_encode_args(output),
                "-ar",
                str(sample_rate),
                "-ac",
                "2",
                str(output),
            ]
            _run_progress(
                cmd_out,
                duration=duration,
                on_progress=(lambda pct, _l: on_progress(70 + pct * 0.28, "Exporting") if on_progress else None),
                label="Exporting",
                cancel=cancel,
            )
        else:
            if on_progress:
                on_progress(55, "Mixing exact frequency layers")
            parts: list[str] = []
            mix_inputs = ["[0:a]"]

            tone_fc, tone_labs = _overlay_layers(
                spec.overlays_hz, duration, gain_db=tone_db, sample_rate=sample_rate
            )
            if tone_fc:
                parts.append(tone_fc)
                mix_inputs.extend(f"[{lab}]" for lab in tone_labs)

            if spec.binaural_hz is not None:
                bfc, blab, left_c, right_c = _binaural_layer(
                    spec.binaural_hz,
                    duration,
                    carrier_hz=spec.carrier_hz,
                    gain_db=binaural_db,
                    sample_rate=sample_rate,
                )
                parts.append(bfc)
                mix_inputs.append(f"[{blab}]")

            n = len(mix_inputs)
            # Music weight 1.0; overlays already gain-scaled. No loudness boost.
            weights = " ".join(["1"] + ["1"] * (n - 1))
            mix = (
                "".join(mix_inputs)
                + f"amix=inputs={n}:duration=first:dropout_transition=0:normalize=0:weights={weights},"
                f"alimiter=limit=0.95:level=disabled[out]"
            )
            parts.append(mix)
            fc = ";".join(parts)
            cmd2 = [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-progress",
                "pipe:1",
                "-nostats",
                "-i",
                str(staged),
                "-filter_complex",
                fc,
                "-map",
                "[out]",
                *_encode_args(output),
                "-ar",
                str(sample_rate),
                "-ac",
                "2",
                str(output),
            ]
            _run_progress(
                cmd2,
                duration=duration,
                on_progress=(lambda pct, _l: on_progress(55 + pct * 0.4, "Mixing layers") if on_progress else None),
                label="Mixing layers",
                cancel=cancel,
            )

    out_duration = _probe_duration(output)
    ratio = (spec.a4_hz / source_a4) if spec.a4_hz else 1.0
    cents = 1200 * math.log2(ratio) if spec.a4_hz else 0.0

    result: dict[str, Any] = {
        "output": str(output),
        "mode": preset_id,
        "label": label,
        "engine": "fortune",
        "processing_mode": spec.mode,
        "mode_label": spec.mode_label,
        "pitch_hz": None,  # never concert-retune to 777/888/etc.
        "a4_hz": spec.a4_hz,
        "source_a4_hz": source_a4 if spec.a4_hz else None,
        "tuning_assumed_a440": bool(spec.a4_hz and tuning_assumed),
        "tones_hz": list(spec.overlays_hz),
        "overlay_db": tone_db,
        "binaural_hz": spec.binaural_hz,
        "binaural_left_hz": left_c,
        "binaural_right_hz": right_c,
        "carrier_hz": spec.carrier_hz if spec.binaural_hz is not None else None,
        "reference_hz": source_a4 if spec.a4_hz else None,
        "pitch_ratio": round(ratio, 8) if spec.a4_hz else None,
        "cents": round(cents, 3) if spec.a4_hz else None,
        "duration": round(out_duration, 3),
        "source_duration": round(duration, 3),
        "sample_rate": sample_rate,
        "filename": output.name,
        "folder": str(output.parent),
        "headphones_note": (
            "Use stereo headphones for the binaural beat experience."
            if spec.binaural_hz is not None
            else None
        ),
    }

    if validate:
        if on_progress:
            on_progress(96, "Validating frequencies")
        try:
            result["validation"] = validate_fortune_export(
                output,
                overlays_hz=spec.overlays_hz,
                a4_hz=spec.a4_hz,
                source_duration=duration,
                binaural_hz=spec.binaural_hz,
                carrier_hz=spec.carrier_hz,
                left_hz=left_c,
                right_hz=right_c,
            )
        except Exception as exc:  # noqa: BLE001 — report, don't fail export
            result["validation"] = {
                "ok": False,
                "error": str(exc),
                "checks": [],
            }

    if on_progress:
        on_progress(100, "Done")
    return result
