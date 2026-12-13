"""Authentication: signed-cookie sessions, PBKDF2 passwords, Google OAuth 2.0.

Security notes
- OAuth client secrets stay on the server (environment variables).
- The authorization code is exchanged server-side; the ID token is verified
  with Google's tokeninfo endpoint and its audience is checked.
- Sessions are random 256-bit tokens. Only their SHA-256 hash is stored.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request, Response

from . import db
from . import config
from .config import SESSION_COOKIE, SESSION_DAYS, google_credentials, settings

PBKDF2_ROUNDS = 240_000


# ── Passwords ────────────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt_hex, digest_hex = stored.split("$", 3)
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds))
    return hmac.compare_digest(digest.hex(), digest_hex)


def password_problem(password: str) -> Optional[str]:
    if len(password) < 8:
        return "Use at least 8 characters for the password."
    if password.lower() in {"password", "12345678", "qwerty123"}:
        return "Choose a stronger password."
    return None


# ── Users ────────────────────────────────────────────────────────────────────
def public_user(row: Any) -> Dict[str, Any]:
    data = db.row_to_dict(row)
    return {
        "id": data["id"],
        "email": data["email"],
        "name": data["name"],
        "avatar_url": data["avatar_url"],
        "provider": data["provider"],
        "created_at": data["created_at"],
    }


def get_user(user_id: str) -> Optional[Dict[str, Any]]:
    row = db.one("SELECT * FROM users WHERE id = ?", [user_id])
    return public_user(row) if row else None


def find_user(email: str) -> Optional[Any]:
    return db.one("SELECT * FROM users WHERE lower(email) = ?", [email.strip().lower()])


def create_user(email: str, name: str = "", password: str = "", provider: str = "password", avatar_url: str = "") -> Dict[str, Any]:
    email = email.strip().lower()
    existing = find_user(email)
    if existing:
        raise ValueError("An account with this email already exists.")
    row = {
        "id": db.uid(),
        "email": email,
        "name": name or email.split("@")[0],
        "avatar_url": avatar_url,
        "password_hash": hash_password(password) if password else "",
        "provider": provider,
        "created_at": db.now(),
    }
    db.insert("users", row)
    return public_user(row)


def upsert_google_user(payload: Dict[str, Any]) -> Dict[str, Any]:
    email = str(payload.get("email") or "").lower()
    if not email:
        raise ValueError("Google account has no email address.")
    row = find_user(email)
    if row:
        values = {"provider": "google"}
        if payload.get("name") and not row["name"]:
            values["name"] = payload["name"]
        if payload.get("picture"):
            values["avatar_url"] = payload["picture"]
        db.update("users", row["id"], values)
        return get_user(row["id"])  # type: ignore[return-value]
    return create_user(email, payload.get("name") or "", provider="google", avatar_url=payload.get("picture") or "")


# ── Sessions ─────────────────────────────────────────────────────────────────
def _session_hash(token: str) -> str:
    return hashlib.sha256((settings.secret_key + token).encode("utf-8")).hexdigest()


def create_session(response: Response, user_id: str, secure: bool = False) -> str:
    token = secrets.token_urlsafe(32)
    expires = db.now() + SESSION_DAYS * 86400
    db.insert("sessions", {"id": _session_hash(token), "user_id": user_id, "expires_at": expires, "created_at": db.now()})
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    return token


def destroy_session(request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute("DELETE FROM sessions WHERE id = ?", [_session_hash(token)])
    response.delete_cookie(SESSION_COOKIE, path="/")


def user_from_request(request: Request) -> Optional[Dict[str, Any]]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    row = db.one("SELECT * FROM sessions WHERE id = ?", [_session_hash(token)])
    if not row or row["expires_at"] < db.now():
        return None
    return get_user(row["user_id"])


def require_user(request: Request) -> Dict[str, Any]:
    user = user_from_request(request)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    return user


# ── Google OAuth 2.0 ─────────────────────────────────────────────────────────
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo?id_token="


def oauth_redirect_uri(request: Any = None) -> str:
    """Callback address. Uses GOOGLE_REDIRECT_URI when set, else the request host."""
    if config.GOOGLE_REDIRECT_URI:
        return config.GOOGLE_REDIRECT_URI
    if request is not None:
        base = str(request.base_url).rstrip("/")
        return f"{base}/api/auth/google/callback"
    return f"{config.PUBLIC_URL}/api/auth/google/callback"


def google_login_url(state: str, redirect_uri: str) -> str:
    client_id, _secret = google_credentials()
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _post_form(url: str, data: Dict[str, str]) -> Dict[str, Any]:
    body = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(url, body, {"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=20) as res:
        return json.loads(res.read(1_000_000))


def _get_json(url: str) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as res:
        return json.loads(res.read(1_000_000))


def exchange_google_code(code: str, redirect_uri: str) -> Dict[str, Any]:
    """Trade the authorization code for an ID token and verify it."""
    client_id, client_secret = google_credentials()
    if not (client_id and client_secret):
        raise ValueError("Google sign-in is not configured on this server.")
    tokens = _post_form(
        GOOGLE_TOKEN_URL,
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
    )
    id_token = tokens.get("id_token")
    if not id_token:
        raise ValueError("Google did not return an identity token.")
    claims = _get_json(GOOGLE_TOKENINFO_URL + urllib.parse.quote(id_token))
    if claims.get("aud") != client_id:
        raise ValueError("The Google token was issued for another application.")
    if str(claims.get("email_verified")).lower() not in ("true", "1"):
        raise ValueError("The Google email address is not verified.")
    if float(claims.get("exp") or 0) < time.time():
        raise ValueError("The Google token has expired.")
    return {
        "email": claims.get("email", ""),
        "name": claims.get("name", "") or claims.get("given_name", ""),
        "picture": claims.get("picture", ""),
        "sub": claims.get("sub", ""),
    }


def seed_account_if_needed() -> None:
    from .config import SEED_EMAIL, SEED_PASSWORD

    count = db.one("SELECT COUNT(*) AS n FROM users")
    if not count or count["n"] or not (SEED_EMAIL and SEED_PASSWORD):
        return
    if password_problem(SEED_PASSWORD):
        return
    create_user(SEED_EMAIL, os.environ.get("NEON_SEED_NAME", "Studio Owner"), SEED_PASSWORD)
