"""Reviewed local database adapter; no window control or message sending."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import dataclass
import hashlib
import importlib
from importlib.metadata import version
from pathlib import Path
import subprocess
import sys
import tempfile
import re
import secrets

from message_store import Message, identity, value_id
from probe import UPSTREAM_COMMIT
from message_store import utc_now


@dataclass(frozen=True)
class Snapshot:
    account: str
    conversation: str
    messages: list[Message]


def discover_conversations(core, db) -> dict:
    """Map actual message-table hashes through contact/session metadata only."""
    names = {"filehelper": "文件传输助手"}
    times = {}
    warnings = 0
    for item in db._db_files:
        rel, path = item[:2]
        basename = Path(str(path)).name.casefold()
        if basename not in {"contact.db", "session.db"}:
            continue
        connection = None
        try:
            connection = db._open(rel)
            if basename == "contact.db":
                for username, nick, remark in connection.execute("SELECT username,nick_name,remark FROM contact"):
                    if isinstance(username, str) and re.fullmatch(r"[\w.@:-]+", username, re.ASCII):
                        names[username] = str(remark or nick or username)
            else:
                for username, stamp in connection.execute(
                        "SELECT username,last_timestamp FROM SessionTable WHERE is_hidden=0"):
                    if isinstance(username, str) and re.fullmatch(r"[\w.@:-]+", username, re.ASCII):
                        names.setdefault(username, username)
                        times[username] = core._normalize_timestamp(stamp)
        except Exception:
            warnings += 1
        finally:
            if connection is not None:
                connection.close()
    names["filehelper"] = "文件传输助手"
    if db.wxid:
        names.setdefault(db.wxid, db.wxid)
    hashes = core._batch_message_hashes(db)
    mapped = {hashlib.md5(name.encode()).hexdigest(): name for name in names}
    conversations = []
    for digest in hashes:
        username = mapped.get(digest)
        if not username or username == db.wxid:
            continue
        if username != "filehelper" and (username.casefold() in core._BATCH_SPECIAL_EXACT
                                         or username.casefold().startswith(core._BATCH_SPECIAL_PREFIXES)):
            continue
        conversations.append({"username": username, "title": names[username],
                              "kind": "helper" if username == "filehelper" else
                              "group" if username.endswith("@chatroom") else "private",
                              "last_message": times.get(username)})
    conversations.sort(key=lambda c: (-(c["last_message"] or 0), c["username"]))
    return {"version": 1, "account": hashlib.sha256(("wechat:" + db.account).encode()).hexdigest(),
            "checked_at": utc_now(), "catalog_id": secrets.token_hex(16),
            "conversations": conversations, "unresolved_tables": len(hashes - mapped.keys()),
            "metadata_warnings": warnings}


class SourceSession:
    def __init__(self, core, db):
        self.core, self.db = core, db
        self.account = hashlib.sha256(("wechat:" + db.account).encode()).hexdigest()
        self.titles = {}

    def discover(self):
        catalog = discover_conversations(self.core, self.db)
        self.titles = {c["username"]: c["title"] for c in catalog["conversations"]}
        return catalog

    def read(self, conversation: str) -> Snapshot:
        core, db = self.core, self.db
        rows = core.load_rows(db, conversation)
        if not rows:
            raise ValueError("source returned no rows; not treated as a successful empty read")
        messages = []
        for row in rows:
            kind = core.low_type(row.get("local_type") or 0)
            sender, strip_prefix = core.resolve_sender(
                row, conversation.endswith("@chatroom"), conversation,
                self.titles.get(conversation, "文件传输助手" if conversation == "filehelper" else conversation),
                self.titles, db.wxid)
            content = (core.parse_content(row.get("local_type"), row.get("message_content"),
                                         row.get("compress_content"),
                                         group_prefix_strip=conversation.endswith("@chatroom") and strip_prefix)
                       if kind in (1, 10000) else f"[未解析的消息类型：{kind}]")
            stamp = core._normalize_timestamp(row.get("create_time"))
            if not stamp:
                raise ValueError("message has no valid event timestamp")
            messages.append(Message(
                key=identity(row.get("server_id"), row.get("_db_rel", ""), row.get("local_id")),
                sent_at=stamp, content=content, kind=kind,
                source_db=row.get("_db_rel", ""), local_id=value_id(row.get("local_id")),
                server_id=value_id(row.get("server_id")), sender_username=sender["sender_username"],
                sender_label=sender["sender"], sender_status=sender["sender_status"], is_self=sender["is_self"]))
        return Snapshot(self.account, conversation, messages)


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

    @contextmanager
    def session(self):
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
                        session = SourceSession(core, db)
                        try:
                            yield session
                        finally:
                            # Drop references before TemporaryDirectory removes decrypted copies.
                            session.db = None
                            del db

    def read(self, conversation: str) -> Snapshot:
        with self.session() as session:
            return session.read(conversation)
