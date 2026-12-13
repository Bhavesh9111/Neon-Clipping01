"""FFmpeg helpers.

Finds a usable FFmpeg binary (system PATH, NEON_FFMPEG, or the bundled
imageio-ffmpeg binary) and provides probe / run / progress helpers.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_FFMPEG: Optional[str] = None
_FFPROBE: Optional[str] = None


def ffmpeg_path() -> str:
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG
    candidates = [os.environ.get("NEON_FFMPEG", ""), shutil.which("ffmpeg") or ""]
    for cand in candidates:
        if cand and Path(cand).exists():
            _FFMPEG = cand
            return _FFMPEG
    try:
        import imageio_ffmpeg

        _FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "FFmpeg was not found. Install FFmpeg on PATH or set NEON_FFMPEG."
        ) from exc
    return _FFMPEG


def ffprobe_path() -> Optional[str]:
    global _FFPROBE
    if _FFPROBE is not None:
        return _FFPROBE or None
    cand = os.environ.get("NEON_FFPROBE", "") or shutil.which("ffprobe") or ""
    _FFPROBE = cand if cand and Path(cand).exists() else ""
    return _FFPROBE or None


def fontconfig_env(cwd: Optional[str] = None) -> Optional[str]:
    """A fontconfig file that points at the bundled fonts (libass needs one)."""
    if os.environ.get("FONTCONFIG_FILE"):
        return os.environ["FONTCONFIG_FILE"]
    fonts = Path(__file__).resolve().parent / "fonts"
    if not fonts.exists():
        return None
    from .config import CACHE_DIR

    conf = Path(CACHE_DIR) / "fontconfig" / "fonts.conf"
    if not conf.exists():
        conf.parent.mkdir(parents=True, exist_ok=True)
        cache = Path(CACHE_DIR) / "fontconfig" / "cache"
        cache.mkdir(parents=True, exist_ok=True)
        conf.write_text(
            '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
            "<fontconfig>\n"
            f"  <dir>{fonts.as_posix()}</dir>\n"
            f"  <cachedir>{cache.as_posix()}</cachedir>\n"
            "</fontconfig>\n",
            encoding="utf-8",
        )
    return str(conf)


def run(args: List[str], timeout: int = 900, cwd: Optional[str] = None) -> subprocess.CompletedProcess:
    env = None
    conf = fontconfig_env(cwd)
    if conf:
        env = {**os.environ, "FONTCONFIG_FILE": conf}
    return subprocess.run(
        [ffmpeg_path(), *args], capture_output=True, text=True, timeout=timeout, cwd=cwd, env=env
    )


def run_bytes(args: List[str], timeout: int = 900, cwd: Optional[str] = None) -> subprocess.CompletedProcess:
    """Run FFmpeg and keep stdout as bytes (for PCM pipes)."""
    env = None
    conf = fontconfig_env(cwd)
    if conf:
        env = {**os.environ, "FONTCONFIG_FILE": conf}
    return subprocess.run(
        [ffmpeg_path(), *args], capture_output=True, timeout=timeout, cwd=cwd, env=env
    )


def probe(path: Path) -> Dict[str, Any]:
    """Return duration, size, fps and stream flags for a media file."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    probe_bin = ffprobe_path()
    if probe_bin:
        res = subprocess.run(
            [probe_bin, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode == 0:
            data = json.loads(res.stdout or "{}")
            streams = data.get("streams", [])
            video = next((s for s in streams if s.get("codec_type") == "video"), None)
            audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
            fmt = data.get("format", {})
            fps = 30.0
            rate = str((video or {}).get("r_frame_rate") or "30/1")
            if "/" in rate:
                num, den = rate.split("/", 1)
                if float(den or 0) > 0:
                    fps = round(float(num) / float(den), 2)
            return {
                "duration": round(float(fmt.get("duration") or (video or {}).get("duration") or 0), 3),
                "width": int((video or {}).get("width") or 0),
                "height": int((video or {}).get("height") or 0),
                "fps": fps,
                "has_video": video is not None,
                "has_audio": audio is not None,
                "size_bytes": int(fmt.get("size") or path.stat().st_size),
            }
    # Fallback: parse `ffmpeg -i` output (works with the bundled binary that ships no ffprobe).
    res = run(["-hide_banner", "-i", str(path)], timeout=60)
    text = (res.stderr or "") + (res.stdout or "")
    dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    size = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
    fps_m = re.search(r"([\d.]+)\s*fps", text)
    duration = 0.0
    if dur:
        duration = int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3))
    return {
        "duration": round(duration, 3),
        "width": int(size.group(1)) if size else 0,
        "height": int(size.group(2)) if size else 0,
        "fps": float(fps_m.group(1)) if fps_m else 30.0,
        "has_video": "Video:" in text,
        "has_audio": "Audio:" in text,
        "size_bytes": path.stat().st_size,
    }


def extract_audio(src: Path, out: Path, sample_rate: int = 16000) -> Path:
    res = run(["-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(sample_rate), str(out)], timeout=1800)
    if res.returncode != 0 or not out.exists():
        raise RuntimeError(f"Audio extraction failed: {(res.stderr or '')[-400:]}")
    return out


def thumbnail(src: Path, out: Path, at: float = 1.0) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    res = run(["-y", "-v", "error", "-ss", f"{max(0.0, at):.2f}", "-i", str(src), "-frames:v", "1",
               "-vf", "scale=480:-2", str(out)], timeout=120)
    if res.returncode != 0 or not out.exists():
        raise RuntimeError(f"Thumbnail failed: {(res.stderr or '')[-300:]}")
    return out


def waveform_peaks(src: Path, buckets: int = 600) -> List[float]:
    """Normalised loudness envelope used for transcript-free moment scoring."""
    import numpy as np

    res = run_bytes(["-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"], timeout=1800)
    if res.returncode != 0:
        return []
    audio = np.frombuffer(res.stdout, dtype=np.int16).astype("float32")
    if audio.size == 0:
        return []
    chunk = max(1, audio.size // max(1, buckets))
    usable = (audio.size // chunk) * chunk
    rms = np.sqrt(np.mean(audio[:usable].reshape(-1, chunk) ** 2, axis=1))
    peak = float(rms.max()) or 1.0
    return [round(float(v) / peak, 4) for v in rms]
