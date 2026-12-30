"""Run an experimental, opt-in Windows notification preview workspace."""
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time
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


def collect(server, source=watch, monitor=None):
    changes = 0
    try:
        with MessageStore(server.reader.path) as store:
            for count in source(store):
                if server.daily.stop.is_set():
                    return
                changes += count
                server.preview_status = ({"changes": changes, "regions": monitor.summary(),
                                          "checked": time.monotonic()}
                                         if monitor else {"changes": changes})
    except (FeedError, OSError, ValueError, sqlite3.Error):
        pass
    if not server.daily.stop.is_set():
        error = ("选区监测已停止。请检查选区和 Windows 文字识别组件，重新启动。" if monitor else
                 "预览采集已停止。请检查 Windows 通知权限并重新启动。")
        server.preview_status = {"changes": changes, "error": error}
        server.daily.stop.set()


def main():
    if sys.platform != "win32" or not sys.stdin.isatty():
        return 1
    monitor = None
    root = Path(os.environ["LOCALAPPDATA"]) / "WeChat-Digest"
    if sys.argv[1:] == ["--row"]:
        from visible_row import RowGroup
        root /= "visible-row"
        print("选区实验模式。置顶 1 至 3 个目标会话，保持列表可见。每轮识别后等待 1.5 秒。")
        print("只框住会话名和下一行预览，避开头像与时间。不会保存图片。")
        print("首次预览不保存。后续变化以识别时间记录，可能误识别、截断或漏掉连续消息。")
        names = []
        for i in range(1, 4):
            name = input(f"第 {i} 个会话名（留空结束输入）：").strip()
            if not name:
                break
            names.append(name)
        if not names:
            return 0
        try:
            monitor = RowGroup(names)
        except ValueError as error:
            print(error)
            return 1
        print(f"请按输入顺序分别框选 {len(names)} 次。任一选区取消，整次监测停止。")
    elif not sys.argv[1:]:
        root /= "previews"
        print("仅保存启动后匹配到的微信系统通知标题和正文，不能补回遗漏消息。")
    else:
        return 1
    print("预览不含可靠账号标识。同名会话可能混合。仅限单账号使用，切换账号前请退出。")
    print("日报选择不限制采集。明文目录：", root)
    print("自动日报仅使用本地规则。输入 YES 开启，其他输入取消。Ctrl+C 停止。")
    if input("> ").strip() != "YES":
        return 0
    with preview_server(root) as server:
        print(server.origin, flush=True)
        if monitor:
            server.row_mode = True
            server.preview_status = {"changes": 0, "regions": monitor.summary()}
        worker = threading.Thread(target=collect, args=(server, monitor.watch if monitor else watch, monitor), daemon=True)
        daily = threading.Thread(target=server.daily.run, daemon=True)
        worker.start()
        daily.start()
        try:
            if not monitor:
                webbrowser.open(server.origin)
            else:
                print("查看简报请打开上方地址。选区被遮挡会暂停识别。", flush=True)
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
