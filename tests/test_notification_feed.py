from datetime import datetime, timedelta
import tempfile
import unittest
from pathlib import Path

from message_store import MessageStore
from message_query import BEIJING
from notification_feed import Feed, FeedError, parse_frame, preview
from notifications import collect, preview_server


def toast(number=1, title="课程群", body="今晚交作业"):
    return dict(id=str(number), time=1767300000123, title=title, body=body)


class NotificationTests(unittest.TestCase):
    def test_restart_rebuilds_reports_without_claiming_full_coverage(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        now = datetime(2026, 1, 3, 8, tzinfo=BEIJING)
        with preview_server(root) as server:
            with MessageStore(server.reader.path) as store:
                feed = Feed(store)
                feed.accept([toast(), toast(2, title="同学")])
            catalog = server.collection.perform("scan")["catalog"]
            server.collection.perform("save", dict(account=catalog["account"], catalog_id=catalog["catalog_id"],
                                                    mode="all", conversations=[]))
            server.daily.configure(True, "08:00", now)
        # Reopen on three missed days and repeat the last tick to check idempotence.
        for _ in range(4):
            with preview_server(root) as server:
                server.daily.tick(now + timedelta(days=2))
                reports = [server.daily.report(key) for key in server.daily.status()["reports"]]
        self.assertEqual([r["message_count"] for r in reports], [0, 0, 2])
        self.assertTrue(all(r["coverage"] == "previews_only" for r in reports))
        self.assertEqual(reports[-1]["brief"]["conversations"], 2)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = MessageStore(Path(directory.name) / "messages.sqlite3")
        self.addCleanup(self.store.connection.close)
        self.feed = Feed(self.store)

    def test_polls_dismissal_restart_and_update(self):
        self.assertEqual(self.feed.accept([toast(), toast()]), 1)
        self.assertEqual(self.feed.accept([toast()]), 0)
        self.assertEqual(self.feed.accept([]), 0)
        self.assertEqual(Feed(self.store).accept([toast()]), 0)
        self.assertEqual(self.feed.accept([toast(body="明天交作业")]), 1)
        row = self.store.connection.execute("SELECT * FROM messages").fetchone()
        self.assertEqual((row["content"], row["sent_at"]), ("明天交作业", 1767300000))

    def test_titles_and_reused_ids_do_not_merge(self):
        self.assertEqual(self.feed.accept([toast(), toast(title="组会")]), 2)
        self.assertEqual(self.feed.accept([dict(toast(), time=1767300000124)]), 1)
        self.assertEqual(self.store.connection.execute("SELECT count(*) FROM messages").fetchone()[0], 3)
        self.assertEqual(self.store.connection.execute(
            "SELECT count(*) FROM collection_state WHERE status!='ok'").fetchone()[0], 0)

    def test_invalid_or_hidden_previews(self):
        for row in [None, {}, toast(title="微信"), toast(body="新消息"), toast(body=" "),
                    dict(toast(), time=True), dict(toast(), id="bad")]:
            self.assertIsNone(preview(row))
        self.assertEqual(self.feed.accept([toast(title="WeChat")]), 0)

    def test_unavailable_is_not_an_empty_snapshot(self):
        self.assertEqual(parse_frame(b'{"rows":[]}'), [])
        for line in [b'{"error":"permission"}', b"private-text", b"[]"]:
            with self.assertRaises(FeedError) as error:
                parse_frame(line)
            self.assertNotIn("private-text", str(error.exception))

    def test_workspace_reports_coverage_and_stops_on_revocation(self):
        def fixture(store):
            yield Feed(store).accept([toast(), toast(title="组会")])
            self.assertEqual(server.preview_status, {"changes": 2})
            raise FeedError("private-text")

        with tempfile.TemporaryDirectory() as folder, preview_server(Path(folder)) as server:
            collect(server, fixture)
            self.assertTrue(server.daily.stop.is_set())
            self.assertIn("error", server.preview_status)
            self.assertNotIn("private-text", str(server.preview_status))
            self.assertEqual(server.reader.catalog()["accounts"][0]["total"], 2)
            self.assertIsNone(server.daily.cloud_offer())
            self.assertEqual(server.digest.brief(dict(account="notification-preview", mode="conversation",
                conversation="组会", start="2026-01-01T00:00", end="2026-01-04T00:00"))["message_count"], 1)
