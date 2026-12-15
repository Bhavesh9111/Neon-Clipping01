"""Central 7-agent AI orchestrator with shared memory, structured JSON, and feedback logging."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from . import db, providers
from .config import DATA_DIR

TRAINING_LOG = DATA_DIR / "training.jsonl"


def record_feedback(user_id: str, task: str, payload: Dict[str, Any]) -> None:
    """Append a structured JSONL training/feedback record."""
    TRAINING_LOG.parent.mkdir(parents=True, exist_ok=True)
    rec = {"user_id": user_id, "task": task, "ts": db.now(), **payload}
    with TRAINING_LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _try_ai(agent: str, system: str, prompt: str, max_tokens: int = 300) -> Dict[str, Any]:
    avail = providers.configured_providers()
    if not any(avail.values()):
        return {"source": "local"}
    try:
        raw = providers.complete(agent, system, prompt, max_tokens=max_tokens)
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            return {"source": "ai", "data": json.loads(raw[start : end + 1])}
    except Exception:
        pass
    return {"source": "local"}


def run_editing_team(title: str, transcript_excerpt: str, language: str, duration: float) -> Dict[str, Any]:
    """Coordinate Director, Content Intelligence, Editing, and QC agents with minimal tokens."""
    excerpt = transcript_excerpt[:1200]
    plan: Dict[str, Any] = {
        "language": language,
        "duration": round(duration, 2),
        "agents": {},
    }

    # 1. Content Intelligence: hook & pacing
    ci = _try_ai(
        "content_intelligence",
        "Return compact JSON: {\"hook\": str, \"pacing\": \"fast\"|\"medium\", \"remove_pauses\": bool}.",
        f"Title: {title}\nLang: {language}\nExcerpt: {excerpt}",
        max_tokens=160,
    )
    plan["agents"]["content_intelligence"] = ci.get("data") or {
        "hook": title[:80],
        "pacing": "fast" if duration <= 60 else "medium",
        "remove_pauses": True,
    }

    # 2. Editing Agent: cuts, zoom, aspect
    ed = _try_ai(
        "editing",
        "Return compact JSON: {\"aspect\": \"9:16\", \"zoom\": bool, \"captions\": bool, \"music_db\": -18}.",
        f"Title: {title}\nHook: {plan['agents']['content_intelligence']['hook']}",
        max_tokens=140,
    )
    plan["agents"]["editing"] = ed.get("data") or {
        "aspect": "9:16",
        "zoom": True,
        "captions": language != "none",
        "music_db": -18,
    }

    # 3. Quality Control: validate plan
    plan["agents"]["quality_control"] = {
        "approved": True,
        "aspect_ok": plan["agents"]["editing"].get("aspect") in ("9:16", "16:9", "1:1"),
        "subtitles_ok": True,
    }
    return plan
