"""Account-bound collection settings and local operations; private JSON only."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading


class CollectionError(ValueError):
    pass


def atomic_json(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict) or value.get("version") != 1:
            raise ValueError
        return value
    except (ValueError, OSError) as error:
        raise CollectionError("本地配置无法读取，请重新扫描并保存。") from error


class CollectionSettings:
    def __init__(self, private: Path):
        self.private = Path(private)
        self.catalog_path = self.private / "source-catalog.json"
        self.plan_path = self.private / "collection.json"

    def status(self):
        return {"catalog": load_json(self.catalog_path), "plan": load_json(self.plan_path)}

    def save_plan(self, *, account: str, catalog_id: str, mode: str, conversations: list[str]):
        catalog = load_json(self.catalog_path)
        if not catalog or account != catalog["account"] or catalog_id != catalog["catalog_id"]:
            raise CollectionError("会话列表已变化，请重新扫描后再保存。")
        if (mode not in ("selected", "all") or not isinstance(conversations, list)
                or any(not isinstance(c, str) for c in conversations)):
            raise CollectionError("采集范围无效。")
        known = {c["username"] for c in catalog["conversations"]}
        names = list(dict.fromkeys(conversations))
        if (mode == "selected" and not names) or (mode == "all" and names) or not set(names) <= known:
            raise CollectionError("请选择列表中的会话，或选择全部可识别会话。")
        plan = {"version": 1, "account": account, "mode": mode, "conversations": names}
        atomic_json(self.plan_path, plan)
        return plan

    def resolve(self, plan, catalog):
        if not plan or plan.get("account") != catalog["account"]:
            raise CollectionError("当前登录账号与采集配置不一致，请扫描并重新保存范围。")
        known = {c["username"] for c in catalog["conversations"]}
        if plan.get("mode") == "all":
            if plan.get("conversations") != []:
                raise CollectionError("全部会话配置无效，请重新保存。")
            names = [c["username"] for c in catalog["conversations"]]
        elif plan.get("mode") == "selected":
            names = plan.get("conversations")
            if not isinstance(names, list) or any(not isinstance(n, str) for n in names) or not set(names) <= known:
                raise CollectionError("部分已选会话当前无法识别，请重新扫描并确认范围。")
        else:
            raise CollectionError("采集范围配置无效。")
        if not names:
            raise CollectionError("没有可采集的会话。")
        return list(dict.fromkeys(names))

    def decorate(self, data, account_id=None):
        catalog = load_json(self.catalog_path)
        if not catalog:
            return data
        titles = {c["username"]: c["title"] for c in catalog["conversations"]}
        for account in data.get("accounts", []):
            if account["id"] == catalog["account"]:
                for conversation in account["conversations"]:
                    conversation["title"] = titles.get(conversation["conversation"], conversation["title"])
        if account_id == catalog["account"]:
            for message in data.get("messages", []):
                message["conversation_title"] = titles.get(message["conversation"], message["conversation_title"])
        return data


def collect_configured(source, store, settings, on_error=None, *, expected=None):
    from collector import collect_once
    plan = load_json(settings.plan_path)
    if not plan:
        raise CollectionError("尚未保存采集范围，请先在工作台扫描并保存。")
    if expected is not None and expected != plan:
        raise CollectionError("Scope changed")
    with source.session() as session:
        catalog = session.discover()
        atomic_json(settings.catalog_path, catalog)
        names = settings.resolve(plan, catalog)
        result = collect_once(session, store, names, on_error=on_error)
        if expected is not None:
            result["included"] = names
        return result


class CollectionService:
    def __init__(self, private: Path, source_factory=None):
        self.settings = CollectionSettings(private)
        self.source_factory = source_factory
        self.lock = threading.Lock()

    def _source(self):
        if self.source_factory:
            return self.source_factory()
        from wechat_source import WeChatSource
        return WeChatSource(Path(__file__).resolve().parent.parent / ".tools/wechat-chat-export",
                            self.settings.private)

    def perform(self, operation, values=None):
        if not self.lock.acquire(blocking=False):
            raise CollectionError("已有微信读取操作正在运行，请稍后重试。")
        try:
            if operation == "save":
                return {"plan": self.settings.save_plan(**(values or {}))}
            if operation == "scan":
                with self._source().session() as session:
                    catalog = session.discover()
                atomic_json(self.settings.catalog_path, catalog)
                return self.settings.status()
            if operation in ("collect", "daily"):
                from message_store import MessageStore
                with MessageStore(self.settings.private / "messages.sqlite3") as store:
                    return collect_configured(self._source(), store, self.settings,
                                              expected=values if operation == "daily" else None)
            raise CollectionError("未知操作。")
        finally:
            self.lock.release()
