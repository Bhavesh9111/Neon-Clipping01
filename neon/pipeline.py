"""High-level pipelines: analyse a video into clips, and export clips."""
from __future__ import annotations

import json
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import analysis, db, ffmpeg, jobs, render, youtube
from .config import EXPORT_DIR, MEDIA_DIR

PRESETS = {
    "15-30": (15.0, 30.0),
    "30-60": (30.0, 60.0),
    "60-90": (60.0, 90.0),
}


def video_dir(video_id: str) -> Path:
    path = MEDIA_DIR / video_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def source_path(video_id: str) -> Path:
    return video_dir(video_id) / "source.mp4"


# ── Analysis ────────────────────────────────────────────────────────────────
def run_analysis(job_id: str, user_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    url = str(payload.get("url") or "").strip()
    video_row = None
    if payload.get("video_id"):
        row = db.one("SELECT * FROM videos WHERE id = ? AND user_id = ?", [payload["video_id"], user_id])
        if row:
            video_row = dict(row)
            url = video_row["url"]

    local_source = source_path(video_row["id"]) if (video_row and not url) else None
    if not url and not (local_source and local_source.exists()):
        raise ValueError("Paste a YouTube link or pick a video first.")

    if local_source and local_source.exists():
        # Uploaded file: no download and no YouTube metadata.
        info = {
            "youtube_id": "", "url": "", "title": video_row["title"], "channel": video_row["channel"],
            "thumbnail": "", "duration": float(video_row["duration"] or 0), "view_count": 0,
            "upload_date": "", "language_hint": video_row["language"], "description": "", "_raw": {},
        }
        youtube_id = ""
        jobs.update(job_id, stage="Reading video information", progress=0.1,
                    message=f"Using the uploaded file \"{info['title']}\"")
        vid = video_row["id"]
        db.update("videos", vid, {"status": "analysing"})
        src = local_source
    else:
        jobs.update(job_id, stage="Reading video information", progress=0.03, message="Reading video information")
        info = youtube.fetch_info(url)
        youtube_id = info["youtube_id"]

        row = db.one("SELECT * FROM videos WHERE user_id = ? AND youtube_id = ?", [user_id, youtube_id])
        if not row and video_row:
            db.execute(
                "UPDATE videos SET youtube_id = ?, url = ?, title = ?, channel = ?, thumbnail = ?, duration = ? WHERE id = ?",
                [youtube_id, info["url"], info["title"], info["channel"], info["thumbnail"], info["duration"], video_row["id"]],
            )
            row = db.one("SELECT * FROM videos WHERE id = ?", [video_row["id"]])
        if not row:
            vid = db.uid()
            db.insert("videos", {
                "id": vid, "user_id": user_id, "youtube_id": youtube_id, "url": info["url"],
                "title": info["title"], "channel": info["channel"], "thumbnail": info["thumbnail"],
                "duration": info["duration"], "status": "downloading", "language": "",
                "meta_json": json.dumps({"view_count": info["view_count"]}), "created_at": db.now(),
            })
        else:
            vid = row["id"]
        db.update("videos", vid, {"status": "downloading"})

        jobs.update(job_id, stage="Downloading video", progress=0.08, message=f"Downloading \"{info['title']}\"")

        def dl_progress(ratio: float, message: str) -> None:
            jobs.update(job_id, stage="Downloading video", progress=0.08 + 0.42 * max(0.0, min(1.0, ratio)), message=message)

        src = source_path(vid)
        if not src.exists() or src.stat().st_size < 1000:
            try:
                downloaded = youtube.download_video(youtube_id, video_dir(vid), "source", 720, dl_progress)
                if downloaded != src:
                    downloaded.replace(src)
            except youtube.YouTubeError:
                db.update("videos", vid, {"status": "error"})
                raise
    meta = ffmpeg.probe(src)
    duration = float(meta["duration"] or info["duration"])
    thumb = video_dir(vid) / "thumb.jpg"
    if not thumb.exists():
        try:
            ffmpeg.thumbnail(src, thumb, 1.0)
        except Exception:
            pass
    db.update("videos", vid, {"duration": duration, "status": "analysing", "thumbnail": info["thumbnail"]})

    # ── Transcript ──────────────────────────────────────────────────────────
    transcript_source = ""
    words: List[Dict[str, Any]] = []
    jobs.update(job_id, stage="Transcribing", progress=0.52, message="Reading the spoken content")
    try:
        words = youtube.yt_caption_words(info) or []
        if words:
            transcript_source = "youtube_captions"
    except Exception:
        words = []
    language_hint = youtube.caption_language(info)
    if not words:
        if analysis.transcript_available():
            jobs.update(job_id, stage="Transcribing with the speech model", progress=0.56,
                        message="No caption track found. Running local speech recognition.")
            audio = video_dir(vid) / "audio.wav"
            ffmpeg.extract_audio(src, audio)
            words, language_hint = analysis.whisper_words(audio, payload.get("language_hint") or language_hint)
            audio.unlink(missing_ok=True)
            transcript_source = "speech_model"
        else:
            jobs.log_message(job_id, "No transcript source is available (no captions, faster-whisper not installed). "
                                     "Clips will be chosen from audio energy only.", level="warning")

    no_subtitles = payload.get("language_mode") == "none"
    language = analysis.detect_language(words, language_hint)
    if payload.get("language_mode") in ("hi", "mr", "en", "hinglish"):
        language = payload["language_mode"]
    jobs.update(job_id, stage="Detecting language", progress=0.62,
                message=f"Language detected: {analysis.language_label(language)}")

    db.update("videos", vid, {
        "transcript_json": json.dumps(words),
        "transcript_source": transcript_source,
        "language": language,
        "status": "analysing",
    })

    # ── Highlights ──────────────────────────────────────────────────────────
    preset = str(payload.get("duration_preset") or "30-60")
    if preset in PRESETS:
        min_len, max_len = PRESETS[preset]
    else:
        min_len = float(payload.get("min_len") or 20)
        max_len = float(payload.get("max_len") or 60)
    min_len = max(5.0, min(170.0, min_len))
    max_len = max(min_len + 1, min(180.0, max_len))
    count = int(payload.get("clip_count") or 4)

    jobs.update(job_id, stage="Finding highlights", progress=0.68, message="Scoring the transcript for strong moments")
    warnings: List[str] = []
    if duration <= min_len + 1.0:
        # Source shorter than the preset: shrink the window instead of failing.
        old_min = min_len
        min_len = max(5.0, min(duration - 1.0, max(5.0, duration * 0.45)))
        max_len = max(min_len + 1.0, min(duration, max_len))
        warnings.append(f"The video is {duration:.0f}s, so the {old_min:.0f}s minimum was reduced to {min_len:.0f}s.")
        jobs.log_message(job_id, warnings[-1], level="warning")
    peaks = ffmpeg.waveform_peaks(src, 900)
    clips = analysis.build_clips(words, duration, count, min_len, max_len, peaks)
    if not clips:
        raise ValueError("No clip could be generated. Try a longer video or a smaller clip length.")

    # ── Persist ─────────────────────────────────────────────────────────────
    project_id = str(payload.get("project_id") or "")
    project = db.one("SELECT * FROM projects WHERE id = ? AND user_id = ?", [project_id, user_id]) if project_id else None
    if not project:
        project_id = db.uid()
        db.insert("projects", {
            "id": project_id, "user_id": user_id, "video_id": vid,
            "title": info["title"][:120] or "New project", "status": "active",
            "settings_json": json.dumps({"preset": preset, "clip_count": count}),
            "created_at": db.now(), "updated_at": db.now(),
        })
        db.update("jobs", job_id, {"project_id": project_id})
    else:
        project_id = project["id"]

    from . import agents

    created = []
    jobs.update(job_id, stage="Generating clips", progress=0.8, message=f"Building {len(clips)} clips with AI team")
    for clip in clips:
        clip_words = analysis.clip_subtitle_words(words, clip["start"], clip["end"], language)
        excerpt = " ".join(str(w.get("text", "")) for w in clip_words)
        team_plan = agents.run_editing_team(clip["title"], excerpt, language, float(clip["end"]) - float(clip["start"]))
        ci = team_plan.get("agents", {}).get("content_intelligence", {})
        ed = team_plan.get("agents", {}).get("editing", {})
        edit = {
            "aspect": ed.get("aspect", "9:16"),
            "zoom": bool(ed.get("zoom", True)),
            "captions": {"enabled": False if no_subtitles else bool(clip_words), "style": "mrbeast", "position": 0.76},
        }
        clip_id = db.uid()
        db.insert("clips", {
            "id": clip_id, "user_id": user_id, "project_id": project_id, "video_id": vid,
            "title": clip["title"], "hook": ci.get("hook") or clip.get("hook", ""), "description": clip.get("description", ""),
            "start": clip["start"], "end": clip["end"], "score": clip["score"], "reason": clip.get("reason", ""),
            "language": language, "words_json": json.dumps(clip_words),
            "edit_json": json.dumps(edit), "status": "draft", "version": 1,
            "created_at": db.now(), "updated_at": db.now(),
        })
        created.append({"id": clip_id, "title": clip["title"], "start": clip["start"], "end": clip["end"], "score": clip["score"]})

    db.update("videos", vid, {"status": "ready"})
    db.update("projects", project_id, {"updated_at": db.now()})
    jobs.update(job_id, stage="Adding subtitles", progress=0.92,
                message=f"{len(created)} clips ready with {analysis.language_label(language)} subtitles")
    return {
        "project_id": project_id,
        "video_id": vid,
        "language": language,
        "language_label": analysis.language_label(language),
        "transcript_source": transcript_source or "none",
        "clip_count": len(created),
        "clips": created,
        "warnings": warnings + ([] if words else ["No transcript was available, so clips come from audio energy only."]),
    }


# ── Export ──────────────────────────────────────────────────────────────────
def clip_words(clip: Dict[str, Any]) -> List[Dict[str, Any]]:
    return db.loads(clip.get("words_json"), []) or []


def run_export(job_id: str, user_id: str, clip_ids: List[str], quality: str = "1080p",
               include_srt: bool = True) -> Dict[str, Any]:
    exports: List[Dict[str, Any]] = []
    total = max(1, len(clip_ids))
    for index, clip_id in enumerate(clip_ids):
        row = db.one("SELECT * FROM clips WHERE id = ? AND user_id = ?", [clip_id, user_id])
        if not row:
            jobs.log_message(job_id, f"Clip {clip_id} not found, skipped", level="warning")
            continue
        clip = dict(row)
        video = db.one("SELECT * FROM videos WHERE id = ?", [clip["video_id"]])
        if not video:
            raise ValueError("The source video was removed.")
        src = source_path(video["id"])
        if not src.exists():
            raise ValueError("The source video file is missing. Analyse the video again.")
        edit = db.loads(clip["edit_json"], {})
        edit["quality"] = quality
        if not (edit.get("music") or {}).get("path"):
            edit.pop("music", None)  # no music chosen: keep the render chain simple
        words = clip_words(clip)
        out = EXPORT_DIR / f"{clip_id}-{int(time.time())}.mp4"
        base = index / total

        def progress(p: float, message: str, base=base, total=total, index=index) -> None:
            jobs.update(job_id, stage=f"Rendering clip {index + 1}/{total}", progress=0.05 + 0.9 * (base + p / total),
                        message=message)

        jobs.log_message(job_id, f"Rendering \"{clip['title']}\" at {quality}")
        meta = render.render_clip(src, float(clip["start"]), float(clip["end"]), edit, words,
                                  clip["language"], out, progress)
        srt_path = out.with_suffix(".srt")
        export_id = db.uid()
        db.insert("exports", {
            "id": export_id, "user_id": user_id, "project_id": clip["project_id"], "clip_id": clip_id,
            "label": clip["title"], "preset": quality, "path": str(out),
            "srt_path": str(srt_path) if srt_path.exists() else "",
            "size_bytes": int(meta.get("size_bytes") or out.stat().st_size),
            "duration": float(meta.get("duration") or 0), "status": "done", "created_at": db.now(),
        })
        db.update("clips", clip_id, {"status": "rendered", "updated_at": db.now()})
        exports.append({
            "id": export_id, "clip_id": clip_id, "label": clip["title"], "path": str(out),
            "srt_path": str(srt_path) if srt_path.exists() else "",
            "size_bytes": int(meta.get("size_bytes") or 0), "duration": float(meta.get("duration") or 0),
            "warnings": meta.get("warnings") or [],
        })
    if not exports:
        raise ValueError("No clip could be exported.")
    if include_srt:
        jobs.log_message(job_id, "Subtitle files saved next to the MP4s")
    return {"exports": exports, "count": len(exports)}


def make_zip(job_id: str, user_id: str, export_ids: List[str]) -> Path:
    rows = []
    for export_id in export_ids:
        row = db.one("SELECT * FROM exports WHERE id = ? AND user_id = ?", [export_id, user_id])
        if row and Path(row["path"]).exists():
            rows.append(row)
    if not rows:
        raise ValueError("Nothing to zip yet.")
    zip_path = EXPORT_DIR / f"neon-clips-{job_id[:8]}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as archive:
        for i, row in enumerate(rows, 1):
            safe = re.sub(r"[^\w\- ]+", "", row["label"] or "clip").strip()[:60] or f"clip-{i}"
            archive.write(row["path"], f"{i:02d}-{safe}.mp4")
            if row["srt_path"] and Path(row["srt_path"]).exists():
                archive.write(row["srt_path"], f"{i:02d}-{safe}.srt")
    return zip_path
