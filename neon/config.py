"""Environment and path configuration.

Secrets are read from environment variables only. A local `.env` file is
loaded for development and is never committed (see .gitignore).
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.environ.get("NEON_DATA_DIR", ROOT / "data")).resolve()
MEDIA_DIR = DATA_DIR / "media"
EXPORT_DIR = DATA_DIR / "exports"
CACHE_DIR = DATA_DIR / "cache"
for _p in (DATA_DIR, MEDIA_DIR, EXPORT_DIR, CACHE_DIR):
    _p.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.environ.get("NEON_DB_PATH", DATA_DIR / "neon.db")).resolve()

HOST = os.environ.get("NEON_HOST", "0.0.0.0")
PORT = int(os.environ.get("NEON_PORT", "3000"))
PUBLIC_URL = os.environ.get(
    "NEON_PUBLIC_URL", f"http://localhost:{PORT}"
).rstrip("/")

SESSION_COOKIE = "neon_session"
SESSION_DAYS = int(os.environ.get("NEON_SESSION_DAYS", "30"))
OAUTH_STATE_COOKIE = "neon_oauth_state"

# Optional override. When empty, the callback address is read from each request,
# so the same build works on localhost and on the public domain.
GOOGLE_REDIRECT_URI = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()

_GOOGLE_CLIENT_SUFFIX = ".apps.googleusercontent.com"


def _google_from_client_file() -> "tuple[str, str]":
    """Read a client JSON downloaded from the Google Cloud Console.

    Put the file in the project root or in the data folder, named
    `google_oauth.json` or `client_secret*.json`. No environment variables
    are then needed.
    """
    import json

    paths = [ROOT / "google_oauth.json", DATA_DIR / "google_oauth.json"]
    paths += sorted(ROOT.glob("client_secret*.json"))
    paths += sorted(DATA_DIR.glob("client_secret*.json"))
    for path in paths:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        block = data.get("web") or data.get("installed") or data
        client_id = str(block.get("client_id") or "").strip()
        client_secret = str(block.get("client_secret") or "").strip()
        if client_id.endswith(_GOOGLE_CLIENT_SUFFIX) and client_secret:
            return client_id, client_secret
    return "", ""


def google_credentials() -> "tuple[str, str]":
    """Google client ID and secret: environment first, then a client JSON file."""
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if client_id and client_secret:
        return client_id, client_secret
    return _google_from_client_file()
YOUTUBE_API_KEY = os.environ.get("YOUTUBE_API_KEY", "")

# Job engine (default 1 for low-memory servers)
MAX_CONCURRENT_JOBS = int(os.environ.get("NEON_MAX_JOBS", "1"))

# Allow a starter account when the database is empty and no OAuth client is set.
SEED_EMAIL = os.environ.get("NEON_SEED_EMAIL", "")
SEED_PASSWORD = os.environ.get("NEON_SEED_PASSWORD", "")

MAX_UPLOAD_BYTES = int(os.environ.get("NEON_MAX_UPLOAD_MB", "1024")) * 1024 * 1024
MAX_CLIP_SECONDS = 180.0
MIN_CLIP_SECONDS = 5.0

_INSECURE_DEFAULT = "change-me-in-env"


class Settings:
    """Runtime settings object (simple, read-only)."""

    def __init__(self) -> None:
        self.secret_key = os.environ.get("NEON_SECRET_KEY") or _INSECURE_DEFAULT
        self.creating_secret = self.secret_key == _INSECURE_DEFAULT
        if self.creating_secret:
            is_prod = (
                os.environ.get("NEON_ENV", "").lower() == "production"
                or (not PUBLIC_URL.startswith("http://localhost") and not PUBLIC_URL.startswith("http://127.0.0.1"))
            )
            if is_prod:
                raise RuntimeError("NEON_SECRET_KEY must be set to a persistent random secret in production.")
            # A random per-process key works for local use but logs users out on restart.
            self.secret_key = secrets.token_hex(32)

    @property
    def google_enabled(self) -> bool:
        return all(google_credentials())

    @property
    def youtube_api_enabled(self) -> bool:
        return bool(YOUTUBE_API_KEY)


settings = Settings()
