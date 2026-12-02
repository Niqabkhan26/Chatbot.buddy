"""Long-term memory CRUD API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app import db
from app.auth import require_auth
from app.config import MAX_MEMORY_CHARS

router = APIRouter(
    prefix="/api/memories",
    tags=["memories"],
    dependencies=[Depends(require_auth)],
)


class MemoryCreateRequest(BaseModel):
    fact: str = Field(..., min_length=1, max_length=MAX_MEMORY_CHARS)
    category: str = Field(default="general", min_length=1, max_length=40)


class MemoryUpdateRequest(BaseModel):
    fact: str = Field(..., min_length=1, max_length=MAX_MEMORY_CHARS)
    category: str | None = Field(default=None, min_length=1, max_length=40)


@router.get("")
def list_memories() -> dict[str, list]:
    """Return all saved long-term memories."""
    return {"memories": db.list_memories()}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_memory(payload: MemoryCreateRequest) -> dict[str, object]:
    """Create a long-term memory fact."""
    clean = payload.fact.strip()
    if not clean:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Memory fact cannot be empty.")
    memory = db.add_memory(fact=clean, category=payload.category)
    return {"memory": memory}


@router.put("/{memory_id}")
def update_memory(memory_id: int, payload: MemoryUpdateRequest) -> dict[str, object]:
    """Edit an existing memory fact."""
    clean = payload.fact.strip()
    if not clean:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Memory fact cannot be empty.")
    updated = db.update_memory(memory_id=memory_id, fact=clean, category=payload.category)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found.")
    return {"memory": updated}


@router.delete("/{memory_id}")
def delete_memory(memory_id: int) -> dict[str, bool]:
    """Delete a memory fact."""
    deleted = db.delete_memory(memory_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found.")
    return {"deleted": True}
