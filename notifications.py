"""Run an experimental, opt-in Windows notification preview workspace."""
import os
from pathlib import Path
import sqlite3
import sys
import threading
import webbrowser

from message_store import MessageStore
from notification_feed import FeedError, watch
from workspace import workspace_server


def preview_server(root):
    database = root / "messages.sqlite3"
    with MessageStore(database):
        pass
    server = workspace_server(database, root / "reports")
    server.collection.previews_only = True
    server.preview_status = {"changes": 0}
    return server


def collect(server, source=watch):
    changes = 0
    try:
        with MessageStore(server.reader.path) as store:
            for count in source(store):
                if server.daily.stop.is_set():
                    return
                changes += count
                server.preview_status = {"changes": changes}
    except (FeedError, OSError, ValueError, sqlite3.Error):
        pass
    if not server.daily.stop.is_set():
        server.preview_status = {"changes": changes, "error": "预览采集已停止。请检查 Windows 通知权限并重新启动。"}
        server.daily.stop.set()


def main():
    if sys.platform != "win32" or not sys.stdin.isatty():
        return 1
    root = Path(os.environ["LOCALAPPDATA"]) / "WeChat-Digest" / "previews"
    print("仅保存启动后匹配到的微信系统通知标题和正文，不能补回遗漏消息。")
    print("通知不含可靠账号标识。同名会话可能混合。仅限单账号使用，切换账号前请退出。")
    print("保存所有可识别预览，日报选择不限制采集。明文目录：", root)
    print("自动日报仅使用本地规则。输入 YES 开启，其他输入取消。Ctrl+C 停止。")
    if input("> ").strip() != "YES":
        return 0
    with preview_server(root) as server:
        print(server.origin, flush=True)
        worker = threading.Thread(target=collect, args=(server,), daemon=True)
        daily = threading.Thread(target=server.daily.run, daemon=True)
        worker.start()
        daily.start()
        try:
            webbrowser.open(server.origin)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.daily.stop.set()
            worker.join(timeout=7)
            daily.join(timeout=10)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
