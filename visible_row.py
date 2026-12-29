"""An explicitly selected two-line preview, never a full conversation."""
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
        self.status = "等待选区"

    def sample(self, store, lines, stamp):
        if (not isinstance(lines, list) or len(lines) != 2 or
                any(not isinstance(x, str) or not x.strip() for x in lines)):
            self.pending = None
            self.status = "暂停 · 请让微信选区保持可见，并确保只有两行"
            return 0
        if clean(lines[0]) != self.title:
            self.pending = None
            self.status = "暂停 · 会话名不匹配，请检查置顶和选区"
            return 0
        body = clean(lines[1])
        if body != self.pending:
            self.pending = body
            self.status = "正在复核预览"
            return 0
        self.status = "正在监测 · 首次预览作为基准，只保存后续变化"
        if self.last is None or self.last == body:
            self.last = body
            return 0
        local = str(stamp)
        message = Message(identity(None, "visible-row", local), stamp // 1000, body,
                          source_db="visible-row", local_id=local, sender_label="屏幕预览（OCR）")
        result = store.ingest("visible-row", self.title, [message], incremental=True)
        self.last = body
        return result["inserted"]

    def watch(self, store):
        for line in frames("visible_row.ps1"):
            try:
                lines = json.loads(line)["lines"]
            except (ValueError, KeyError, TypeError):
                raise FeedError("选区无效或操作已取消。") from None
            yield self.sample(store, lines, time.time_ns() // 1_000_000)
