"""Transactional local message storage. This module never accesses WeChat."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def value_id(value) -> str:
    if isinstance(value, bytes):
        return "hex:" + value.hex()
    return str(value) if value is not None else ""


def identity(server_id, source_db: str, local_id) -> str:
    """Server IDs survive shard moves; local IDs are scoped to their shard."""
    server = value_id(server_id)
    parts = (["server", server] if server not in ("", "0", "hex:") else
             ["local", source_db, value_id(local_id)])
    if parts[0] == "local" and (not source_db or not value_id(local_id)):
        raise ValueError("message identity is missing")
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class Message:
    key: str
    sent_at: int
    content: str
    source_db: str = ""
    local_id: str = ""
    server_id: str = ""
    kind: int = 1
    sender_username: str | None = None
    sender_label: str = "unknown"
    sender_status: str = "unresolved"
    is_self: bool | None = None

    def fingerprint(self) -> str:
        # Shard/local placement is provenance, not a logical content change.
        payload = {k: v for k, v in asdict(self).items()
                   if k not in {"key", "source_db", "local_id", "server_id"}}
        return hashlib.sha256(json.dumps(payload, sort_keys=True,
                                         ensure_ascii=False).encode()).hexdigest()


class MessageStore:
    def __init__(self, path: str | Path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=15)
        self.connection.row_factory = sqlite3.Row
        try:
            version = self.connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError("unsupported message database schema")
            self.connection.executescript("""
                CREATE TABLE IF NOT EXISTS messages (
                    account TEXT NOT NULL, conversation TEXT NOT NULL,
                    message_key TEXT NOT NULL, sent_at INTEGER NOT NULL,
                    content TEXT NOT NULL, kind INTEGER NOT NULL,
                    source_db TEXT NOT NULL, local_id TEXT NOT NULL, server_id TEXT NOT NULL,
                    sender_username TEXT, sender_label TEXT NOT NULL,
                    sender_status TEXT NOT NULL, is_self INTEGER,
                    fingerprint TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
                    PRIMARY KEY (account, conversation, message_key)
                );
                CREATE INDEX IF NOT EXISTS messages_time
                    ON messages(account, conversation, sent_at);
                CREATE TABLE IF NOT EXISTS collection_state (
                    account TEXT NOT NULL, conversation TEXT NOT NULL,
                    last_attempt TEXT NOT NULL, last_success TEXT,
                    status TEXT NOT NULL, error_code TEXT,
                    source_count INTEGER NOT NULL DEFAULT 0,
                    max_event_time INTEGER,
                    PRIMARY KEY (account, conversation)
                );
                CREATE TABLE IF NOT EXISTS collection_history (
                    id INTEGER PRIMARY KEY, checked_at TEXT NOT NULL,
                    account TEXT, conversation TEXT NOT NULL,
                    status TEXT NOT NULL, error_code TEXT,
                    source_count INTEGER, inserted INTEGER, updated INTEGER,
                    unchanged INTEGER
                );
                PRAGMA user_version = 1;
            """)
        except BaseException:
            self.connection.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.connection.close()

    def ingest(self, account: str, conversation: str, messages: list[Message], *, incremental=False) -> dict:
        """A delta only describes new events. Absence from a delta is not a deletion."""
        if not account or not conversation:
            raise ValueError("account and conversation are required")
        unique = {}
        for message in messages:
            if (not message.key or not isinstance(message.content, str)
                    or type(message.sent_at) is not int or message.sent_at < 0):
                raise ValueError("invalid message")
            if message.key in unique and unique[message.key].fingerprint() != message.fingerprint():
                raise ValueError("conflicting duplicate identity in source snapshot")
            unique[message.key] = message
        now = utc_now()
        inserted = updated = unchanged = 0
        # BEGIN IMMEDIATE serializes overlapping collectors before counts are read.
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            for message in unique.values():
                old = self.connection.execute(
                    "SELECT fingerprint, first_seen FROM messages "
                    "WHERE account=? AND conversation=? AND message_key=?",
                    (account, conversation, message.key)).fetchone()
                fingerprint = message.fingerprint()
                if old is None:
                    inserted += 1
                elif old["fingerprint"] != fingerprint:
                    updated += 1
                else:
                    unchanged += 1
                self.connection.execute("""
                    INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(account,conversation,message_key) DO UPDATE SET
                        sent_at=excluded.sent_at, content=excluded.content, kind=excluded.kind,
                        source_db=excluded.source_db, local_id=excluded.local_id,
                        server_id=excluded.server_id, sender_username=excluded.sender_username,
                        sender_label=excluded.sender_label, sender_status=excluded.sender_status,
                        is_self=excluded.is_self, fingerprint=excluded.fingerprint,
                        last_seen=excluded.last_seen
                """, (account, conversation, message.key, message.sent_at, message.content,
                      message.kind, message.source_db, message.local_id, message.server_id,
                      message.sender_username, message.sender_label, message.sender_status,
                      message.is_self, fingerprint, old["first_seen"] if old else now, now))
            total, maximum = self.connection.execute(
                "SELECT COUNT(*),MAX(sent_at) FROM messages WHERE account=? AND conversation=?",
                (account, conversation)).fetchone()
            not_observed = 0 if incremental else total - len(unique)
            status = "source_incomplete" if not_observed else "ok"
            self.connection.execute("""
                INSERT INTO collection_state VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(account,conversation) DO UPDATE SET
                    last_attempt=excluded.last_attempt,
                    last_success=COALESCE(excluded.last_success,collection_state.last_success),
                    status=excluded.status,error_code=NULL,source_count=excluded.source_count,
                    max_event_time=COALESCE(
                        MAX(collection_state.max_event_time,excluded.max_event_time),
                        collection_state.max_event_time,excluded.max_event_time)
            """, (account, conversation, now, now if not not_observed else None,
                  status, None, len(unique), maximum))
            self.connection.execute("""
                INSERT INTO collection_history(checked_at,account,conversation,status,
                    source_count,inserted,updated,unchanged) VALUES (?,?,?,?,?,?,?,?)
            """, (now, account, conversation, status, len(unique), inserted, updated, unchanged))
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise
        return {"status": status, "source_rows": len(messages), "source_messages": len(unique),
                "inserted": inserted, "updated": updated, "unchanged": unchanged,
                "stored_total": total, "not_observed_in_source": not_observed}

    def record_failure(self, account: str | None, conversation: str, error_code: str) -> None:
        # Before the source identifies the active account, log an unbound failure.
        # Never assign that failure to a previously logged-in account by guessing.
        now = utc_now()
        with self.connection:
            if account:
                self.connection.execute("""
                    INSERT INTO collection_state(account,conversation,last_attempt,status,error_code)
                    VALUES (?,?,?,'failed',?) ON CONFLICT(account,conversation) DO UPDATE SET
                    last_attempt=excluded.last_attempt,status='failed',error_code=excluded.error_code
                """, (account, conversation, now, error_code))
            self.connection.execute("""
                INSERT INTO collection_history(checked_at,account,conversation,status,error_code)
                VALUES (?,?,?,'failed',?)
            """, (now, account, conversation, error_code))

    def history(self) -> list[dict]:
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM collection_history ORDER BY id")]

    def state(self, account: str, conversation: str) -> dict | None:
        row = self.connection.execute(
            "SELECT * FROM collection_state WHERE account=? AND conversation=?",
            (account, conversation)).fetchone()
        return dict(row) if row else None

    def messages(self, account: str, conversation: str) -> list[dict]:
        rows = self.connection.execute(
            "SELECT * FROM messages WHERE account=? AND conversation=? "
            "ORDER BY sent_at,message_key", (account, conversation)).fetchall()
        return [dict(row) for row in rows]
