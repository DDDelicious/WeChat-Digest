"""Independently verify each explicitly selected two-line preview."""
import json
import re
import time

from message_store import Message, identity
from notification_feed import FeedError, frames


def clean(text):
    # Windows OCR puts artificial spaces between adjacent Chinese characters.
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", text.strip())


class RowMonitor:
    def __init__(self, title):
        self.title = clean(title)
        if not self.title or len(self.title) > 128:
            raise ValueError("请填写一个会话名。")
        self.last = self.pending = None
        self.status = "等待完成所有框选"
        self.changes = 0
        self.state = "waiting"
        self.last_change = None

    def sample(self, store, lines, stamp):
        confirmed = isinstance(lines, dict) and lines.get("confirmed") is True
        if isinstance(lines, dict):
            lines = lines.get("lines")
        if (not isinstance(lines, list) or len(lines) != 2 or
                any(not isinstance(x, str) or not x.strip() for x in lines)):
            self.pending = None
            self.state = "paused"
            self.status = "暂停 · 请露出选区并保留两行文字"
            return 0
        if clean(lines[0]) != self.title:
            self.pending = None
            self.state = "paused"
            self.status = "暂停 · 会话名不匹配，请检查置顶和选区"
            return 0
        body = clean(lines[1])
        repeated = body == self.pending
        self.pending = body
        if not repeated and not confirmed:
            self.state = "checking"
            self.status = "正在复核预览"
            return 0
        self.state = "active"
        self.status = "正在监测"
        if self.last is None or self.last == body:
            self.last = body
            return 0
        local = str(stamp)
        message = Message(identity(None, "visible-row", local), stamp // 1000, body,
                          source_db="visible-row", local_id=local, sender_label="屏幕预览（OCR）")
        result = store.ingest("visible-row", self.title, [message], incremental=True)
        self.changes += result["inserted"]
        self.last_change = stamp
        self.last = body
        return result["inserted"]


class RowGroup:
    def __init__(self, names):
        if not 1 <= len(names) <= 3:
            raise ValueError("请选择 1 至 3 个会话。")
        self.rows = [RowMonitor(name) for name in names]
        if len({row.title for row in self.rows}) != len(self.rows):
            raise ValueError("会话名称重复，无法区分。")

    def summary(self):
        # Positions identify regions. Do not echo titles or preview text to status clients.
        return [{"status": row.status, "state": row.state, "changes": row.changes,
                 "last_change": row.last_change} for row in self.rows]

    def sample(self, store, pairs, stamp):
        if not isinstance(pairs, list) or len(pairs) != len(self.rows):
            raise FeedError("选区数量不一致，请重新启动。")
        return sum(row.sample(store, pair, stamp) for row, pair in zip(self.rows, pairs))

    def watch(self, store):
        for line in frames("visible_row.ps1", "-Count", str(len(self.rows))):
            try:
                pairs = json.loads(line)["pairs"]
            except (ValueError, KeyError, TypeError):
                raise FeedError("选区无效或操作已取消。") from None
            yield self.sample(store, pairs, time.time_ns() // 1_000_000)
