"""Unit tests for SQLite persistence (chats, messages, memories, attachments, settings)."""

from __future__ import annotations

import unittest

from app import db
from tests.helpers import cleanup_isolated_env, create_isolated_env


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir, self.test_settings = create_isolated_env()

    def tearDown(self) -> None:
        cleanup_isolated_env(self.tmp_dir)

    def test_chat_crud_and_like_search_escaping(self) -> None:
        c1 = db.create_chat("Python 100% Guide")
        c2 = db.create_chat("Daily Notes")
        db.add_message(c2["id"], "user", "Buy groceries")

        all_chats = db.list_chats()
        self.assertEqual({c["id"] for c in all_chats}, {c1["id"], c2["id"]})

        # Ensure '%' matches literal '%' rather than every chat
        pct_hits = db.list_chats("100%")
        self.assertEqual(len(pct_hits), 1)
        self.assertEqual(pct_hits[0]["id"], c1["id"])

        # Search also matches message content
        msg_hits = db.list_chats("groceries")
        self.assertEqual(len(msg_hits), 1)
        self.assertEqual(msg_hits[0]["id"], c2["id"])

        renamed = db.rename_chat(c1["id"], "Python Mastery")
        self.assertIsNotNone(renamed)
        self.assertEqual(renamed["title"], "Python Mastery")

        self.assertTrue(db.delete_chat(c1["id"]))
        self.assertIsNone(db.get_chat(c1["id"]))

    def test_message_editing_and_summary_watermark_reset(self) -> None:
        chat = db.create_chat("Summary Reset Test")
        m1 = db.add_message(chat["id"], "user", "First turn")
        m2 = db.add_message(chat["id"], "assistant", "First answer")
        m3 = db.add_message(chat["id"], "user", "Second turn")
        db.update_chat_summary(chat["id"], "Earlier summary", m2["id"])

        db.update_message_content(chat["id"], m1["id"], "Edited first turn")
        db.delete_messages_after(chat["id"], m1["id"], inclusive=False)

        remaining = db.list_messages(chat["id"])
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["content"], "Edited first turn")
        self.assertNotIn(m3["id"], [m["id"] for m in remaining])

        refreshed_chat = db.get_chat(chat["id"])
        self.assertEqual(refreshed_chat["summary"], "")
        self.assertEqual(refreshed_chat["summary_upto_id"], 0)

    def test_memories_crud_and_deduplication(self) -> None:
        m1 = db.add_memory("Lives in Lahore", "personal")
        m2 = db.add_memory("lives in lahore", "general")
        self.assertEqual(m1["id"], m2["id"])
        self.assertEqual(m2["category"], "general")
        self.assertEqual(len(db.list_memories()), 1)

        updated = db.update_memory(m1["id"], "Lives in Lahore, PK", "personal")
        self.assertIsNotNone(updated)
        self.assertEqual(updated["fact"], "Lives in Lahore, PK")

        self.assertTrue(db.delete_memory(m1["id"]))
        self.assertEqual(db.list_memories(), [])

    def test_attachment_cleanup_on_chat_delete(self) -> None:
        chat = db.create_chat("Attachments Chat")
        storage_name = "sample-image.png"
        disk_file = self.test_settings.uploads_dir / storage_name
        disk_file.write_bytes(b"\x89PNG\r\n\x1a\nfake")

        att = db.create_attachment(
            attachment_id="att-1",
            kind="image",
            filename="pic.png",
            mime_type="image/png",
            size_bytes=12,
            storage_name=storage_name,
        )
        db.add_message(chat["id"], "user", "See image", attachment_ids=[att["id"]])

        self.assertTrue(disk_file.exists())
        self.assertTrue(db.delete_chat(chat["id"]))
        self.assertFalse(disk_file.exists())

    def test_settings_clamping(self) -> None:
        updated = db.update_app_settings(temperature=9.5, model="gemini-3.5-flash-lite")
        self.assertEqual(updated["temperature"], 2.0)
        updated_low = db.update_app_settings(temperature=-1.0)
        self.assertEqual(updated_low["temperature"], 0.0)


if __name__ == "__main__":
    unittest.main()
