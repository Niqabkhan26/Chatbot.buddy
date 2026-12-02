"""SQLite persistence for chats, messages, attachments, memories, and settings."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import DEFAULT_SYSTEM_PROMPT, MAX_MEMORY_CHARS, settings


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with foreign keys enabled."""
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.database_path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create database tables, apply lightweight migrations, and seed default settings."""
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                summary_upto_id INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                sources_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_messages_chat_id
                ON messages(chat_id, id);

            CREATE TABLE IF NOT EXISTS attachments (
                id TEXT PRIMARY KEY,
                chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
                message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('image', 'file')),
                filename TEXT NOT NULL,
                mime_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                storage_name TEXT NOT NULL DEFAULT '',
                extracted_text TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_attachments_msg_id
                ON attachments(message_id);

            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fact TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'general',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        cols = {row["name"] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
        if "sources_json" not in cols:
            conn.execute("ALTER TABLE messages ADD COLUMN sources_json TEXT NOT NULL DEFAULT '[]'")

        defaults = {
            "system_prompt": DEFAULT_SYSTEM_PROMPT,
            "model": settings.model_name,
            "temperature": "0.7",
        }
        for key, value in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _remove_upload_files(storage_names: list[str]) -> None:
    for name in storage_names:
        if not name:
            continue
        path = Path(settings.uploads_dir) / name
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass


def _serialize_attachment(row: sqlite3.Row, include_extracted: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row["id"],
        "kind": row["kind"],
        "filename": row["filename"],
        "mime_type": row["mime_type"],
        "size_bytes": row["size_bytes"],
        "url": f"/api/uploads/{row['id']}" if row["kind"] == "image" else None,
    }
    if include_extracted:
        data["storage_name"] = row["storage_name"]
        data["extracted_text"] = row["extracted_text"]
    return data


def _format_message_row(
    row: sqlite3.Row,
    attachments_by_msg: dict[int, list[dict[str, Any]]],
) -> dict[str, Any]:
    try:
        sources = json.loads(row["sources_json"] or "[]")
        if not isinstance(sources, list):
            sources = []
    except json.JSONDecodeError:
        sources = []

    return {
        "id": row["id"],
        "chat_id": row["chat_id"],
        "role": row["role"],
        "content": row["content"],
        "sources": sources,
        "attachments": attachments_by_msg.get(row["id"], []),
        "created_at": row["created_at"],
    }


# --- Chats ---

def list_chats(search: str | None = None) -> list[dict[str, Any]]:
    """Return all chats ordered by most recently updated, optionally filtered."""
    with get_conn() as conn:
        if search and search.strip():
            pattern = f"%{_escape_like(search.strip())}%"
            rows = conn.execute(
                """
                SELECT DISTINCT c.id, c.title, c.created_at, c.updated_at
                FROM chats c
                LEFT JOIN messages m ON m.chat_id = c.id
                WHERE c.title LIKE ? ESCAPE '\\'
                   OR m.content LIKE ? ESCAPE '\\'
                ORDER BY c.updated_at DESC
                """,
                (pattern, pattern),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, title, created_at, updated_at
                FROM chats
                ORDER BY updated_at DESC
                """
            ).fetchall()
        return [dict(r) for r in rows]


def create_chat(title: str = "New Chat") -> dict[str, Any]:
    """Create and return a new chat record."""
    chat_id = str(uuid.uuid4())
    now = _utc_now()
    clean_title = (title or "New Chat").strip()[:120] or "New Chat"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO chats (id, title, summary, summary_upto_id, created_at, updated_at)
            VALUES (?, ?, '', 0, ?, ?)
            """,
            (chat_id, clean_title, now, now),
        )
        row = conn.execute(
            "SELECT id, title, summary, summary_upto_id, created_at, updated_at FROM chats WHERE id = ?",
            (chat_id,),
        ).fetchone()
        return dict(row)


def get_chat(chat_id: str) -> dict[str, Any] | None:
    """Fetch a single chat by ID."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, title, summary, summary_upto_id, created_at, updated_at FROM chats WHERE id = ?",
            (chat_id,),
        ).fetchone()
        return _row_to_dict(row)


def rename_chat(chat_id: str, title: str) -> dict[str, Any] | None:
    """Rename a chat and return the updated record."""
    clean_title = title.strip()[:120]
    now = _utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE chats SET title = ?, updated_at = ? WHERE id = ?",
            (clean_title, now, chat_id),
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT id, title, created_at, updated_at FROM chats WHERE id = ?",
            (chat_id,),
        ).fetchone()
        return _row_to_dict(row)


def delete_chat(chat_id: str) -> bool:
    """Delete a chat, all its messages, and any uploaded files."""
    storage_names: list[str] = []
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT storage_name FROM attachments WHERE chat_id = ? AND storage_name != ''",
            (chat_id,),
        ).fetchall()
        storage_names = [r["storage_name"] for r in rows]
        cur = conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        deleted = cur.rowcount > 0
    if deleted and storage_names:
        _remove_upload_files(storage_names)
    return deleted


def update_chat_summary(chat_id: str, summary: str, summary_upto_id: int) -> None:
    """Store rolling conversation summary and watermark message ID."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE chats SET summary = ?, summary_upto_id = ? WHERE id = ?",
            (summary, summary_upto_id, chat_id),
        )


# --- Attachments ---

def create_attachment(
    attachment_id: str,
    kind: str,
    filename: str,
    mime_type: str,
    size_bytes: int,
    storage_name: str = "",
    extracted_text: str = "",
) -> dict[str, Any]:
    """Persist an uploaded image or parsed document prior to message binding."""
    now = _utc_now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO attachments (
                id, chat_id, message_id, kind, filename, mime_type,
                size_bytes, storage_name, extracted_text, created_at
            )
            VALUES (?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attachment_id,
                kind,
                filename[:255],
                mime_type,
                size_bytes,
                storage_name,
                extracted_text,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM attachments WHERE id = ?", (attachment_id,)).fetchone()
        return _serialize_attachment(row, include_extracted=False)


def get_attachment(attachment_id: str) -> dict[str, Any] | None:
    """Fetch a single attachment including storage details."""
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM attachments WHERE id = ?", (attachment_id,)).fetchone()
        if not row:
            return None
        return _serialize_attachment(row, include_extracted=True)


def bind_attachments_to_message(chat_id: str, message_id: int, attachment_ids: list[str]) -> list[dict[str, Any]]:
    """Link uploaded attachments to a chat message."""
    if not attachment_ids:
        return []
    with get_conn() as conn:
        for att_id in attachment_ids:
            conn.execute(
                """
                UPDATE attachments
                SET chat_id = ?, message_id = ?
                WHERE id = ? AND (message_id IS NULL OR chat_id = ?)
                """,
                (chat_id, message_id, att_id, chat_id),
            )
        rows = conn.execute(
            "SELECT * FROM attachments WHERE message_id = ? ORDER BY rowid ASC",
            (message_id,),
        ).fetchall()
        return [_serialize_attachment(r, include_extracted=False) for r in rows]


# --- Messages ---

def list_messages(chat_id: str, include_extracted: bool = False) -> list[dict[str, Any]]:
    """Return messages for a chat in chronological order, including attachments and sources."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, chat_id, role, content, sources_json, created_at
            FROM messages
            WHERE chat_id = ?
            ORDER BY id ASC
            """,
            (chat_id,),
        ).fetchall()

        att_rows = conn.execute(
            """
            SELECT * FROM attachments
            WHERE chat_id = ? AND message_id IS NOT NULL
            ORDER BY rowid ASC
            """,
            (chat_id,),
        ).fetchall()

    attachments_by_msg: dict[int, list[dict[str, Any]]] = {}
    for att in att_rows:
        mid = int(att["message_id"])
        attachments_by_msg.setdefault(mid, []).append(
            _serialize_attachment(att, include_extracted=include_extracted)
        )

    return [_format_message_row(r, attachments_by_msg) for r in rows]


def add_message(
    chat_id: str,
    role: str,
    content: str,
    sources: list[dict[str, Any]] | None = None,
    attachment_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Append a message to a chat, optionally binding attachments and web sources."""
    now = _utc_now()
    sources_json = json.dumps(sources or [], ensure_ascii=False)
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO messages (chat_id, role, content, sources_json, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (chat_id, role, content, sources_json, now),
        )
        msg_id = int(cur.lastrowid)

        if attachment_ids:
            for att_id in attachment_ids:
                conn.execute(
                    """
                    UPDATE attachments
                    SET chat_id = ?, message_id = ?
                    WHERE id = ? AND message_id IS NULL
                    """,
                    (chat_id, msg_id, att_id),
                )

        conn.execute(
            "UPDATE chats SET updated_at = ? WHERE id = ?",
            (now, chat_id),
        )
        row = conn.execute(
            "SELECT id, chat_id, role, content, sources_json, created_at FROM messages WHERE id = ?",
            (msg_id,),
        ).fetchone()
        att_rows = conn.execute(
            "SELECT * FROM attachments WHERE message_id = ? ORDER BY rowid ASC",
            (msg_id,),
        ).fetchall()

    atts = {msg_id: [_serialize_attachment(a, include_extracted=False) for a in att_rows]}
    return _format_message_row(row, atts)


def get_last_message(chat_id: str, role: str | None = None) -> dict[str, Any] | None:
    """Fetch the latest message in a chat, optionally filtered by role."""
    with get_conn() as conn:
        if role:
            row = conn.execute(
                """
                SELECT id, chat_id, role, content, sources_json, created_at
                FROM messages
                WHERE chat_id = ? AND role = ?
                ORDER BY id DESC LIMIT 1
                """,
                (chat_id, role),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT id, chat_id, role, content, sources_json, created_at
                FROM messages
                WHERE chat_id = ?
                ORDER BY id DESC LIMIT 1
                """,
                (chat_id,),
            ).fetchone()
        if not row:
            return None
        att_rows = conn.execute(
            "SELECT * FROM attachments WHERE message_id = ? ORDER BY rowid ASC",
            (row["id"],),
        ).fetchall()
    atts = {int(row["id"]): [_serialize_attachment(a, include_extracted=False) for a in att_rows]}
    return _format_message_row(row, atts)


def update_message_content(chat_id: str, message_id: int, content: str) -> dict[str, Any] | None:
    """Update a message's content and bump chat timestamp."""
    now = _utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE messages SET content = ? WHERE id = ? AND chat_id = ?",
            (content, message_id, chat_id),
        )
        if cur.rowcount == 0:
            return None
        conn.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now, chat_id))
        row = conn.execute(
            "SELECT id, chat_id, role, content, sources_json, created_at FROM messages WHERE id = ?",
            (message_id,),
        ).fetchone()
        att_rows = conn.execute(
            "SELECT * FROM attachments WHERE message_id = ? ORDER BY rowid ASC",
            (message_id,),
        ).fetchall()
    atts = {message_id: [_serialize_attachment(a, include_extracted=False) for a in att_rows]}
    return _format_message_row(row, atts)


def delete_messages_after(chat_id: str, message_id: int, inclusive: bool = False) -> None:
    """Delete messages after (or at and after) a message ID, resetting stale summary if needed."""
    op = ">=" if inclusive else ">"
    storage_names: list[str] = []
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT a.storage_name FROM attachments a
            JOIN messages m ON m.id = a.message_id
            WHERE m.chat_id = ? AND m.id {op} ? AND a.storage_name != ''
            """,
            (chat_id, message_id),
        ).fetchall()
        storage_names = [r["storage_name"] for r in rows]

        conn.execute(
            f"DELETE FROM messages WHERE chat_id = ? AND id {op} ?",
            (chat_id, message_id),
        )
        chat_row = conn.execute(
            "SELECT summary_upto_id FROM chats WHERE id = ?",
            (chat_id,),
        ).fetchone()
        if chat_row and chat_row["summary_upto_id"] >= (message_id if inclusive else message_id + 1):
            conn.execute(
                "UPDATE chats SET summary = '', summary_upto_id = 0 WHERE id = ?",
                (chat_id,),
            )
    if storage_names:
        _remove_upload_files(storage_names)


# --- Memories ---

def list_memories() -> list[dict[str, Any]]:
    """Return all saved long-term user memories ordered newest first."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, fact, category, created_at, updated_at
            FROM memories
            ORDER BY updated_at DESC, id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def add_memory(fact: str, category: str = "general") -> dict[str, Any]:
    """Insert a new long-term memory fact (avoiding exact case-insensitive duplicates)."""
    clean_fact = fact.strip()[:MAX_MEMORY_CHARS]
    clean_cat = (category or "general").strip()[:40] or "general"
    now = _utc_now()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id, fact, category, created_at, updated_at FROM memories WHERE LOWER(fact) = LOWER(?)",
            (clean_fact,),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE memories SET category = ?, updated_at = ? WHERE id = ?",
                (clean_cat, now, existing["id"]),
            )
            row = conn.execute(
                "SELECT id, fact, category, created_at, updated_at FROM memories WHERE id = ?",
                (existing["id"],),
            ).fetchone()
            return dict(row)

        cur = conn.execute(
            """
            INSERT INTO memories (fact, category, created_at, updated_at)
            VALUES (?, ?, ?, ?)
            """,
            (clean_fact, clean_cat, now, now),
        )
        row = conn.execute(
            "SELECT id, fact, category, created_at, updated_at FROM memories WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)


def update_memory(memory_id: int, fact: str, category: str | None = None) -> dict[str, Any] | None:
    """Update an existing memory fact."""
    clean_fact = fact.strip()[:MAX_MEMORY_CHARS]
    now = _utc_now()
    with get_conn() as conn:
        if category is not None:
            clean_cat = category.strip()[:40] or "general"
            cur = conn.execute(
                "UPDATE memories SET fact = ?, category = ?, updated_at = ? WHERE id = ?",
                (clean_fact, clean_cat, now, memory_id),
            )
        else:
            cur = conn.execute(
                "UPDATE memories SET fact = ?, updated_at = ? WHERE id = ?",
                (clean_fact, now, memory_id),
            )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT id, fact, category, created_at, updated_at FROM memories WHERE id = ?",
            (memory_id,),
        ).fetchone()
        return _row_to_dict(row)


def delete_memory(memory_id: int) -> bool:
    """Delete a memory fact by ID."""
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
        return cur.rowcount > 0


# --- Settings ---

def get_app_settings() -> dict[str, Any]:
    """Return user-editable settings (system_prompt, model, temperature)."""
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        data = {r["key"]: r["value"] for r in rows}
    try:
        temperature = float(data.get("temperature", "0.7"))
    except ValueError:
        temperature = 0.7
    return {
        "system_prompt": data.get("system_prompt", DEFAULT_SYSTEM_PROMPT),
        "model": data.get("model") or settings.model_name,
        "temperature": max(0.0, min(2.0, temperature)),
    }


def update_app_settings(
    system_prompt: str | None = None,
    model: str | None = None,
    temperature: float | None = None,
) -> dict[str, Any]:
    """Persist updated settings and return the new state."""
    updates: dict[str, str] = {}
    if system_prompt is not None:
        updates["system_prompt"] = system_prompt.strip() or DEFAULT_SYSTEM_PROMPT
    if model is not None and model.strip():
        updates["model"] = model.strip()
    if temperature is not None:
        clamped = max(0.0, min(2.0, float(temperature)))
        updates["temperature"] = f"{clamped:.2f}"

    if updates:
        with get_conn() as conn:
            for key, value in updates.items():
                conn.execute(
                    """
                    INSERT INTO settings (key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, value),
                )
    return get_app_settings()
