"""Frequency tune engine — pitch-retune music + optional healing / brainwave layers.

True retune assumes source concert pitch A=440 Hz, then pitch-shifts by target/440
so the whole track sits at the chosen reference (e.g. 432). Multi-Hz stacks keep
that primary retune and softly blend pure tones (and binaural beats for sleep bands).
"""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .blender import (
    BlenderError,
    CancelToken,
    CancelledError,
    ProgressCb,
    _subprocess_kwargs,
    branding_metadata_args,
    get_ffmpeg,
    get_ffprobe,
)

A440 = 440.0
TONE_GAIN = 0.045  # soft underlay so music stays primary
BINAURAL_GAIN = 0.055
CARRIER_HZ = 200.0  # comfortable carrier for binaural underlays


@dataclass(frozen=True)
class TunePreset:
    id: str
    label: str
    group: str  # healing | sleep | meditation | regeneration | fortune | custom
    blurb: str
    pitch_hz: Optional[float]  # None = keep original pitch (tones/beats only)
    tones_hz: tuple[float, ...] = ()
    binaural_hz: Optional[float] = None  # beat frequency for L/R difference


PRESETS: list[TunePreset] = [
    TunePreset(
        "432",
        "432 Hz · Deep calm",
        "healing",
        "Pitch-retune the whole track from A440 → A432 (true concert retune).",
        432.0,
    ),
    TunePreset(
        "528",
        "528 Hz · Repair tone",
        "healing",
        "Solfeggio “miracle” pitch — full-track retune to 528 Hz reference.",
        528.0,
    ),
    TunePreset(
        "432+528",
        "432 + 528 Hz",
        "healing",
        "Retune to 432 Hz, then blend a soft 528 Hz sine underlay.",
        432.0,
        (528.0,),
    ),
    TunePreset(
        "528+432",
        "528 + 432 Hz",
        "healing",
        "Retune to 528 Hz, then blend a soft 432 Hz sine underlay.",
        528.0,
        (432.0,),
    ),
    TunePreset(
        "432+528+963",
        "432 + 528 + 963 Hz",
        "meditation",
        "Retune to 432 Hz with soft 528 & 963 Hz healing overlays.",
        432.0,
        (528.0, 963.0),
    ),
    TunePreset(
        "432+528+741",
        "432 + 528 + 741 Hz",
        "meditation",
        "Retune to 432 Hz with soft 528 & 741 Hz overlays (expression / cleanse).",
        432.0,
        (528.0, 741.0),
    ),
    TunePreset(
        "432+528+741+963",
        "432 + 528 + 741 + 963 Hz",
        "regeneration",
        "Full stack: retune to 432 Hz + soft Solfeggio underlay tones.",
        432.0,
        (528.0, 741.0, 963.0),
    ),
    TunePreset(
        "delta",
        "Delta · Deep sleep (2 Hz)",
        "sleep",
        "Keep music pitch; add a gentle 2 Hz binaural beat for deep sleep.",
        None,
        (),
        2.0,
    ),
    TunePreset(
        "theta",
        "Theta · Dream / meditation (6 Hz)",
        "sleep",
        "Keep music pitch; add a gentle 6 Hz binaural beat (theta).",
        None,
        (),
        6.0,
    ),
    TunePreset(
        "alpha",
        "Alpha · Calm focus (10 Hz)",
        "meditation",
        "Keep music pitch; add a gentle 10 Hz binaural beat (alpha).",
        None,
        (),
        10.0,
    ),
    TunePreset(
        "432+delta",
        "432 Hz + Delta sleep",
        "sleep",
        "True 432 Hz retune plus soft 2 Hz binaural for sleep journeys.",
        432.0,
        (),
        2.0,
    ),
    TunePreset(
        "528+theta",
        "528 Hz + Theta",
        "meditation",
        "528 Hz retune plus soft 6 Hz binaural for meditative states.",
        528.0,
        (),
        6.0,
    ),
    # —— Fortune (accurate 3-mode engine — see fortune_engine.py) ——
    # pitch_hz / tones_hz / binaural_hz kept for API display only; processing
    # is routed exclusively through fortune_engine (never concert-retune to 777+).
    TunePreset(
        "1111",
        "1111 Hz · Manifestation",
        "fortune",
        "Exact Tone Overlay — original music unchanged + exact 1111 Hz sine.",
        None,
        (1111.0,),
    ),
    TunePreset(
        "777",
        "777 Hz · Peace & Good Fortune",
        "fortune",
        "Exact Tone Overlay — original music unchanged + exact 777 Hz sine.",
        None,
        (777.0,),
    ),
    TunePreset(
        "888",
        "888 Hz · Wealth & Abundance",
        "fortune",
        "Exact Tone Overlay — original music unchanged + exact 888 Hz sine.",
        None,
        (888.0,),
    ),
    TunePreset(
        "528+888",
        "528 Hz + 888 Hz · Love & Prosperity",
        "fortune",
        "Multi-Frequency Overlay — exact 528 Hz + 888 Hz sines (music unchanged).",
        None,
        (528.0, 888.0),
    ),
    TunePreset(
        "963",
        "963 Hz · Inner Peace",
        "fortune",
        "Exact Tone Overlay — original music unchanged + exact 963 Hz sine.",
        None,
        (963.0,),
    ),
    TunePreset(
        "888+28+432",
        "888 + 28 + 432 Hz · Deep Abundance",
        "fortune",
        "A4=432 musical tuning + exact 888 Hz overlay + 28 Hz stereo binaural.",
        432.0,
        (888.0,),
        28.0,
    ),
    TunePreset(
        "444+888",
        "444 Hz + 888 Hz · Money Magnet",
        "fortune",
        "A4=444 musical tuning + exact 888 Hz sine overlay.",
        444.0,
        (888.0,),
    ),
    TunePreset(
        "gamma40",
        "40 Hz Gamma · Calm Focus",
        "fortune",
        "Binaural Beat — L200/R240 Hz (40 Hz difference). Stereo headphones.",
        None,
        (),
        40.0,
    ),
]


def list_presets() -> list[dict[str, Any]]:
    from .fortune_engine import get_fortune_spec

    out: list[dict[str, Any]] = []
    for p in PRESETS:
        item: dict[str, Any] = {
            "id": p.id,
            "label": p.label,
            "group": p.group,
            "blurb": p.blurb,
            "pitchHz": p.pitch_hz,
            "tonesHz": list(p.tones_hz),
            "binauralHz": p.binaural_hz,
        }
        fs = get_fortune_spec(p.id) if p.group == "fortune" else None
        if fs:
            item.update(
                {
                    "engine": "fortune",
                    "mode": fs.mode,
                    "modeLabel": fs.mode_label,
                    "a4Hz": fs.a4_hz,
                    "overlaysHz": list(fs.overlays_hz),
                    "overlayDb": fs.overlay_db,
                    "binauralHz": fs.binaural_hz,
                    "carrierHz": fs.carrier_hz if fs.binaural_hz is not None else None,
                    "headphonesNote": bool(fs.binaural_hz),
                }
            )
        out.append(item)
    return out


def get_preset(preset_id: str) -> TunePreset:
    for p in PRESETS:
        if p.id == preset_id:
            return p
    raise BlenderError(f"Unknown preset: {preset_id}")


def parse_custom_hz(raw: str) -> tuple[Optional[float], tuple[float, ...], Optional[float]]:
    """
    Accept forms like:
      432
      432+528
      432 + 528 + 963
      delta:2 / theta:6 / alpha:10  (binaural only)
      432+delta:2
    """
    text = (raw or "").strip().lower().replace(",", "+")
    if not text:
        raise BlenderError("Enter a frequency or choose a preset.")

    pitch: Optional[float] = None
    tones: list[float] = []
    binaural: Optional[float] = None

    named = {
        "delta": 2.0,
        "theta": 6.0,
        "alpha": 10.0,
        "beta": 18.0,
        "gamma": 40.0,
    }

    parts = [p.strip() for p in re.split(r"[+/|&]+", text) if p.strip()]
    for part in parts:
        if part in named:
            binaural = named[part]
            continue
        if ":" in part:
            name, val = part.split(":", 1)
            name = name.strip()
            try:
                hz = float(val.strip())
            except ValueError as exc:
                raise BlenderError(f"Invalid custom value: {part}") from exc
            if name in named or name in {"beat", "binaural"}:
                if not (0.1 <= hz <= 100):
                    raise BlenderError("Brainwave / binaural Hz must be between 0.1 and 100.")
                binaural = hz
            else:
                raise BlenderError(f"Unknown custom token: {part}")
            continue
        try:
            hz = float(part.replace("hz", "").strip())
        except ValueError as exc:
            raise BlenderError(f"Invalid frequency: {part}") from exc
        if not (20 <= hz <= 2000):
            raise BlenderError(f"Tone/pitch Hz out of range (20–2000): {hz}")
        if pitch is None:
            pitch = hz
        else:
            tones.append(hz)

    if pitch is None and binaural is None and not tones:
        raise BlenderError("Could not parse custom frequency.")
    return pitch, tuple(tones), binaural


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
    try:
        raw = subprocess.check_output(cmd, text=True, **_subprocess_kwargs()).strip()
        dur = float(raw)
    except (subprocess.CalledProcessError, ValueError) as exc:
        raise BlenderError("Could not read audio duration.") from exc
    if dur <= 0:
        raise BlenderError("Could not determine audio duration.")
    return dur


def _run_progress(
    cmd: list[str],
    *,
    duration: float,
    on_progress: Optional[ProgressCb],
    label: str,
    cancel: Optional[CancelToken],
) -> None:
    if cancel:
        cancel.check()
    kwargs = _subprocess_kwargs(
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    proc = subprocess.Popen(cmd, **kwargs)
    if cancel:
        cancel.attach(proc)
    assert proc.stdout is not None
    time_re = re.compile(r"out_time_ms=(\d+)")
    last = -1.0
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
            if len(tail) > 30:
                tail.pop(0)
            m = time_re.search(line)
            if m and duration > 0 and on_progress:
                ms = int(m.group(1))
                pct = min(99.0, (ms / 1_000_000) / duration * 100)
                if pct - last >= 0.8:
                    last = pct
                    on_progress(pct, label)
        code = proc.wait()
    finally:
        if cancel:
            cancel.detach(proc)
    if cancel and cancel.cancelled:
        raise CancelledError("Cancelled by user")
    if code != 0:
        detail = "\n".join(tail[-10:]) if tail else "no ffmpeg output"
        raise BlenderError(f"Tune failed while {label.lower()} (exit {code}).\n{detail}")


def _atempo_chain(ratio: float) -> str:
    """atempo only accepts 0.5–100.0; chain for extreme ratios."""
    parts: list[str] = []
    r = ratio
    while r > 2.0:
        parts.append("atempo=2.0")
        r /= 2.0
    while r < 0.5:
        parts.append("atempo=0.5")
        r /= 0.5
    parts.append(f"atempo={r:.10f}")
    return ",".join(parts)


def _pitch_filter(pitch_hz: float, sample_rate: int = 48000) -> str:
    ratio = pitch_hz / A440
    if abs(ratio - 1.0) < 1e-6:
        return f"aresample={sample_rate},aformat=sample_fmts=fltp:channel_layouts=stereo"
    new_rate = max(1000, int(round(sample_rate * ratio)))
    # Resample clock → pitch change, then atempo restores original duration.
    return (
        f"asetrate={new_rate},"
        f"aresample={sample_rate},"
        f"{_atempo_chain(1.0 / ratio)},"
        f"aformat=sample_fmts=fltp:channel_layouts=stereo"
    )


def _tone_filters(tones: tuple[float, ...], duration: float, sample_rate: int = 48000) -> tuple[str, list[str]]:
    """Build sine generators; returns (filter_complex_extra, map_labels)."""
    if not tones:
        return "", []
    chunks: list[str] = []
    labels: list[str] = []
    gain = TONE_GAIN / max(1, len(tones))
    for i, hz in enumerate(tones):
        lab = f"t{i}"
        chunks.append(
            f"sine=frequency={hz:.6f}:sample_rate={sample_rate}:duration={duration:.6f},"
            f"volume={gain:.5f},aformat=sample_fmts=fltp:channel_layouts=stereo[{lab}]"
        )
        labels.append(lab)
    return ";".join(chunks), labels


def _binaural_filter(beat_hz: float, duration: float, sample_rate: int = 48000) -> tuple[str, str]:
    left = CARRIER_HZ
    right = CARRIER_HZ + beat_hz
    fc = (
        f"sine=frequency={left:.6f}:sample_rate={sample_rate}:duration={duration:.6f}[bl];"
        f"sine=frequency={right:.6f}:sample_rate={sample_rate}:duration={duration:.6f}[br];"
        f"[bl][br]join=inputs=2:channel_layout=stereo,volume={BINAURAL_GAIN:.5f},"
        f"aformat=sample_fmts=fltp:channel_layouts=stereo[bin]"
    )
    return fc, "bin"


def tune_music(
    source: str | Path,
    output: str | Path,
    *,
    preset_id: Optional[str] = None,
    custom: Optional[str] = None,
    overlay_db: Optional[float] = None,
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
) -> dict[str, Any]:
    source = Path(source)
    output = Path(output)
    if not source.is_file():
        raise BlenderError(f"Source not found: {source}")

    # Fortune presets use the dedicated accurate 3-mode engine
    if preset_id:
        from .fortune_engine import is_fortune_preset, tune_fortune

        if is_fortune_preset(preset_id):
            preset = get_preset(preset_id)
            return tune_fortune(
                source,
                output,
                preset_id=preset_id,
                label=preset.label,
                overlay_db=overlay_db,
                on_progress=on_progress,
                cancel=cancel,
                validate=True,
            )

    if preset_id:
        preset = get_preset(preset_id)
        pitch_hz, tones, binaural = preset.pitch_hz, preset.tones_hz, preset.binaural_hz
        label = preset.label
        mode = preset.id
    else:
        pitch_hz, tones, binaural = parse_custom_hz(custom or "")
        label = custom or "custom"
        mode = "custom"

    if pitch_hz is None and not tones and binaural is None:
        raise BlenderError("Nothing to tune — choose a preset or enter a frequency.")

    duration = _probe_duration(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 48000

    if on_progress:
        on_progress(2, "Analyzing audio")

    with tempfile.TemporaryDirectory(prefix="vbtune_", dir=str(output.parent)) as tmp:
        work = Path(tmp)
        staged = work / "staged.wav"

        # Stage 1: extract + optional pitch retune to WAV
        if on_progress:
            on_progress(8, "Retuning pitch" if pitch_hz else "Preparing audio")
        pitch_af = _pitch_filter(pitch_hz, sample_rate) if pitch_hz else (
            f"aresample={sample_rate},aformat=sample_fmts=fltp:channel_layouts=stereo"
        )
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
            "pcm_s16le",
            str(staged),
        ]
        _run_progress(
            cmd1,
            duration=duration,
            on_progress=(lambda pct, _l: on_progress(8 + pct * 0.45, "Retuning pitch") if on_progress else None),
            label="Retuning pitch",
            cancel=cancel,
        )

        if not tones and binaural is None:
            if on_progress:
                on_progress(70, "Exporting tuned music")
            cmd_out = [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-progress",
                "pipe:1",
                "-nostats",
                "-i",
                str(staged),
                *_audio_encode_args(output),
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
                on_progress(58, "Blending frequency layers")
            tone_fc, tone_labs = _tone_filters(tones, duration, sample_rate)
            parts: list[str] = []
            mix_inputs = ["[0:a]"]
            if tone_fc:
                parts.append(tone_fc)
                mix_inputs.extend(f"[{lab}]" for lab in tone_labs)
            if binaural is not None:
                bfc, blab = _binaural_filter(binaural, duration, sample_rate)
                parts.append(bfc)
                mix_inputs.append(f"[{blab}]")
            n = len(mix_inputs)
            # Normalize mix weights: music dominant
            weights = " ".join(["1"] + ["1"] * (n - 1))
            mix = "".join(mix_inputs) + f"amix=inputs={n}:duration=first:dropout_transition=0:weights={weights},volume=1.15[out]"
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
                *_audio_encode_args(output),
                "-ar",
                str(sample_rate),
                "-ac",
                "2",
                str(output),
            ]
            _run_progress(
                cmd2,
                duration=duration,
                on_progress=(lambda pct, _l: on_progress(58 + pct * 0.38, "Blending layers") if on_progress else None),
                label="Blending layers",
                cancel=cancel,
            )

    if on_progress:
        on_progress(100, "Done")

    ratio = (pitch_hz / A440) if pitch_hz else 1.0
    cents = 1200 * math.log2(ratio) if pitch_hz else 0.0
    return {
        "output": str(output),
        "mode": mode,
        "label": label,
        "pitch_hz": pitch_hz,
        "tones_hz": list(tones),
        "binaural_hz": binaural,
        "reference_hz": A440 if pitch_hz else None,
        "pitch_ratio": round(ratio, 8) if pitch_hz else None,
        "cents": round(cents, 3) if pitch_hz else None,
        "duration": round(duration, 3),
        "filename": output.name,
        "folder": str(output.parent),
    }


def _audio_encode_args(path: Path) -> list[str]:
    """Prefer MP3; fall back to AAC in .m4a when lame is unavailable."""
    if path.suffix.lower() == ".m4a":
        codec = ["-c:a", "aac", "-b:a", "192k"]
    else:
        codec = ["-c:a", "libmp3lame", "-b:a", "192k"]
    return codec + branding_metadata_args(has_video=False, has_audio=True)


def _choose_output_ext() -> str:
    try:
        out = subprocess.check_output(
            [get_ffmpeg(), "-hide_banner", "-encoders"],
            text=True,
            stderr=subprocess.STDOUT,
            **_subprocess_kwargs(),
        )
        if "libmp3lame" in out:
            return ".mp3"
    except Exception:
        pass
    return ".m4a"


def tuned_output_path(source: Path, tag: str) -> Path:
    stem = source.stem.strip() or "music"
    stem = re.sub(r"[^\w\s.\-()+=@#&]", "_", stem, flags=re.UNICODE).strip(" ._") or "music"
    safe_tag = re.sub(r"[^\w.\-+]+", "_", tag)[:48] or "tuned"
    ext = _choose_output_ext()
    name = f"Tuned_{stem}_{safe_tag}{ext}"
    dest = source.parent / name
    if not dest.exists():
        return dest
    n = 1
    while True:
        candidate = source.parent / f"Tuned_{stem}_{safe_tag} ({n}){ext}"
        if not candidate.exists():
            return candidate
        n += 1
