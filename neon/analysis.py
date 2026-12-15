"""Transcript, language detection and highlight selection.

The engine works in three layers:
1. Words: YouTube caption track (free, word-timed) or Faster-Whisper if installed.
2. Language: script analysis of the transcript, so Hindi stays Hindi.
3. Segments: sentence windows scored on hooks, emotion, questions, stories
   and speech energy; duplicates and overlaps are removed.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

DEVA_RE = re.compile(r"[\u0900-\u097F]")
LATIN_RE = re.compile(r"[A-Za-z]")

HOOK_WORDS = {
    "secret", "mistake", "never", "always", "truth", "actually", "nobody", "everyone",
    "biggest", "best", "worst", "crazy", "insane", "shocking", "problem", "why", "how",
    "reason", "important", "listen", "real", "first", "last", "never", "money", "free",
    "galti", "sach", "asli", "kyun", "kaise", "matlab", "zaroori", "samjho", "dekho",
    "badi", "sabse", "paisa", "log", "jhooth", "sahi", "baat", "secret",
}
EMOTION_WORDS = {
    "love", "hate", "amazing", "wow", "crazy", "scared", "angry", "funny", "laugh",
    "cry", "unbelievable", "incredible", "shock", "fear", "happy", "sad", "insane",
    "pagal", "mazaa", "mast", "bhai", "yaar", "arre", "wah", "hasi", "rona", "dar",
    "gussa", "dil", "zindagi", "kamaal", "shandar", "bekaar",
}
LEARN_WORDS = {
    "because", "means", "example", "learn", "understand", "step", "result", "data",
    "study", "research", "explain", "concept", "principle", "matlab", "samajh",
    "seekho", "sikhao", "jaankari", "tarika", "kaaran", "udaharan", "gyaan",
}
FILLER = {"um", "uh", "hmm", "yeah", "okay", "ok", "so", "like", "you", "know", "matlab", "toh", "na"}


# ── Language ────────────────────────────────────────────────────────────────
def detect_language(words: List[Dict[str, Any]], hint: str = "") -> str:
    text = " ".join(str(w.get("text", "")) for w in words[:4000])
    deva = len(DEVA_RE.findall(text))
    latin = len(LATIN_RE.findall(text))
    letters = deva + latin
    hint = (hint or "").lower().split("-")[0]
    if letters == 0:
        return hint if len(hint) == 2 else "en"
    deva_ratio = deva / letters
    latin_ratio = latin / letters
    if deva_ratio >= 0.06 and latin_ratio >= 0.2:
        # Hindi and English spoken together: write it as readable Hinglish.
        return "hinglish"
    if deva_ratio >= 0.06:
        return "mr" if hint == "mr" else "hi"
    if hint in ("hi", "hinglish") and latin:
        return "hinglish"
    return hint if len(hint) == 2 else "en"


LANGUAGE_LABELS = {
    "hi": "Hindi (Devanagari)",
    "mr": "Marathi (Devanagari)",
    "hinglish": "Hinglish (Hindi in Roman letters)",
    "en": "English",
}


def language_label(code: str) -> str:
    return LANGUAGE_LABELS.get(code, f"{code} (original language)")


def subtitle_text(token: str, language: str) -> str:
    """Keep the spoken language. Hinglish is written in Roman letters only."""
    if language == "hinglish":
        try:
            from .translit import to_hinglish

            return to_hinglish(token)
        except Exception:
            return token
    return token


# ── Transcript ──────────────────────────────────────────────────────────────
def whisper_words(audio_path: Path, language_hint: str = "") -> Tuple[List[Dict[str, Any]], str]:
    """Full-file transcription with word timestamps. Needs faster-whisper."""
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # pragma: no cover - depends on install
        raise RuntimeError(
            "No speech-to-text model is installed. Install faster-whisper, or use a YouTube "
            "video that has captions."
        ) from exc

    model_name = os_model()
    model = _get_whisper_model(WhisperModel, model_name)
    lang = language_hint if len(language_hint) == 2 else None
    # Decode with FFmpeg and hand Whisper a float32 array: avoids PyAV version issues.
    from . import ffmpeg as media

    import numpy as np

    decoded = media.run_bytes(["-v", "error", "-i", str(audio_path), "-vn", "-ac", "1", "-ar", "16000",
                               "-f", "f32le", "pipe:1"], timeout=3600)
    if decoded.returncode != 0 or not decoded.stdout:
        raise RuntimeError("Audio could not be decoded for transcription.")
    samples = np.frombuffer(decoded.stdout, dtype=np.float32)

    def run(forced: Optional[str]) -> Tuple[List[Dict[str, Any]], str]:
        segments, info = model.transcribe(
            samples, beam_size=1, language=forced or lang, word_timestamps=True,
            vad_filter=True, condition_on_previous_text=False,
        )
        collected = []
        for seg in segments:
            for w in seg.words or []:
                token = (w.word or "").strip()
                if token and w.end > w.start:
                    collected.append({"start": round(w.start, 3), "end": round(w.end, 3), "text": token})
        return collected, (info.language or "")

    words, detected = run(None)
    text = " ".join(w["text"] for w in words[:80])
    arabic_script = bool(re.search(r"[\u0600-\u06FF]", text))  # the model chose Urdu/Arabic script
    if arabic_script and detected in ("ur", "ar", "fa") and not (len(language_hint) == 2 and language_hint not in ("hi", "ur")):
        # Small models often confuse Hindi with Urdu. Ask for Hindi explicitly.
        words, detected = run("hi")
    return words, detected


_WHISPER_CACHE: Dict[str, Any] = {}


def _get_whisper_model(whisper_cls: Any, model_name: str) -> Any:
    if model_name not in _WHISPER_CACHE:
        try:
            _WHISPER_CACHE[model_name] = whisper_cls(model_name, device="cpu", compute_type="int8")
        except Exception:
            _WHISPER_CACHE[model_name] = whisper_cls(
                model_name, device="cpu", compute_type="int8",
                download_root=str(Path.home() / ".cache" / "neon"),
            )
    return _WHISPER_CACHE[model_name]


def os_model() -> str:
    import os

    return os.environ.get("NEON_WHISPER_MODEL", "tiny")


def transcript_available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except Exception:
        return False


# ── Segment building ────────────────────────────────────────────────────────
def split_sentences(words: List[Dict[str, Any]], max_seconds: float = 14.0, gap: float = 0.7) -> List[Dict[str, Any]]:
    sentences: List[Dict[str, Any]] = []
    cur: List[Dict[str, Any]] = []
    for word in words:
        cur.append(word)
        token = str(word.get("text", "")).rstrip()
        ends_sentence = token[-1:] in ".?!…।"
        cur_len = cur[-1]["end"] - cur[0]["start"]
        if ends_sentence or cur_len >= max_seconds:
            sentences.append(_sentence(cur))
            cur = []
    if cur:
        sentences.append(_sentence(cur))
    # Merge very short fragments into the next sentence for context.
    merged: List[Dict[str, Any]] = []
    for s in sentences:
        if merged and (s["end"] - s["start"]) < 0.6:
            merged[-1]["end"] = s["end"]
            merged[-1]["text"] += " " + s["text"]
            merged[-1]["words"].extend(s["words"])
        else:
            merged.append(s)
    return merged


def _sentence(words: List[Dict[str, Any]]) -> Dict[str, Any]:
    text = " ".join(str(w.get("text", "")) for w in words).strip()
    return {
        "start": round(float(words[0]["start"]), 3),
        "end": round(float(words[-1]["end"]), 3),
        "text": text,
        "words": list(words),
    }


def _score_sentence(sentence: Dict[str, Any], peak: float = 0.5) -> Tuple[float, List[str]]:
    text = sentence["text"].lower()
    tokens = re.findall(r"[\w\u0900-\u097F']+", text)
    if not tokens:
        return 0.0, []
    reasons: List[str] = []
    word_count = len(tokens)
    duration = max(0.8, sentence["end"] - sentence["start"])
    rate = word_count / duration
    score = 35.0
    score += min(12.0, rate * 3.0)
    if word_count < 5:
        score -= 18
        reasons.append("short fragment")

    hooks = [w for w in tokens if w in HOOK_WORDS]
    if hooks:
        score += min(14, 4 + 2.2 * len(hooks))
        reasons.append("strong hook")
    emotions = [w for w in tokens if w in EMOTION_WORDS]
    if emotions:
        score += min(16, 6 + 2.4 * len(emotions))
        reasons.append("emotional language")
    learn = [w for w in tokens if w in LEARN_WORDS]
    if learn:
        score += min(10, 4 + 1.6 * len(learn))
        reasons.append("explains an idea")
    if "?" in text:
        score += 6
        reasons.append("question")
    if "!" in text:
        score += 5
    numerals = [t for t in tokens if t.isdigit()]
    if numerals:
        score += min(6, 2 * len(numerals))
        reasons.append("specific numbers")
    fillers = sum(1 for t in tokens if t in FILLER)
    score -= min(14, fillers * 2.2)
    if re.search(r"(subscribe|like and share|bell icon|sponsor|intro|outro)", text):
        score -= 22
        reasons.append("housekeeping talk")
    score += (peak - 0.5) * 18
    return max(0.0, min(100.0, score)), reasons


def _jaccard(a: str, b: str) -> float:
    sa = set(re.findall(r"[\w\u0900-\u097F']+", a.lower()))
    sb = set(re.findall(r"[\w\u0900-\u097F']+", b.lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / max(1, len(sa | sb))


def build_clips(
    words: List[Dict[str, Any]],
    duration: float,
    count: int,
    min_len: float,
    max_len: float,
    peaks: Optional[List[float]] = None,
) -> List[Dict[str, Any]]:
    """Return scored, non-overlapping clip windows that end on a sentence."""
    count = max(1, min(12, int(count)))
    min_len = max(5.0, float(min_len))
    max_len = max(min_len + 1.0, min(180.0, float(max_len)))
    if duration < min_len:
        raise ValueError("This video is shorter than the smallest clip length you selected.")

    sentences = split_sentences(words) if words else []
    if not sentences:
        return _peaks_only(duration, count, min_len, max_len, peaks or [])

    candidates: List[Dict[str, Any]] = []
    n = len(sentences)
    for i in range(n):
        start = sentences[i]["start"]
        if duration - start < min_len:
            break
        acc_text: List[str] = []
        acc_words: List[Dict[str, Any]] = []
        reasons: List[str] = []
        for j in range(i, n):
            s = sentences[j]
            if s["end"] - start > max_len:
                break
            acc_text.append(s["text"])
            acc_words.extend(s["words"])
            length = s["end"] - start
            if length < min_len:
                continue
            peak = _peak_at(peaks, (start + s["end"]) / 2, duration)
            base, why = _score_sentence({"start": start, "end": s["end"], "text": " ".join(acc_text)}, peak)
            completeness = 1.0 - abs(length - (min_len + max_len) / 2) / max(1.0, max_len)
            score = base + 8 * completeness
            dedup = list(dict.fromkeys(reasons + why))
            candidates.append(
                {
                    "start": round(start, 2),
                    "end": round(s["end"], 2),
                    "score": round(min(99.0, score), 1),
                    "text": " ".join(acc_text).strip(),
                    "words": list(acc_words),
                    "reasons": dedup,
                }
            )

    # Keep only the best version of each start point (avoid 20 near-duplicate windows).
    best_by_start: Dict[float, Dict[str, Any]] = {}
    for cand in candidates:
        key = round(cand["start"], 1)
        if key not in best_by_start or cand["score"] > best_by_start[key]["score"]:
            best_by_start[key] = cand
    ranked = sorted(best_by_start.values(), key=lambda c: -c["score"])

    picked: List[Dict[str, Any]] = []
    for cand in ranked:
        if len(picked) >= count:
            break
        overlap = any(cand["start"] < p["end"] + 1.0 and p["start"] < cand["end"] + 1.0 for p in picked)
        if overlap:
            continue
        if any(_jaccard(cand["text"], p["text"]) > 0.72 for p in picked):
            continue
        picked.append(cand)
    picked.sort(key=lambda c: c["start"])

    for index, clip in enumerate(picked):
        clip["index"] = index
        clip["id"] = None
        clip["title"], clip["hook"] = auto_title(clip, index)
        clip["description"] = auto_description(clip["text"])
        if not clip["reasons"]:
            clip["reasons"] = ["clear spoken moment"]
        clip["reason"] = ", ".join(clip["reasons"][:3]).capitalize()
    return picked


def _peak_at(peaks: List[float], at: float, duration: float) -> float:
    if not peaks or duration <= 0:
        return 0.5
    idx = int(max(0, min(len(peaks) - 1, (at / duration) * len(peaks))))
    return float(peaks[idx])


def _peaks_only(duration: float, count: int, min_len: float, max_len: float, peaks: List[float]) -> List[Dict[str, Any]]:
    """No transcript: fall back to loud, dense audio windows and say so."""
    length = min(max_len, max(min_len, max(min_len, duration / max(1, count + 1))))
    windows = []
    if not peaks:
        step = min(max_len, max(min_len, duration / count))
        for i in range(count):
            start = min(duration - min_len, i * step)
            if start < 0:
                break
            windows.append({"start": round(start, 2), "end": round(min(duration, start + step), 2), "score": 50.0})
    else:
        hop = 0.25
        best = []
        window_buckets = max(1, int(length / (duration / len(peaks))))
        for i in range(0, max(1, len(peaks) - window_buckets), max(1, int(window_buckets * hop))):
            chunk = peaks[i:i + window_buckets]
            if not chunk:
                continue
            start = duration * i / len(peaks)
            best.append(
                {
                    "start": round(start, 2),
                    "end": round(min(duration, start + length), 2),
                    "score": round(50 + 45 * (sum(chunk) / len(chunk)), 1),
                }
            )
        rows = sorted(best, key=lambda c: -c["score"])
        chosen: List[Dict[str, Any]] = []
        for row in rows:
            if len(chosen) >= count:
                break
            if any(row["start"] < c["end"] and c["start"] < row["end"] for c in chosen):
                continue
            chosen.append(row)
        windows = sorted(chosen, key=lambda c: c["start"])
    out = []
    for i, w in enumerate(windows):
        text = "No transcript available for this section."
        out.append({
            **w, "index": i, "text": text, "words": [], "reasons": ["loud, high-energy section"],
            "reason": "Loud, high-energy section (no transcript available)",
            "title": f"Highlight {i + 1}", "hook": "", "description": "High-energy moment detected from the audio track.",
        })
    return out


def auto_title(clip: Dict[str, Any], index: int) -> Tuple[str, str]:
    text = re.sub(r"\s+", " ", clip.get("text", "")).strip()
    sentences = re.split(r"(?<=[.?!…।])\s+", text)
    first = sentences[0] if sentences else text
    words = first.split()
    title_words = words[:8] if len(words) >= 4 else words
    title = " ".join(title_words).strip(" .,-")
    if not title:
        title = f"Highlight {index + 1}"
    title = title[0].upper() + title[1:]
    hook = " ".join(words[:6]).strip(" .,-")
    return title[:70], hook[:60]


def auto_description(text: str) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    return clean[:220]


def clip_subtitle_words(words: List[Dict[str, Any]], start: float, end: float, language: str) -> List[Dict[str, Any]]:
    """Clip-local subtitle words in the spoken language."""
    out = []
    for w in words:
        w_start = float(w["start"])
        w_end = float(w["end"])
        if w_end <= start or w_start >= end:
            continue
        out.append(
            {
                "start": round(max(0.0, w_start - start), 3),
                "end": round(min(end, w_end) - start, 3),
                "text": subtitle_text(str(w.get("text", "")), language),
            }
        )
    return out
