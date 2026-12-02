"""Integration tests for chat streaming, 429 retry/backoff, tools, uploads, export, and logging."""

from __future__ import annotations

import asyncio
import io
import logging
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from docx import Document
from fastapi.testclient import TestClient
from openai import RateLimitError

from app import config, db, llm, tools
from app.main import SensitiveDataFilter, app
from tests.helpers import cleanup_isolated_env, create_isolated_env

WORKSPACE = Path(__file__).resolve().parent.parent


def _make_docx_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph(text)
    doc.save(buf)
    return buf.getvalue()


def _make_minimal_pdf_bytes(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream_body = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_body)} >> stream\n".encode("ascii")
        + stream_body
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("ascii")
    )
    return bytes(out)


class FakeAsyncStream:
    def __init__(self, chunks):
        self._iter = iter(chunks)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._iter)
        except StopIteration:
            raise StopAsyncIteration


def _make_rate_limit_error(retry_after: str = "1") -> RateLimitError:
    request = httpx2.Request("POST", "https://example.com/v1/chat/completions")
    response = httpx2.Response(429, headers={"Retry-After": retry_after}, request=request)
    return RateLimitError("Rate limit reached", response=response, body=None)


class ChatAndSmartFeaturesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir, self.test_settings = create_isolated_env()
        self.orig_get_client = llm._get_client
        self.orig_search_web = tools.search_web

    def tearDown(self) -> None:
        llm._get_client = self.orig_get_client
        tools.search_web = self.orig_search_web
        cleanup_isolated_env(self.tmp_dir)

    def _login(self, client: TestClient) -> None:
        resp = client.post("/api/auth/login", json={"password": "unit-test-password"})
        self.assertEqual(resp.status_code, 200)

    def test_stream_tools_uploads_export_and_history_summary(self) -> None:
        calls: list[dict] = []

        class FakeCompletions:
            async def create(self, **kwargs):
                calls.append(kwargs)
                if not kwargs.get("stream"):
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content="Test Summary or Title"))]
                    )
                msgs = kwargs["messages"]
                if not any(m.get("role") == "tool" for m in msgs):
                    tc = SimpleNamespace(
                        index=None,
                        id="call_ws_1",
                        function=SimpleNamespace(name="web_search", arguments='{"query":"Buddy test"}'),
                        extra_content={"google": {"thought_signature": "sig_123"}},
                    )
                    return FakeAsyncStream(
                        [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=[tc]))])]
                    )
                return FakeAsyncStream(
                    [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="All done!", tool_calls=None))])]
                )

        async def fake_search(query: str, max_results: int = 5):
            return [{"title": "Buddy Docs", "url": "https://example.com/docs", "snippet": f"Info for {query}"}]

        tools.search_web = fake_search
        llm._get_client = lambda: SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

        with TestClient(app) as client:
            self._login(client)

            # PWA assets check
            sw = client.get("/sw.js")
            self.assertEqual(sw.status_code, 200)
            assets_match = re.search(r"APP_SHELL_ASSETS\s*=\s*\[([\s\S]*?)\];", sw.text)
            self.assertIsNotNone(assets_match)
            for asset_path in re.findall(r'"([^"]+)"', assets_match.group(1)):
                self.assertEqual(client.get(asset_path).status_code, 200, asset_path)

            # Upload validations
            png_bytes = (WORKSPACE / "static" / "icons" / "icon-32.png").read_bytes()
            up_img = client.post("/api/uploads", files={"file": ("photo.png", png_bytes, "image/png")})
            self.assertEqual(up_img.status_code, 201)
            img_id = up_img.json()["attachment"]["id"]
            self.assertEqual(client.get(f"/api/uploads/{img_id}").status_code, 200)

            self.assertEqual(
                client.post("/api/uploads", files={"file": ("fake.png", b"bad", "image/png")}).status_code,
                422,
            )
            self.assertEqual(
                client.post("/api/uploads", files={"file": ("run.exe", b"MZ", "application/octet-stream")}).status_code,
                415,
            )
            self.assertEqual(
                client.post("/api/uploads", files={"file": ("empty.txt", b"", "text/plain")}).status_code,
                400,
            )

            oversize = b"x" * (config.MAX_UPLOAD_BYTES + 10)
            self.assertEqual(
                client.post("/api/uploads", files={"file": ("big.txt", oversize, "text/plain")}).status_code,
                413,
            )

            up_txt = client.post("/api/uploads", files={"file": ("note.txt", b"TXT body", "text/plain")})
            up_docx = client.post(
                "/api/uploads",
                files={
                    "file": (
                        "doc.docx",
                        _make_docx_bytes("DOCX body"),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
            up_pdf = client.post(
                "/api/uploads",
                files={"file": ("doc.pdf", _make_minimal_pdf_bytes("PDF body"), "application/pdf")},
            )
            self.assertEqual(up_txt.status_code, 201)
            self.assertEqual(up_docx.status_code, 201)
            self.assertEqual(up_pdf.status_code, 201)

            # Stream chat with attachments + tools
            chat = client.post("/api/chats", json={"title": "New Chat"}).json()["chat"]
            cid = chat["id"]
            sr = client.post(
                f"/api/chats/{cid}/stream",
                json={
                    "content": "Summarize & search",
                    "attachment_ids": [
                        img_id,
                        up_txt.json()["attachment"]["id"],
                        up_docx.json()["attachment"]["id"],
                        up_pdf.json()["attachment"]["id"],
                    ],
                },
            )
            self.assertEqual(sr.status_code, 200)
            self.assertIn("event: sources", sr.text)
            self.assertIn("https://example.com/docs", sr.text)
            self.assertIn("event: done", sr.text)

            # Verify extra_content thought_signature was forwarded on Round 2
            round2_msgs = calls[1]["messages"]
            assistant_tool_msg = next(m for m in round2_msgs if m.get("role") == "assistant")
            self.assertEqual(
                assistant_tool_msg["tool_calls"][0]["extra_content"],
                {"google": {"thought_signature": "sig_123"}},
            )

            # Export Markdown
            exp = client.get(f"/api/chats/{cid}/export?format=md")
            self.assertEqual(exp.status_code, 200)
            self.assertIn("https://example.com/docs", exp.text)

            # Regenerate & edit-last
            self.assertEqual(client.post(f"/api/chats/{cid}/regenerate").status_code, 200)
            self.assertEqual(
                client.post(f"/api/chats/{cid}/edit-last", json={"content": "Updated question"}).status_code,
                200,
            )

            # History summarization on >14 messages
            for i in range(16):
                db.add_message(cid, "user" if i % 2 == 0 else "assistant", f"Msg {i}")
            payload = asyncio.run(
                llm.build_conversation_messages(
                    db.get_chat(cid),
                    db.list_messages(cid, include_extracted=True),
                    "System",
                    "gemini-3.5-flash-lite",
                )
            )
            self.assertIn("Summary of earlier conversation", payload[0]["content"])

    def test_rate_limit_single_retry_and_backoff(self) -> None:
        sleep_calls: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        # Case 1: 429 once -> retries once and succeeds
        attempt_counter = {"count": 0}

        class FlakyCompletions:
            async def create(self, **kwargs):
                attempt_counter["count"] += 1
                if attempt_counter["count"] == 1:
                    raise _make_rate_limit_error(retry_after="1.0")
                return FakeAsyncStream(
                    [SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Recovered!", tool_calls=None))])]
                )

        llm._get_client = lambda: SimpleNamespace(chat=SimpleNamespace(completions=FlakyCompletions()))

        async def collect_ok():
            return [
                ev
                async for ev in llm.stream_chat_completion(
                    [{"role": "user", "content": "Hi"}],
                    model="gemini-3.5-flash-lite",
                    temperature=0.5,
                    use_web_search=False,
                )
            ]

        with patch("app.llm.asyncio.sleep", side_effect=fake_sleep):
            events = asyncio.run(collect_ok())

        self.assertEqual(attempt_counter["count"], 2)
        self.assertEqual(sleep_calls, [1.0])
        self.assertIn(("delta", "Recovered!"), events)
        self.assertIn(("done", None), events)

        # Case 2: 429 twice -> retries once then emits friendly rate_limit error
        sleep_calls.clear()
        attempt_counter["count"] = 0

        class Always429Completions:
            async def create(self, **kwargs):
                attempt_counter["count"] += 1
                raise _make_rate_limit_error(retry_after="10.0")

        llm._get_client = lambda: SimpleNamespace(chat=SimpleNamespace(completions=Always429Completions()))

        with patch("app.llm.asyncio.sleep", side_effect=fake_sleep):
            err_events = asyncio.run(collect_ok())

        self.assertEqual(attempt_counter["count"], 2)
        # Retry-After=10s is clamped to RATE_LIMIT_MAX_BACKOFF_SECONDS (4.0s)
        self.assertEqual(sleep_calls, [llm.RATE_LIMIT_MAX_BACKOFF_SECONDS])
        self.assertEqual(err_events[0][0], "error")
        self.assertEqual(err_events[0][1]["code"], "rate_limit")

    def test_sensitive_data_log_filter_redacts_secrets(self) -> None:
        log_filter = SensitiveDataFilter()
        record = logging.LogRecord(
            name="buddy.test",
            level=logging.WARNING,
            pathname=__file__,
            lineno=1,
            msg="key=%s pass=%s Bearer secret-jwt-token buddy_session=cookieval",
            args=(self.test_settings.api_key, self.test_settings.app_password),
            exc_info=None,
        )
        self.assertTrue(log_filter.filter(record))
        rendered = record.getMessage()
        self.assertNotIn(self.test_settings.api_key, rendered)
        self.assertNotIn(self.test_settings.app_password, rendered)
        self.assertNotIn("secret-jwt-token", rendered)
        self.assertNotIn("cookieval", rendered)
        self.assertIn("***REDACTED***", rendered)


if __name__ == "__main__":
    unittest.main()
