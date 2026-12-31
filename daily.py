"""Beijing reports. Cloud processing requires separate, scope-bound consent."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
import hashlib
import json
import re
import sqlite3
import threading

from collection import CollectionError, atomic_json, load_json
from brief import summarize
from digest import SnapshotTooLarge, build_result, make_batches, read_snapshot
from message_query import BEIJING
from message_store import utc_now
from model_client import ModelSettings, ChatClient, DEEPSEEK_MODEL, DEEPSEEK_URL


DAY = timedelta(days=1)


def scope_id(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


class Daily:
    def __init__(self, reader, collection):
        self.reader = reader
        self.collection = collection
        self.root = collection.settings.private
        self.path = self.root / "daily.json"
        self.folder = self.root / "daily"
        self.stop = threading.Event()

    @contextmanager
    def exclusive(self):
        # A dedicated lock DB avoids blocking message ingestion across app instances.
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.root / "daily-lock.sqlite3", timeout=0)) as db:
            try:
                db.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                raise CollectionError("日报正在执行，请稍后重试。") from exc
            yield

    def plan(self):
        return load_json(self.collection.settings.plan_path)

    def cloud_offer(self):
        if getattr(self.collection, "previews_only", False):
            return None  # Notification titles cannot establish account or sender identity.
        plan = self.plan()
        if not plan or plan.get("mode") != "selected" or not plan.get("conversations"):
            return None
        config = ModelSettings(self.root).read()
        if not (config.get("environment") and config["mode"] == "model"
                and config["model"] == DEEPSEEK_MODEL and config["base_url"] == DEEPSEEK_URL):
            return None
        return {"scope": scope_id(plan), "selected": plan["conversations"], "revision": config["revision"],
                "model": DEEPSEEK_MODEL, "base_url": DEEPSEEK_URL,
                "count": len(plan["conversations"])}

    def configure(self, enabled, at, now=None, *, consent=None):
        if type(enabled) is not bool or not isinstance(at, str) or not re.fullmatch(
                r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
            raise CollectionError("请设置有效的北京时间。")
        with self.exclusive():
            plan = self.plan() if enabled else None
            if enabled and not plan:
                raise CollectionError("请先保存采集范围。")
            if consent is not None and (not enabled or consent != self.cloud_offer()
                                        or consent.get("scope") != scope_id(plan)):
                raise CollectionError("请重新确认指定会话、DeepSeek 设置和日报授权。")
            now = (now or datetime.now(BEIJING)).astimezone(BEIJING)
            old = load_json(self.path) or {}
            scope = scope_id(plan)
            due = old["due"] if old.get("scope") == scope and old.get("enabled") else str(now.date())
            atomic_json(self.path, dict(version=1, enabled=enabled, at=at, scope=scope, consent=consent,
                                        due=due, oversized=old.get("oversized", []) if old.get("scope") == scope else [],
                                        status="等待执行" if enabled else "已关闭"))
        return self.status()

    def status(self):
        state = load_json(self.path) or dict(enabled=False, at="08:00", status="未开启")
        reports = sorted((p.stem for p in self.folder.glob("*.json")
                          if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}-[a-f0-9]{64}", p.stem)), reverse=True)
        try:
            offer = self.cloud_offer()
        except (ValueError, OSError):
            offer = None
        return {**state, "reports": reports, "offer": offer}

    def report(self, key):
        if key not in self.status()["reports"]:
            raise CollectionError("未找到该日报。")
        result = load_json(self.folder / (key + ".json"))
        if not result or "sources" not in result:
            raise CollectionError("无法读取日报。")
        if "brief" not in result or any("due" not in row for row in result["brief"]["items"]):
            result["brief"] = summarize(result["sources"], result["groups"] if result.get("mode") == "model" else None)
        self.annotate_preview(result)
        return result

    def annotate_preview(self, result):
        if getattr(self.collection, "previews_only", False):
            result["coverage"] = "previews_only"

    def tick(self, now=None):
        now = (now or datetime.now(BEIJING)).astimezone(BEIJING)
        if not self.path.exists():
            return
        with self.exclusive():
            state = load_json(self.path)
            if not state["enabled"]:
                return
            due = date.fromisoformat(state["due"])
            if now < datetime.fromisoformat(f"{due}T{state['at']}").replace(tzinfo=BEIJING):
                return
            if now.timestamp() < state.get("retry", 0):
                return
            try:
                plan = self.plan()
                if not plan or scope_id(plan) != state["scope"]:
                    state.update(enabled=False, status="采集范围已变更，请重新开启日报。")
                else:
                    self.generate(state, plan, due)
            except SnapshotTooLarge:
                # A fixed snapshot limit cannot be resolved by repeated source reads.
                state.setdefault("oversized", []).append(str(due - DAY))
                state.update(status="当日消息超限，请按时段手动整理。", due=str(due + DAY))
                state.pop("retry", None)
            except Exception:
                state.update(status="生成失败，15 分钟后重试。请检查消息来源、会话范围和本地存储。",
                             retry=now.timestamp() + 900)
            atomic_json(self.path, state)

    def generate(self, state, plan, due):
        day = due - DAY
        path = self.folder / f"{day}-{state['scope']}.json"
        outcome = ""
        if not path.exists():
            state.update(status=f"正在整理 {day} 的消息")
            atomic_json(self.path, state)
            collected = self.collection.perform("daily", plan)
            if collected["status"] != "ok":
                raise CollectionError("Incomplete collection")
            selection = dict(account=plan["account"], mode="all", conversation="",
                             start=f"{day}T00:00", end=f"{due}T00:00")
            messages, window = read_snapshot(self.reader, selection, included=collected["included"])
            self.collection.settings.decorate({"messages": messages}, plan["account"])
            consent = state.get("consent")
            if consent:
                sources, batches = make_batches(messages)
            else:
                sources = {f"m{i}": row for i, row in enumerate(messages, 1)}
                batches = []
            job = dict(selection=selection, range=window, sources=sources, batches=batches,
                       prepared_at=utc_now(), config={"mode": "offline"})
            result = build_result(job, None, lambda _: None)
            if consent and batches:
                outcome = " · 已用本地规则"
                try:
                    # A durable attempt flag prevents duplicate billing after interruption.
                    if consent != self.cloud_offer():
                        state["consent"] = None
                        outcome += "（配置变化，授权已解除）"
                    elif len(batches) > 10:
                        outcome += "（超过 10 批）"
                    elif not path.with_suffix(".attempt").exists():
                        config = ModelSettings(self.root).read()
                        if (config["revision"] != consent["revision"] or config["mode"] != "model"
                                or config["base_url"] != DEEPSEEK_URL or config["model"] != DEEPSEEK_MODEL):
                            raise CollectionError("Model settings changed")
                        self.folder.mkdir(parents=True, exist_ok=True)
                        path.with_suffix(".attempt").touch(exist_ok=False)
                        result = build_result(dict(job, config=config), ChatClient, lambda _: None)
                        outcome = " · DeepSeek"
                except Exception:
                    outcome += "（模型不可用，未重试）"
                result["daily_status"] = outcome
            self.annotate_preview(result)
            atomic_json(path, result)
        else:
            self.report(path.stem)  # Recover after a crash between the two atomic writes.
        state.update(due=str(due + DAY), status=f"{day} 日报已保存{outcome}")
        state.pop("retry", None)

    def run(self):
        while not self.stop.is_set():
            try:
                self.tick()
            except (CollectionError, OSError, sqlite3.Error, ValueError, KeyError, TypeError):
                print("Daily schedule unavailable or busy; retrying in 30s.", flush=True)
            self.stop.wait(30)
