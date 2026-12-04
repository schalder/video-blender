"""Automated Fortune preset frequency accuracy tests.

Run:  python -m backend.tests.test_fortune_presets
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.blender import get_ffmpeg  # noqa: E402
from backend.fortune_engine import FORTUNE_SPECS, tune_fortune  # noqa: E402
from backend.tuner import list_presets  # noqa: E402


def _make_test_music(path: Path, seconds: float = 6.0, sr: int = 48000) -> None:
    """Synthetic bed far from carriers (200/240) and Fortune overlay tones."""
    cmd = [
        get_ffmpeg(),
        "-y",
        "-hide_banner",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=110:sample_rate={sr}:duration={seconds}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=165:sample_rate={sr}:duration={seconds}",
        "-filter_complex",
        "[0:a][1:a]amix=inputs=2:duration=first,volume=0.35,aformat=channel_layouts=stereo",
        "-c:a",
        "pcm_s16le",
        str(path),
    ]
    subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def test_legacy_categories_untouched() -> None:
    presets = list_presets()
    by_id = {p["id"]: p for p in presets}
    # Healing 528 still advertises concert-style pitch in legacy API fields
    assert by_id["528"]["group"] == "healing"
    assert by_id["528"].get("engine") is None
    assert by_id["528"]["pitchHz"] == 528.0
    assert by_id["delta"]["group"] == "sleep"
    assert by_id["delta"].get("engine") is None


def test_fortune_specs_complete() -> None:
    assert len(FORTUNE_SPECS) == 8
    for pid in ("1111", "777", "888", "528+888", "963", "888+28+432", "444+888", "gamma40"):
        assert pid in FORTUNE_SPECS


def test_all_fortune_presets_validate() -> None:
    failures: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vb_fortune_test_") as tmp:
        tmp_path = Path(tmp)
        src = tmp_path / "bed.wav"
        _make_test_music(src, seconds=6.0)

        for preset_id, spec in FORTUNE_SPECS.items():
            preset = next(p for p in list_presets() if p["id"] == preset_id)
            out = tmp_path / f"out_{preset_id.replace('+', '_')}.wav"
            result = tune_fortune(
                src,
                out,
                preset_id=preset_id,
                label=preset["label"],
                overlay_db=-30.0,  # stronger for synthetic detection
                validate=True,
            )
            val = result.get("validation") or {}
            if not out.is_file():
                failures.append(f"{preset_id}: missing output")
                continue
            # Duration must stay close
            if abs(result["duration"] - result["source_duration"]) > 0.35:
                failures.append(
                    f"{preset_id}: duration drift {result['source_duration']} → {result['duration']}"
                )
            # Overlay-only must not set pitch_hz concert retune
            if spec.mode in {"overlay", "multi_overlay", "binaural"} and result.get("pitch_hz"):
                failures.append(f"{preset_id}: unexpected pitch_hz {result.get('pitch_hz')}")
            if not val.get("ok"):
                bad = [c for c in val.get("checks", []) if not c.get("ok")]
                failures.append(f"{preset_id}: validation failed → {bad}")

    if failures:
        raise AssertionError("Fortune tests failed:\n- " + "\n- ".join(failures))
    print("All 8 Fortune presets passed validation.")


def main() -> int:
    test_legacy_categories_untouched()
    print("OK legacy categories untouched")
    test_fortune_specs_complete()
    print("OK 8 Fortune specs present")
    test_all_fortune_presets_validate()
    print("OK all Fortune presets validated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
