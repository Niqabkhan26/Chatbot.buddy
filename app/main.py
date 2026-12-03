"""FastAPI application entrypoint for Buddy."""

from __future__ import annotations

import logging
import os
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.config import settings as app_settings
from app.routes import auth, chat_stream, chats, memories, settings, uploads

class SensitiveDataFilter(logging.Filter):
    """Redact configured secrets and auth tokens from log records."""

    _BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
    _COOKIE_RE = re.compile(r"(buddy_session=)[^;\s]+")

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        secrets_to_mask = [
            app_settings.api_key,
            app_settings.app_password,
            app_settings.secret_key,
            app_settings.tavily_api_key,
        ]
        for secret in secrets_to_mask:
            if secret and len(secret) >= 4 and secret in msg:
                msg = msg.replace(secret, "***REDACTED***")
        msg = self._BEARER_RE.sub(r"\1***REDACTED***", msg)
        msg = self._COOKIE_RE.sub(r"\1***REDACTED***", msg)
        record.msg = msg
        record.args = ()
        return True

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
for _handler in logging.getLogger().handlers:
    _handler.addFilter(SensitiveDataFilter())
# Prevent httpx/openai from logging full request headers or sensitive URLs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("httpcore2").setLevel(logging.WARNING)
logging.getLogger("openai").setLevel(logging.WARNING)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite schema and default settings on startup."""
    db.init_db()
    yield

app = FastAPI(title="Buddy AI Assistant", lifespan=lifespan)

app.include_router(auth.router)
app.include_router(chats.router)
app.include_router(chat_stream.router)
app.include_router(settings.router)
app.include_router(uploads.router)
app.include_router(memories.router)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/api/health")
def health_check() -> dict[str, str]:
    """Unauthenticated health endpoint for uptime checks."""
    return {"status": "ok"}

@app.get("/manifest.json")
def serve_manifest() -> FileResponse:
    """Serve the Web App Manifest from root scope."""
    return FileResponse(
        STATIC_DIR / "manifest.json",
        media_type="application/manifest+json",
    )

@app.get("/sw.js")
def serve_service_worker() -> FileResponse:
    """Serve the Service Worker at root scope without stale caching."""
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )

@app.get("/favicon.ico")
def serve_favicon() -> FileResponse:
    """Serve the app favicon."""
    return FileResponse(STATIC_DIR / "icons" / "icon-32.png", media_type="image/png")

@app.get("/")
def serve_index() -> FileResponse:
    """Serve the single-page web frontend."""
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )
