import tempfile
import unittest
from pathlib import Path

from message_store import MessageStore
from notifications import preview_server
from visible_row import RowMonitor


class RowTests(unittest.TestCase):
    def test_changes_require_stable_title_and_two_samples(self):
        with tempfile.TemporaryDirectory() as folder, preview_server(Path(folder)) as server:
            with MessageStore(server.reader.path) as store:
                monitor = RowMonitor("课程群")
                samples = [
                    ["课 程 群", "旧消息"], ["课程群", "旧消息"],
                    ["课程群", "误识别"], [], ["其他群", "私密"], ["其他群", "私密"],
                    ["课程群", "组 会 改 到 下 午 四 点"], ["课程群", "组会改到下午四点"],
                    ["课程群", "组会改到下午四点"], ["课程群", "第二条"], ["课程群", "第二条"],
                ]
                changes = [monitor.sample(store, pair, 1767300000000 + 1500*i) for i, pair in enumerate(samples)]
                self.assertEqual(changes, [0,0,0,0,0,0,0,1,0,0,1])
            report = server.digest.brief(dict(account="visible-row", mode="conversation", conversation="课程群",
                start="2026-01-01T00:00", end="2026-01-04T00:00"))
            self.assertEqual(report["message_count"], 2)
            self.assertEqual(report["brief"]["items"][0]["kind"], "change")
            self.assertNotIn("私密", str(report))
            self.assertNotIn("旧消息", str(report))

    def test_irregular_rows_never_write(self):
        monitor = RowMonitor("A")
        for lines in [None, ["A"], ["A", "  "], ["A", "B", "C"], ["A", 1], ["B", "text"]]:
            self.assertEqual(monitor.sample(None, lines, 0), 0)
        self.assertIsNone(monitor.last)
