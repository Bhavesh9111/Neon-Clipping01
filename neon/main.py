"""Application entry point: `python -m neon.main`."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth, db, jobs
from .api import health, router
from .config import HOST, PORT, settings

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.connect()
    jobs.mark_interrupted()
    auth.seed_account_if_needed()
    if settings.creating_secret:
        print("[NEON] NEON_SECRET_KEY is not set. A temporary key is in use; sessions reset when the server restarts.")
    Path(WEB_DIR).exists() or print(f"[NEON] Warning: web folder not found at {WEB_DIR}")
    yield


app = FastAPI(title="Neon Clipping", version="2.0.0", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
app.include_router(router)

if WEB_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIR)), name="assets")


@app.get("/")
def index():
    page = WEB_DIR / "index.html"
    if not page.exists():
        return JSONResponse({"error": "web/index.html is missing"}, status_code=500)
    return FileResponse(page, media_type="text/html")


@app.get("/{path:path}")
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    page = WEB_DIR / "index.html"
    return FileResponse(page, media_type="text/html")


def run() -> None:
    import uvicorn

    # proxy_headers keeps the real scheme/host behind a reverse proxy, so the
    # Google callback address and the secure-cookie flag stay correct in production.
    uvicorn.run(
        "neon.main:app",
        host=HOST,
        port=PORT,
        log_level=os.environ.get("NEON_LOG_LEVEL", "info"),
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    run()
