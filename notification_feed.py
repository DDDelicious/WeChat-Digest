"""Opt-in Windows toast previews. Titles are buckets, not verified chat identities."""
from collections import defaultdict
from pathlib import Path
import json
import os
import subprocess

from message_store import Message, identity


class FeedError(Exception):
    pass


def parse_frame(line):
    try:
        data = json.loads(line)
    except (ValueError, TypeError):
        raise FeedError("通知接口返回格式错误。") from None
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        if isinstance(data, dict) and data.get("error") == "permission":
            raise FeedError("Windows 未允许通知访问，已停止。")
        raise FeedError("无法打开 Windows 通知接口，已停止。")
    return data["rows"]


def preview(row):
    if not isinstance(row, dict):
        return None
    token, stamp = row.get("id"), row.get("time")
    title, body = row.get("title"), row.get("body")
    if (not isinstance(token, str) or not token.isdecimal() or len(token) > 10
            or type(stamp) is not int or not 0 < stamp < 253402214400000
            or not isinstance(title, str) or not isinstance(body, str)):
        return None
    title, body = title.strip(), body.strip()
    if (not title or len(title) > 256 or title.casefold() in {"微信", "wechat", "weixin"}
            or not body or len(body) > 16000 or body in {"你收到了一条消息", "你收到一条新消息", "新消息"}):
        return None
    local = f"{token}:{stamp}"
    return title, Message(identity(None, "windows-toast", local), stamp // 1000, body,
                          source_db="windows-toast", local_id=local, sender_label="通知预览")


class Feed:
    def __init__(self, store):
        self.store = store
        self.previous = {}

    def accept(self, rows):
        # Keep only fingerprints between polls. A dismissed toast must not erase history.
        current = {}
        for row in rows:
            parsed = preview(row)
            if parsed:
                title, message = parsed
                current[title, message.key] = message
        fingerprints = {key: msg.fingerprint() for key, msg in current.items()}
        changes = defaultdict(list)
        for key, fingerprint in fingerprints.items():
            if self.previous.get(key) != fingerprint:
                changes[key[0]].append(current[key])
        count = 0
        for title, messages in changes.items():
            result = self.store.ingest("notification-preview", title, messages, incremental=True)
            count += result["inserted"] + result["updated"]
        self.previous = fingerprints
        return count


def frames(script_name, *args):
    script = Path(__file__).with_name(script_name)
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    with subprocess.Popen([str(shell), "-NoProfile", "-NonInteractive", "-File", str(script),
                           *args, "-OwnerId", str(os.getpid())],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                          creationflags=subprocess.CREATE_NO_WINDOW, env={
                              k: v for k, v in os.environ.items()
                              if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
                                               "APPDATA", "PROGRAMDATA", "PROGRAMFILES", "PATH", "PSMODULEPATH"}
                          }) as process:
        try:
            yield from process.stdout
            raise FeedError("通知读取进程已退出。")
        finally:
            if process.poll() is None:
                process.terminate()


def watch(store):
    feed = Feed(store)
    for line in frames("windows_notifications.ps1", "-Mode", "Watch"):
        yield feed.accept(parse_frame(line))
