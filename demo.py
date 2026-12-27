"""Isolated, synthetic demo. Never instantiate a WeChat source."""
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import argparse
import threading
import webbrowser

from app import QueryServer
from collection import CollectionService
from message_query import MessageQuery, BEIJING
from message_store import Message, identity


class Example:
    def __init__(self):
        now = datetime.now(BEIJING)
        due = (now + timedelta(hours=3)).strftime("%Y年%m月%d日 %H:%M")
        self.stamp = int(now.timestamp()) - 300
        self.chats = {
            "课程通知（示例）": ["收到"] * 51 + ["https://example.org/notes", "周末一起吃饭吧", "选课名单已公布。"] + [f"实验报告 {due} 前提交。", "请确认分组名单。"],
            "课题组（示例）": ["明天下午三点开组会。", "组会改到下午四点，以这条为准。", "答辩地点待定。"]}

    @contextmanager
    def session(self):
        yield self

    def discover(self):
        return dict(version=1, account="demo", catalog_id="example", unresolved_tables=0,
                    metadata_warnings=0, conversations=[dict(username=name, title=name, kind="group")
                                                        for name in self.chats])

    def read(self, conversation):
        rows = [Message(identity(i, "example", i), self.stamp+i, text, sender_label="班长",
                        sender_status="resolved", is_self=False, server_id=str(i), local_id=str(i))
                for i, text in enumerate(self.chats[conversation], 1)]
        text = "请回复参会人数。" if "课题" in conversation else "已确认分组名单。"
        rows.append(Message(identity(101, "example", 101), self.stamp-86400, text,
                            sender_label="班长", sender_status="resolved", is_self=False))
        return SimpleNamespace(account="demo", conversation=conversation, messages=rows)


def demo_server(root, port=0):
    example = Example()
    service = CollectionService(root, lambda: example)
    service.perform("scan")
    service.perform("save", dict(account="demo", catalog_id="example", mode="selected",
                                 conversations=list(example.chats)))
    service.perform("collect")
    server = QueryServer(("127.0.0.1", port), MessageQuery(root / "messages.sqlite3"), collection=service)
    server.demo = True
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="digest-demo-") as folder, demo_server(Path(folder)) as server:
        print(server.origin, flush=True)
        worker = threading.Thread(target=server.daily.run, daemon=True)
        worker.start()
        try:
            if args.open:
                webbrowser.open(server.origin)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.daily.stop.set()
            worker.join(timeout=5)
