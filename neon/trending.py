"""Topic discovery and recommendations.

Honesty rules:
- View counts and "most popular" results come from the YouTube Data API, the
  only source of verified public metrics here. They are labelled `verified`.
- Without an API key the app still discovers videos through search, but the
  ranking is clearly labelled as a recommendation, not trending data.
"""
from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from . import youtube
from .config import YOUTUBE_API_KEY

TOPIC_LIBRARY: List[Dict[str, str]] = [
    {"topic": "Artificial Intelligence", "category": "Technology"},
    {"topic": "Startup funding stories", "category": "Business"},
    {"topic": "Cricket match analysis", "category": "Cricket"},
    {"topic": "Motivational life lessons", "category": "Motivation"},
    {"topic": "Personal finance in India", "category": "Business"},
    {"topic": "Gaming highlights", "category": "Gaming"},
    {"topic": "Podcast clips", "category": "Podcasts"},
    {"topic": "Space and science news", "category": "News"},
    {"topic": "Study and exam tips", "category": "Education"},
    {"topic": "Comedy stand-up clips", "category": "Entertainment"},
    {"topic": "AI tools for creators", "category": "Artificial Intelligence"},
    {"topic": "Coding tutorials", "category": "Education"},
    {"topic": "Film and entertainment interviews", "category": "Entertainment"},
    {"topic": "Health and fitness myths", "category": "Education"},
    {"topic": "Indian business case studies", "category": "Business"},
]


def _tokens(text: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 2]


def _relevance(query: str, title: str, description: str = "") -> float:
    q = set(_tokens(query))
    t = set(_tokens(title + " " + description))
    if not q or not t:
        return 0.0
    overlap = len(q & t) / len(q)
    return round(overlap, 3)


def _engagement(view_count: int, duration: float) -> float:
    """A transparent heuristic: log views, with a penalty for very long uploads."""
    if view_count <= 0:
        return 0.0
    base = math.log10(view_count + 10) / 7.0
    if duration > 7200:
        base *= 0.8
    return round(min(1.0, base), 3)


def recommend_topics(limit: int = 6) -> List[Dict[str, Any]]:
    """Deterministic daily rotation, clearly marked as AI recommendations."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d-%H")
    seed = int(hashlib.sha256(day.encode()).hexdigest()[:8], 16)
    ranked = sorted(
        TOPIC_LIBRARY,
        key=lambda item: int(hashlib.sha256(f"{day}-{item['topic']}".encode()).hexdigest()[:6], 16),
    )
    out = []
    for item in ranked[:limit]:
        out.append({
            "topic": item["topic"],
            "category": item["category"],
            "source": "ai_recommendation",
            "why": f"Rotation for this {datetime.now(timezone.utc).strftime('%A')} based on the {item['category']} category. "
                   "This is a recommendation, not a measured trend.",
        })
    return out


def discover(topic: str, limit: int = 8) -> Dict[str, Any]:
    topic = (topic or "").strip()
    if not topic:
        return {"topic": topic, "videos": [], "note": "Enter a topic to discover videos."}
    verified = bool(YOUTUBE_API_KEY)
    videos = youtube.search_videos_api(topic, limit) if verified else []
    if not videos:
        videos = youtube.search_videos(topic, limit)
        verified = False
    for video in videos:
        rel = _relevance(topic, video.get("title", ""))
        engagement = _engagement(int(video.get("view_count") or 0), float(video.get("duration") or 0))
        score = round(0.6 * rel + 0.4 * engagement, 3)
        video["relevance"] = rel
        video["engagement_score"] = engagement
        video["rank_score"] = score
        video["metrics_verified"] = verified
        reasons = []
        if rel > 0:
            reasons.append(f"title matches the topic ({int(rel * 100)}%)")
        if verified and video.get("view_count"):
            reasons.append(f"{int(video['view_count']):,} public views")
        if 120 <= float(video.get("duration") or 0) <= 7200:
            reasons.append("length suits clip extraction")
        video["why"] = ", ".join(reasons) or "found by YouTube search"
    videos.sort(key=lambda v: -v["rank_score"])
    note = (
        "Ranks combine title relevance and public view counts from the YouTube Data API."
        if verified
        else "Ranks combine title relevance with search order. View counts are not verified, "
             "because no YouTube API key is set."
    )
    return {"topic": topic, "videos": videos, "note": note, "verified": verified}


def trending(region: str = "IN", limit: int = 16) -> Dict[str, Any]:
    popular = youtube.trending_videos(region, limit)
    topics = recommend_topics(6)
    if popular:
        for video in popular:
            video["metrics_verified"] = True
            video["why"] = f"Currently on YouTube's most-popular list for {region.upper()}"
        note = "Video list and view counts come from the YouTube Data API most-popular chart."
    else:
        note = ("No YOUTUBE_API_KEY is set, so no verified trending chart is available. "
                "The topics below are AI recommendations only.")
    return {
        "region": region.upper(),
        "verified_videos": popular,
        "topics": topics,
        "verified": bool(popular),
        "note": note,
    }
