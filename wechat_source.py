"""Reviewed local database adapter; no window control or message sending."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
import hashlib
import importlib
from importlib.metadata import version
from pathlib import Path
import subprocess
import sys
import tempfile

from message_store import Message, identity, value_id
from probe import UPSTREAM_COMMIT


@dataclass(frozen=True)
class Snapshot:
    account: str
    conversation: str
    messages: list[Message]


class WeChatSource:
    def __init__(self, upstream: Path, private: Path):
        self.upstream = upstream.resolve()
        self.private = private.resolve()
        self.private.mkdir(parents=True, exist_ok=True)
        self.core = None

    def _load(self):
        actual = subprocess.run(["git", "-C", str(self.upstream), "rev-parse", "HEAD"],
                                capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(self.upstream), "status", "--porcelain",
                                "--untracked-files=no"], capture_output=True, text=True,
                               check=True, timeout=30).stdout.strip()
        if actual != UPSTREAM_COMMIT or dirty:
            raise ValueError("reference source is not the clean reviewed commit")
        if version("wechatauto-replica") != "1.2.4.4":
            raise ValueError("unexpected database dependency version")
        sys.path.insert(0, str(self.upstream))
        self.core = importlib.import_module("exporter_core")
        if Path(self.core.__file__).resolve() != self.upstream / "exporter_core.py":
            raise ValueError("reference module resolved to an unexpected path")

    def read(self, conversation: str) -> Snapshot:
        with (self.private / "collector-source.log").open("a", encoding="utf-8") as log:
            with redirect_stdout(log), redirect_stderr(log):
                if self.core is None:
                    self._load()
                core = self.core
                # The dependency keeps one console handler. Rebind it before each read.
                import logging
                for handler in logging.getLogger().handlers:
                    if type(handler) is logging.StreamHandler:
                        # The previous poll's private log is closed; setStream()
                        # would try to flush that closed stream before rebinding.
                        if getattr(handler.stream, "closed", False):
                            handler.stream = log
                        else:
                            handler.setStream(log)
                with tempfile.TemporaryDirectory(prefix="collect-", dir=self.private) as directory:
                    with core._upstream_sensitive_sandbox(Path(directory)):
                        db = core.WeChatDB(workdir=directory)
                        account = hashlib.sha256(("wechat:" + db.account).encode()).hexdigest()
                        rows = core.load_rows(db, conversation)
                        if not rows:
                            raise ValueError("source returned no rows; not treated as a successful empty read")
                        messages = []
                        for row in rows:
                            kind = core.low_type(row.get("local_type") or 0)
                            sender, strip_prefix = core.resolve_sender(
                                row, conversation.endswith("@chatroom"), conversation,
                                "文件传输助手" if conversation == "filehelper" else conversation,
                                {}, db.wxid)
                            content = (core.parse_content(
                                row.get("local_type"), row.get("message_content"),
                                row.get("compress_content"),
                                group_prefix_strip=conversation.endswith("@chatroom") and strip_prefix)
                                if kind in (1, 10000) else f"[未解析的消息类型：{kind}]")
                            stamp = core._normalize_timestamp(row.get("create_time"))
                            if not stamp:
                                raise ValueError("message has no valid event timestamp")
                            messages.append(Message(
                                key=identity(row.get("server_id"), row.get("_db_rel", ""),
                                             row.get("local_id")),
                                sent_at=stamp, content=content, kind=kind,
                                source_db=row.get("_db_rel", ""), local_id=value_id(row.get("local_id")),
                                server_id=value_id(row.get("server_id")),
                                sender_username=sender["sender_username"],
                                sender_label=sender["sender"], sender_status=sender["sender_status"],
                                is_self=sender["is_self"]))
                        del rows, db
                    return Snapshot(account, conversation, messages)
