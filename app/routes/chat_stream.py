"""SSE chat streaming, regenerate, and edit-last-message endpoints."""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app import db, llm
from app.auth import require_auth
from app.config import MAX_MESSAGE_CHARS

router = APIRouter(
    prefix="/api/chats",
    tags=["chat-stream"],
    dependencies=[Depends(require_auth)],
)


class StreamMessageRequest(BaseModel):
    content: str = Field(default="", max_length=MAX_MESSAGE_CHARS)
    attachment_ids: list[str] = Field(default_factory=list, max_length=6)
    use_web_search: bool = True
    retry_last: bool = False


class EditLastRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=MAX_MESSAGE_CHARS)
    use_web_search: bool = True


def _sse_event(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_assistant_response(
    chat_id: str,
    user_message_record: dict[str, Any],
    request: Request,
    should_autotitle: bool,
    use_web_search: bool = True,
) -> StreamingResponse:
    """Shared SSE generator for new turns, regenerate, and edit-last-message."""

    async def event_generator() -> AsyncIterator[str]:
        chat = db.get_chat(chat_id)
        if not chat:
            yield _sse_event("error", {"code": "not_found", "message": "Chat not found."})
            return

        app_settings = db.get_app_settings()
        model = app_settings["model"]
        temperature = float(app_settings["temperature"])
        system_prompt = app_settings["system_prompt"]

        yield _sse_event(
            "meta",
            {
                "chat_id": chat_id,
                "user_message": user_message_record,
                "model": model,
            },
        )

        all_messages = db.list_messages(chat_id, include_extracted=True)
        payload = await llm.build_conversation_messages(
            chat=chat,
            all_messages=all_messages,
            system_prompt=system_prompt,
            model=model,
        )

        chunks: list[str] = []
        collected_sources: list[dict[str, Any]] = []
        aborted = False
        had_error = False

        try:
            async for kind, data in llm.stream_chat_completion(
                payload,
                model=model,
                temperature=temperature,
                use_web_search=use_web_search,
            ):
                if await request.is_disconnected():
                    aborted = True
                    break
                if kind == "delta":
                    chunks.append(data)
                    yield _sse_event("delta", {"text": data})
                elif kind == "status":
                    yield _sse_event("status", {"message": data})
                elif kind == "memory_saved":
                    yield _sse_event("memory_saved", {"memory": data})
                elif kind == "sources":
                    collected_sources = data
                    yield _sse_event("sources", {"sources": data})
                elif kind == "error":
                    had_error = True
                    yield _sse_event("error", data)
                    return
                elif kind == "done":
                    break
        except asyncio.CancelledError:
            aborted = True

        full_text = "".join(chunks).strip()
        if aborted:
            if full_text:
                db.add_message(chat_id, "assistant", full_text, sources=collected_sources)
            return

        if had_error:
            return

        if not full_text:
            yield _sse_event(
                "error",
                {"code": "empty_reply", "message": "The model returned an empty reply. Please retry."},
            )
            return

        assistant_msg = db.add_message(
            chat_id,
            "assistant",
            full_text,
            sources=collected_sources,
        )

        if should_autotitle:
            new_title = await llm.generate_chat_title(
                user_message=user_message_record["content"],
                assistant_reply=full_text,
                model=model,
            )
            db.rename_chat(chat_id, new_title)
            yield _sse_event("title", {"title": new_title})

        yield _sse_event("done", {"assistant_message": assistant_msg})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{chat_id}/stream")
async def stream_message(
    chat_id: str,
    payload: StreamMessageRequest,
    request: Request,
) -> StreamingResponse:
    """Append a user message (or reuse failed last turn on retry) and stream reply."""
    chat = db.get_chat(chat_id)
    if not chat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")

    clean_content = payload.content.strip()
    if not clean_content and not payload.attachment_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Message cannot be empty.",
        )
    if not clean_content:
        clean_content = "Please analyze the attached file(s)."

    existing = db.list_messages(chat_id)
    if (
        payload.retry_last
        and existing
        and existing[-1]["role"] == "user"
        and existing[-1]["content"].strip() == clean_content
    ):
        user_msg = existing[-1]
        is_first_turn = len(existing) == 1 and chat["title"] == "New Chat"
    else:
        user_msg = db.add_message(
            chat_id,
            "user",
            clean_content,
            attachment_ids=payload.attachment_ids,
        )
        is_first_turn = len(existing) == 0 and chat["title"] == "New Chat"

    return _stream_assistant_response(
        chat_id=chat_id,
        user_message_record=user_msg,
        request=request,
        should_autotitle=is_first_turn,
        use_web_search=payload.use_web_search,
    )


@router.post("/{chat_id}/regenerate")
async def regenerate_last_reply(chat_id: str, request: Request) -> StreamingResponse:
    """Remove the last assistant reply (if any) and re-stream from the last user turn."""
    chat = db.get_chat(chat_id)
    if not chat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")

    messages = db.list_messages(chat_id)
    if not messages:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No messages to regenerate.")

    if messages[-1]["role"] == "assistant":
        db.delete_messages_after(chat_id, messages[-1]["id"], inclusive=True)
        messages = db.list_messages(chat_id)

    if not messages or messages[-1]["role"] != "user":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No user message found to regenerate from.",
        )

    is_first_turn = len(messages) == 1 and chat["title"] == "New Chat"
    return _stream_assistant_response(
        chat_id=chat_id,
        user_message_record=messages[-1],
        request=request,
        should_autotitle=is_first_turn,
    )


@router.post("/{chat_id}/edit-last")
async def edit_last_user_message(
    chat_id: str,
    payload: EditLastRequest,
    request: Request,
) -> StreamingResponse:
    """Edit the last user message, drop subsequent replies, and stream a new response."""
    chat = db.get_chat(chat_id)
    if not chat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat not found.")

    clean_content = payload.content.strip()
    if not clean_content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Message cannot be empty.",
        )

    last_user = db.get_last_message(chat_id, role="user")
    if not last_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No user message found to edit.",
        )

    updated = db.update_message_content(chat_id, last_user["id"], clean_content)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")

    db.delete_messages_after(chat_id, last_user["id"], inclusive=False)
    remaining = db.list_messages(chat_id)
    is_first_turn = len(remaining) == 1 and chat["title"] == "New Chat"

    return _stream_assistant_response(
        chat_id=chat_id,
        user_message_record=updated,
        request=request,
        should_autotitle=is_first_turn,
        use_web_search=payload.use_web_search,
    )
