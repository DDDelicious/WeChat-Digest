"""Time windows, isolation, read-only behavior and paging over synthetic SQLite."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from message_query import MessageQuery, QueryChanged, QueryError, StorageUnavailable, parse_time
from message_store import MessageStore
from test_message_store import message


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "messages.sqlite3"
        self.store = MessageStore(self.path)
        self.reader = MessageQuery(self.path, cursor_secret=b"synthetic-test-key")
        self.start = "2026-12-09T09:00:00"
        self.end = "2026-12-09T10:00:00"
        self.stamp = parse_time(self.start)

    def tearDown(self):
        self.store.connection.close()
        self.directory.cleanup()

    def seed(self):
        self.store.ingest("a", "chat-one", [message(1, self.stamp - 1), message(2, self.stamp),
                                             message(3, self.stamp + 10), message(4, self.stamp + 3600)])
        self.store.ingest("a", "chat-two", [message(2, self.stamp)])
        self.store.ingest("b", "chat-one", [message(2, self.stamp, content="other account private text")])

    def query(self, **overrides):
        values = dict(account="a", mode="all", start=self.start, end=self.end)
        values.update(overrides)
        return self.reader.query(**values)

    def test_window_includes_start_excludes_end_and_adjacent_windows_do_not_overlap(self):
        self.seed()
        first = self.query()
        second = self.query(start=self.end, end="2026-12-09T11:00:00")
        self.assertEqual(first["total"], 3)
        self.assertEqual(second["total"], 1)
        self.assertTrue(all(self.stamp <= m["sent_at"] < self.stamp + 3600 for m in first["messages"]))
        keys = lambda result: {(m["conversation"], m["id"]) for m in result["messages"]}
        self.assertFalse(keys(first) & keys(second))

    def test_all_scope_covers_only_selected_account(self):
        self.seed()
        result = self.query()
        self.assertEqual({m["conversation"] for m in result["messages"]}, {"chat-one", "chat-two"})
        self.assertNotIn("other account private text", str(result))

    def test_single_conversation_does_not_include_other_conversations(self):
        self.seed()
        result = self.query(mode="conversation", conversation="chat-one")
        self.assertEqual(result["total"], 2)
        self.assertEqual({m["conversation"] for m in result["messages"]}, {"chat-one"})

    def test_beijing_naive_and_explicit_offsets_are_equivalent(self):
        self.seed()
        naive = self.query()
        utc = self.query(start="2026-12-09T01:00:00Z", end="2026-12-09T02:00:00+00:00")
        offset = self.query(start=self.start + "+08:00", end=self.end + "+08:00")
        self.assertEqual(naive, utc)
        self.assertEqual(naive, offset)
        self.assertEqual(naive["range"]["start"], "2026-12-09T09:00:00+08:00")

    def test_repeated_queries_do_not_consume_messages_or_change_database(self):
        self.seed()
        before = self.path.read_bytes()
        first = self.query()
        self.reader.catalog()
        self.assertEqual(first, self.query())
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(self.store.history()), 3)
        self.assertNotIn("server_id", first["messages"][0])
        self.assertNotIn("source_db", first["messages"][0])

    def test_pagination_is_stable_for_same_time_and_same_id_in_multiple_conversations(self):
        for chat in ["one", "two", "three"]:
            self.store.ingest("a", chat, [message(i, self.stamp) for i in range(1, 5)])
        cursor = ""
        items = []
        for _ in range(10):
            page = self.query(limit=2, cursor=cursor)
            self.assertEqual(page["total"], 12)
            items.extend(page["messages"])
            cursor = page["next_cursor"]
            if not cursor:
                break
        self.assertEqual(len(items), 12)
        self.assertEqual(len({(m["conversation"], m["id"]) for m in items}), 12)
        self.assertEqual([(m["sent_at"], m["conversation"], m["id"]) for m in items],
                         sorted((m["sent_at"], m["conversation"], m["id"]) for m in items))

    def test_cursor_cannot_be_reused_for_different_account_scope_or_time(self):
        self.seed()
        cursor = self.query(limit=1)["next_cursor"]
        for overrides in [dict(account="b"), dict(mode="conversation", conversation="chat-one"),
                          dict(start="2026-12-09T08:00:00")]:
            with self.subTest(overrides=overrides), self.assertRaises(QueryError):
                self.query(cursor=cursor, **overrides)

    def test_cursor_tampering_and_invalid_encoding_are_rejected(self):
        self.seed()
        cursor = self.query(limit=1)["next_cursor"]
        for invalid in ["not a cursor", "A" + cursor[1:], cursor[:10], "x" * 3000]:
            with self.subTest(cursor=invalid[:20]), self.assertRaises(QueryError):
                self.query(cursor=invalid)

    def test_late_arrival_invalidates_existing_page_cursor(self):
        self.seed()
        cursor = self.query(limit=1)["next_cursor"]
        self.store.ingest("a", "chat-one", [message(10, self.stamp - 1)])
        with self.assertRaises(QueryChanged):
            self.query(cursor=cursor)

    def test_content_edit_invalidates_cursor(self):
        self.seed()
        cursor = self.query(limit=1)["next_cursor"]
        self.store.ingest("a", "chat-one", [message(2, self.stamp, content="edited")])
        with self.assertRaises(QueryChanged):
            self.query(cursor=cursor)

    def test_unchanged_poll_does_not_invalidate_cursor(self):
        self.seed()
        cursor = self.query(limit=1)["next_cursor"]
        self.store.ingest("a", "chat-one", [message(1, self.stamp - 1), message(2, self.stamp),
                                             message(3, self.stamp + 10), message(4, self.stamp + 3600)])
        self.assertEqual(len(self.query(limit=1, cursor=cursor)["messages"]), 1)

    def test_changes_in_other_accounts_do_not_invalidate_cursor(self):
        self.seed()
        cursor = self.query(limit=1)["next_cursor"]
        self.store.ingest("b", "chat-one", [message(3, self.stamp)])
        self.assertEqual(len(self.query(limit=1, cursor=cursor)["messages"]), 1)

    def test_catalog_reports_stored_conversations_and_latest_failure(self):
        self.seed()
        self.store.record_failure(None, "synthetic-chat", "SyntheticError")
        catalog = self.reader.catalog()
        self.assertTrue(catalog["available"])
        self.assertEqual([a["total"] for a in catalog["accounts"]], [5, 1])
        self.assertEqual(len(catalog["accounts"][0]["conversations"]), 2)
        self.assertEqual(catalog["latest_attempt"]["status"], "failed")
        self.assertNotIn("account", catalog["latest_attempt"])

    def test_filehelper_name_media_placeholder_and_sender_are_preserved(self):
        self.store.ingest("a", "filehelper", [replace(message(1, self.stamp, content="[media]"),
                                                    kind=3, is_self=False)])
        result = self.query()["messages"][0]
        self.assertEqual(result["conversation_title"], "文件传输助手")
        self.assertEqual(result["content"], "[media]")
        self.assertEqual(result["kind"], 3)
        self.assertIs(result["is_self"], False)

    def test_missing_database_is_not_created(self):
        missing = Path(self.directory.name) / "missing/messages.sqlite3"
        reader = MessageQuery(missing)
        self.assertFalse(reader.catalog()["available"])
        with self.assertRaises(StorageUnavailable):
            reader.query(account="a", mode="all", start=self.start, end=self.end)
        self.assertFalse(missing.parent.exists())

    def test_unknown_schema_is_not_migrated_by_query(self):
        self.store.connection.execute("PRAGMA user_version=99")
        before = self.path.read_bytes()
        with self.assertRaises(StorageUnavailable):
            self.reader.catalog()
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_query_parameters_fail_instead_of_widening_scope(self):
        self.seed()
        cases = [dict(account=""), dict(account="a' OR 1=1 --"), dict(mode="unknown"),
                 dict(mode="conversation"), dict(conversation="chat-one"),
                 dict(mode="conversation", conversation="not-stored"), dict(limit=0), dict(limit=201),
                 dict(limit=True), dict(start=self.end), dict(end="2026-12-09T08:00:00"),
                 dict(start="2026-02-30T09:00:00"), dict(start="2026-12-09"),
                 dict(start="2026-12-09T09:00:00.500"), dict(start="2026-12-09T09:00:00+08:99"),
                 dict(start="invalid")]
        for values in cases:
            with self.subTest(values=values), self.assertRaises(QueryError):
                self.query(**values)

    def test_empty_time_range_returns_zero_without_changing_data(self):
        self.seed()
        result = self.query(start="2026-12-10T00:00:00", end="2026-12-11T00:00:00")
        self.assertEqual((result["total"], result["messages"], result["next_cursor"]), (0, [], None))


if __name__ == "__main__":
    unittest.main()
