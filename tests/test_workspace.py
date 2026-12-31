"""End-to-end local store tests with generated data and the real daily scheduler."""
from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest

from collection import CollectionError
from message_query import BEIJING
from message_store import MessageStore
from test_message_store import message
from workspace import workspace_server


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.path = root / "input/messages.sqlite3"
        self.path.parent.mkdir()
        self.home = root / "output"
        self.now = datetime(2026, 1, 3, 8, tzinfo=BEIJING)
        self.start = int((self.now - timedelta(days=1, hours=8)).timestamp())
        with MessageStore(self.path) as store:
            store.ingest("test", "a", [message(1, self.start, "请提交实验报告。")])

    def configure(self, server, mode="all"):
        catalog = server.collection.perform("scan")["catalog"]
        server.collection.perform("save", dict(account="test", catalog_id=catalog["catalog_id"],
                                               mode=mode, conversations=[] if mode == "all" else ["a"]))
        server.daily.configure(True, "08:00", self.now)

    def test_busy_day_fresh_conversations_restart_and_read_only_input(self):
        with workspace_server(self.path, self.home) as server:
            self.configure(server)
        with MessageStore(self.path) as store:
            store.ingest("test", "b", [message(i, self.start + i, "请核对名单。" + "x"*120)
                                       for i in range(1, 2001)])
        before = self.path.read_bytes()
        with workspace_server(self.path, self.home) as server:
            server.daily.tick(self.now)
            status = server.daily.status()
            self.assertEqual(len(status["reports"]), 1)
            report = server.daily.report(status["reports"][0])
            self.assertNotIn("coverage", report)
            self.assertEqual(report["message_count"], 2001)
            self.assertEqual(report["brief"]["conversations"], 2)
            self.assertEqual(len(report["sources"]), 2001)
            self.assertEqual(max(len(row["evidence"]) for row in report["brief"]["items"]), 2000)
            selection = dict(account="test", mode="conversation", conversation="b",
                             start="2026-01-02T00:00", end="2026-01-03T00:00")
            self.assertEqual(server.digest.brief(selection)["message_count"], 2000)
            self.assertEqual(server.digest.prepare(dict(selection, mode="all", conversation=""))["message_count"], 2001)
        with workspace_server(self.path, self.home) as server:
            server.daily.tick(self.now)
            self.assertEqual(server.daily.status()["reports"], status["reports"])
        self.assertEqual(before, self.path.read_bytes())
        self.assertFalse((self.path.parent / "daily.json").exists())

    def test_selected_scope_and_multi_account_guard(self):
        with workspace_server(self.path, self.home) as server:
            self.configure(server, "selected")
            with MessageStore(self.path) as store:
                store.ingest("test", "b", [message(2, self.start)])
            server.daily.tick(self.now)
            report = server.daily.report(server.daily.status()["reports"][0])
            self.assertEqual(report["message_count"], 1)
            with MessageStore(self.path) as store:
                store.ingest("other", "a", [message(3, self.start)])
            with self.assertRaises(CollectionError):
                server.collection.perform("scan")
            with self.assertRaises(CollectionError):
                server.collection.perform("collect")
            server.daily.tick(self.now + timedelta(days=1))
            self.assertEqual(len(server.daily.status()["reports"]), 1)
            self.assertIn("retry", server.daily.status())
