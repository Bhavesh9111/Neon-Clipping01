"""AI Animation Studio: story/storyboard generation, character consistency, TTS voiceover, and FFmpeg scene rendering."""
from __future__ import annotations

import base64
import json
import os
import platform
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

from . import db, ffmpeg, providers, publish
from .config import DATA_DIR, EXPORT_DIR

ANIM_DIR = DATA_DIR / "animations"


def generate_story_and_storyboard(topic: str, style: str = "stickman", scenes_count: int = 4) -> Dict[str, Any]:
    """Generate a structured story, character sheet, and scene-by-scene storyboard."""
    avail = providers.configured_providers()
    if any(avail.values()):
        try:
            raw = providers.complete(
                "director",
                (
                    "Return compact JSON with keys: title, hook, character (name, style, colors), "
                    "scenes (list of {scene_number, duration, narration, visual, camera})."
                ),
                f"Topic: {topic}\nStyle: {style}\nScenes: {scenes_count}",
                max_tokens=500,
            )
            s, e = raw.find("{"), raw.rfind("}")
            if s != -1 and e > s:
                data = json.loads(raw[s : e + 1])
                if isinstance(data.get("scenes"), list) and data["scenes"]:
                    return data
        except Exception:
            pass

    # If the user pasted a multi-sentence story, split it into scenes directly without generic hooks
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", (topic or "").strip()) if s.strip()]
    if len(sentences) >= 2:
        scenes = []
        for i, sent in enumerate(sentences[:max(2, min(8, scenes_count))]):
            scenes.append({
                "scene_number": i + 1,
                "duration": 4.0,
                "narration": sent,
                "visual": f"{style} scene: {sent}",
                "camera": "zoom_in" if i % 2 == 0 else "pan_right",
            })
        return {
            "title": sentences[0][:60],
            "hook": sentences[0][:80],
            "character": {"name": "Hero", "style": style, "colors": "#22D3EE,#0F172A"},
            "scenes": scenes,
        }

    clean = (topic or "Amazing Story").strip()[:80]
    scenes: List[Dict[str, Any]] = []
    beats = [
        ("Hook", f"Did you know this about {clean}?"),
        ("Setup", f"It all started when {clean} changed everything."),
        ("Climax", f"Here is the surprising truth behind {clean}."),
        ("Ending", f"And that is why {clean} still matters today."),
    ]
    for i in range(max(2, min(8, scenes_count))):
        lbl, narr = beats[i % len(beats)]
        scenes.append({
            "scene_number": i + 1,
            "duration": 4.0,
            "narration": narr,
            "visual": f"{style} character in {lbl.lower()} scene: {clean}",
            "camera": "zoom_in" if i % 2 == 0 else "pan_right",
        })
    return {
        "title": clean,
        "hook": f"The truth about {clean}",
        "character": {"name": "Hero", "style": style, "colors": "#22D3EE,#0F172A"},
        "scenes": scenes,
    }


def _generate_gemini_image(prompt: str, out_png: Path, aspect: str = "9:16") -> Tuple[bool, str]:
    """Generate a scene illustration via Gemini or OpenAI. Returns (ok, error_message)."""
    g_key = os.environ.get("GEMINI_API_KEY", "").strip()
    errors: List[str] = []
    if g_key:
        blocked = providers.is_image_quota_exhausted("gemini")
        if blocked:
            errors.append(f"gemini: quota exhausted ({blocked})")
        else:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-image:generateContent?key={g_key}"
            body = {
                "contents": [{"parts": [{"text": f"Generate a {aspect} cinematic 2D cartoon scene illustration: {prompt}"}]}],
                "generationConfig": {"responseModalities": ["IMAGE"]},
            }
            try:
                req = urllib.request.Request(
                    url, data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for part in data["candidates"][0]["content"]["parts"]:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        out_png.write_bytes(base64.b64decode(inline["data"]))
                        if out_png.is_file() and out_png.stat().st_size > 100:
                            return True, ""
            except urllib.error.HTTPError as exc:
                body_err = exc.read().decode("utf-8", "ignore")[:240]
                if exc.code == 429:
                    providers.mark_image_quota_exhausted("gemini", "HTTP 429 quota exceeded")
                errors.append(f"gemini-2.5-flash-image ({exc.code}): {body_err}")
            except Exception as exc:
                errors.append(f"gemini-2.5-flash-image: {exc}")
    o_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if o_key:
        blocked = providers.is_image_quota_exhausted("openai")
        if blocked:
            errors.append(f"openai: quota exhausted ({blocked})")
        else:
            o_model = os.environ.get("OPENAI_IMAGE_MODEL", "gpt-image-1").strip() or "gpt-image-1"
            try:
                size = "1024x1536" if aspect == "9:16" else "1536x1024" if aspect == "16:9" else "1024x1024"
                req = urllib.request.Request(
                    "https://api.openai.com/v1/images/generations",
                    data=json.dumps({"model": o_model, "prompt": prompt, "size": size}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {o_key}"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                item = data["data"][0]
                if item.get("b64_json"):
                    out_png.write_bytes(base64.b64decode(item["b64_json"]))
                elif item.get("url"):
                    with urllib.request.urlopen(item["url"], timeout=30) as img_resp:
                        out_png.write_bytes(img_resp.read())
                if out_png.is_file() and out_png.stat().st_size > 100:
                    return True, ""
            except urllib.error.HTTPError as exc:
                body_err = exc.read().decode("utf-8", "ignore")[:240]
                if exc.code == 429:
                    providers.mark_image_quota_exhausted("openai", "HTTP 429 insufficient_quota")
                errors.append(f"openai {o_model} ({exc.code}): {body_err}")
            except Exception as exc:
                errors.append(f"openai {o_model}: {exc}")
    return False, "; ".join(errors) or "No image-generation API key configured"


def _render_pillow_scene(sc: Dict[str, Any], character: Dict[str, Any], idx: int, out_png: Path, w: int, h: int, font_path: str) -> bool:
    """Render an illustrated stickman scene with background, character, and subtitle panel using Pillow."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        import textwrap
    except Exception:
        return False

    img = Image.new("RGB", (w, h), "#111B3B")
    draw = ImageDraw.Draw(img)
    locs = ["village", "mountain", "mountain_peak", "lake"]
    loc = sc.get("location") or locs[idx % len(locs)]
    sky = {"village": "#18264B", "mountain": "#17213B", "mountain_peak": "#10182F", "lake": "#15294D"}.get(loc, "#111B3B")
    draw.rectangle((0, 0, w, h), fill=sky)
    for i in range(55):
        sx, sy = (i * 137 + 47) % w, (i * 83 + 35) % int(h * 0.45)
        draw.ellipse((sx, sy, sx + 3, sy + 3), fill="#FFF2C6")
    draw.ellipse((w - 185, 115, w - 55, 245), fill="#FFE7A0")

    if loc == "village":
        for hx in [int(w * 0.08), int(w * 0.28), int(w * 0.68)]:
            draw.rectangle((hx, int(h * 0.57), hx + 125, int(h * 0.73)), fill="#273653")
            draw.polygon([(hx - 15, int(h * 0.57)), (hx + 62, int(h * 0.50)), (hx + 140, int(h * 0.57))], fill="#704B43")
            draw.rectangle((hx + 45, int(h * 0.62), hx + 78, int(h * 0.67)), fill="#FFD88A")
        draw.rectangle((0, int(h * 0.73), w, h), fill="#263B42")
    elif loc in ("mountain", "mountain_peak"):
        draw.polygon([(0, int(h * 0.72)), (int(w * 0.25), int(h * 0.38)), (int(w * 0.48), int(h * 0.66)), (int(w * 0.71), int(h * 0.35)), (w, int(h * 0.73))], fill="#35435F")
        draw.rectangle((0, int(h * 0.75), w, h), fill="#18263C")
    else:
        draw.polygon([(0, int(h * 0.56)), (int(w * 0.22), int(h * 0.37)), (int(w * 0.45), int(h * 0.57)), (int(w * 0.70), int(h * 0.36)), (w, int(h * 0.57))], fill="#334564")
        draw.rectangle((0, int(h * 0.59), w, h), fill="#173E60")
        for i in range(8):
            rw = 60 + i * 12
            ry = int(h * 0.62) + i * 35
            draw.line((w - 120 - rw // 2, ry, w - 120 + rw // 2, ry), fill="#EBDDA6", width=3)

    # Consistent character
    cx, cy = w // 2, int(h * 0.64)
    scarf = character.get("scarf", "#E53935")
    backpack = character.get("backpack", "#795548")
    draw.rounded_rectangle((cx - 31, cy + 36, cx - 5, cy + 85), radius=8, fill=backpack)
    draw.ellipse((cx - 25, cy - 55, cx + 25, cy - 5), fill="white", outline="#111111", width=4)
    draw.ellipse((cx - 13, cy - 34, cx - 7, cy - 28), fill="black")
    draw.ellipse((cx + 7, cy - 34, cx + 13, cy - 28), fill="black")
    draw.line((cx, cy - 5, cx, cy + 68), fill="white", width=7)
    draw.line((cx, cy + 12, cx - 35, cy + 42), fill="white", width=6)
    draw.line((cx, cy + 12, cx + 35, cy + 42), fill="white", width=6)
    draw.line((cx - 13, cy + 2, cx + 15, cy + 8), fill=scarf, width=9)
    draw.line((cx + 10, cy + 8, cx + 25, cy + 25), fill=scarf, width=7)
    draw.line((cx, cy + 68, cx - 22, cy + 112), fill="white", width=7)
    draw.line((cx, cy + 68, cx + 22, cy + 112), fill="white", width=7)

    # Subtitle panel with bundled Unicode font (prevents square boxes)
    draw.rounded_rectangle((25, int(h * 0.78), w - 25, int(h * 0.96)), radius=25, fill="#080F20")
    fonts_dir = Path(__file__).resolve().parent / "fonts"
    narr_str = str(sc.get("narration") or "")
    has_deva = any("\u0900" <= ch <= "\u097F" for ch in narr_str)
    cand = fonts_dir / ("NotoSansDevanagari-Bold.ttf" if has_deva else "NotoSans-Bold.ttf")
    use_font = str(cand) if cand.is_file() else font_path
    try:
        fnt = ImageFont.truetype(use_font, 34) if use_font and Path(use_font).exists() else ImageFont.load_default()
    except Exception:
        fnt = ImageFont.load_default()
    y = int(h * 0.81)
    for line in textwrap.wrap(narr_str, width=36)[:4]:
        bbox = draw.textbbox((0, 0), line, font=fnt)
        draw.text(((w - (bbox[2] - bbox[0])) / 2, y), line, font=fnt, fill="white")
        y += 44
    img.save(out_png)
    return out_png.is_file()


def _tts_wav(text: str, out_wav: Path) -> bool:
    """Generate local TTS narration WAV on Windows (zero API cost)."""
    if platform.system() != "Windows" or not text.strip():
        return False
    safe = text.replace("'", " ").replace('"', " ")[:300]
    ps = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        f"$s.SetOutputToWaveFile('{out_wav.as_posix()}');"
        f"$s.Speak('{safe}');$s.Dispose()"
    )
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=20)
        return res.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 100
    except Exception:
        return False


def render_animation(
    user_id: str,
    story: Dict[str, Any],
    aspect: str = "9:16",
    font_path: str = "",
) -> Dict[str, Any]:
    """Render storyboard scenes with TTS voiceover, stickman/3D-style framing, and kinetic captions."""
    proj_id = db.uid()
    work = ANIM_DIR / proj_id
    work.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    w, h = (1080, 1920) if aspect == "9:16" else (1920, 1080) if aspect == "16:9" else (1080, 1080)
    safe_font = (font_path or "").replace("\\", "/").replace(":", r"\:")
    scenes = story.get("scenes") or []
    seg_files: List[Path] = []
    palettes = [("0x0B1020", "0x1E293B", "0x22D3EE"), ("0x130F26", "0x2E1065", "0xA855F7"), ("0x091A24", "0x164E63", "0x38BDF8")]

    for idx, sc in enumerate(scenes):
        dur = max(2.5, min(12.0, float(sc.get("duration") or 4.0)))
        seg = work / f"scene_{idx:02d}.mp4"
        wav = work / f"narr_{idx:02d}.wav"
        has_tts = _tts_wav(str(sc.get("narration") or ""), wav)
        if has_tts:
            try:
                dur = max(dur, float(ffmpeg.probe(wav).get("duration") or dur) + 0.3)
            except Exception:
                pass

        narr = re.sub(r"[':%\\,\n]", " ", str(sc.get("narration") or ""))[:58]
        sky, floor, accent = palettes[idx % len(palettes)]
        cx, cy = w // 2, int(h * 0.48)
        scene_img = work / f"scene_{idx:02d}.png"
        char_desc = f"{story.get('character', {}).get('style', 'stickman')} character ({story.get('character', {}).get('colors', '')})"
        has_img, img_err = _generate_gemini_image(f"{sc.get('visual', narr)}, {char_desc}, cinematic 2D cartoon, no text", scene_img, aspect)
        if not has_img:
            if not sc.get("allow_fallback", False) and (os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")):
                raise RuntimeError(f"Scene {idx + 1} image generation failed: {img_err}")
            has_img = _render_pillow_scene(sc, story.get("character") or {}, idx, scene_img, w, h, font_path)

        audio_in = ["-i", str(wav)] if has_tts else ["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={dur:.2f}"]
        if has_img:
            frames = int(dur * 30)
            vf_img = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},zoompan=z='min(zoom+0.0012,1.15)':d={frames}:s={w}x{h}:fps=30"
            if safe_font:
                vf_img += f",drawtext=fontfile='{safe_font}':text='{narr}':fontsize=42:fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=14:x=(w-text_w)/2:y={int(h*0.78)}"
            res = ffmpeg.run(
                ["-y", "-v", "error", "-loop", "1", "-t", f"{dur:.2f}", "-i", str(scene_img), *audio_in,
                 "-vf", vf_img, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(seg)],
                timeout=60,
            )
        else:
            vf_parts = [
                f"drawbox=x=0:y={int(h*0.62)}:w={w}:h={int(h*0.38)}:color={floor}:t=fill",
                f"drawbox=x={cx-28}:y={cy-130}:w=56:h=56:color=white:t=4",
                f"drawbox=x={cx-4}:y={cy-74}:w=8:h=130:color=white:t=fill",
                f"drawbox=x={cx-55}:y={cy-45}:w=110:h=8:color={accent}:t=fill",
                f"drawbox=x={cx-32}:y={cy+56}:w=8:h=90:color=white:t=fill",
                f"drawbox=x={cx+24}:y={cy+56}:w=8:h=90:color=white:t=fill",
            ]
            if safe_font:
                vf_parts.append(
                    f"drawtext=fontfile='{safe_font}':text='{narr}':fontsize=42:fontcolor=white:"
                    f"box=1:boxcolor=black@0.65:boxborderw=14:x=(w-text_w)/2:y={int(h*0.76)}"
                )
            res = ffmpeg.run(
                ["-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={sky}:s={w}x{h}:d={dur:.2f}:r=30", *audio_in,
                 "-vf", ",".join(vf_parts), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(seg)],
                timeout=60,
            )
        if res.returncode == 0 and seg.is_file():
            seg_files.append(seg)

    if not seg_files:
        raise RuntimeError("Failed to render animation scenes.")

    concat_txt = work / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_files), encoding="utf-8")
    out_mp4 = EXPORT_DIR / f"anim_{proj_id}.mp4"
    res = ffmpeg.run(
        ["-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", "-movflags", "+faststart", str(out_mp4)],
        timeout=60,
    )
    if res.returncode != 0 or not out_mp4.is_file():
        raise RuntimeError("Failed to assemble animation MP4.")

    full_text = " ".join(str(s.get("narration", "")) for s in scenes)
    meta = publish.generate_metadata(str(story.get("title") or "AI Animation"), full_text, "en")
    thumbs = publish.generate_thumbnails(out_mp4, work / "thumbs", 0.0, max(2.0, sum(float(s.get("duration") or 4.0) for s in scenes)), meta["title"], font_path)
    return {
        "project_id": proj_id,
        "download_url": f"/api/animation/file/{proj_id}",
        "metadata": meta,
        "thumbnails": thumbs,
        "size_bytes": out_mp4.stat().st_size,
    }
