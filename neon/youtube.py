"""YouTube discovery and download helpers.

Uses permitted public interfaces only: yt-dlp metadata/transcripts and, when a
YOUTUBE_API_KEY is configured, the official YouTube Data API v3.
"""
from __future__ import annotations

import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import YOUTUBE_API_KEY
from .ffmpeg import ffmpeg_path

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
ALLOWED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}


class YouTubeError(RuntimeError):
    pass


def parse_video_id(url: str) -> Optional[str]:
    url = (url or "").strip()
    if VIDEO_ID_RE.match(url):
        return url
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        return None
    if host.endswith("youtu.be"):
        candidate = parsed.path.strip("/").split("/")[0]
        return candidate if VIDEO_ID_RE.match(candidate) else None
    query = urllib.parse.parse_qs(parsed.query)
    if query.get("v") and VIDEO_ID_RE.match(query["v"][0]):
        return query["v"][0]
    for prefix in ("/shorts/", "/live/", "/embed/", "/v/"):
        if parsed.path.startswith(prefix):
            candidate = parsed.path[len(prefix):].split("/")[0]
            if VIDEO_ID_RE.match(candidate):
                return candidate
    return None


def canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def _ydl_opts(extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 3,
        "ffmpeg_location": ffmpeg_path(),
    }
    if extra:
        opts.update(extra)
    return opts


def _ydl(extra: Optional[Dict[str, Any]] = None):
    import yt_dlp

    return yt_dlp.YoutubeDL(_ydl_opts(extra))


def _best_thumbnail(info: Dict[str, Any]) -> str:
    if info.get("thumbnail"):
        return info["thumbnail"]
    thumbs = info.get("thumbnails") or []
    pick = sorted(thumbs, key=lambda t: (t.get("width") or 0) * (t.get("height") or 0))
    return pick[-1]["url"] if pick else f"https://i.ytimg.com/vi/{info.get('id')}/hqdefault.jpg"


def normalise_info(info: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "youtube_id": info.get("id", ""),
        "url": info.get("webpage_url") or canonical_url(info.get("id", "")),
        "title": info.get("title") or "Untitled video",
        "channel": info.get("uploader") or info.get("channel") or "",
        "thumbnail": _best_thumbnail(info),
        "duration": float(info.get("duration") or 0),
        "view_count": int(info.get("view_count") or 0),
        "like_count": int(info.get("like_count") or 0),
        "upload_date": info.get("upload_date") or "",
        "language_hint": str(info.get("language") or ""),
        "description": (info.get("description") or "")[:600],
    }


def fetch_info(url_or_id: str) -> Dict[str, Any]:
    """Read public metadata and available captions without downloading video."""
    video_id = parse_video_id(url_or_id)
    if not video_id:
        raise YouTubeError("That is not a valid YouTube video link. Use a full youtube.com or youtu.be URL.")
    url = canonical_url(video_id)
    try:
        with _ydl() as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise YouTubeError(f"YouTube did not return this video: {str(exc)[-220:]}") from exc
    if not info:
        raise YouTubeError("YouTube did not return this video.")
    if info.get("is_live"):
        raise YouTubeError("Live streams cannot be clipped. Use a finished upload or a VOD.")
    data = normalise_info(info)
    data["_raw"] = info
    return data


def yt_caption_words(info: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """Word-timed transcript from YouTube's own caption track, when present."""
    try:
        from . import captions_yt

        return captions_yt.from_info(info)
    except Exception:
        return None


def caption_language(info: Dict[str, Any]) -> str:
    raw = info.get("_raw") or info
    lang = str(raw.get("language") or "").lower()
    return lang.split("-")[0][:8]


def search_videos(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Discover public videos for a topic. Uses yt-dlp search (no API key needed)."""
    query = (query or "").strip()
    if not query:
        return []
    limit = max(1, min(25, int(limit)))
    try:
        with _ydl({"extract_flat": "in_playlist", "skip_download": True}) as ydl:
            result = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    except Exception as exc:
        raise YouTubeError(f"Video discovery failed: {str(exc)[-220:]}") from exc
    out = []
    for entry in (result or {}).get("entries") or []:
        if not entry or not entry.get("id"):
            continue
        out.append(
            {
                "youtube_id": entry["id"],
                "url": canonical_url(entry["id"]),
                "title": entry.get("title") or "Untitled",
                "channel": entry.get("uploader") or entry.get("channel") or "",
                "thumbnail": _best_thumbnail(entry),
                "duration": float(entry.get("duration") or 0),
                "view_count": int(entry.get("view_count") or 0),
                "source": "youtube_search",
            }
        )
    return out


def _api(path: str, params: Dict[str, str]) -> Dict[str, Any]:
    params = {**params, "key": YOUTUBE_API_KEY}
    url = f"https://www.googleapis.com/youtube/v3/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as res:
        import json

        return json.loads(res.read(4_000_000))


def _api_video(item: Dict[str, Any]) -> Dict[str, Any]:
    snippet = item.get("snippet", {})
    stats = item.get("statistics", {})
    thumbs = snippet.get("thumbnails", {})
    thumb = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
    duration = 0.0
    iso = item.get("contentDetails", {}).get("duration", "")
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if m:
        duration = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)
    return {
        "youtube_id": item.get("id", ""),
        "url": canonical_url(item.get("id", "")),
        "title": snippet.get("title", ""),
        "channel": snippet.get("channelTitle", ""),
        "thumbnail": thumb,
        "duration": float(duration),
        "view_count": int(stats.get("viewCount") or 0),
        "like_count": int(stats.get("likeCount") or 0),
        "published_at": snippet.get("publishedAt", ""),
        "source": "youtube_api",
    }


def trending_videos(region: str = "IN", limit: int = 20) -> List[Dict[str, Any]]:
    """Verified popular videos from the official API. Empty list if no key."""
    if not YOUTUBE_API_KEY:
        return []
    try:
        data = _api(
            "videos",
            {"part": "snippet,statistics,contentDetails", "chart": "mostPopular",
             "regionCode": region.upper()[:2], "maxResults": str(max(1, min(50, limit)))},
        )
    except Exception:
        return []
    return [_api_video(item) for item in data.get("items", [])]


def search_videos_api(query: str, limit: int = 10) -> List[Dict[str, Any]]:
    if not YOUTUBE_API_KEY:
        return []
    try:
        found = _api(
            "search",
            {"part": "snippet", "q": query, "type": "video", "maxResults": str(max(1, min(25, limit))),
             "order": "relevance"},
        )
    except Exception:
        return []
    ids = [i["id"]["videoId"] for i in found.get("items", []) if i.get("id", {}).get("videoId")]
    if not ids:
        return []
    try:
        details = _api("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids)})
    except Exception:
        details = {"items": []}
    return [_api_video(item) for item in details.get("items", [])]


def download_video(url_or_id: str, dest_dir: Path, name: str = "source", max_height: int = 720,
                   progress=None) -> Path:
    """Download one video at up to `max_height` and return the MP4 path."""
    video_id = parse_video_id(url_or_id)
    if not video_id:
        raise YouTubeError("That is not a valid YouTube video link.")
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"{name}.mp4"

    def hook(status: Dict[str, Any]) -> None:
        if not progress:
            return
        if status.get("status") == "downloading":
            total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
            got = status.get("downloaded_bytes") or 0
            if total:
                progress(got / total, f"Downloading video {got / 1048576:.0f} / {total / 1048576:.0f} MB")
        elif status.get("status") == "finished":
            progress(1.0, "Download finished, merging streams")

    opts = {
        "format": (
            f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]/"
            f"best[height<={max_height}][ext=mp4]/bestvideo[height<={max_height}]+bestaudio/best[height<={max_height}]/best"
        ),
        "outtmpl": str(dest_dir / f"{name}.%(ext)s"),
        "merge_output_format": "mp4",
        "progress_hooks": [hook],
        "overwrites": True,
    }
    try:
        with _ydl(opts) as ydl:
            ydl.download([canonical_url(video_id)])
    except Exception as exc:
        raise YouTubeError(
            "The video could not be downloaded. It may be age-restricted, region-locked, private, "
            "or blocked for automated access. Upload the file you own instead. "
            f"({str(exc)[-180:]})"
        ) from exc
    for candidate in sorted(dest_dir.glob(f"{name}.*")):
        if candidate.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov"):
            if candidate.suffix.lower() != ".mp4":
                from .ffmpeg import run

                fixed = dest_dir / f"{name}.mp4"
                res = run(["-y", "-v", "error", "-i", str(candidate), "-c", "copy", str(fixed)], timeout=3600)
                if res.returncode == 0 and fixed.exists():
                    candidate.unlink(missing_ok=True)
                    return fixed
            return candidate
    raise YouTubeError("The download finished but no video file was produced.")


def download_audio(url_or_id: str, dest_dir: Path, name: str = "audio", progress=None) -> Path:
    video_id = parse_video_id(url_or_id)
    if not video_id:
        raise YouTubeError("That is not a valid YouTube video link.")
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"{name}.m4a"

    def hook(status: Dict[str, Any]) -> None:
        if not progress:
            return
        if status.get("status") == "downloading":
            total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
            got = status.get("downloaded_bytes") or 0
            if total:
                progress(got / total, f"Downloading audio {got / 1048576:.1f} MB")

    opts = {
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": str(dest_dir / f"{name}.%(ext)s"),
        "progress_hooks": [hook],
        "overwrites": True,
    }
    try:
        with _ydl(opts) as ydl:
            ydl.download([canonical_url(video_id)])
    except Exception as exc:
        raise YouTubeError(f"Audio download failed: {str(exc)[-200:]}") from exc
    for candidate in sorted(dest_dir.glob(f"{name}.*")):
        if candidate.suffix.lower() in (".m4a", ".webm", ".opus", ".mp3", ".aac", ".wav"):
            return candidate
    raise YouTubeError("Audio download finished but no audio file was produced.")
