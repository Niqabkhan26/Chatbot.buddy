"""Settings and available-models API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app import db, llm
from app.auth import require_auth
from app.config import DEFAULT_SYSTEM_PROMPT, MAX_SYSTEM_PROMPT_CHARS

router = APIRouter(
    prefix="/api",
    tags=["settings"],
    dependencies=[Depends(require_auth)],
)


class UpdateSettingsRequest(BaseModel):
    system_prompt: str | None = Field(default=None, min_length=1, max_length=MAX_SYSTEM_PROMPT_CHARS)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)


@router.get("/settings")
def get_settings() -> dict[str, object]:
    """Return current Buddy settings plus the default system prompt."""
    return {
        "settings": db.get_app_settings(),
        "default_system_prompt": DEFAULT_SYSTEM_PROMPT,
    }


@router.put("/settings")
def update_settings(payload: UpdateSettingsRequest) -> dict[str, object]:
    """Update system prompt, active model, or temperature."""
    updated = db.update_app_settings(
        system_prompt=payload.system_prompt,
        model=payload.model,
        temperature=payload.temperature,
    )
    return {"settings": updated}


@router.get("/models")
async def get_models() -> dict[str, list[str]]:
    """Return available models from the configured provider."""
    models = await llm.list_available_models()
    return {"models": models}
