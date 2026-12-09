"""Real SQLite transactions with synthetic messages, no WeChat dependency."""
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from message_store import Message, MessageStore, identity


def message(number=1, stamp=100, content="synthetic text", shard="a.db", server=None):
    server = number if server is None else server
    return Message(key=identity(server, shard, number), sent_at=stamp, content=content,
                   source_db=shard, local_id=str(number), server_id=str(server))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "messages.sqlite3"
        self.store = MessageStore(self.path)

    def tearDown(self):
        self.store.connection.close()
        self.directory.cleanup()

    def test_restart_does_not_insert_existing_messages_again(self):
        first = self.store.ingest("account-a", "chat-a", [message(), message(2)])
        self.assertEqual(first["inserted"], 2)
        self.store.connection.close()
        self.store = MessageStore(self.path)
        second = self.store.ingest("account-a", "chat-a", [message(), message(2)])
        self.assertEqual((second["inserted"], second["unchanged"], second["stored_total"]), (0, 2, 2))

    def test_account_and_conversation_namespaces_are_independent(self):
        for account, chat in [("a", "one"), ("b", "one"), ("a", "two")]:
            self.assertEqual(self.store.ingest(account, chat, [message()])["inserted"], 1)
        self.store.ingest("a", "one", [message(content="changed only here")])
        self.assertEqual(self.store.messages("b", "one")[0]["content"], "synthetic text")
        self.assertEqual(self.store.messages("a", "two")[0]["content"], "synthetic text")

    def test_same_timestamp_and_late_arrival_are_not_lost(self):
        self.store.ingest("a", "chat", [message(stamp=200)])
        result = self.store.ingest("a", "chat", [message(stamp=200), message(2, stamp=200),
                                                message(3, stamp=50)])
        self.assertEqual(result["inserted"], 2)
        self.assertEqual([r["sent_at"] for r in self.store.messages("a", "chat")], [50, 200, 200])
        self.assertEqual(self.store.state("a", "chat")["max_event_time"], 200)

    def test_source_shrink_preserves_data_and_last_success(self):
        self.store.ingest("a", "chat", [message(), message(2)])
        before = self.store.state("a", "chat")
        result = self.store.ingest("a", "chat", [message()])
        after = self.store.state("a", "chat")
        self.assertEqual((result["status"], result["not_observed_in_source"]), ("source_incomplete", 1))
        self.assertEqual(len(self.store.messages("a", "chat")), 2)
        self.assertEqual(after["last_success"], before["last_success"])
        self.assertEqual(self.store.ingest("a", "chat", [message(), message(2)])["status"], "ok")

    def test_content_edit_updates_in_place_and_preserves_first_seen(self):
        with patch("message_store.utc_now", return_value="first"):
            self.store.ingest("a", "chat", [message()])
        with patch("message_store.utc_now", return_value="second"):
            result = self.store.ingest("a", "chat", [message(content="edited")])
        row = self.store.messages("a", "chat")[0]
        self.assertEqual((result["inserted"], result["updated"], result["stored_total"]), (0, 1, 1))
        self.assertEqual((row["content"], row["first_seen"], row["last_seen"]), ("edited", "first", "second"))

    def test_sender_resolution_can_improve_without_creating_a_duplicate(self):
        item = message()
        self.store.ingest("a", "chat", [item])
        resolved = replace(item, sender_username="synthetic-sender", sender_label="Synthetic",
                           sender_status="resolved", is_self=False)
        result = self.store.ingest("a", "chat", [resolved])
        self.assertEqual((result["inserted"], result["updated"]), (0, 1))
        self.assertEqual(self.store.messages("a", "chat")[0]["sender_username"], "synthetic-sender")

    def test_server_identity_deduplicates_across_shards(self):
        one = message(server=123)
        moved = replace(one, source_db="b.db", local_id="99")
        result = self.store.ingest("a", "chat", [one, moved])
        self.assertEqual((result["source_rows"], result["source_messages"], result["inserted"]), (2, 1, 1))
        result = self.store.ingest("a", "chat", [one])
        self.assertEqual((result["updated"], result["unchanged"]), (0, 1))

    def test_local_only_identity_includes_shard(self):
        result = self.store.ingest("a", "chat", [message(server=0), message(server=0, shard="b.db")])
        self.assertEqual(result["inserted"], 2)

    def test_conflicting_duplicate_identity_rejects_entire_snapshot(self):
        self.store.ingest("a", "chat", [message()])
        with self.assertRaises(ValueError):
            self.store.ingest("a", "chat", [message(2), message(2, content="conflict")])
        self.assertEqual(len(self.store.messages("a", "chat")), 1)
        self.assertEqual(len(self.store.history()), 1)

    def test_sql_failure_rolls_back_messages_state_and_success_history(self):
        self.store.ingest("a", "chat", [message()])
        before = self.store.state("a", "chat")
        self.store.connection.executescript("""
            CREATE TRIGGER reject_test_message BEFORE INSERT ON messages
            WHEN NEW.content='reject' BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END;
        """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.ingest("a", "chat", [message(), message(2), message(3, content="reject")])
        self.assertEqual(len(self.store.messages("a", "chat")), 1)
        self.assertEqual(self.store.state("a", "chat"), before)
        self.assertEqual(len(self.store.history()), 1)

    def test_failure_does_not_advance_progress_and_recovery_can_retry(self):
        self.store.ingest("a", "chat", [message()])
        before = self.store.state("a", "chat")
        self.store.record_failure("a", "chat", "SyntheticError")
        state = self.store.state("a", "chat")
        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["last_success"], before["last_success"])
        self.assertEqual(state["max_event_time"], before["max_event_time"])
        self.assertEqual(self.store.ingest("a", "chat", [message(), message(2)])["inserted"], 1)
        self.assertEqual(self.store.state("a", "chat")["status"], "ok")

    def test_unidentified_source_failure_is_not_assigned_to_previous_account(self):
        self.store.ingest("a", "chat", [message()])
        before = self.store.state("a", "chat")
        self.store.record_failure(None, "chat", "ConnectionError")
        self.assertEqual(self.store.state("a", "chat"), before)
        self.assertIsNone(self.store.history()[-1]["account"])
        self.assertEqual(self.store.history()[-1]["status"], "failed")

    def test_invalid_timestamp_does_not_partially_write(self):
        for stamp in [-1, True, "100"]:
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                self.store.ingest("a", "chat", [message(), replace(message(2), sent_at=stamp)])
        self.assertEqual(self.store.messages("a", "chat"), [])

    def test_unsupported_schema_is_rejected_without_overwriting(self):
        self.store.connection.execute("PRAGMA user_version=99")
        with self.assertRaises(ValueError):
            MessageStore(self.path)
        self.assertEqual(self.store.connection.execute("PRAGMA user_version").fetchone()[0], 99)

    def test_identity_accepts_blob_ids_and_rejects_missing_ids(self):
        self.assertEqual(identity(123, "a", 1), identity("123", "b", 2))
        self.assertNotEqual(identity(b"one", "a", 1), identity(b"two", "a", 1))
        for local in [None, ""]:
            with self.subTest(local=local), self.assertRaises(ValueError):
                identity(0, "a", local)


if __name__ == "__main__":
    unittest.main()
