"""All times refer to synthetic messages sent on a Tuesday in Beijing."""
from unittest import TestCase

from brief import summarize
from deadlines import deadline
from message_query import parse_time
from test_brief import source


class DeadlineTests(TestCase):
    stamp = parse_time("2026-12-15T23:55:00")

    def test_relative_dates_use_message_day(self):
        for text, expected in [
            ("今晚八点截止", "2026-12-15T20:00"),
            ("今晚八点前提交材料", "2026-12-15T20:00"),
            ("明晚八点半截止", "2026-12-16T20:30"),
            ("明天上午九点前请提交", "2026-12-16T09:00"),
            ("后天下午两点15分前完成", "2026-12-17T14:15"),
            ("今日 23：59 截止", "2026-12-15T23:59"),
            ("今天中午十二点截止", "2026-12-15T12:00"),
            ("今天十七点截止", "2026-12-15T17:00"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(deadline(text, self.stamp), expected + "+08:00")

    def test_calendar_and_week(self):
        for text, expected in [
            ("本周五下午四点前提交", "2026-12-18T16:00"),
            ("下星期一 08:05 截止", "2026-12-21T08:05"),
            ("下周五 18:00 截止", "2026-12-25T18:00"),
            ("周天晚上十点截止", "2026-12-20T22:00"),
            ("12月20号 18:30 截止", "2026-12-20T18:30"),
            ("2027年1月2日 16:00截止", "2027-01-02T16:00"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(deadline(text, self.stamp), expected + "+08:00")

    def test_midnight_and_year_boundary(self):
        stamp = parse_time("2026-12-31T16:01:00Z")
        self.assertEqual(deadline("明天 00:00 截止", stamp), "2027-01-02T00:00+08:00")

    def test_do_not_guess(self):
        for text in ["今晚截止", "明天三点截止", "明天八点开会", "下午四点截止",
                     "明天上午九点开会", "明天18:00前往教室", "明天08:60截止",
                     "明天25:00截止", "2月30日18:00截止", "明天20:00截止吗？",
                     "周一18:00截止", "1月1日18:00截止", "下下周一18:00截止",
                     "取消今晚八点截止的要求", "今天17:00截止改到明天18:00",
                     "明天上午九点或下午三点截止", "明天中午两点截止", "今晚十二点截止"]:
            with self.subTest(text=text):
                self.assertIsNone(deadline(text, self.stamp))

    def test_change_keeps_latest_deadline_and_both_sources(self):
        rows = {"a": source("实验报告今晚八点截止", self.stamp),
                "b": source("实验报告截止时间改为明天下午五点", self.stamp + 1)}
        items = summarize(rows)["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["due"], "2026-12-16T17:00+08:00")
        self.assertEqual(items[0]["evidence"], ["a", "b"])

    def test_model_must_match_original_deadline(self):
        sources = {"a": source("明晚八点截止", self.stamp)}
        item = dict(text="明晚九点截止", kind="todo", evidence=["a"])
        groups = [{"items": [item]}]
        self.assertIsNone(summarize(sources, groups)["items"][0]["due"])
        item["text"] = "明天20:00截止"
        self.assertEqual(summarize(sources, groups)["items"][0]["due"], "2026-12-16T20:00+08:00")
