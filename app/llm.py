"""OpenAI-compatible LLM client, streaming, conversation summarization, and auto-titling."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, AsyncIterator
from urllib.parse import urlparse

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    RateLimitError,
)

from app import db, files, tools
from app.config import (
    HISTORY_CHAR_THRESHOLD,
    HISTORY_RECENT_MESSAGES,
    MAX_MEMORIES_IN_PROMPT,
    settings,
)

logger = logging.getLogger("buddy.llm")

KNOWN_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-argon",
    "gemini-4-carbon",
]

MODEL_CACHE_TTL_SECONDS = 300.0
_cached_client: AsyncOpenAI | None = None
_cached_client_key: tuple[str, str] | None = None
_models_cache: tuple[float, list[str]] | None = None


def _get_client() -> AsyncOpenAI:
    global _cached_client, _cached_client_key
    if not settings.api_key:
        raise ValueError("API key is not configured on the server.")
    if "aistudio.google.com" in settings.provider_base_url:
        raise ValueError(
            "PROVIDER_BASE_URL in .env points to the AI Studio webpage instead of the API. "
            "Set PROVIDER_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/ and restart."
        )
    parsed = urlparse(settings.provider_base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            "PROVIDER_BASE_URL in .env is not a valid http(s) URL (check for typos before '://'). "
            "Set PROVIDER_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/ and restart."
        )
    key = (settings.api_key, settings.provider_base_url)
    if _cached_client is None or _cached_client_key != key:
        # max_retries=0 avoids 30s+ silent stalls on 429/503; UI provides instant Retry.
        _cached_client = AsyncOpenAI(
            api_key=settings.api_key,
            base_url=settings.provider_base_url,
            timeout=90.0,
            max_retries=0,
        )
        _cached_client_key = key
    return _cached_client


def _friendly_error(exc: Exception) -> tuple[str, str]:
    """Map provider exceptions to safe, friendly (code, message) pairs."""
    if isinstance(exc, ValueError):
        return ("config_error", str(exc))
    if isinstance(exc, AuthenticationError):
        return ("auth_error", "Provider rejected the API key. Check your server configuration.")
    if isinstance(exc, RateLimitError):
        return ("rate_limit", "The AI provider is rate-limiting requests right now. Please wait a moment and retry.")
    if isinstance(exc, APITimeoutError):
        return ("timeout", "The AI provider took too long to respond. Please try again.")
    if isinstance(exc, APIConnectionError):
        return ("network_error", "Could not reach the AI provider. Check your internet connection and provider URL.")
    if isinstance(exc, APIError):
        status_code = getattr(exc, "status_code", None)
        body_text = str(getattr(exc, "body", "") or "").lower()
        if status_code == 429:
            return ("rate_limit", "The AI provider is rate-limiting requests right now. Please wait a moment and retry.")
        if status_code == 503:
            return (
                "provider_busy",
                "The selected model is temporarily busy (503). Retry in a moment or switch to another model in Settings (e.g. gemini-3.5-flash-lite).",
            )
        if status_code == 400 and "api key" in body_text:
            return ("auth_error", "Provider rejected the API key. Check GEMINI_API_KEY in your .env file.")
        if status_code == 404:
            return ("config_error", "Provider endpoint or model was not found (404). Check PROVIDER_BASE_URL and MODEL_NAME.")
        return ("provider_error", f"AI provider returned an error ({status_code or 'unknown'}). Please try again.")
    return ("unknown_error", "Something went wrong while generating a reply. Please try again.")


async def list_available_models() -> list[str]:
    """Query the configured provider's /models endpoint with a 5-minute cache."""
    global _models_cache
    now = time.monotonic()
    if _models_cache is not None and (now - _models_cache[0]) < MODEL_CACHE_TTL_SECONDS:
        return list(_models_cache[1])

    seen: list[str] = []

    def _add(model_id: str) -> None:
        clean = model_id.strip()
        if clean.startswith("models/"):
            clean = clean[len("models/"):]
        if clean and clean not in seen:
            seen.append(clean)

    _add(settings.model_name)

    try:
        client = _get_client()
        resp = await client.models.list()
        for item in getattr(resp, "data", []) or []:
            mid = getattr(item, "id", "")
            if mid and "embedding" not in mid.lower() and "imagen" not in mid.lower():
                _add(mid)
    except Exception as exc:
        logger.info("Could not fetch live model list from provider: %s", type(exc).__name__)

    if "generativelanguage.googleapis.com" in settings.provider_base_url:
        for fallback in KNOWN_GEMINI_MODELS:
            _add(fallback)

    _models_cache = (now, seen)
    return list(seen)


async def _summarize_turns(
    existing_summary: str,
    turns: list[dict[str, Any]],
    model: str,
) -> str | None:
    """Compress older conversation turns into a concise rolling summary."""
    transcript_lines = []
    for msg in turns:
        label = "User" if msg["role"] == "user" else "Assistant"
        snippet = msg["content"][:1500]
        att_notes = [a["filename"] for a in msg.get("attachments", [])]
        if att_notes:
            snippet += f" [Attachments: {', '.join(att_notes)}]"
        transcript_lines.append(f"{label}: {snippet}")
    transcript = "\n".join(transcript_lines)

    prompt = (
        "Summarize the conversation so far in concise bullet points, preserving key facts, "
        "user preferences, decisions, code/file context, and open questions. "
        "Keep it under 250 words and write in plain factual language."
    )
    user_payload = ""
    if existing_summary:
        user_payload += f"Previous summary:\n{existing_summary}\n\n"
    user_payload += f"Newer turns to fold in:\n{transcript}"

    try:
        client = _get_client()
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": user_payload},
            ],
            temperature=0.2,
            max_tokens=400,
        )
        text = (response.choices[0].message.content or "").strip()
        return text or None
    except Exception as exc:
        logger.warning("Conversation summarization skipped (%s)", type(exc).__name__)
        return None


def _format_user_message_content(msg: dict[str, Any]) -> str | list[dict[str, Any]]:
    """Build text or multimodal content blocks for a message with attachments."""
    text = msg["content"] or ""
    attachments = msg.get("attachments") or []
    file_sections: list[str] = []
    image_parts: list[dict[str, Any]] = []

    for att in attachments:
        if att["kind"] == "file" and att.get("extracted_text"):
            file_sections.append(
                f"[Attached file: {att['filename']}]\n{att['extracted_text']}\n[End of {att['filename']}]"
            )
        elif att["kind"] == "image" and att.get("storage_name"):
            data_url = files.image_to_data_url(att["storage_name"], att["mime_type"])
            if data_url:
                image_parts.append({"type": "image_url", "image_url": {"url": data_url}})

    combined_text = text
    if file_sections:
        prefix = f"{combined_text}\n\n" if combined_text else ""
        combined_text = prefix + "\n\n".join(file_sections)

    if image_parts:
        parts: list[dict[str, Any]] = []
        if combined_text:
            parts.append({"type": "text", "text": combined_text})
        parts.extend(image_parts)
        return parts

    return combined_text


async def build_conversation_messages(
    chat: dict[str, Any],
    all_messages: list[dict[str, Any]],
    system_prompt: str,
    model: str,
) -> list[dict[str, Any]]:
    """Build the messages payload with memories, attachments, and history summarization."""
    summary = chat.get("summary") or ""
    summary_upto_id = int(chat.get("summary_upto_id") or 0)

    # Messages not yet folded into summary.
    active_messages = [m for m in all_messages if m["id"] > summary_upto_id]
    total_chars = sum(len(m["content"]) for m in active_messages)

    if len(active_messages) > HISTORY_RECENT_MESSAGES or total_chars > HISTORY_CHAR_THRESHOLD:
        keep_count = min(HISTORY_RECENT_MESSAGES, len(active_messages))
        kept: list[dict[str, Any]] = []
        kept_chars = 0
        for msg in reversed(active_messages):
            msg_len = len(msg["content"])
            if len(kept) >= 4 and (len(kept) >= keep_count or kept_chars + msg_len > HISTORY_CHAR_THRESHOLD):
                break
            kept.append(msg)
            kept_chars += msg_len
        kept.reverse()

        older = active_messages[: len(active_messages) - len(kept)]
        if older:
            new_summary = await _summarize_turns(summary, older, model)
            if new_summary:
                summary = new_summary
                summary_upto_id = older[-1]["id"]
                db.update_chat_summary(chat["id"], summary, summary_upto_id)
            active_messages = kept

    system_content = system_prompt.strip()

    memories = db.list_memories()[:MAX_MEMORIES_IN_PROMPT]
    if memories:
        mem_lines = "\n".join(f"- [{m['category']}] {m['fact']}" for m in memories)
        system_content += f"\n\n[Long-term memory about the user:\n{mem_lines}]"

    if summary:
        system_content += f"\n\n[Summary of earlier conversation:\n{summary}]"

    payload: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
    for msg in active_messages:
        if msg["role"] == "user":
            payload.append({"role": "user", "content": _format_user_message_content(msg)})
        else:
            payload.append({"role": "assistant", "content": msg["content"]})
    return payload


RATE_LIMIT_BACKOFF_SECONDS = 1.5
RATE_LIMIT_MAX_BACKOFF_SECONDS = 4.0


def _retry_delay_seconds(exc: Exception) -> float:
    """Compute a bounded backoff delay from Retry-After header or default."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers:
        raw_retry = headers.get("retry-after") or headers.get("Retry-After")
        if raw_retry:
            try:
                parsed = float(raw_retry)
                return max(0.5, min(RATE_LIMIT_MAX_BACKOFF_SECONDS, parsed))
            except ValueError:
                pass
    return RATE_LIMIT_BACKOFF_SECONDS


async def _create_completion_with_retry(
    client: AsyncOpenAI,
    req_kwargs: dict[str, Any],
) -> Any:
    """Call chat.completions.create with one retry + backoff on 429 rate limits."""
    try:
        return await client.chat.completions.create(**req_kwargs)
    except RateLimitError as exc:
        delay = _retry_delay_seconds(exc)
        logger.warning("Provider rate limited (429); retrying once after %.1fs", delay)
        await asyncio.sleep(delay)
        return await client.chat.completions.create(**req_kwargs)
    except APIError as exc:
        if getattr(exc, "status_code", None) == 429:
            delay = _retry_delay_seconds(exc)
            logger.warning("Provider returned 429; retrying once after %.1fs", delay)
            await asyncio.sleep(delay)
            return await client.chat.completions.create(**req_kwargs)
        raise


async def stream_chat_completion(
    messages: list[dict[str, Any]],
    model: str,
    temperature: float,
    use_web_search: bool = True,
) -> AsyncIterator[tuple[str, Any]]:
    """Stream tokens and handle model-driven tool calls (web search, save_memory)."""
    working_messages: list[dict[str, Any]] = list(messages)
    enabled_tools = tools.get_enabled_tools(use_web_search=use_web_search)
    collected_sources: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    emitted_any = False

    try:
        client = _get_client()
        use_tools_flag = bool(enabled_tools)

        for _round in range(3):
            req_kwargs: dict[str, Any] = {
                "model": model,
                "messages": working_messages,
                "temperature": temperature,
                "stream": True,
            }
            # Allow at most 2 tool rounds, then force a tool-free final synthesis.
            if use_tools_flag and _round < 2:
                req_kwargs["tools"] = enabled_tools
            elif _round == 2 and not emitted_any:
                working_messages.append(
                    {
                        "role": "user",
                        "content": "Now provide your final answer based on the information gathered above (or clearly state what could not be found).",
                    }
                )

            try:
                stream = await _create_completion_with_retry(client, req_kwargs)
            except BadRequestError as exc:
                # Fallback gracefully if a custom model/provider rejects tool definitions.
                body_str = str(getattr(exc, "body", "") or exc).lower()
                if use_tools_flag and ("tool" in body_str or "function" in body_str):
                    logger.info("Provider rejected tools parameter, retrying without tools.")
                    use_tools_flag = False
                    req_kwargs.pop("tools", None)
                    stream = await _create_completion_with_retry(client, req_kwargs)
                else:
                    raise

            round_text_parts: list[str] = []
            tool_calls_map: dict[int, dict[str, Any]] = {}

            async for chunk in stream:
                if not getattr(chunk, "choices", None):
                    continue
                delta = chunk.choices[0].delta

                text = getattr(delta, "content", None)
                if text:
                    emitted_any = True
                    round_text_parts.append(text)
                    yield ("delta", text)

                delta_tools = getattr(delta, "tool_calls", None)
                if delta_tools:
                    for tc in delta_tools:
                        raw_idx = getattr(tc, "index", None)
                        tc_id = getattr(tc, "id", None)
                        if raw_idx is not None:
                            idx = int(raw_idx)
                        elif tc_id and all(v.get("id") != tc_id for v in tool_calls_map.values()):
                            idx = len(tool_calls_map)
                        elif tc_id:
                            idx = next(k for k, v in tool_calls_map.items() if v.get("id") == tc_id)
                        else:
                            idx = max(tool_calls_map.keys(), default=0)

                        entry = tool_calls_map.setdefault(
                            idx,
                            {"id": "", "name": "", "arguments": "", "extra_content": None},
                        )
                        if tc_id:
                            entry["id"] = tc_id
                        extra_content = getattr(tc, "extra_content", None)
                        if extra_content is None and getattr(tc, "model_extra", None):
                            extra_content = tc.model_extra.get("extra_content")
                        if extra_content is not None:
                            entry["extra_content"] = extra_content
                        fn = getattr(tc, "function", None)
                        if fn:
                            if getattr(fn, "name", None):
                                entry["name"] += fn.name
                            if getattr(fn, "arguments", None):
                                entry["arguments"] += fn.arguments

            if not tool_calls_map:
                break

            ordered_calls = [tool_calls_map[k] for k in sorted(tool_calls_map)]
            tool_names = {c["name"] for c in ordered_calls}
            if "web_search" in tool_names:
                yield ("status", "Searching the web...")
            elif "save_memory" in tool_names:
                yield ("status", "Saving to memory...")

            assistant_tool_calls = []
            for idx, call in enumerate(ordered_calls):
                call_id = call["id"] or f"call_{_round}_{idx}"
                tc_payload: dict[str, Any] = {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": call["name"],
                        "arguments": call["arguments"] or "{}",
                    },
                }
                if call.get("extra_content") is not None:
                    tc_payload["extra_content"] = call["extra_content"]
                assistant_tool_calls.append(tc_payload)
            working_messages.append(
                {
                    "role": "assistant",
                    "content": "".join(round_text_parts) or None,
                    "tool_calls": assistant_tool_calls,
                }
            )

            for call_meta in assistant_tool_calls:
                result = await tools.execute_tool_call(
                    call_meta["function"]["name"],
                    call_meta["function"]["arguments"],
                )
                for src in result.get("sources", []):
                    url = src.get("url", "")
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        collected_sources.append(src)
                if result.get("memory"):
                    yield ("memory_saved", result["memory"])

                working_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_meta["id"],
                        "content": result["output"],
                    }
                )

        if not emitted_any:
            yield ("error", {"code": "empty_reply", "message": "The model returned an empty reply. Please retry."})
            return

        if collected_sources:
            yield ("sources", collected_sources)
        yield ("done", None)
    except Exception as exc:
        code, message = _friendly_error(exc)
        logger.warning("LLM stream failed (%s: %s)", code, type(exc).__name__)
        yield ("error", {"code": code, "message": message})


async def generate_chat_title(
    user_message: str,
    assistant_reply: str,
    model: str,
) -> str:
    """Generate a short chat title from the first exchange, with deterministic fallback."""
    fallback = re.sub(r"\s+", " ", user_message.strip())[:48]
    if len(user_message.strip()) > 48:
        fallback = fallback.rsplit(" ", 1)[0].rstrip(".,:;!?") + "…"
    fallback = fallback or "New Chat"

    try:
        client = _get_client()
        req_kwargs: dict[str, Any] = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Generate a concise 3 to 6 word title for this chat based on the user's "
                        "first message. Reply with ONLY the title—no quotes, no markdown, no trailing period. "
                        "Match the user's language."
                    ),
                },
                {
                    "role": "user",
                    "content": f"User: {user_message[:600]}\nAssistant: {assistant_reply[:400]}",
                },
            ],
            "temperature": 0.3,
            "max_tokens": 30,
            "timeout": 6.0,
        }
        if "generativelanguage.googleapis.com" in settings.provider_base_url:
            req_kwargs["reasoning_effort"] = "minimal"
        resp = await client.chat.completions.create(**req_kwargs)
        raw = (resp.choices[0].message.content or "").strip()
        cleaned = re.sub(r'^["\'`#*]+|["\'`.#*]+$', "", raw).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)[:80]
        return cleaned or fallback
    except Exception as exc:
        logger.info("Auto-title fallback used (%s)", type(exc).__name__)
        return fallback
