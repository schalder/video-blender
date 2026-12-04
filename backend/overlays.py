"""Badge + designed lower-third overlays for Long video and Sync mode.

Lower thirds are multi-layer ASS panels (bar, accent, typography) — not plain
floating text. The first opens at ~5s; any extras are spaced by video length.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .blender import (
    WIDTH,
    BlenderError,
    CancelToken,
    ProgressCb,
    _encoder_args,
    _hwaccel_prefix,
    _run_ffmpeg_with_fallback,
    get_ffmpeg,
    probe,
)
from .paths import app_root, resource_root


def badge_asset() -> Path:
    for root in (resource_root(), app_root()):
        candidate = root / "frontend" / "assets" / "4k-ultra-hd.png"
        if candidate.is_file():
            return candidate
    raise BlenderError("4K ULTRA HD badge asset missing. Reinstall Video Blender.")


def subscribe_cta_asset() -> Path:
    for root in (resource_root(), app_root()):
        for name in ("subscribe-cta.png", "subscribe-cta.webp"):
            candidate = root / "frontend" / "assets" / name
            if candidate.is_file():
                return candidate
    raise BlenderError("Subscribe CTA asset missing. Reinstall Video Blender.")


LOWER_THIRD_STYLES: list[dict[str, str]] = [
    {
        "id": "nebula_slide",
        "label": "Nebula Slide",
        "blurb": "Violet glass panel — cinematic slide-in",
    },
    {
        "id": "glow_fade",
        "label": "Glow Fade",
        "blurb": "Warm soft bar — sleep & frequency labels",
    },
    {
        "id": "wave_reveal",
        "label": "Wave Reveal",
        "blurb": "Teal neural bar — brainwave content",
    },
    {
        "id": "lotus_bloom",
        "label": "Lotus Bloom",
        "blurb": "Golden rule panel — meditation & spiritual",
    },
    {
        "id": "particle_sweep",
        "label": "Particle Sweep",
        "blurb": "Dark cinematic plate — premium titles",
    },
    {
        "id": "holographic_panel",
        "label": "Holographic Panel",
        "blurb": "Cyan sci-fi frame — neural visualization",
    },
    {
        "id": "subscribe_cta",
        "label": "Subscribe CTA",
        "blurb": "Glossy Subscribe + bell banner graphic",
    },
]

STYLE_IDS = {s["id"] for s in LOWER_THIRD_STYLES}

# Panel recipes — ASS override colors are &HBBGGRR; alpha via separate \1a (&HAA)
_PANEL = {
    "nebula_slide": {
        "fill_c": "&H3A1828",
        "fill_a": "&H55",
        "accent_c": "&HFF9AD8",
        "accent_a": "&H10",
        "rule_c": "&HE8A0FF",
        "rule_a": "&H30",
        "text_c": "&HFFF0FF",
        "outline_c": "&H401060",
        "sub_c": "&HD890FF",
    },
    "glow_fade": {
        "fill_c": "&H1A2030",
        "fill_a": "&H50",
        "accent_c": "&HFFD0A0",
        "accent_a": "&H10",
        "rule_c": "&HFFC890",
        "rule_a": "&H35",
        "text_c": "&HFFF4E8",
        "outline_c": "&H604020",
        "sub_c": "&HFFC8A0",
    },
    "wave_reveal": {
        "fill_c": "&H281810",
        "fill_a": "&H52",
        "accent_c": "&H80E0D0",
        "accent_a": "&H10",
        "rule_c": "&H90E8C8",
        "rule_a": "&H30",
        "text_c": "&HD0FFF0",
        "outline_c": "&H104030",
        "sub_c": "&H80E0C0",
    },
    "lotus_bloom": {
        "fill_c": "&H281818",
        "fill_a": "&H50",
        "accent_c": "&H78D0F0",
        "accent_a": "&H10",
        "rule_c": "&H88D8F8",
        "rule_a": "&H30",
        "text_c": "&HE8F8FF",
        "outline_c": "&H704020",
        "sub_c": "&H78C8E8",
    },
    "particle_sweep": {
        "fill_c": "&H121010",
        "fill_a": "&H48",
        "accent_c": "&HC8D0D8",
        "accent_a": "&H18",
        "rule_c": "&HB8C0C8",
        "rule_a": "&H40",
        "text_c": "&HF0F4F8",
        "outline_c": "&H182030",
        "sub_c": "&HC0C8D0",
    },
    "holographic_panel": {
        "fill_c": "&H181810",
        "fill_a": "&H4A",
        "accent_c": "&H60FFE8",
        "accent_a": "&H08",
        "rule_c": "&H70FFE0",
        "rule_a": "&H28",
        "text_c": "&HE0FFF0",
        "outline_c": "&H004040",
        "sub_c": "&H60E8FF",
    },
    "subscribe_cta": {
        "fill_c": "&H201010",
        "fill_a": "&H48",
        "accent_c": "&H4A4AFF",
        "accent_a": "&H08",
        "rule_c": "&H6060FF",
        "rule_a": "&H28",
        "text_c": "&HFFFFFF",
        "outline_c": "&H200000",
        "sub_c": "&HC0C0FF",
    },
}

# ASS vector bell (drawn next to Subscribe CTA text)
_BELL_PATH = (
    "m 8 4 b 8 0 18 0 18 4 l 18 12 b 18 17 15 20 13 22 l 13 26 l 11 26 l 11 22 "
    "b 9 20 6 17 6 12 l 6 4 m 9 26 l 15 26 l 15 28 l 9 28"
)


@dataclass
class LowerThirdSpec:
    style: str
    text: str


@dataclass
class ScheduledLowerThird:
    style: str
    text: str
    start: float
    appear: float
    hold: float
    exit_d: float

    @property
    def end(self) -> float:
        return self.start + self.appear + self.hold + self.exit_d


def list_lower_third_styles() -> list[dict[str, str]]:
    return list(LOWER_THIRD_STYLES)


def parse_lower_thirds(raw: Any) -> list[LowerThirdSpec]:
    if not raw:
        return []
    if isinstance(raw, str):
        import json

        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise BlenderError("Invalid lower-thirds data.") from exc
    if not isinstance(raw, list):
        raise BlenderError("Lower thirds must be a list.")
    out: list[LowerThirdSpec] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        style = str(item.get("style") or "nebula_slide").strip()
        text = str(item.get("text") or "").strip()
        if style not in STYLE_IDS:
            style = "nebula_slide"
        # Subscribe CTA is an image banner — text optional
        if not text:
            if style == "subscribe_cta":
                text = "Subscribe"
            else:
                continue
        if len(text) > 120:
            text = text[:120]
        out.append(LowerThirdSpec(style=style, text=text))
    if len(out) > 24:
        raise BlenderError("Maximum 24 lower thirds per video.")
    return out


def schedule_lower_thirds(items: list[LowerThirdSpec], duration: float) -> list[ScheduledLowerThird]:
    """First lower third opens at ~5s; remaining are spaced across the length."""
    if not items or duration <= 1:
        return []

    appear = 0.85
    exit_d = 0.95
    # First panel after 5 seconds (or earlier on very short videos)
    if duration >= 12.0:
        first_start = 5.0
    elif duration >= 7.0:
        first_start = min(5.0, duration * 0.35)
    else:
        first_start = max(0.6, min(2.5, duration * 0.2))

    def _hold_for(slot: float) -> float:
        return min(14.0, max(5.5, slot - appear - exit_d - 1.5))

    n = len(items)
    if n == 1:
        hold = min(14.0, max(6.0, min(12.0, duration * 0.14)))
        event = appear + hold + exit_d
        if first_start + event > duration - 0.4:
            hold = max(4.0, duration - first_start - appear - exit_d - 0.4)
        return [
            ScheduledLowerThird(items[0].style, items[0].text, first_start, appear, hold, exit_d)
        ]

    # Remaining titles live in the stretch after the first panel exits
    first_hold = min(12.0, max(6.0, min(10.0, duration * 0.08)))
    first_event = appear + first_hold + exit_d
    first = ScheduledLowerThird(
        items[0].style, items[0].text, first_start, appear, first_hold, exit_d
    )

    rest = items[1:]
    rest_n = len(rest)
    gap_after_first = min(4.0, max(1.2, duration * 0.01))
    region_start = first.end + gap_after_first
    region_end = max(region_start + 1.5, duration - 1.5)
    usable = max(1.5, region_end - region_start)
    slot = usable / rest_n
    # Shrink holds when many titles share a short remaining window
    hold = min(_hold_for(slot), max(3.5, slot * 0.72))

    scheduled = [first]
    for i, item in enumerate(rest):
        start = region_start + i * slot
        hold_i = hold
        event = appear + hold_i + exit_d
        if start + event > duration - 0.3:
            hold_i = max(3.0, duration - start - appear - exit_d - 0.3)
            event = appear + hold_i + exit_d
            if start + event > duration - 0.2:
                start = max(region_start, duration - event - 0.2)
        scheduled.append(
            ScheduledLowerThird(item.style, item.text, start, appear, hold_i, exit_d)
        )
    return scheduled


def _ass_escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")
    text = text.replace("\n", "\\N")
    return text


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _estimate_panel_width(text: str) -> int:
    """Rough panel width from character count (PlayRes 1920)."""
    # ~28px average glyph at 52pt + padding
    w = int(120 + min(1280, max(300, len(text) * 28)))
    return w


def _rect_path(w: int, h: int) -> str:
    return f"m 0 0 l {w} 0 l {w} {h} l 0 {h}"


def _dialogue_layers(ev: ScheduledLowerThird, play_res_y: int = 1080) -> list[str]:
    """Build designed multi-layer ASS dialogues for one lower third."""
    # Subscribe CTA is burned as a PNG banner, not ASS text
    if ev.style == "subscribe_cta":
        return []
    look = _PANEL.get(ev.style, _PANEL["nebula_slide"])
    text = _ass_escape(ev.text)
    panel_w = _estimate_panel_width(ev.text)
    panel_h = 100
    accent_w = 8
    x = 56
    y = play_res_y - 148
    t0, t1 = ev.start, ev.end
    fade_in = int(ev.appear * 1000)
    fade_out = int(ev.exit_d * 1000)
    slide_ms = int(ev.appear * 1000)

    lines: list[str] = []

    def dlg(layer: int, start: float, end: float, body: str) -> str:
        return f"Dialogue: {layer},{_ts(start)},{_ts(end)},LT,,0,0,0,,{body}"

    # --- style-specific motion for the whole stack ---
    if ev.style == "nebula_slide":
        x0 = x - 520
        move = f"\\move({x0},{y},{x},{y},0,{slide_ms})"
        fad = f"\\fad({int(fade_in * 0.45)},{fade_out})"
    elif ev.style == "glow_fade":
        move = f"\\pos({x},{y})"
        fad = f"\\fad({fade_in},{fade_out})"
    elif ev.style == "wave_reveal":
        move = f"\\move({x - 60},{y},{x},{y},0,{slide_ms})"
        fad = f"\\fad({int(fade_in * 0.7)},{int(fade_out * 0.9)})"
    elif ev.style == "lotus_bloom":
        move = f"\\pos({x},{y})"
        fad = f"\\fad({fade_in},{fade_out})\\fscx92\\fscy92\\t(0,{slide_ms},\\fscx100\\fscy100)"
    elif ev.style == "particle_sweep":
        move = f"\\move({x - 100},{y},{x},{y},0,{slide_ms})"
        fad = f"\\fad({int(fade_in * 0.75)},{fade_out})"
    elif ev.style == "subscribe_cta":
        move = f"\\move({x - 40},{y},{x},{y},0,{slide_ms})"
        fad = f"\\fad({int(fade_in * 0.7)},{fade_out})"
    else:  # holographic_panel — rise from below
        move = f"\\move({x},{y + 28},{x},{y},0,{slide_ms})"
        fad = f"\\fad({int(fade_in * 0.85)},{fade_out})"

    show_bell = ev.style == "subscribe_cta" or "bell" in ev.text.lower()
    if show_bell:
        panel_w = max(panel_w, _estimate_panel_width(ev.text) + 36)

    # Layer 0 — glass / plate background
    fill_path = _rect_path(panel_w, panel_h)
    lines.append(
        dlg(
            0,
            t0,
            t1,
            f"{{{move}{fad}\\p1\\bord0\\shad0\\c{look['fill_c']}\\1a{look['fill_a']}\\3a&HFF&\\4a&HFF&}}"
            f"{fill_path}{{\\p0}}",
        )
    )

    # Layer 1 — left accent stripe
    accent_path = _rect_path(accent_w, panel_h)
    lines.append(
        dlg(
            1,
            t0,
            t1,
            f"{{{move}{fad}\\p1\\bord0\\shad0\\c{look['accent_c']}\\1a{look['accent_a']}\\3a&HFF&\\4a&HFF&}}"
            f"{accent_path}{{\\p0}}",
        )
    )

    # Layer 2 — thin underline rule under text area
    rule_y = y + panel_h - 18
    rule_x = x + accent_w + 22
    rule_w = max(120, panel_w - accent_w - 48)
    # Re-express move/pos for rule (same animation)
    if "\\move(" in move:
        # parse start/end from move — rebuild for rule baseline
        if ev.style == "nebula_slide":
            rule_move = f"\\move({x0 + accent_w + 22},{rule_y},{rule_x},{rule_y},0,{slide_ms})"
        elif ev.style == "wave_reveal":
            rule_move = f"\\move({x - 60 + accent_w + 22},{rule_y},{rule_x},{rule_y},0,{slide_ms})"
        elif ev.style == "particle_sweep":
            rule_move = f"\\move({x - 100 + accent_w + 22},{rule_y},{rule_x},{rule_y},0,{slide_ms})"
        elif ev.style == "holographic_panel":
            rule_move = f"\\move({rule_x},{rule_y + 28},{rule_x},{rule_y},0,{slide_ms})"
        elif ev.style == "subscribe_cta":
            rule_move = f"\\move({x - 40 + accent_w + 22},{rule_y},{rule_x},{rule_y},0,{slide_ms})"
        else:
            rule_move = f"\\pos({rule_x},{rule_y})"
    else:
        rule_move = f"\\pos({rule_x},{rule_y})"
    rule_fad = fad if "\\fscx" not in fad else f"\\fad({fade_in},{fade_out})"
    lines.append(
        dlg(
            2,
            t0,
            t1,
            f"{{{rule_move}{rule_fad}\\p1\\bord0\\shad0\\c{look['rule_c']}\\1a{look['rule_a']}\\3a&HFF&\\4a&HFF&}}"
            f"{_rect_path(rule_w, 2)}{{\\p0}}",
        )
    )

    # Layer 3 — holographic top rail (sci-fi frame)
    if ev.style == "holographic_panel":
        rail_y = y + 8
        rail_move = f"\\move({x + accent_w + 10},{rail_y + 28},{x + accent_w + 10},{rail_y},0,{slide_ms})"
        lines.append(
            dlg(
                2,
                t0,
                t1,
                f"{{{rail_move}{fad}\\p1\\bord0\\shad0\\c{look['accent_c']}\\1a{look['accent_a']}\\3a&HFF&\\4a&HFF&}}"
                f"{_rect_path(max(80, panel_w - accent_w - 28), 2)}{{\\p0}}",
            )
        )

    # Layer 3b — bell icon for subscribe / bell CTAs
    bell_pad = 0
    if show_bell:
        bell_pad = 34
        bx = x + accent_w + 14
        by = y + 22
        if ev.style == "subscribe_cta":
            bell_move = f"\\move({bx - 40},{by},{bx},{by},0,{slide_ms})"
        elif ev.style == "nebula_slide":
            bell_move = f"\\move({x0 + accent_w + 14},{by},{bx},{by},0,{slide_ms})"
        else:
            bell_move = f"\\pos({bx},{by})"
        lines.append(
            dlg(
                3,
                t0,
                t1,
                f"{{{bell_move}{fad}\\p1\\bord0\\shad0\\c{look['accent_c']}\\1a&H00&\\3a&HFF&\\4a&HFF&"
                f"\\fscx110\\fscy110}}{_BELL_PATH}{{\\p0}}",
            )
        )

    # Layer 4 — main title text only (user input — never style names)
    tx = x + accent_w + 22 + bell_pad
    ty = y + 28
    if ev.style == "nebula_slide":
        text_move = f"\\move({x0 + accent_w + 22 + bell_pad},{ty},{tx},{ty},0,{slide_ms})"
    elif ev.style == "wave_reveal":
        text_move = f"\\move({x - 60 + accent_w + 22 + bell_pad},{ty},{tx},{ty},0,{slide_ms})"
    elif ev.style == "particle_sweep":
        text_move = f"\\move({x - 100 + accent_w + 22 + bell_pad},{ty},{tx},{ty},0,{slide_ms})"
    elif ev.style == "holographic_panel":
        text_move = f"\\move({tx},{ty + 28},{tx},{ty},0,{slide_ms})"
    elif ev.style == "subscribe_cta":
        text_move = f"\\move({tx - 40},{ty},{tx},{ty},0,{slide_ms})"
    elif ev.style == "lotus_bloom":
        text_move = (
            f"\\pos({tx},{ty})\\fscx92\\fscy92\\t(0,{slide_ms},\\fscx100\\fscy100)"
        )
    else:
        text_move = f"\\pos({tx},{ty})"

    text_fad = f"\\fad({fade_in},{fade_out})"
    lines.append(
        dlg(
            4,
            t0,
            t1,
            f"{{{text_move}{text_fad}\\an7\\fs52\\b1\\c{look['text_c']}\\3c{look['outline_c']}"
            f"\\bord1.6\\shad0\\blur0.35\\fsp0.6\\1a&H00&}}{text}",
        )
    )

    return lines


def parse_watermark(raw: Any) -> str:
    """Return trimmed watermark text, or empty if disabled/blank."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if len(text) > 80:
        text = text[:80]
    return text


def _watermark_dialogue(text: str, duration: float, play_res_y: int = 1080) -> str:
    """Straight vertical translucent text along the right edge for the full runtime."""
    safe = _ass_escape(text)
    # Right margin; rotate -90° so the line reads bottom→top along the edge
    x = WIDTH - 58
    y = play_res_y // 2
    # Slightly stronger than before so larger type stays readable (&HA8 ≈ 34% visible).
    override = (
        f"{{\\an5\\pos({x},{y})\\frz-90\\fs54\\b1\\fsp5"
        f"\\c&HFFFFFF&\\1a&HA8&\\bord0\\shad0\\blur0.35}}"
    )
    return f"Dialogue: 0,{_ts(0)},{_ts(max(0.5, duration))},WM,,0,0,0,,{override}{safe}"


def write_overlay_ass(
    events: list[ScheduledLowerThird],
    path: Path,
    *,
    watermark: str = "",
    duration: float = 0.0,
) -> None:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: LT,Avenir Next,52,&H00FFFFFF,&H000000FF,&H00401060,&H80000000,-1,0,0,0,100,100,0.4,0,1,0,0,7,0,0,0,1
Style: WM,Avenir Next,54,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,5,0,1,0,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for ev in events:
        if ev.style == "subscribe_cta":
            continue
        layers = _dialogue_layers(ev)
        if not layers:
            continue
        lines.extend(layers)
        lines.append("")
    if watermark and duration > 0:
        lines.append(_watermark_dialogue(watermark, duration))
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_lower_thirds_ass(events: list[ScheduledLowerThird], path: Path) -> None:
    write_overlay_ass(events, path)


def apply_overlays(
    source: Path,
    dest: Path,
    *,
    badge: bool = True,
    lower_thirds: Optional[list[LowerThirdSpec]] = None,
    watermark: str = "",
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
    progress_base: float = 92.0,
    progress_span: float = 6.0,
    label: str = "Applying overlays",
) -> dict[str, Any]:
    """Burn badge, lower thirds, and/or vertical watermark into video.

    Prefer calling this on the *short loop unit* for badge/watermark, then
    stream-copy concat. Only burn lower thirds on the full timeline (they are
    time-scheduled across the whole export). Subscribe CTA uses a PNG banner.
    """
    source = Path(source)
    dest = Path(dest)
    if not source.is_file():
        raise BlenderError("Overlay source video missing.")

    info = probe(source)
    duration = info.duration
    lower_thirds = lower_thirds or []
    events = schedule_lower_thirds(lower_thirds, duration)
    wm = parse_watermark(watermark)
    cta_events = [e for e in events if e.style == "subscribe_cta"]
    text_events = [e for e in events if e.style != "subscribe_cta"]

    if not badge and not events and not wm:
        if source.resolve() != dest.resolve():
            import shutil

            shutil.copy2(source, dest)
        return {"badge": False, "lower_thirds": 0, "watermark": "", "scheduled": []}

    if on_progress:
        on_progress(progress_base, label)

    with tempfile.TemporaryDirectory(prefix="vbovl_") as tmp:
        tmp_path = Path(tmp)
        ass_path = tmp_path / "overlay.ass"
        need_ass = bool(text_events or wm)
        if need_ass:
            write_overlay_ass(text_events, ass_path, watermark=wm, duration=duration)

        inputs = ["-i", str(source)]
        filter_parts: list[str] = []
        label_v = "[0:v]"
        next_idx = 1
        badge_idx: Optional[int] = None
        cta_idx: Optional[int] = None

        if badge:
            inputs += ["-i", str(badge_asset())]
            badge_idx = next_idx
            next_idx += 1
        if cta_events:
            inputs += ["-i", str(subscribe_cta_asset())]
            cta_idx = next_idx
            next_idx += 1

        if need_ass:
            ass_esc = (
                str(ass_path)
                .replace("\\", "/")
                .replace(":", "\\:")
                .replace("'", r"\'")
                .replace(",", "\\,")
                .replace("[", "\\[")
                .replace("]", "\\]")
                .replace(";", "\\;")
            )
            filter_parts.append(f"{label_v}ass={ass_esc}[vlt]")
            label_v = "[vlt]"

        if badge_idx is not None:
            filter_parts.append(
                f"[{badge_idx}:v]scale={int(WIDTH * 0.11)}:-1,format=rgba,"
                f"colorchannelmixer=aa=0.92[logo]"
            )
            filter_parts.append(f"{label_v}[logo]overlay=24:24:format=auto[vbadge]")
            label_v = "[vbadge]"

        if cta_idx is not None:
            # Expand still banner to full timeline, then alpha-fade in/out per event
            # (avoid abrupt enable=between hard cuts).
            cta_w = int(WIDTH * 0.58)
            dur = max(1.0, float(duration))
            filter_parts.append(
                f"[{cta_idx}:v]scale={cta_w}:-1,format=rgba,"
                f"loop=loop=-1:size=1:start=0,fps=30,"
                f"trim=duration={dur:.3f},setpts=PTS-STARTPTS[ctabase]"
            )
            n_cta = len(cta_events)
            if n_cta == 1:
                cta_labels = ["[ctabase]"]
            else:
                split_outs = "".join(f"[ctas{i}]" for i in range(n_cta))
                filter_parts.append(f"[ctabase]split={n_cta}{split_outs}")
                cta_labels = [f"[ctas{i}]" for i in range(n_cta)]

            for i, ev in enumerate(cta_events):
                fade_in = max(0.45, min(1.4, float(ev.appear)))
                fade_out = max(0.45, min(1.4, float(ev.exit_d)))
                # Keep fades inside the event window
                max_fade = max(0.35, (ev.end - ev.start) / 2.2)
                fade_in = min(fade_in, max_fade)
                fade_out = min(fade_out, max_fade)
                fade_out_st = max(ev.start + fade_in, ev.end - fade_out)
                faded = f"[ctaf{i}]"
                filter_parts.append(
                    f"{cta_labels[i]}fade=t=in:st={ev.start:.3f}:d={fade_in:.3f}:alpha=1,"
                    f"fade=t=out:st={fade_out_st:.3f}:d={fade_out:.3f}:alpha=1{faded}"
                )
                out = f"[vcta{i}]"
                filter_parts.append(
                    f"{label_v}{faded}overlay=(W-w)/2:H-h-72:format=auto{out}"
                )
                label_v = out

        out_label = label_v
        fc = ";".join(filter_parts) if filter_parts else None

        def build(soft: bool) -> list[str]:
            cmd = [
                get_ffmpeg(),
                "-y",
                "-hide_banner",
                "-progress",
                "pipe:1",
                "-nostats",
                *_hwaccel_prefix(soft),
                *inputs,
            ]
            if fc:
                cmd += ["-filter_complex", fc, "-map", out_label]
            else:
                cmd += ["-map", "0:v:0"]
            cmd += [
                "-map",
                "0:a?",
                *_encoder_args(info.has_audio, soft=soft),
                str(dest),
            ]
            return cmd

        def wrapped(pct: float, _l: str) -> None:
            if on_progress:
                on_progress(progress_base + (pct / 100.0) * progress_span, label)

        # Hardware first; ASS is usually fine on VT / falls back to software
        _run_ffmpeg_with_fallback(
            build,
            duration_hint=max(1.0, min(duration, 120.0)),
            on_progress=wrapped if on_progress else None,
            label=label,
            cancel=cancel,
        )

    return {
        "badge": badge,
        "lower_thirds": len(events),
        "watermark": wm,
        "scheduled": [
            {
                "style": e.style,
                "text": e.text,
                "start": round(e.start, 2),
                "end": round(e.end, 2),
            }
            for e in events
        ],
    }


def burn_static_overlays(
    source: Path,
    dest: Path,
    *,
    badge: bool = False,
    watermark: str = "",
    on_progress: Optional[ProgressCb] = None,
    cancel: Optional[CancelToken] = None,
    progress_base: float = 55.0,
    progress_span: float = 8.0,
) -> dict[str, Any]:
    """Bake badge + watermark into a short loop unit (safe to stream-copy forever)."""
    return apply_overlays(
        source,
        dest,
        badge=badge,
        lower_thirds=[],
        watermark=watermark,
        on_progress=on_progress,
        cancel=cancel,
        progress_base=progress_base,
        progress_span=progress_span,
        label="Stamping badge / watermark",
    )
