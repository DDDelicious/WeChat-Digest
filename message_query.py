"""Read-only queries over collected messages; never accesses the WeChat process."""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3

BEIJING = timezone(timedelta(hours=8))


class QueryError(ValueError):
    pass


class QueryChanged(QueryError):
    pass


class StorageUnavailable(RuntimeError):
    pass


def parse_time(value: str) -> int:
    """Second precision; offset-less form values are Beijing time, not host time."""
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?", value):
        raise QueryError("请填写有效的开始和结束时间，精确到分钟或秒。")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=BEIJING)
        stamp = int(parsed.timestamp())
        if stamp < 0:
            raise ValueError
        return stamp
    except (ValueError, OverflowError, OSError) as error:
        raise QueryError("时间无效，请检查日期与时区。") from error


def display_time(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, BEIJING).isoformat(timespec="seconds")


def conversation_title(username: str) -> str:
    # No contact names have been collected yet. Do not invent them.
    return "文件传输助手" if username == "filehelper" else username


class MessageQuery:
    def __init__(self, path: str | Path, cursor_secret: bytes | None = None):
        self.path = Path(path).resolve()
        self.secret = cursor_secret if cursor_secret is not None else secrets.token_bytes(32)

    @contextmanager
    def _read(self):
        if not self.path.is_file():
            raise StorageUnavailable("尚无采集数据库，请先运行采集器。")
        connection = None
        try:
            connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=5)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
            if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise StorageUnavailable("采集数据库版本不受支持。")
            yield connection
        except sqlite3.Error as error:
            raise StorageUnavailable("暂时无法读取采集数据库，请稍后重试。") from error
        finally:
            if connection is not None:
                connection.close()

    def catalog(self) -> dict:
        if not self.path.exists():
            return {"available": False, "accounts": [], "latest_attempt": None}
        with self._read() as db:
            accounts = []
            for index, row in enumerate(db.execute(
                    "SELECT account,COUNT(*) AS total FROM messages GROUP BY account ORDER BY account"), 1):
                conversations = []
                for item in db.execute("""
                    SELECT m.conversation,COUNT(*) AS total,MIN(m.sent_at) AS first_message,
                        MAX(m.sent_at) AS last_message,s.status,s.last_attempt,s.last_success
                    FROM messages m LEFT JOIN collection_state s
                        ON s.account=m.account AND s.conversation=m.conversation
                    WHERE m.account=? GROUP BY m.conversation ORDER BY last_message DESC,m.conversation
                """, (row["account"],)):
                    entry = dict(item)
                    entry["title"] = conversation_title(entry["conversation"])
                    conversations.append(entry)
                accounts.append({"id": row["account"], "label": f"本地账号 {index}",
                                 "total": row["total"], "conversations": conversations})
            latest = db.execute(
                "SELECT checked_at,status,error_code FROM collection_history ORDER BY id DESC LIMIT 1"
            ).fetchone()
            return {"available": True, "accounts": accounts,
                    "latest_attempt": dict(latest) if latest else None}

    def _encode_cursor(self, scope: str, revision: int, row) -> str:
        payload = json.dumps({"scope": scope, "revision": revision,
                              "after": [row["sent_at"], row["conversation"], row["message_key"]]},
                             separators=(",", ":")).encode()
        signature = hmac.digest(self.secret, payload, "sha256")
        return base64.urlsafe_b64encode(signature + payload).decode()

    def _decode_cursor(self, cursor: str, scope: str, revision: int) -> list:
        try:
            if len(cursor) > 2048:
                raise ValueError
            data = base64.b64decode(cursor, altchars=b"-_", validate=True)
            signature, payload = data[:32], data[32:]
            if not hmac.compare_digest(signature, hmac.digest(self.secret, payload, "sha256")):
                raise ValueError
            parsed = json.loads(payload)
            after = parsed["after"]
            if (parsed["scope"] != scope or type(parsed["revision"]) is not int
                    or not isinstance(after, list) or len(after) != 3
                    or type(after[0]) is not int or not all(isinstance(s, str) for s in after[1:])):
                raise ValueError
            if parsed["revision"] != revision:
                raise QueryChanged("采集数据已更新，请重新查询，避免遗漏新同步的消息。")
            return after
        except QueryChanged:
            raise
        except (ValueError, KeyError, TypeError, UnicodeError) as error:
            raise QueryError("分页凭据已失效，请重新查询。") from error

    def query(self, *, account: str, mode: str, start: str, end: str,
              conversation: str = "", limit: int = 50, cursor: str = "", included=None) -> dict:
        if not account:
            raise QueryError("请选择一个账号；不同账号不会合并查询。")
        if mode not in ("all", "conversation"):
            raise QueryError("请选择全部已采集会话或单个会话。")
        if (mode == "conversation" and not conversation) or (mode == "all" and conversation):
            raise QueryError("查询范围与会话选择不一致。")
        if type(limit) is not int or not 1 <= limit <= 200:
            raise QueryError("每页数量须为 1 到 200。")
        lower, upper = parse_time(start), parse_time(end)
        if lower >= upper:
            raise QueryError("结束时间必须晚于开始时间。")
        scope = hashlib.sha256(json.dumps(
            [account, mode, conversation, lower, upper, included], separators=(",", ":")).encode()).hexdigest()
        with self._read() as db:
            if included is None and not db.execute("SELECT 1 FROM messages WHERE account=? LIMIT 1", (account,)).fetchone():
                raise QueryError("所选账号尚无已采集消息，请刷新会话列表。")
            if conversation and not db.execute(
                    "SELECT 1 FROM messages WHERE account=? AND conversation=? LIMIT 1",
                    (account, conversation)).fetchone():
                raise QueryError("该会话不在所选账号的已采集范围内。")
            selection = "account=?"
            parameters = [account]
            if conversation:
                selection += " AND conversation=?"
                parameters.append(conversation)
            if included is not None:
                selection += " AND conversation IN (SELECT value FROM json_each(?))"
                parameters.append(json.dumps(included))
            # Invalidate paging only when messages changed, not on an unchanged poll.
            revision = db.execute(
                f"SELECT COALESCE(MAX(id),0) FROM collection_history WHERE {selection} "
                "AND (inserted>0 OR updated>0)", parameters).fetchone()[0]
            where = selection + " AND sent_at>=? AND sent_at<?"
            values = parameters + [lower, upper]
            total = db.execute(f"SELECT COUNT(*) FROM messages WHERE {where}", values).fetchone()[0]
            after = self._decode_cursor(cursor, scope, revision) if cursor else None
            if after:
                where += " AND (sent_at,conversation,message_key)>(?,?,?)"
                values += after
            rows = db.execute(
                f"SELECT message_key,conversation,sent_at,content,kind,sender_label,"
                f"sender_status,is_self FROM messages WHERE {where} "
                "ORDER BY sent_at,conversation,message_key LIMIT ?", values + [limit + 1]).fetchall()
            has_more = len(rows) > limit
            rows = rows[:limit]
            messages = [{"id": r["message_key"], "conversation": r["conversation"],
                         "conversation_title": conversation_title(r["conversation"]),
                         "sent_at": r["sent_at"], "sent_at_text": display_time(r["sent_at"]),
                         "content": r["content"], "kind": r["kind"],
                         "sender": r["sender_label"], "sender_status": r["sender_status"],
                         "is_self": None if r["is_self"] is None else bool(r["is_self"])} for r in rows]
            return {"total": total, "messages": messages,
                    "next_cursor": self._encode_cursor(scope, revision, rows[-1]) if has_more else None,
                    "range": {"start": display_time(lower), "end_exclusive": display_time(upper),
                              "timezone": "UTC+08:00"}}
