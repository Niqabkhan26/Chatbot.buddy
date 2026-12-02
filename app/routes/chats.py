"""Chat CRUD and search API endpoints."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app import db
from app.auth import require_auth
from app.config import MAX_SEARCH_QUERY_CHARS, MAX_TITLE_CHARS

router = APIRouter(
    prefix="/api/chats",
    tags=["chats"],
    dependencies=[Depends(require_auth)],
)


class CreateChatRequest(BaseModel):
    title: str = Field(default="New Chat", min_length=1, max_length=MAX_TITLE_CHARS)


class RenameChatRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=MAX_TITLE_CHARS)


@router.get("")
def list_chats(q: str | None = Query(default=None, max_length=MAX_SEARCH_QUERY_CHARS)) -> dict[str, list]:
    """List chats ordered by latest activity, optionally filtered by search query."""
    return {"chats": db.list_chats(search=q)}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_chat(payload: CreateChatRequest | None = None) -> dict[str, object]:
    """Create a new empty chat."""
    title = payload.title if payload else "New Chat"
    chat = db.create_chat(title=title)
    return {"chat": chat}


@router.get("/{chat_id}")
def get_chat(chat_id: str) -> dict[str, object]:
    """Fetch a chat and all of its messages."""
    chat = db.get_chat(chat_id)
    if not chat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")
    messages = db.list_messages(chat_id)
    return {"chat": chat, "messages": messages}


@router.patch("/{chat_id}")
def rename_chat(chat_id: str, payload: RenameChatRequest) -> dict[str, object]:
    """Rename an existing chat."""
    clean = payload.title.strip()
    if not clean:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Title cannot be empty.")
    updated = db.rename_chat(chat_id, clean)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")
    return {"chat": updated}


@router.delete("/{chat_id}")
def delete_chat(chat_id: str) -> dict[str, bool]:
    """Delete a chat and all of its messages."""
    deleted = db.delete_chat(chat_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")
    return {"deleted": True}


@router.get("/{chat_id}/export")
def export_chat_markdown(
    chat_id: str,
    format: str = Query(default="md", pattern="^(md)$"),
) -> Response:
    """Download a chat transcript as a clean Markdown file."""
    chat = db.get_chat(chat_id)
    if not chat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")
    messages = db.list_messages(chat_id)

    lines: list[str] = [f"# {chat['title']}", ""]
    for msg in messages:
        speaker = "You" if msg["role"] == "user" else "Buddy"
        lines.append(f"## {speaker}")
        if msg.get("attachments"):
            att_labels = [f"- Attachment: `{a['filename']}` ({a['kind']})" for a in msg["attachments"]]
            lines.extend(att_labels)
            lines.append("")
        lines.append(msg["content"])
        if msg.get("sources"):
            lines.append("")
            lines.append("**Sources:**")
            for src in msg["sources"]:
                lines.append(f"- [{src.get('title', src.get('url'))}]({src.get('url')})")
        lines.extend(["", "---", ""])

    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", chat["title"]).strip("-") or "buddy-chat"
    filename = f"{safe_slug[:60]}.md"
    return Response(
        content="\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
