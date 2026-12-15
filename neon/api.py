"""FastAPI routes for the Neon Clipping platform."""
from __future__ import annotations

import asyncio
import json
import secrets
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from . import analysis, auth, db, jobs, pipeline, render, trending, youtube
from .config import (EXPORT_DIR, MAX_UPLOAD_BYTES, MEDIA_DIR, OAUTH_STATE_COOKIE, YOUTUBE_API_KEY, settings)

router = APIRouter(prefix="/api")


# ── helpers ─────────────────────────────────────────────────────────────────
def user(request: Request) -> Dict[str, Any]:
    return auth.require_user(request)


def clip_public(row: Any) -> Dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "project_id": data["project_id"],
        "video_id": data["video_id"],
        "title": data["title"],
        "hook": data["hook"],
        "description": data["description"],
        "start": data["start"],
        "end": data["end"],
        "duration": round(float(data["end"]) - float(data["start"]), 3),
        "score": data["score"],
        "reason": data["reason"],
        "language": data["language"],
        "words": db.loads(data["words_json"], []),
        "edit": db.loads(data["edit_json"], {}),
        "status": data["status"],
        "version": data.get("version", 1),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def project_public(row: Any) -> Dict[str, Any]:
    data = dict(row)
    video = db.one("SELECT * FROM videos WHERE id = ?", [data["video_id"]]) if data.get("video_id") else None
    count = db.one("SELECT COUNT(*) AS n FROM clips WHERE project_id = ?", [data["id"]])
    return {
        "id": data["id"],
        "title": data["title"],
        "video_id": data.get("video_id"),
        "status": data["status"],
        "settings": db.loads(data["settings_json"], {}),
        "clips": count["n"] if count else 0,
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
        "video": {
            "id": video["id"],
            "title": video["title"],
            "channel": video["channel"],
            "thumbnail": video["thumbnail"],
            "duration": video["duration"],
            "language": video["language"],
        } if video else None,
    }


def video_public(row: Any) -> Dict[str, Any]:
    data = dict(row)
    words = db.loads(data["transcript_json"], [])
    return {
        "id": data["id"],
        "youtube_id": data["youtube_id"],
        "url": data["url"],
        "title": data["title"],
        "channel": data["channel"],
        "thumbnail": data["thumbnail"],
        "duration": data["duration"],
        "language": data["language"],
        "language_label": analysis.language_label(data["language"]) if data["language"] else "",
        "transcript_source": data["transcript_source"],
        "transcript_available": bool(words),
        "word_count": len(words),
        "status": data["status"],
        "created_at": data["created_at"],
    }


def export_public(row: Any) -> Dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "clip_id": data["clip_id"],
        "project_id": data["project_id"],
        "label": data["label"],
        "preset": data["preset"],
        "size_bytes": data["size_bytes"],
        "duration": data["duration"],
        "has_srt": bool(data["srt_path"]) and Path(data["srt_path"]).exists(),
        "created_at": data["created_at"],
    }


# ── auth ────────────────────────────────────────────────────────────────────
@router.get("/auth/me")
def me(request: Request) -> Dict[str, Any]:
    account = auth.user_from_request(request)
    return {"user": account, "google_enabled": settings.google_enabled, "config": server_config()}


def server_config() -> Dict[str, Any]:
    return {
        "google_login": settings.google_enabled,
        "youtube_api": bool(YOUTUBE_API_KEY),
        "transcription": analysis.transcript_available(),
        "font": bool(render.find_font()),
        "ffmpeg": True,
    }


@router.post("/auth/register")
def register(request: Request, response: Response, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    name = str(body.get("name") or "").strip()[:80]
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(400, "Enter a valid email address.")
    problem = auth.password_problem(password)
    if problem:
        raise HTTPException(400, problem)
    try:
        account = auth.create_user(email, name, password)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    auth.create_session(response, account["id"], secure=request.url.scheme == "https")
    return {"user": account}


@router.post("/auth/login")
def login(request: Request, response: Response, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    row = auth.find_user(email)
    if not row or not row["password_hash"] or not auth.verify_password(password, row["password_hash"]):
        raise HTTPException(401, "Email or password is not correct.")
    account = auth.public_user(row)
    auth.create_session(response, account["id"], secure=request.url.scheme == "https")
    return {"user": account}


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> Dict[str, Any]:
    auth.destroy_session(request, response)
    return {"ok": True}


@router.post("/auth/password")
def change_password(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM users WHERE id = ?", [account["id"]])
    current = str(body.get("current_password") or "")
    new_password = str(body.get("new_password") or "")
    if row["password_hash"] and not auth.verify_password(current, row["password_hash"]):
        raise HTTPException(400, "The current password is not correct.")
    problem = auth.password_problem(new_password)
    if problem:
        raise HTTPException(400, problem)
    db.update("users", account["id"], {"password_hash": auth.hash_password(new_password)})
    return {"ok": True}


@router.post("/auth/password/forgot")
def forgot_password(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    email = str(body.get("email") or "").strip().lower()
    row = auth.find_user(email)
    if row:
        token = secrets.token_urlsafe(24)
        db.insert("password_resets", {"token": token, "user_id": row["id"], "expires_at": db.now() + 3600,
                                      "created_at": db.now()})
        # No mail service is configured: print the token for the server owner.
        print(f"[NEON] Password reset token for {email}: {token}")
        return {
            "ok": True,
            "message": "A reset token was created. Ask the server owner to read it from the server log, "
                       "or configure an email service.",
        }
    return {"ok": True, "message": "If that email exists, a reset token was created."}


@router.post("/auth/password/reset")
def reset_password(request: Request, response: Response, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    token = str(body.get("token") or "")
    new_password = str(body.get("password") or "")
    row = db.one("SELECT * FROM password_resets WHERE token = ?", [token])
    if not row or row["expires_at"] < db.now():
        raise HTTPException(400, "This reset token is not valid or has expired.")
    problem = auth.password_problem(new_password)
    if problem:
        raise HTTPException(400, problem)
    db.update("users", row["user_id"], {"password_hash": auth.hash_password(new_password)})
    db.execute("DELETE FROM password_resets WHERE token = ?", [token])
    auth.create_session(response, row["user_id"], secure=request.url.scheme == "https")
    return {"ok": True, "user": auth.get_user(row["user_id"])}


@router.get("/auth/google/start")
def google_start(request: Request) -> RedirectResponse:
    if not settings.google_enabled:
        raise HTTPException(400, "Google sign-in is not configured. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET, "
                                 "or put the client_secret JSON file from Google in the project folder.")
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(auth.google_login_url(state, auth.oauth_redirect_uri(request)))
    response.set_cookie(OAUTH_STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https", path="/")
    return response


@router.get("/auth/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    if error:
        return RedirectResponse(f"/?login=error&reason={error}")
    expected = request.cookies.get(OAUTH_STATE_COOKIE)
    if not expected or state != expected:
        return RedirectResponse("/?login=error&reason=state")
    if not code:
        return RedirectResponse("/?login=error&reason=code")
    try:
        claims = auth.exchange_google_code(code, auth.oauth_redirect_uri(request))
        account = auth.upsert_google_user(claims)
    except Exception as exc:
        return RedirectResponse(f"/?login=error&reason={str(exc)[:80]}")
    response = RedirectResponse("/")
    auth.create_session(response, account["id"], secure=request.url.scheme == "https")
    response.delete_cookie(OAUTH_STATE_COOKIE, path="/")
    return response


# ── discovery ───────────────────────────────────────────────────────────────
@router.post("/videos/resolve")
def resolve_video(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    url = str(body.get("url") or "").strip()
    if not youtube.parse_video_id(url):
        raise HTTPException(400, "That is not a valid YouTube link. Paste a full video URL.")
    try:
        info = youtube.fetch_info(url)
    except youtube.YouTubeError as exc:
        raise HTTPException(422, str(exc)) from exc
    words = youtube.yt_caption_words(info) or []
    return {
        "video": {
            "youtube_id": info["youtube_id"],
            "url": info["url"],
            "title": info["title"],
            "channel": info["channel"],
            "thumbnail": info["thumbnail"],
            "duration": info["duration"],
            "view_count": info["view_count"],
            "upload_date": info["upload_date"],
            "captions": bool(words),
            "caption_language": youtube.caption_language(info),
        },
        "analyse_ready": True,
    }


@router.post("/discover")
def discover(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    user(request)
    topic = str(body.get("topic") or "").strip()
    limit = int(body.get("limit") or 8)
    return trending.discover(topic, limit)


@router.get("/trending")
def trending_route(request: Request, region: str = Query("IN")) -> Dict[str, Any]:
    user(request)
    return trending.trending(region)


@router.get("/topics")
def topics_route(request: Request) -> Dict[str, Any]:
    user(request)
    return {"topics": trending.recommend_topics(8)}


# ── analysis ────────────────────────────────────────────────────────────────
@router.post("/analyze")
def analyze(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    url = str(body.get("url") or "").strip()
    if url and not youtube.parse_video_id(url):
        raise HTTPException(400, "That is not a valid YouTube link.")
    job = jobs.create(account["id"], "analyze", title="Analyse video and generate clips",
                      payload={**body, "url": url})
    jobs.submit(job["id"], pipeline.run_analysis, job["id"], account["id"], {**body, "url": url})
    return {"job": jobs.serialize(job)}


@router.get("/videos")
def list_videos(request: Request) -> Dict[str, Any]:
    account = user(request)
    rows = db.q("SELECT * FROM videos WHERE user_id = ? ORDER BY created_at DESC", [account["id"]])
    return {"videos": [video_public(r) for r in rows]}


@router.get("/videos/{video_id}")
def get_video(request: Request, video_id: str) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM videos WHERE id = ? AND user_id = ?", [video_id, account["id"]])
    if not row:
        raise HTTPException(404, "Video not found")
    data = video_public(row)
    data["transcript"] = db.loads(row["transcript_json"], [])
    return {"video": data}


@router.get("/videos/{video_id}/media")
def video_media(request: Request, video_id: str) -> FileResponse:
    account = user(request)
    row = db.one("SELECT * FROM videos WHERE id = ? AND user_id = ?", [video_id, account["id"]])
    if not row:
        raise HTTPException(404, "Video not found")
    path = pipeline.source_path(video_id)
    if not path.exists():
        raise HTTPException(404, "Source video file is missing")
    return FileResponse(path, media_type="video/mp4", filename=f"{row['title'][:40]}.mp4")


@router.get("/videos/{video_id}/thumbnail")
def video_thumb(request: Request, video_id: str) -> FileResponse:
    account = user(request)
    row = db.one("SELECT * FROM videos WHERE id = ? AND user_id = ?", [video_id, account["id"]])
    if not row:
        raise HTTPException(404, "Video not found")
    path = pipeline.video_dir(video_id) / "thumb.jpg"
    if not path.exists():
        raise HTTPException(404, "No thumbnail")
    return FileResponse(path, media_type="image/jpeg")


@router.post("/videos/upload")
async def upload_video(request: Request, file: UploadFile = File(...), title: str = Query("Uploaded video")) -> Dict[str, Any]:
    """Upload a video you own (MP4/MKV/MOV/WEBM)."""
    account = user(request)
    suffix = Path(file.filename or "video.mp4").suffix.lower()
    if suffix not in (".mp4", ".mkv", ".mov", ".webm", ".m4v"):
        raise HTTPException(400, "Choose an MP4, MOV, MKV or WEBM file.")
    video_id = db.uid()
    target = pipeline.source_path(video_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with target.open("wb") as out:
        while chunk := await file.read(4 * 1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                out.close()
                target.unlink(missing_ok=True)
                raise HTTPException(413, "The file is larger than the upload limit.")
            out.write(chunk)
    try:
        meta = render.ffmpeg.probe(target)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(400, f"This file is not a readable video: {exc}") from exc
    thumb = pipeline.video_dir(video_id) / "thumb.jpg"
    try:
        render.ffmpeg.thumbnail(target, thumb, 1.0)
    except Exception:
        pass
    db.insert("videos", {
        "id": video_id, "user_id": account["id"], "youtube_id": "", "url": "", "title": title[:120] or "Uploaded video",
        "channel": "Your upload", "thumbnail": "", "duration": meta["duration"], "language": "",
        "transcript_json": "[]", "transcript_source": "", "source_path": str(target), "status": "ready",
        "meta_json": json.dumps(meta), "created_at": db.now(),
    })
    return {"video": video_public(db.one("SELECT * FROM videos WHERE id = ?", [video_id]))}


# ── AI providers & token usage ──────────────────────────────────────────────
@router.get("/ai/providers")
def ai_providers(request: Request) -> Dict[str, Any]:
    user(request)
    from . import providers
    return {"providers": providers.configured_providers(), "defaults": providers.DEFAULT_AGENT_MODELS}


@router.post("/ai/connect")
def ai_connect(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    import os
    user(request)
    prov = str(body.get("provider") or "").lower()
    key = str(body.get("api_key") or "").strip()
    env_map = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}
    if prov not in env_map or not key:
        raise HTTPException(400, "Valid provider and API key are required.")
    os.environ[env_map[prov]] = key
    from . import providers
    return {"providers": providers.configured_providers()}


@router.post("/ai/disconnect")
def ai_disconnect(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    import os
    user(request)
    prov = str(body.get("provider") or "").lower()
    env_map = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}
    if prov not in env_map:
        raise HTTPException(400, "Unknown provider.")
    os.environ.pop(env_map[prov], None)
    from . import providers
    return {"providers": providers.configured_providers()}


@router.get("/ai/usage")
def ai_usage(request: Request) -> Dict[str, Any]:
    user(request)
    from . import providers
    return {"usage": providers.usage_summary()}


@router.get("/hardware")
def hardware_status(request: Request) -> Dict[str, Any]:
    user(request)
    from . import hardware
    return {"hardware": hardware.detect_hardware()}


@router.post("/animation/story")
def animation_story(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    user(request)
    from . import animation
    topic = str(body.get("topic") or "").strip()
    if not topic:
        raise HTTPException(400, "Topic is required.")
    style = str(body.get("style") or "stickman")
    scenes = int(body.get("scenes") or 4)
    return {"story": animation.generate_story_and_storyboard(topic, style, scenes)}


@router.post("/animation/render")
def animation_render(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    from . import animation, render as rmod
    story = body.get("story") or {}
    if not story.get("scenes"):
        raise HTTPException(400, "Storyboard scenes are required.")
    aspect = str(body.get("aspect") or "9:16")
    font = str(rmod.find_font("en"))
    try:
        return animation.render_animation(account["id"], story, aspect=aspect, font_path=font)
    except RuntimeError as exc:
        msg = str(exc)
        code = 429 if "429" in msg else 502 if ("400" in msg or "401" in msg or "image generation failed" in msg) else 500
        raise HTTPException(code, msg) from exc


@router.get("/animation/file/{project_id}")
def animation_file(request: Request, project_id: str) -> FileResponse:
    user(request)
    safe_id = "".join(c for c in project_id if c.isalnum() or c in ("-", "_"))
    path = EXPORT_DIR / f"anim_{safe_id}.mp4"
    if not path.is_file():
        raise HTTPException(404, "Animation file not found.")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@router.post("/clips/{clip_id}/publish")
def generate_publish_package(request: Request, clip_id: str) -> Dict[str, Any]:
    account = user(request)
    clip = db.one("SELECT * FROM clips WHERE id = ? AND user_id = ?", [clip_id, account["id"]])
    if not clip:
        raise HTTPException(404, "Clip not found")
    video = db.one("SELECT * FROM videos WHERE id = ? AND user_id = ?", [clip["video_id"], account["id"]])
    if not video or not video.get("source_path"):
        raise HTTPException(400, "Source video is not available on disk.")
    from . import publish, render as rmod
    words = db.loads(clip.get("words_json"), []) or []
    transcript = " ".join(str(w.get("text", "")) for w in words)
    meta = publish.generate_metadata(clip["title"], transcript, clip.get("language") or "en")
    out_dir = pipeline.video_dir(clip["video_id"]) / "thumbs" / clip_id
    font = str(rmod.pick_font(clip.get("language") or "en"))
    thumbs = publish.generate_thumbnails(
        Path(video["source_path"]), out_dir, float(clip["start"]), float(clip["end"]), meta["title"], font
    )
    return {"metadata": meta, "thumbnails": thumbs}


# ── jobs ────────────────────────────────────────────────────────────────────
@router.get("/jobs")
def list_jobs(request: Request, limit: int = Query(12)) -> Dict[str, Any]:
    account = user(request)
    return {"jobs": jobs.recent(account["id"], max(1, min(50, limit)))}


@router.get("/jobs/{job_id}")
def get_job(request: Request, job_id: str, events: bool = True) -> Dict[str, Any]:
    account = user(request)
    job = jobs.get(job_id, account["id"])
    if not job:
        raise HTTPException(404, "Job not found")
    data = jobs.serialize(job)
    if events:
        data["events"] = jobs.events(job_id)
    return {"job": data}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(request: Request, job_id: str) -> Dict[str, Any]:
    account = user(request)
    job = jobs.cancel(job_id, account["id"])
    if not job:
        raise HTTPException(404, "Job not found")
    return {"job": jobs.serialize(job)}


@router.get("/jobs/{job_id}/download")
def download_job_zip(request: Request, job_id: str) -> FileResponse:
    account = user(request)
    job = jobs.get(job_id, account["id"])
    if not job:
        raise HTTPException(404, "Job not found")
    zip_path = EXPORT_DIR / f"neon-clips-{job_id[:8]}.zip"
    if not zip_path.exists():
        raise HTTPException(404, "This job has no ZIP file")
    return FileResponse(zip_path, filename="neon-clips.zip", media_type="application/zip")


# ── projects ────────────────────────────────────────────────────────────────
@router.get("/projects")
def list_projects(request: Request) -> Dict[str, Any]:
    account = user(request)
    rows = db.q("SELECT * FROM projects WHERE user_id = ? AND status != 'deleted' ORDER BY updated_at DESC",
                [account["id"]])
    return {"projects": [project_public(r) for r in rows]}


@router.get("/projects/{project_id}")
def get_project(request: Request, project_id: str) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM projects WHERE id = ? AND user_id = ?", [project_id, account["id"]])
    if not row:
        raise HTTPException(404, "Project not found")
    clips = db.q("SELECT * FROM clips WHERE project_id = ? ORDER BY start ASC", [project_id])
    data = project_public(row)
    data["clip_list"] = [clip_public(c) for c in clips]
    video = db.one("SELECT * FROM videos WHERE id = ?", [row["video_id"]]) if row["video_id"] else None
    data["video_detail"] = video_public(video) if video else None
    return {"project": data}


@router.patch("/projects/{project_id}")
def rename_project(request: Request, project_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM projects WHERE id = ? AND user_id = ?", [project_id, account["id"]])
    if not row:
        raise HTTPException(404, "Project not found")
    title = str(body.get("title") or "").strip()[:120]
    if not title:
        raise HTTPException(400, "Enter a project name.")
    db.update("projects", project_id, {"title": title, "updated_at": db.now()})
    return {"project": project_public(db.one("SELECT * FROM projects WHERE id = ?", [project_id]))}


@router.delete("/projects/{project_id}")
def delete_project(request: Request, project_id: str) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM projects WHERE id = ? AND user_id = ?", [project_id, account["id"]])
    if not row:
        raise HTTPException(404, "Project not found")
    db.execute("DELETE FROM clips WHERE project_id = ?", [project_id])
    db.execute("DELETE FROM projects WHERE id = ?", [project_id])
    return {"ok": True}


# ── clips ───────────────────────────────────────────────────────────────────
@router.get("/clips")
def list_clips(request: Request, project_id: str = Query("")) -> Dict[str, Any]:
    account = user(request)
    if project_id:
        rows = db.q("SELECT * FROM clips WHERE project_id = ? AND user_id = ? ORDER BY start ASC",
                    [project_id, account["id"]])
    else:
        rows = db.q("SELECT * FROM clips WHERE user_id = ? ORDER BY created_at DESC LIMIT 200", [account["id"]])
    return {"clips": [clip_public(r) for r in rows]}


@router.get("/clips/{clip_id}")
def get_clip(request: Request, clip_id: str) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM clips WHERE id = ? AND user_id = ?", [clip_id, account["id"]])
    if not row:
        raise HTTPException(404, "Clip not found")
    data = clip_public(row)
    video = db.one("SELECT * FROM videos WHERE id = ?", [row["video_id"]])
    data["video"] = video_public(video) if video else None
    data["exports"] = [export_public(r) for r in db.q(
        "SELECT * FROM exports WHERE clip_id = ? AND user_id = ? ORDER BY created_at DESC",
        [clip_id, account["id"]])]
    return {"clip": data}


@router.put("/clips/{clip_id}")
def update_clip(request: Request, clip_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM clips WHERE id = ? AND user_id = ?", [clip_id, account["id"]])
    if not row:
        raise HTTPException(404, "Clip not found")
    values: Dict[str, Any] = {"updated_at": db.now()}
    if "title" in body:
        values["title"] = str(body["title"])[:120]
    if "hook" in body:
        values["hook"] = str(body["hook"])[:120]
    if "description" in body:
        values["description"] = str(body["description"])[:600]
    if "start" in body or "end" in body:
        start = float(body.get("start", row["start"]))
        end = float(body.get("end", row["end"]))
        if end - start < 2 or end - start > 300:
            raise HTTPException(400, "Clip length must be between 2 and 300 seconds.")
        values["start"] = round(start, 3)
        values["end"] = round(end, 3)
    if "words" in body and isinstance(body["words"], list):
        cleaned = []
        for word in body["words"][:4000]:
            try:
                start = max(0.0, float(word.get("start", 0)))
                end = max(start + 0.05, float(word.get("end", 0)))
            except (TypeError, ValueError):
                continue
            text = str(word.get("text", ""))[:80]
            if text:
                cleaned.append({"start": round(start, 3), "end": round(end, 3), "text": text})
        values["words_json"] = json.dumps(cleaned, ensure_ascii=False)
    if "edit" in body and isinstance(body["edit"], dict):
        values["edit_json"] = json.dumps(render.normalise_edit(body["edit"]), ensure_ascii=False)
    if len(values) > 1:
        values["version"] = int(row.get("version", 1)) + 1
    db.update("clips", clip_id, values)
    return {"clip": clip_public(db.one("SELECT * FROM clips WHERE id = ?", [clip_id]))}


@router.post("/clips/{clip_id}/duplicate")
def duplicate_clip(request: Request, clip_id: str) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM clips WHERE id = ? AND user_id = ?", [clip_id, account["id"]])
    if not row:
        raise HTTPException(404, "Clip not found")
    new_id = db.uid()
    data = dict(row)
    data.update({"id": new_id, "title": f"{row['title']} (copy)"[:120], "status": "draft",
                 "version": int(row.get("version", 1)) + 1,
                 "created_at": db.now(), "updated_at": db.now()})
    db.insert("clips", data)
    return {"clip": clip_public(db.one("SELECT * FROM clips WHERE id = ?", [new_id]))}


@router.delete("/clips/{clip_id}")
def delete_clip(request: Request, clip_id: str) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM clips WHERE id = ? AND user_id = ?", [clip_id, account["id"]])
    if not row:
        raise HTTPException(404, "Clip not found")
    db.execute("DELETE FROM clips WHERE id = ?", [clip_id])
    return {"ok": True}


# ── captions ────────────────────────────────────────────────────────────────
@router.post("/clips/{clip_id}/transcribe")
def retranscribe(request: Request, clip_id: str, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Re-run speech recognition on the clip range with a chosen language."""
    account = user(request)
    row = db.one("SELECT * FROM clips WHERE id = ? AND user_id = ?", [clip_id, account["id"]])
    if not row:
        raise HTTPException(404, "Clip not found")
    if not analysis.transcript_available():
        raise HTTPException(400, "faster-whisper is not installed on this server, so speech recognition is unavailable.")
    video = db.one("SELECT * FROM videos WHERE id = ?", [row["video_id"]])
    if not video:
        raise HTTPException(404, "Source video not found")
    language = str(body.get("language") or row["language"] or "")
    src = pipeline.source_path(video["id"])
    audio = pipeline.video_dir(video["id"]) / f"clip-{clip_id}.wav"
    job = jobs.create(account["id"], "transcribe", title="Transcribe clip", project_id=row["project_id"])

    def work() -> Dict[str, Any]:
        jobs.update(job["id"], stage="Extracting audio", progress=0.1)
        render.ffmpeg.run(["-y", "-v", "error", "-ss", f"{row['start']:.3f}",
                           "-t", f"{float(row['end']) - float(row['start']):.3f}",
                           "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(audio)], timeout=900)
        jobs.update(job["id"], stage="Recognising speech", progress=0.35,
                    message=f"Recognising speech ({analysis.language_label(language)})")
        words, hint = analysis.whisper_words(audio, language)
        audio.unlink(missing_ok=True)
        detected = analysis.detect_language(words, hint or language)
        local = [{"start": w["start"], "end": w["end"], "text": analysis.subtitle_text(w["text"], detected)}
                 for w in words]
        db.update("clips", clip_id, {"words_json": json.dumps(local, ensure_ascii=False),
                                     "language": detected, "updated_at": db.now()})
        return {"words": len(local), "language": detected}

    jobs.submit(job["id"], work)
    return {"job": jobs.serialize(job)}


# ── exports ─────────────────────────────────────────────────────────────────
@router.post("/exports")
def create_export(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    clip_ids = body.get("clip_ids") or ([body["clip_id"]] if body.get("clip_id") else [])
    clip_ids = [str(c) for c in clip_ids if c]
    if not clip_ids:
        raise HTTPException(400, "Choose at least one clip to export.")
    quality = str(body.get("quality") or "1080p")
    if quality not in ("720p", "1080p", "4k"):
        raise HTTPException(400, "Choose 720p, 1080p or 4k.")
    include_srt = bool(body.get("include_srt", True))
    zip_result = bool(body.get("zip", len(clip_ids) > 1))
    job = jobs.create(account["id"], "export", title=f"Export {len(clip_ids)} clip(s)",
                      project_id=str(body.get("project_id") or ""))

    def work() -> Dict[str, Any]:
        result = pipeline.run_export(job["id"], account["id"], clip_ids, quality, include_srt)
        if zip_result and len(result["exports"]) > 1:
            jobs.update(job["id"], stage="Packing ZIP", progress=0.96, message="Packing the ZIP archive")
            zip_path = pipeline.make_zip(job["id"], account["id"], [e["id"] for e in result["exports"]])
            result["zip"] = f"/api/jobs/{job['id']}/download"
            result["zip_size"] = zip_path.stat().st_size
        return result

    jobs.submit(job["id"], work)
    return {"job": jobs.serialize(job)}


@router.get("/exports")
def list_exports(request: Request) -> Dict[str, Any]:
    account = user(request)
    rows = db.q("SELECT * FROM exports WHERE user_id = ? ORDER BY created_at DESC LIMIT 100", [account["id"]])
    return {"exports": [export_public(r) for r in rows]}


@router.get("/exports/{export_id}/file")
def export_file(request: Request, export_id: str, subtitle: bool = False) -> FileResponse:
    account = user(request)
    row = db.one("SELECT * FROM exports WHERE id = ? AND user_id = ?", [export_id, account["id"]])
    if not row:
        raise HTTPException(404, "Export not found")
    raw_path = (row.get("srt_path") if subtitle else row.get("path")) or ""
    path = Path(raw_path) if raw_path else None
    if not path or not path.is_file():
        raise HTTPException(404, "The exported file is missing from this server.")
    media = "application/x-subrip" if subtitle else "video/mp4"
    return FileResponse(path, media_type=media, filename=path.name)


@router.delete("/exports/{export_id}")
def delete_export(request: Request, export_id: str) -> Dict[str, Any]:
    account = user(request)
    row = db.one("SELECT * FROM exports WHERE id = ? AND user_id = ?", [export_id, account["id"]])
    if not row:
        raise HTTPException(404, "Export not found")
    Path(row["path"]).unlink(missing_ok=True)
    if row["srt_path"]:
        Path(row["srt_path"]).unlink(missing_ok=True)
    db.execute("DELETE FROM exports WHERE id = ?", [export_id])
    return {"ok": True}


@router.post("/assets/music")
async def upload_music(request: Request, file: UploadFile = File(...)) -> Dict[str, Any]:
    account = user(request)
    suffix = Path(file.filename or "music.mp3").suffix.lower()
    if suffix not in (".mp3", ".m4a", ".wav", ".aac", ".ogg"):
        raise HTTPException(400, "Choose an MP3, M4A, WAV, AAC or OGG file.")
    asset_id = db.uid()
    folder = MEDIA_DIR / "assets"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{asset_id}{suffix}"
    size = 0
    with target.open("wb") as out:
        while chunk := await file.read(2 * 1024 * 1024):
            size += len(chunk)
            if size > 30 * 1024 * 1024:
                out.close()
                target.unlink(missing_ok=True)
                raise HTTPException(413, "Music files must be smaller than 30 MB.")
            out.write(chunk)
    return {"asset": {"id": asset_id, "name": file.filename, "path": str(target)}}


# ── dashboard ───────────────────────────────────────────────────────────────
@router.get("/dashboard")
def dashboard(request: Request) -> Dict[str, Any]:
    account = user(request)
    user_id = account["id"]
    videos = db.one("SELECT COUNT(*) AS n FROM videos WHERE user_id = ?", [user_id]) or {"n": 0}
    clips = db.one("SELECT COUNT(*) AS n FROM clips WHERE user_id = ?", [user_id]) or {"n": 0}
    exports = db.one("SELECT COUNT(*) AS n FROM exports WHERE user_id = ?", [user_id]) or {"n": 0}
    projects = db.q("SELECT * FROM projects WHERE user_id = ? AND status != 'deleted' ORDER BY updated_at DESC LIMIT 6",
                    [user_id])
    queue = [j for j in jobs.recent(user_id, 10) if j["status"] in ("queued", "running")]
    recent_exports = db.q("SELECT * FROM exports WHERE user_id = ? ORDER BY created_at DESC LIMIT 5", [user_id])
    languages = db.q("SELECT language, COUNT(*) AS n FROM clips WHERE user_id = ? GROUP BY language", [user_id])
    return {
        "stats": {
            "videos": videos["n"],
            "clips": clips["n"],
            "exports": exports["n"],
            "projects": len(projects),
        },
        "projects": [project_public(p) for p in projects],
        "queue": queue,
        "recent_jobs": jobs.recent(user_id, 6),
        "exports": [export_public(e) for e in recent_exports],
        "languages": [{"language": r["language"] or "unknown", "count": r["n"]} for r in languages],
        "recommendations": trending.recommend_topics(3),
    }


# ── settings ────────────────────────────────────────────────────────────────
DEFAULT_PREFS = {
    "caption_style": "mrbeast",
    "caption_position": 0.76,
    "caption_color": "#FFFFFF",
    "caption_highlight": "#00E5FF",
    "custom_font": "",
    "aspect": "9:16",
    "quality": "1080p",
    "clip_count": 4,
    "duration_preset": "30-60",
    "language_mode": "auto",
    "auto_number_clips": True,
}


def prefs(user_id: str) -> Dict[str, Any]:
    row = db.one("SELECT json FROM user_settings WHERE user_id = ?", [user_id])
    return {**DEFAULT_PREFS, **db.loads(row["json"] if row else "{}", {})}


@router.get("/settings")
def get_settings(request: Request) -> Dict[str, Any]:
    account = user(request)
    return {"settings": prefs(account["id"]), "server": server_config()}


@router.put("/settings")
def put_settings(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    account = user(request)
    merged = {**prefs(account["id"]), **{k: v for k, v in (body.get("settings") or body).items() if k in DEFAULT_PREFS}}
    if db.one("SELECT 1 FROM user_settings WHERE user_id = ?", [account["id"]]):
        db.execute("UPDATE user_settings SET json = ? WHERE user_id = ?", [json.dumps(merged), account["id"]])
    else:
        db.insert("user_settings", {"user_id": account["id"], "json": json.dumps(merged)})
    return {"settings": merged}


@router.get("/profile")
def profile(request: Request) -> Dict[str, Any]:
    account = user(request)
    videos = db.one("SELECT COUNT(*) AS n FROM videos WHERE user_id = ?", [account["id"]]) or {"n": 0}
    clips = db.one("SELECT COUNT(*) AS n FROM clips WHERE user_id = ?", [account["id"]]) or {"n": 0}
    exports = db.one("SELECT COUNT(*) AS n FROM exports WHERE user_id = ?", [account["id"]]) or {"n": 0}
    return {"user": account, "usage": {"videos": videos["n"], "clips": clips["n"], "exports": exports["n"]}}


# ── live updates ────────────────────────────────────────────────────────────
class Hub:
    def __init__(self) -> None:
        self.clients: Dict[str, List[asyncio.Queue]] = {}
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def queue_for(self, user_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        self.clients.setdefault(user_id, []).append(queue)
        return queue

    def detach(self, user_id: str, queue: asyncio.Queue) -> None:
        if user_id in self.clients and queue in self.clients[user_id]:
            self.clients[user_id].remove(queue)

    def publish(self, user_id: str, payload: Dict[str, Any]) -> None:
        if not self.loop or user_id not in self.clients:
            return
        for queue in list(self.clients[user_id]):
            self.loop.call_soon_threadsafe(self._put, queue, payload)

    @staticmethod
    def _put(queue: asyncio.Queue, payload: Dict[str, Any]) -> None:
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass


hub = Hub()
jobs.subscribe(hub.publish)


@router.websocket("/ws")
async def websocket(ws: WebSocket) -> None:
    account = auth.user_from_request(ws)  # type: ignore[arg-type]
    if not account:
        await ws.close(code=4401)
        return
    await ws.accept()
    queue = hub.queue_for(account["id"])
    hub.attach_loop(asyncio.get_running_loop())
    try:
        await ws.send_text(json.dumps({"type": "hello", "user": account["email"]}))
        while True:
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=20)
                await ws.send_text(json.dumps(payload, default=str))
            except asyncio.TimeoutError:
                await ws.send_text(json.dumps({"type": "ping", "ts": time.time()}))
    except WebSocketDisconnect:
        pass
    finally:
        hub.detach(account["id"], queue)


@router.get("/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "version": "2.0.0", "transcription": analysis.transcript_available()}
