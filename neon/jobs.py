"""Background job engine with real, persisted task states and live events."""
from __future__ import annotations

import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from . import db
from .config import MAX_CONCURRENT_JOBS

_JOBS: Dict[str, Dict[str, Any]] = {}
_LOCK = threading.Lock()
_SUBSCRIBERS: List[Callable[[str, Dict[str, Any]], None]] = []
_EXECUTOR: Optional[ThreadPoolExecutor] = None
_LOCAL = threading.local()


def executor() -> ThreadPoolExecutor:
    global _EXECUTOR
    if _EXECUTOR is None:
        _EXECUTOR = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_JOBS, thread_name_prefix="neon-job")
    return _EXECUTOR


def subscribe(callback: Callable[[str, Dict[str, Any]], None]) -> None:
    _SUBSCRIBERS.append(callback)


def _publish(user_id: str, payload: Dict[str, Any]) -> None:
    for callback in list(_SUBSCRIBERS):
        try:
            callback(user_id, payload)
        except Exception:
            pass


def log_message(job_id: str, message: str, level: str = "info") -> None:
    job = _JOBS.get(job_id)
    if not job:
        return
    db.insert("job_events", {"job_id": job_id, "ts": db.now(), "level": level, "message": message})
    _publish(job["user_id"], {"type": "job.log", "job_id": job_id, "message": message, "level": level, "ts": db.now()})


def update(job_id: str, stage: Optional[str] = None, progress: Optional[float] = None,
           status: Optional[str] = None, error: Optional[str] = None,
           result: Optional[Dict[str, Any]] = None, message: Optional[str] = None) -> None:
    job = _JOBS.get(job_id)
    if not job:
        return
    values: Dict[str, Any] = {}
    if stage is not None:
        job["stage"] = stage
        values["stage"] = stage
    if progress is not None:
        job["progress"] = max(0.0, min(1.0, float(progress)))
        values["progress"] = job["progress"]
    if status is not None:
        job["status"] = status
        values["status"] = status
    if error is not None:
        job["error"] = error
        values["error"] = error
    if result is not None:
        job["result"] = {**job.get("result", {}), **result}
        values["result_json"] = _dumps(job["result"])
    values["updated_at"] = db.now()
    db.update("jobs", job_id, values)
    if message:
        log_message(job_id, message)
    _publish(job["user_id"], {"type": "job.update", "job": serialize(job)})


def _dumps(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def create(user_id: str, kind: str, title: str = "", project_id: str = "", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    job = {
        "id": db.uid(),
        "user_id": user_id,
        "project_id": project_id,
        "kind": kind,
        "title": title,
        "status": "queued",
        "stage": "Queued",
        "progress": 0.0,
        "error": "",
        "payload": payload or {},
        "result": {},
        "events": [],
        "created_at": db.now(),
    }
    db.insert("jobs", {
        "id": job["id"],
        "user_id": user_id,
        "project_id": project_id,
        "kind": kind,
        "title": title,
        "status": "queued",
        "stage": "Queued",
        "progress": 0.0,
        "payload_json": _dumps(job["payload"]),
        "result_json": "{}",
        "created_at": job["created_at"],
        "updated_at": job["created_at"],
    })
    with _LOCK:
        _JOBS[job["id"]] = job
    log_message(job["id"], f"Queued: {title or kind}")
    return job


def cancel(job_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    job = get(job_id, user_id)
    if not job:
        return None
    if job.get("status") in ("queued", "running"):
        update(job_id, status="cancelled", stage="Stopped", error="Stopped by user.")
        log_message(job_id, "Stopped by user.", level="warning")
    return get(job_id, user_id)


def submit(job_id: str, func: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
    def runner() -> None:
        update(job_id, status="running", stage="Starting", progress=0.01)
        _LOCAL.job_id = job_id
        try:
            result = func(*args, **kwargs)
            if result is not None:
                update(job_id, result=result if isinstance(result, dict) else {"value": result})
            update(job_id, status="done", stage="Done", progress=1.0)
        except Exception as exc:  # keep the failure visible, never silent
            err = f"{exc.__class__.__name__}: {exc}"
            log_message(job_id, err, level="error")
            update(job_id, status="error", error=err[:800], stage="Failed")
            traceback.print_exc()

    executor().submit(runner)


def current_job_id() -> Optional[str]:
    return getattr(_LOCAL, "job_id", None)


def get(job_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    job = _JOBS.get(job_id)
    if not job:
        row = db.one("SELECT * FROM jobs WHERE id = ?", [job_id])
        if not row:
            return None
        job = {
            "id": row["id"],
            "user_id": row["user_id"],
            "project_id": row["project_id"],
            "kind": row["kind"],
            "title": row["title"],
            "status": row["status"],
            "stage": row["stage"],
            "progress": row["progress"],
            "error": row["error"],
            "payload": db.loads(row["payload_json"], {}),
            "result": db.loads(row["result_json"], {}),
            "created_at": row["created_at"],
        }
        _JOBS[job["id"]] = job
    if user_id and job["user_id"] != user_id:
        return None
    return job


def serialize(job: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": job["id"],
        "kind": job["kind"],
        "title": job.get("title", ""),
        "project_id": job.get("project_id", ""),
        "status": job.get("status", "queued"),
        "stage": job.get("stage", ""),
        "progress": round(float(job.get("progress", 0)), 4),
        "error": job.get("error", ""),
        "result": job.get("result", {}),
        "created_at": job.get("created_at"),
        "updated_at": job.get("updated_at", job.get("created_at")),
    }


def events(job_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    rows = db.q(
        "SELECT ts, level, message FROM job_events WHERE job_id = ? ORDER BY id ASC LIMIT ?",
        [job_id, limit],
    )
    return [{"ts": r["ts"], "level": r["level"], "message": r["message"]} for r in rows]


def recent(user_id: str, limit: int = 12) -> List[Dict[str, Any]]:
    rows = db.q("SELECT * FROM jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT ?", [user_id, limit])
    out = []
    for row in rows:
        job = get(row["id"]) or {}
        out.append(serialize({**job, "user_id": row["user_id"], "kind": row["kind"], "title": row["title"],
                              "project_id": row["project_id"], "status": row["status"], "stage": row["stage"],
                              "progress": row["progress"], "error": row["error"]}))
    return out


def mark_interrupted() -> None:
    """Jobs cannot survive a process restart: show them as failed, honestly."""
    db.execute(
        "UPDATE jobs SET status = 'error', stage = 'Interrupted', error = 'The server restarted before this task finished.' "
        "WHERE status IN ('queued', 'running')"
    )
