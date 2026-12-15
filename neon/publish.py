"""Publishing package: SEO metadata and 4 distinct FFmpeg-rendered thumbnail variations."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

from . import ffmpeg, providers

THUMB_STYLES = [
    {"id": "cinematic", "label": "Cinematic", "bg": "eq=contrast=1.18:brightness=-0.04:saturation=1.25", "color": "0xF59E0B", "y": "(h-text_h)*0.78"},
    {"id": "bold", "label": "Bold High-Contrast", "bg": "eq=contrast=1.35:saturation=1.45", "color": "0xFFFFFF", "y": "(h-text_h)*0.18"},
    {"id": "minimal", "label": "Minimal Pro", "bg": "eq=contrast=1.05:saturation=0.75", "color": "0xE2E8F0", "y": "(h-text_h)*0.84"},
    {"id": "curiosity", "label": "Curiosity-Driven", "bg": "eq=contrast=1.22:saturation=1.35", "color": "0x22D3EE", "y": "(h-text_h)*0.50"},
]


def generate_metadata(title: str, transcript: str, language: str) -> Dict[str, Any]:
    """Generate SEO title, description, hashtags, keywords, category, and filename."""
    avail = providers.configured_providers()
    if any(avail.values()):
        try:
            raw = providers.complete(
                "content_intelligence",
                "Return compact JSON with keys: title, description, hashtags (list), keywords (list), category.",
                f"Title: {title}\nLang: {language}\nTranscript: {transcript[:900]}",
                max_tokens=260,
            )
            s, e = raw.find("{"), raw.rfind("}")
            if s != -1 and e > s:
                data = json.loads(raw[s : e + 1])
                slug = re.sub(r"[^a-z0-9]+", "-", str(data.get("title", title)).lower()).strip("-")[:48] or "clip"
                data["filename"] = f"{slug}.mp4"
                return data
        except Exception:
            pass

    clean_title = (title or "Highlight Clip").strip()[:90]
    slug = re.sub(r"[^a-z0-9]+", "-", clean_title.lower()).strip("-")[:48] or "clip"
    return {
        "title": clean_title,
        "description": (transcript[:280].strip() or clean_title) + "\n\n#Shorts #Reels",
        "hashtags": ["#Shorts", "#Reels", "#Trending", "#AI"],
        "keywords": [w for w in re.findall(r"[A-Za-z0-9]+", clean_title.lower()) if len(w) > 3][:8],
        "category": "Entertainment",
        "filename": f"{slug}.mp4",
    }


def generate_thumbnails(
    source: Path,
    out_dir: Path,
    start: float,
    end: float,
    title: str,
    font_path: str,
) -> List[Dict[str, str]]:
    """Render 4 distinct thumbnail variations from different timestamps of the clip."""
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = max(1.0, end - start)
    safe_font = font_path.replace("\\", "/").replace(":", r"\:")
    short_text = re.sub(r"[':%\\,\n]", " ", (title or "WATCH THIS")[:28]).strip().upper()
    results: List[Dict[str, str]] = []

    for idx, st in enumerate(THUMB_STYLES):
        ts = start + dur * (0.15 + idx * 0.22)
        out_file = out_dir / f"thumb_{st['id']}.jpg"
        vf = (
            f"scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,{st['bg']},"
            f"drawtext=fontfile='{safe_font}':text='{short_text}':fontsize=54:"
            f"fontcolor={st['color']}:box=1:boxcolor=black@0.65:boxborderw=14:x=(w-text_w)/2:y={st['y']}"
        )
        res = ffmpeg.run(
            ["-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(source), "-frames:v", "1", "-vf", vf, "-q:v", "3", str(out_file)],
            timeout=30,
        )
        if res.returncode == 0 and out_file.is_file():
            results.append({"id": st["id"], "label": st["label"], "path": str(out_file)})
    return results
