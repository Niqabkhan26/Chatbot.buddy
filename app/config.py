"""Application configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

_dotenv_path = BASE_DIR / ".env"
_alt_env_path = BASE_DIR / "env"
if _dotenv_path.exists():
    load_dotenv(_dotenv_path, override=False)
elif _alt_env_path.exists():
    load_dotenv(_alt_env_path, override=False)

# --- Streamlit Secrets ko bhi parho ---
try:
    import streamlit as st
    _SECRETS = dict(st.secrets) if hasattr(st, "secrets") else {}
except Exception:
    _SECRETS = {}

def _get_env(name: str, default: str = "") -> str:
    # 1. pehle system env, 2. phir Streamlit Secrets
    val = os.getenv(name)
    if val:
        return val.strip()
    if name in _SECRETS:
        return str(_SECRETS.get(name, "")).strip()
    return default

DEFAULT_SYSTEM_PROMPT = (
    "You are Buddy, a knowledgeable, honest and friendly assistant. "
    "Answer any topic: coding, study, writing, math, business, health, daily life. "
    "Think step by step on hard problems. Give clear, accurate answers: short for "
    "simple questions, detailed for complex ones. Reply in the language the user "
    "writes in (English, Urdu, Roman Urdu). If unsure, say so instead of guessing. "
    "Ask a clarifying question when a request is ambiguous."
)

DEFAULT_BASE_URL = "https://api.groq.com/openai/v1/"
DEFAULT_MODEL_NAME = "llama-3.3-70b-versatile"

MAX_MESSAGE_CHARS = 32_000
MAX_SYSTEM_PROMPT_CHARS = 8_000
MAX_TITLE_CHARS = 120
MAX_SEARCH_QUERY_CHARS = 200
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_FILE_CHARS = 24_000
MAX_MEMORY_CHARS = 500
MAX_MEMORIES_IN_PROMPT = 40
HISTORY_RECENT_MESSAGES = 14
HISTORY_CHAR_THRESHOLD = 18_000

logger = logging.getLogger("buddy.config")

@dataclass(frozen=True)
class Settings:
    api_key: str
    provider_base_url: str
    model_name: str
    app_password: str
    secret_key: str
    database_path: Path
    uploads_dir: Path
    cookie_secure: bool
    tavily_api_key: str = ""
    session_ttl_seconds: int = 60 * 60 * 24 * 14

def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}

def load_settings() -> Settings:
    api_key = (
        _get_env("GROQ_API_KEY")
        or _get_env("OPENAI_API_KEY")
        or _get_env("API_KEY")
        or ""
    ).strip()
    provider_base_url = (
        _get_env("PROVIDER_BASE_URL") or DEFAULT_BASE_URL
    ).strip()
    model_name = (_get_env("MODEL_NAME") or DEFAULT_MODEL_NAME).strip()
    app_password = _get_env("APP_PASSWORD").strip()
    secret_key = _get_env("SECRET_KEY").strip()

    db_raw = _get_env("DATABASE_PATH", str(BASE_DIR / "buddy.db")).strip()
    database_path = Path(db_raw)
    if not database_path.is_absolute():
        database_path = (BASE_DIR / database_path).resolve()

    uploads_raw = _get_env("UPLOADS_DIR", str(BASE_DIR / "data" / "uploads")).strip()
    uploads_dir = Path(uploads_raw)
    if not uploads_dir.is_absolute():
        uploads_dir = (BASE_DIR / uploads_dir).resolve()

    cookie_secure = _parse_bool(_get_env("COOKIE_SECURE"), default=False)
    tavily_api_key = _get_env("TAVILY_API_KEY").strip()

    missing = [
        name
        for name, val in [
            ("GROQ_API_KEY", api_key),
            ("APP_PASSWORD", app_password),
            ("SECRET_KEY", secret_key),
        ]
        if not val
    ]
    if missing:
        logger.warning("Missing required environment variables: %s", ", ".join(missing))

    return Settings(
        api_key=api_key,
        provider_base_url=provider_base_url,
        model_name=model_name,
        app_password=app_password,
        secret_key=secret_key,
        database_path=database_path,
        uploads_dir=uploads_dir,
        cookie_secure=cookie_secure,
        tavily_api_key=tavily_api_key,
    )

settings = load_settings()
