"""Unified multi-provider AI client (OpenAI, Anthropic, Gemini) with caching, fallback, and token tracking."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

_LOCK = threading.Lock()
_CACHE: Dict[str, Tuple[str, Dict[str, int]]] = {}
_IMAGE_QUOTA_BLOCKED: Dict[str, str] = {}
_USAGE: Dict[str, Any] = {
    "total_tokens": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "estimated_cost_usd": 0.0,
    "cache_hits": 0,
    "requests": 0,
    "by_agent": {},
    "by_model": {},
}

# Approximate USD per 1M tokens (input, output)
_PRICING: Dict[str, Tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 5.00),
}

DEFAULT_AGENT_MODELS: Dict[str, Tuple[str, str]] = {
    "director": ("gemini", "gemini-2.0-flash"),
    "video_analysis": ("gemini", "gemini-2.0-flash"),
    "content_intelligence": ("openai", "gpt-4o-mini"),
    "subtitle": ("gemini", "gemini-2.0-flash"),
    "editing": ("anthropic", "claude-3-5-haiku-latest"),
    "quality_control": ("openai", "gpt-4o-mini"),
    "production": ("gemini", "gemini-2.0-flash"),
}


def configured_providers() -> Dict[str, bool]:
    return {
        "openai": bool(os.environ.get("OPENAI_API_KEY", "").strip()),
        "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY", "").strip()),
        "gemini": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
    }


def mark_image_quota_exhausted(provider: str, reason: str) -> None:
    with _LOCK:
        _IMAGE_QUOTA_BLOCKED[provider] = reason


def is_image_quota_exhausted(provider: str) -> str:
    with _LOCK:
        return _IMAGE_QUOTA_BLOCKED.get(provider, "")


def provider_capabilities() -> Dict[str, Dict[str, Any]]:
    """Return per-provider configuration and capability status (never conflating text with image)."""
    avail = configured_providers()
    out: Dict[str, Dict[str, Any]] = {}
    for p in ("openai", "anthropic", "gemini"):
        blocked = is_image_quota_exhausted(p)
        out[p] = {
            "configured": avail[p],
            "text_ready": avail[p],
            "image_ready": False,
            "status": "quota_exhausted" if blocked else ("configured" if avail[p] else "missing"),
            "error": blocked,
        }
    return out


def _record(agent: str, model: str, prompt_toks: int, comp_toks: int, cached: bool) -> None:
    in_p, out_p = _PRICING.get(model, (0.50, 1.50))
    cost = 0.0 if cached else (prompt_toks * in_p + comp_toks * out_p) / 1_000_000.0
    with _LOCK:
        _USAGE["requests"] += 1
        if cached:
            _USAGE["cache_hits"] += 1
        else:
            _USAGE["prompt_tokens"] += prompt_toks
            _USAGE["completion_tokens"] += comp_toks
            _USAGE["total_tokens"] += prompt_toks + comp_toks
            _USAGE["estimated_cost_usd"] = round(_USAGE["estimated_cost_usd"] + cost, 6)
        ag = _USAGE["by_agent"].setdefault(agent, {"tokens": 0, "cost_usd": 0.0, "calls": 0})
        ag["calls"] += 1
        if not cached:
            ag["tokens"] += prompt_toks + comp_toks
            ag["cost_usd"] = round(ag["cost_usd"] + cost, 6)
        md = _USAGE["by_model"].setdefault(model, {"tokens": 0, "calls": 0})
        md["calls"] += 1
        if not cached:
            md["tokens"] += prompt_toks + comp_toks


def usage_summary() -> Dict[str, Any]:
    with _LOCK:
        return json.loads(json.dumps(_USAGE))


def _post_json(url: str, headers: Dict[str, str], body: Dict[str, Any], timeout: int = 30) -> Dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _call_openai(model: str, system: str, prompt: str, max_tokens: int) -> Tuple[str, int, int]:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not key and base == "https://api.openai.com/v1":
        raise RuntimeError("OPENAI_API_KEY not set")
    data = _post_json(
        f"{base}/chat/completions",
        {"Authorization": f"Bearer {key or 'local'}"},
        {
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
            "temperature": 0.2,
        },
    )
    text = data["choices"][0]["message"]["content"]
    u = data.get("usage", {})
    return text, int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0))


def _call_anthropic(model: str, system: str, prompt: str, max_tokens: int) -> Tuple[str, int, int]:
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
    if not key and base == "https://api.anthropic.com":
        raise RuntimeError("ANTHROPIC_API_KEY not set")
    data = _post_json(
        f"{base}/v1/messages",
        {"x-api-key": key or "local", "anthropic-version": "2023-06-01"},
        {
            "model": model,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": max_tokens,
        },
    )
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    u = data.get("usage", {})
    return text, int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0))


def _call_gemini(model: str, system: str, prompt: str, max_tokens: int) -> Tuple[str, int, int]:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    data = _post_json(
        url,
        {},
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": 0.2},
        },
    )
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    u = data.get("usageMetadata", {})
    return text, int(u.get("promptTokenCount", 0)), int(u.get("candidatesTokenCount", 0))


_CALLERS = {"openai": _call_openai, "anthropic": _call_anthropic, "gemini": _call_gemini}


def complete(
    agent: str,
    system: str,
    prompt: str,
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    max_tokens: int = 400,
) -> str:
    """Call an AI provider with caching and automatic fallback across configured providers."""
    def_prov, def_mod = DEFAULT_AGENT_MODELS.get(agent, ("gemini", "gemini-2.0-flash"))
    prov = provider or def_prov
    mod = model or def_mod

    cache_key = hashlib.sha256(f"{prov}:{mod}:{system}:{prompt}".encode("utf-8")).hexdigest()
    with _LOCK:
        if cache_key in _CACHE:
            text, toks = _CACHE[cache_key]
            _record(agent, mod, toks["p"], toks["c"], cached=True)
            return text

    avail = configured_providers()
    order: List[Tuple[str, str]] = [(prov, mod)]
    for p, m in [("gemini", "gemini-2.0-flash"), ("openai", "gpt-4o-mini"), ("anthropic", "claude-3-5-haiku-latest")]:
        if p != prov and avail.get(p):
            order.append((p, m))

    last_err: Optional[Exception] = None
    for p, m in order:
        if not avail.get(p):
            continue
        try:
            text, p_toks, c_toks = _CALLERS[p](m, system, prompt, max_tokens)
            with _LOCK:
                _CACHE[cache_key] = (text, {"p": p_toks, "c": c_toks})
            _record(agent, m, p_toks, c_toks, cached=False)
            return text
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"No AI provider succeeded: {last_err or 'no API keys configured'}")
