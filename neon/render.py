"""FFmpeg render engine for clip edits and exports.

One clip edit spec -> one MP4. The spec is a plain dict so the editor,
the export dialog and the API all share the same shape.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import ffmpeg
from .config import CACHE_DIR

QUALITY = {"720p": 720, "1080p": 1080, "4k": 2160}
ASPECTS = {"9:16": (9, 16), "16:9": (16, 9), "1:1": (1, 1)}

DEFAULT_EDIT: Dict[str, Any] = {
    "aspect": "9:16",
    "quality": "1080p",
    "width": 0,
    "height": 0,
    "fps": 30,
    "trim_start": 0.0,
    "trim_end": 0.0,
    "speed": 1.0,
    "rotate": 0,
    "crop": None,
    "fit": "fill",
    "zoom": "none",
    "smart_reframe": False,
    "brightness": 0.0,
    "contrast": 1.0,
    "saturation": 1.0,
    "filter": "none",
    "fade_in": 0.0,
    "fade_out": 0.0,
    "volume": 1.0,
    "mute": False,
    "remove_silence": False,
    "silence_db": -35.0,
    "captions": {
        "enabled": True,
        "style": "mrbeast",
        "font": "",
        "size": 100,
        "color": "#FFFFFF",
        "highlight": "#00E5FF",
        "position": 0.76,
        "outline": 4,
        "background": False,
    },
    "text_overlays": [],
    "watermark": {"text": "", "position": "top-right", "opacity": 0.6, "size": 32},
    "progress_bar": False,
    "progress_color": "#8B5CF6",
    "music": {"path": "", "volume": 0.18, "fade_out": 1.5},
}

BUNDLED_FONTS = Path(__file__).resolve().parent / "fonts"

# (path, family name). The bundled fonts are the default; system fonts are a fallback.
FONT_CANDIDATES = [
    (str(BUNDLED_FONTS / "NotoSans-Bold.ttf"), "Noto Sans"),
    (str(BUNDLED_FONTS / "NotoSansDevanagari-Bold.ttf"), "Noto Sans Devanagari"),
    (os.environ.get("NEON_FONT", ""), "Custom"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVu Sans"),
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", "Liberation Sans"),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "Arial"),
    ("C:/Windows/Fonts/arialbd.ttf", "Arial"),
    ("C:/Windows/Fonts/Nirmala.ttf", "Nirmala UI"),
]


def find_font(devanagari: bool = False) -> Optional[str]:
    if devanagari:
        for path, family in FONT_CANDIDATES:
            if "Devanagari" in path or "Nirmala" in path:
                if path and Path(path).exists():
                    return path
    for path, _family in FONT_CANDIDATES:
        if path and Path(path).exists():
            return path
    return None


def font_family(path: Optional[str]) -> str:
    for candidate, family in FONT_CANDIDATES:
        if candidate and path and Path(candidate) == Path(path):
            return family
    if path:
        return Path(path).stem
    return "Noto Sans"


def fonts_dir(path: Optional[str]) -> str:
    if path and Path(path).parent.exists():
        return str(Path(path).parent)
    return str(BUNDLED_FONTS) if BUNDLED_FONTS.exists() else ""


def _deep_merge(base: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    out = json.loads(json.dumps(base))
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def normalise_edit(edit: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    e = _deep_merge(DEFAULT_EDIT, edit or {})
    e["aspect"] = e["aspect"] if e["aspect"] in ASPECTS else "9:16"
    e["quality"] = e["quality"] if e["quality"] in QUALITY else "1080p"
    e["speed"] = max(0.25, min(4.0, float(e.get("speed") or 1.0)))
    e["rotate"] = int(e.get("rotate") or 0) % 360
    e["fps"] = max(12, min(60, int(e.get("fps") or 30)))
    e["volume"] = max(0.0, min(2.0, float(e.get("volume") or 1.0)))
    e["brightness"] = max(-1.0, min(1.0, float(e.get("brightness") or 0.0)))
    e["contrast"] = max(0.2, min(2.5, float(e.get("contrast") or 1.0)))
    e["saturation"] = max(0.0, min(3.0, float(e.get("saturation") or 1.0)))
    e["fade_in"] = max(0.0, min(5.0, float(e.get("fade_in") or 0.0)))
    e["fade_out"] = max(0.0, min(5.0, float(e.get("fade_out") or 0.0)))
    e["trim_start"] = max(0.0, float(e.get("trim_start") or 0.0))
    e["trim_end"] = max(0.0, float(e.get("trim_end") or 0.0))
    overlays = e.get("text_overlays") or []
    cleaned = []
    for o in overlays:
        text = str(o.get("text", "")).strip()
        if not text:
            continue
        cleaned.append({
            "text": text[:160],
            "start": max(0.0, float(o.get("start") or 0.0)),
            "end": max(0.5, float(o.get("end") or 3.0)),
            "x": max(0.0, min(1.0, float(o.get("x", 0.5)))),
            "y": max(0.0, min(1.0, float(o.get("y", 0.5)))),
            "size": max(10, min(240, int(o.get("size") or 54))),
            "color": str(o.get("color") or "#FFFFFF"),
        })
    e["text_overlays"] = cleaned[:8]
    return e


def target_size(edit: Dict[str, Any]) -> Tuple[int, int]:
    if int(edit.get("width") or 0) > 0 and int(edit.get("height") or 0) > 0:
        return max(64, int(edit["width"]) // 2 * 2), max(64, int(edit["height"]) // 2 * 2)
    aw, ah = ASPECTS[edit["aspect"]]
    short = QUALITY[edit["quality"]]
    if aw >= ah:
        height = short
        width = int(round(short * aw / ah))
    else:
        width = short
        height = int(round(short * ah / aw))
    return width // 2 * 2, height // 2 * 2


def _ass_time(t: float) -> str:
    """ASS uses h:mm:ss.cc (centiseconds), not milliseconds."""
    total = max(0.0, float(t))
    hours = int(total // 3600)
    minutes = int((total % 3600) // 60)
    seconds = int(total % 60)
    centis = int(round((total - int(total)) * 100))
    if centis >= 100:
        centis = 99
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centis:02d}"


def _stamp(t: float, comma: bool = True) -> str:
    ms = int(round((t - int(t)) * 1000))
    total = int(t)
    sep = "," if comma else "."
    return f"{total // 3600:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}{sep}{ms:03d}"


def group_words(words: List[Dict[str, Any]], max_words: int = 5) -> List[List[Dict[str, Any]]]:
    groups: List[List[Dict[str, Any]]] = []
    current: List[Dict[str, Any]] = []
    for i, word in enumerate(words):
        current.append(word)
        token = str(word.get("text", "")).rstrip()
        nxt = words[i + 1] if i + 1 < len(words) else None
        pause = nxt is not None and (nxt["start"] - word["end"]) > 0.5
        if len(current) >= max_words or token[-1:] in ".?!…।,;" or pause:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def write_srt(words: List[Dict[str, Any]], path: Path) -> Path:
    lines = []
    for i, group in enumerate(group_words(words, 7), 1):
        text = " ".join(str(w.get("text", "")) for w in group).strip()
        if not text:
            continue
        lines.append(f"{i}\n{_stamp(group[0]['start'])} --> {_stamp(group[-1]['end'])}\n{text}\n")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_vtt(words: List[Dict[str, Any]], path: Path) -> Path:
    lines = ["WEBVTT", ""]
    for i, group in enumerate(group_words(words, 7), 1):
        text = " ".join(str(w.get("text", "")) for w in group).strip()
        if not text:
            continue
        lines.append(f"{i}")
        lines.append(f"{_stamp(group[0]['start'], False)} --> {_stamp(group[-1]['end'], False)}")
        lines.append(text)
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _hex(value: str) -> str:
    value = str(value or "#FFFFFF").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", value):
        value = "FFFFFF"
    return "0x" + value.upper()


def _ass_colour(value: str) -> str:
    value = str(value or "#FFFFFF").strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", value):
        value = "FFFFFF"
    return f"&H00{value[4:6]}{value[2:4]}{value[0:2]}&"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(words: List[Dict[str, Any]], edit: Dict[str, Any], size: Tuple[int, int], out: Path) -> Path:
    """ASS subtitles with the active word highlighted, styled by the edit spec."""
    width, height = size
    cap = edit["captions"]
    style = str(cap.get("style") or "mrbeast")
    devanagari = any(re.search(r"[\u0900-\u097F]", str(w.get("text", ""))) for w in words)
    base = find_font(devanagari)
    font = str(cap.get("font") or "") or font_family(base)
    scale = int(cap.get("size") or 100) / 100.0
    font_size = max(18, int((height / 1920) * 78 * scale))
    outline = max(0, int(cap.get("outline") or 4))
    pos_y = int(max(0.08, min(0.95, float(cap.get("position") or 0.76))) * height)
    primary = _ass_colour(cap.get("color", "#FFFFFF"))
    highlight = _ass_colour(cap.get("highlight", "#00E5FF"))
    border_style = 3 if cap.get("background") else 1
    back = "&H78000000&" if cap.get("background") else "&H00000000&"
    bold = -1 if style in ("mrbeast", "hormozi", "bold") else 0
    upper = style in ("mrbeast", "hormozi")

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
        "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        f"Style: Main,{font},{font_size},{primary},{highlight},&H00000000&,{back},{bold},0,0,0,100,100,0,0,"
        f"{border_style},{outline},1,2,60,60,{max(0, height - pos_y - font_size)},1",
        "[Events]",
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    events: List[str] = []
    # Keep each line inside the frame: estimate character width from the font size.
    max_chars = max(12, int((width * 0.92) / max(1.0, font_size * 0.62)))
    groups: List[List[Dict[str, Any]]] = []
    for base_group in group_words(words, 5):
        chunk: List[Dict[str, Any]] = []
        for word in base_group:
            trial = " ".join(str(w.get("text", "")) for w in [*chunk, word])
            if chunk and len(trial) > max_chars:
                groups.append(chunk)
                chunk = []
            chunk.append(word)
        if chunk:
            groups.append(chunk)
    for group in groups:
        if not group:
            continue
        group_start = group[0]["start"]
        group_end = max(group[-1]["end"], group_start + 0.35)
        rendered = [_ass_escape(str(w.get("text", ""))) for w in group]
        if upper:
            rendered = [t.upper() for t in rendered]
        active = 0
        for i, word in enumerate(group):
            start = max(group_start, word["start"])
            end = group[i + 1]["start"] if i + 1 < len(group) else group_end
            if end <= start:
                end = start + 0.08
            active = i
            chunks = []
            for k, text in enumerate(rendered):
                if k == active:
                    chunks.append(r"{\c" + highlight + r"\fscx108\fscy108\t(0,110,\fscx100\fscy100)}" + text)
                else:
                    chunks.append(r"{\c" + primary + "}" + text)
            events.append(
                f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Main,,0,0,0,,"
                f"{{\\pos({width // 2},{pos_y})}}{' '.join(chunks)}"
            )
    out.write_text("\n".join(header + events), encoding="utf-8")
    return out


def detect_silences(path: Path, threshold_db: float = -35.0, min_duration: float = 0.45) -> List[Tuple[float, float]]:
    res = ffmpeg.run(["-hide_banner", "-i", str(path), "-af",
                      f"silencedetect=noise={threshold_db}dB:d={min_duration}", "-f", "null", "-"], timeout=1200)
    out: List[Tuple[float, float]] = []
    start: Optional[float] = None
    for line in (res.stderr or "").splitlines():
        m = re.search(r"silence_start:\s*(-?[0-9.]+)", line)
        if m:
            start = max(0.0, float(m.group(1)))
        m = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m and start is not None:
            out.append((start, float(m.group(1))))
            start = None
    return out


def keep_ranges(duration: float, silences: List[Tuple[float, float]], pad: float = 0.12) -> List[Tuple[float, float]]:
    keep: List[Tuple[float, float]] = []
    cursor = 0.0
    for s, e in silences:
        if s - pad > cursor:
            keep.append((cursor, s - pad))
        cursor = max(cursor, e + pad)
    if duration - cursor > 0.2:
        keep.append((cursor, duration))
    merged: List[Tuple[float, float]] = []
    for s, e in keep:
        if e - s < 0.3:
            continue
        if merged and s - merged[-1][1] < 0.05:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged or [(0.0, duration)]


def remap_words(words: List[Dict[str, Any]], ranges: List[Tuple[float, float]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    offset = 0.0
    for start, end in ranges:
        for word in words:
            mid = (word["start"] + word["end"]) / 2
            if start <= mid < end:
                out.append({
                    "start": round(offset + max(0.0, word["start"] - start), 3),
                    "end": round(max(offset + 0.15, offset + min(end, word["end"]) - start), 3),
                    "text": word["text"],
                })
        offset += end - start
    return out


def _atempo(speed: float) -> str:
    parts = []
    remaining = speed
    while remaining > 2.0:
        parts.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        parts.append("atempo=0.5")
        remaining /= 0.5
    parts.append(f"atempo={remaining:.4f}")
    return ",".join(parts)


def _drawtext(text: str, font: str, size: int, colour: str, x: str, y: str,
              enable: Optional[str] = None, alpha: float = 1.0) -> str:
    safe_font = font.replace("\\", "/").replace(":", r"\:")
    safe = (text.replace("\\", "/").replace(":", r"\:").replace("'", "")
            .replace("%", r"\%").replace("\n", " ").replace(",", r"\,"))
    expr = f"drawtext=fontfile='{safe_font}':text='{safe}':fontsize={size}:fontcolor={colour}@{alpha:.2f}:x={x}:y={y}"
    if enable:
        expr += f":enable='{enable}'"
    return expr


def build_render_plan(edit: Optional[Dict[str, Any]], words: List[Dict[str, Any]], source: Path,
                      start: float, end: float, work: Path,
                      src_v: str = "[0:v]", src_a: str = "[0:a]",
                      has_audio: bool = True) -> Dict[str, Any]:
    """Pure planning step: returns filter chains and subtitle words (unit-testable)."""
    edits = normalise_edit(edit)
    width, height = target_size(edits)
    trim_start = min(edits["trim_start"], max(0.0, end - start - 1.0))
    seg_start = start + trim_start
    trim_end = min(edits["trim_end"], max(0.0, end - seg_start - 0.5))
    seg_end = end - trim_end
    duration = seg_end - seg_start
    speed = edits["speed"]

    keep: List[Tuple[float, float]] = [(0.0, duration)]
    if edits["remove_silence"]:
        probe_file = work / "silence_probe.m4a"
        ffmpeg.run(["-y", "-v", "error", "-ss", f"{seg_start:.3f}", "-t", f"{duration:.3f}",
                    "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", str(probe_file)], timeout=1200)
        if probe_file.exists():
            silences = detect_silences(probe_file, float(edits.get("silence_db") or -35.0))
            keep = keep_ranges(duration, silences)
            probe_file.unlink(missing_ok=True)

    caption_words: List[Dict[str, Any]] = []
    if edits["captions"].get("enabled") and words:
        local = []
        for word in words:
            ws = float(word["start"]) - seg_start
            we = float(word["end"]) - seg_start
            if we <= 0 or ws >= duration:
                continue
            local.append({"start": max(0.0, ws), "end": min(duration, we), "text": word["text"]})
        if keep != [(0.0, duration)]:
            local = remap_words(local, keep)
        caption_words = [
            {"start": round(w["start"] / speed, 3),
             "end": round(max(w["start"] / speed + 0.2, w["end"] / speed), 3),
             "text": w["text"]}
            for w in local
        ]

    removed = sum(e - s for s, e in keep)
    out_duration = removed / speed

    # 1. Normalisation: optional crop, rotation, aspect fill, zoom.
    norm: List[str] = []
    if edits.get("crop"):
        crop = edits["crop"] or {}
        cw = max(0.05, min(1.0, float(crop.get("w", 1))))
        ch = max(0.05, min(1.0, float(crop.get("h", 1))))
        cx = max(0.0, min(1.0 - cw, float(crop.get("x", 0))))
        cy = max(0.0, min(1.0 - ch, float(crop.get("y", 0))))
        norm.append(f"crop=iw*{cw:.4f}:ih*{ch:.4f}:iw*{cx:.4f}:ih*{cy:.4f}")
    if edits["rotate"] in (90, 270):
        norm.append("transpose=1" if edits["rotate"] == 90 else "transpose=2")
    elif edits["rotate"] == 180:
        norm.extend(["hflip", "vflip"])
    if edits["fit"] == "blur":
        norm.append(f"split=2[bga][fga];[bga]scale={width}:{height}:force_original_aspect_ratio=increase,"
                    f"crop={width}:{height},gblur=sigma=20[bg];"
                    f"[fga]scale={width}:{height}:force_original_aspect_ratio=decrease[fg];"
                    f"[bg][fg]overlay=(W-w)/2:(H-h)/2[normalised]")
        norm_out = "[normalised]"
    else:
        ypos = "(ih-oh)*0.30" if edits["aspect"] == "9:16" else "(ih-oh)/2"
        norm.append(f"scale={width}:{height}:force_original_aspect_ratio=increase")
        norm.append(f"crop={width}:{height}:(iw-ow)/2:{ypos}")
        norm_out = ""
    if edits["zoom"] == "punch":
        norm.append(f"scale={int(width * 1.08)}:{int(height * 1.08)}:force_original_aspect_ratio=increase")
        norm.append(f"crop={width}:{height}:'(iw-ow)/2+sin(t*0.7)*14':'(ih-oh)/2+cos(t*0.5)*10'")
    elif edits["zoom"] == "slow":
        norm.append(f"scale={int(width * 1.05)}:{int(height * 1.05)}:force_original_aspect_ratio=increase")
        norm.append(f"crop={width}:{height}:'(iw-ow)/2+sin(t*0.25)*8':'(ih-oh)/2'")

    # 2. Effects and overlays.
    fx: List[str] = []
    if edits["brightness"] or edits["contrast"] != 1.0 or edits["saturation"] != 1.0:
        fx.append(f"eq=brightness={edits['brightness']:.3f}:contrast={edits['contrast']:.3f}:saturation={edits['saturation']:.3f}")
    preset = edits["filter"]
    if preset == "cinematic":
        fx.append("eq=contrast=1.10:saturation=0.92:brightness=-0.02")
        fx.append("colorbalance=rs=-0.03:bs=0.05")
    elif preset == "vibrant":
        fx.append("eq=contrast=1.08:saturation=1.30:brightness=0.02")
    elif preset == "noir":
        fx.append("hue=s=0")
        fx.append("eq=contrast=1.25:brightness=-0.03")
    elif preset == "warm":
        fx.append("colorbalance=rs=0.06:gs=0.02:bs=-0.05")
    elif preset == "cool":
        fx.append("colorbalance=rs=-0.05:bs=0.07")
    if speed != 1.0:
        fx.append(f"setpts=PTS/{speed:.4f}")
    fx.append(f"fps={edits['fps']}")
    if edits["fade_in"] > 0:
        fx.append(f"fade=t=in:st=0:d={edits['fade_in']:.2f}")
    if edits["fade_out"] > 0 and out_duration > edits["fade_out"]:
        fx.append(f"fade=t=out:st={max(0.0, out_duration - edits['fade_out']):.2f}:d={edits['fade_out']:.2f}")
    if edits.get("progress_bar"):
        bar = max(6, int(height * 0.008))
        fx.append(f"drawbox=x=0:y=ih-{bar}:w=iw*t/{max(0.5, out_duration):.3f}:h={bar}:"
                  f"color={_hex(edits.get('progress_color', '#8B5CF6'))}@0.9:t=fill")

    font = find_font()
    skipped: List[str] = []
    if font:
        for overlay in edits["text_overlays"]:
            fx.append(_drawtext(
                overlay["text"], font, int(overlay["size"] * width / 1080), _hex(overlay["color"]),
                f"(w-text_w)*{overlay['x']:.3f}", f"(h-text_h)*{overlay['y']:.3f}",
                enable=f"between(t,{overlay['start']:.2f},{overlay['end']:.2f})",
            ))
        mark = edits.get("watermark") or {}
        if str(mark.get("text", "")).strip():
            pos = str(mark.get("position") or "top-right")
            sx = {"top-left": "24", "bottom-left": "24", "center": "(w-text_w)/2"}.get(pos, "w-text_w-24")
            sy = {"top-left": "24", "top-right": "24", "center": "(h-text_h)/2"}.get(pos, "h-text_h-24")
            fx.append(_drawtext(str(mark["text"])[:60], font, int(float(mark.get("size") or 32) * width / 1080),
                                "0xFFFFFF", sx, sy,
                                alpha=max(0.05, min(1.0, float(mark.get("opacity") or 0.6)))))
    else:
        if edits["text_overlays"] or str((edits.get("watermark") or {}).get("text", "")).strip():
            skipped.append("Text overlays need a font on this server (set NEON_FONT to a .ttf file).")

    ass_path = build_ass(caption_words, edits, (width, height), work / "captions.ass") if caption_words else None

    af: List[str] = []
    if speed != 1.0:
        af.append(_atempo(speed))
    if edits.get("mute"):
        af.append("volume=0")
    else:
        af.append(f"volume={edits['volume']:.3f}")
    if edits["fade_in"] > 0:
        af.append(f"afade=t=in:st=0:d={edits['fade_in']:.2f}")
    if edits["fade_out"] > 0 and out_duration > edits["fade_out"]:
        af.append(f"afade=t=out:st={max(0.0, out_duration - edits['fade_out']):.2f}:d={edits['fade_out']:.2f}")

    # 3. Silence removal: trim, then concatenate, then normalise and style.
    chains: List[str] = []
    if keep != [(0.0, duration)]:
        n = len(keep)
        chains.append(f"{src_v}split={n}" + "".join(f"[s{i}]" for i in range(n)))
        for i, (s, e) in enumerate(keep):
            chains.append(f"[s{i}]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        chains.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vcat]")
        v_base = "[vcat]"
        if has_audio:
            chains.append(f"{src_a}asplit={n}" + "".join(f"[q{i}]" for i in range(n)))
            for i, (s, e) in enumerate(keep):
                chains.append(f"[q{i}]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]")
            chains.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[acat]")
            chains.append("[acat]" + ("," + ",".join(af) if af else "anull") + "[a]")
        else:
            chains.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=0:{out_duration:.3f}[a]")
    else:
        v_base = src_v
        if has_audio:
            chains.append(f"{src_a}" + (",".join(af) if af else "anull") + "[a]")
        else:
            chains.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=0:{out_duration:.3f}[a]")

    vchain = ",".join(norm)
    pre = f"{v_base}{vchain}"
    chains.append(pre + ",null[vnorm]" if vchain else pre + "null[vnorm]")
    fx_chain = ",".join(fx) if fx else "null"
    if ass_path:
        # Fonts come from FONTCONFIG_FILE (see ffmpeg.fontconfig_env), which is more
        # reliable than the fontsdir option when the path has spaces or colons.
        chains.append(f"[vnorm]{fx_chain},ass=filename=captions.ass[v]")
    else:
        chains.append(f"[vnorm]{fx_chain}[v]")

    return {
        "edit": edits,
        "width": width,
        "height": height,
        "segment": (seg_start, seg_end, duration),
        "out_duration": out_duration,
        "keep": keep,
        "chains": [c for c in chains if c],
        "caption_words": caption_words,
        "ass_path": ass_path,
        "warnings": skipped,
    }


def render_clip(source: Path, start: float, end: float, edit: Optional[Dict[str, Any]],
                words: List[Dict[str, Any]], language: str, out_path: Path,
                progress: Callable[[float, str], None] = lambda p, m: None,
                audio_path: Optional[Path] = None) -> Dict[str, Any]:
    """Render the edit spec to MP4. Returns probe data plus render warnings."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = CACHE_DIR / f"render_{out_path.stem}"
    work.mkdir(parents=True, exist_ok=True)
    if not source.exists():
        raise FileNotFoundError("The source video for this clip is missing. Analyse the video again.")

    info = ffmpeg.probe(source)
    progress(0.05, "Preparing render plan")
    edits_guess = normalise_edit(edit)
    music = edits_guess.get("music") or {}
    music_path = Path(str(music.get("path") or "")) if music.get("path") else None
    has_music = bool(music_path and music_path.exists())

    plan = build_render_plan(edit, words, source, start, end, work,
                             src_v="[1:v]" if has_music else "[0:v]",
                             src_a="[1:a]" if has_music else "[0:a]",
                             has_audio=bool(info["has_audio"]))
    seg_start, seg_end, duration = plan["segment"]
    edits = plan["edit"]
    out_duration = plan["out_duration"]

    inputs: List[str] = ["-ss", f"{seg_start:.3f}", "-t", f"{duration:.3f}", "-i", str(source)]
    if has_music:
        inputs = ["-stream_loop", "-1", "-i", str(music_path), *inputs]

    chains = list(plan["chains"])
    if has_music:
        volume = max(0.0, min(1.0, float(music.get("volume") or 0.18)))
        fade = max(0.0, float(music.get("fade_out") or 1.5))
        chains.append(f"[0:a]volume={volume:.3f},afade=t=out:st={max(0.0, out_duration - fade):.2f}:d={fade:.2f}[music]")
        chains.append("[a][music]amix=inputs=2:duration=first:dropout_transition=2[aout]")
        a_label = "[aout]"
    else:
        a_label = "[a]"

    cmd = [
        "-y", "-v", "error", *inputs,
        "-filter_complex", ";".join(chains),
        "-map", "[v]", "-map", a_label,
        "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "17" if edits["quality"] == "4k" else "19",
        "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", "-shortest",
        str(out_path),
    ]
    out_path.unlink(missing_ok=True)
    progress(0.15, "Rendering video and audio")
    result = ffmpeg.run(cmd, timeout=7200, cwd=str(work))
    if result.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError(f"Render failed: {(result.stderr or '')[-700:]}")
    progress(0.92, "Verifying output")
    meta = ffmpeg.probe(out_path)
    if meta["duration"] <= 0:
        raise RuntimeError("Render produced an unreadable file.")
    if plan["caption_words"]:
        write_srt(plan["caption_words"], out_path.with_suffix(".srt"))
    meta["width"] = meta["width"] or plan["width"]
    meta["height"] = meta["height"] or plan["height"]
    meta["warnings"] = plan["warnings"]
    shutil.rmtree(work, ignore_errors=True)
    return meta
