"""Shared isolated test environment setup (temporary SQLite DB and uploads dir)."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from app import auth, config, db, files, llm, main, tools
from app.routes import auth as auth_routes


def create_isolated_env() -> tuple[Path, config.Settings]:
    """Configure an isolated temporary DB, uploads directory, and test secrets."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="buddy_unittest_"))
    uploads_dir = tmp_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    test_settings = config.Settings(
        api_key="test-fake-gemini-key-1234",
        provider_base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        model_name="gemini-3.5-flash-lite",
        app_password="unit-test-password",
        secret_key="unit-test-hmac-secret-key",
        database_path=tmp_dir / "test_buddy.db",
        uploads_dir=uploads_dir,
        cookie_secure=False,
        tavily_api_key="",
    )

    os.environ["DATABASE_PATH"] = str(test_settings.database_path)
    os.environ["UPLOADS_DIR"] = str(test_settings.uploads_dir)

    config.settings = test_settings
    auth.settings = test_settings
    auth_routes.settings = test_settings
    db.settings = test_settings
    files.settings = test_settings
    llm.settings = test_settings
    tools.settings = test_settings
    main.app_settings = test_settings

    auth.login_rate_limiter._attempts.clear()
    llm._cached_client = None
    llm._cached_client_key = None
    llm._models_cache = None

    db.init_db()
    return tmp_dir, test_settings


def cleanup_isolated_env(tmp_dir: Path) -> None:
    """Remove temporary test directory safely."""
    shutil.rmtree(tmp_dir, ignore_errors=True)
