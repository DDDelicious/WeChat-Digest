import tempfile
import unittest
from pathlib import Path

from message_store import MessageStore
from notifications import preview_server
from notification_feed import FeedError
from visible_row import RowGroup, RowMonitor


class RowTests(unittest.TestCase):
    def test_verified_single_frame_burst_and_unverified_noise(self):
        with tempfile.TemporaryDirectory() as folder, preview_server(Path(folder)) as server:
            with MessageStore(server.reader.path) as store:
                monitor = RowMonitor("课程群")
                cases = [("旧", True), ("一", True), ("误读", False), ("二", True),
                         ("三", True), ("三", True), ("四", False), ("四", False)]
                counts = [monitor.sample(store, {"lines": ["课程群", text], "confirmed": flag},
                                         1767300000000 + i * 1500)
                          for i, (text, flag) in enumerate(cases)]
                self.assertEqual(counts, [0, 1, 0, 1, 1, 0, 0, 1])
                self.assertEqual(monitor.sample(store, {"lines": ["其他", "私密"], "confirmed": True}, 1), 0)
                records = store.connection.execute("SELECT content FROM messages ORDER BY sent_at")
                self.assertEqual([r[0] for r in records], ["一", "二", "三", "四"])

    def test_ambiguous_and_incomplete_selections(self):
        for names in [[], ["  "], ["组 会", "组会"], list("ABCD")]:
            with self.assertRaises(ValueError):
                RowGroup(names)
        with self.assertRaises(FeedError):
            RowGroup(["A", "B"]).sample(None, [["A", "only one"]], 1)

    def test_independent_regions_during_occlusion_and_recovery(self):
        group = RowGroup(["课程群", "组会", "同学"])
        start = [["课程群", "旧"], ["组会", "旧"], ["同学", "旧"]]
        new = [["课程群", "请提交实验报告"], ["组会", "组会改到明天"], ["同学", "周五考试"]]
        frames = [start, start, new, [[], new[1], ["陌生群", "私密消息"]], new, new, new]
        with tempfile.TemporaryDirectory() as folder, preview_server(Path(folder)) as server:
            with MessageStore(server.reader.path) as store:
                counts = []
                for i, pairs in enumerate(frames):
                    counts.append(group.sample(store, pairs, 1767300000000 + 1500*i))
                    if i == 3:
                        self.assertEqual([s["state"] for s in group.summary()], ["paused", "active", "paused"])
                self.assertEqual(counts, [0, 0, 0, 1, 0, 2, 0])
            self.assertEqual([s["changes"] for s in group.summary()], [1, 1, 1])
            self.assertEqual([s["state"] for s in group.summary()], ["active"] * 3)
            self.assertEqual(group.summary()[1]["last_change"], 1767300004500)
            self.assertNotIn("课程群", str(group.summary()))
            scope = dict(account="visible-row", mode="all", conversation="",
                         start="2026-01-01T00:00", end="2026-01-04T00:00")
            report = server.digest.brief(scope)
            self.assertEqual(report["message_count"], 3)
            self.assertNotIn("私密消息", str(report))
            for title, body in new:
                single = server.digest.brief(dict(scope, mode="conversation", conversation=title))
                self.assertEqual([s["content"] for s in single["sources"].values()], [body])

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
