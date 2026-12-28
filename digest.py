"""Prepare bounded message snapshots and generate private, cited digest jobs."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import secrets
import threading
import time

from brief import summarize
from collection import CollectionSettings, atomic_json
from message_store import utc_now
from model_client import ChatClient, DigestError, ModelSettings, endpoint_info

# All original messages remain available for evidence in the browser.
MAX_MESSAGES = 20_000
MAX_CHARACTERS = 2_400_000
BATCH_CHARACTERS = 6000
MAX_BATCHES = 60


class SnapshotTooLarge(DigestError):
    pass


def read_snapshot(reader, selection, **filters):
    if not isinstance(selection, dict) or set(selection) != {"account", "mode", "conversation", "start", "end"}:
        raise DigestError("摘要查询条件不完整，请重新选择范围。")
    if any(not isinstance(value, str) for value in selection.values()):
        raise DigestError("摘要查询条件无效，请重新选择范围。")
    messages, cursor, total, characters = [], "", None, 0
    while True:
        page = reader.query(**selection, **filters, limit=200, cursor=cursor)
        if page["total"] > MAX_MESSAGES:
            raise SnapshotTooLarge(f"本次最多处理 {MAX_MESSAGES} 条消息，请缩小时间范围。")
        characters += sum(len(m["content"]) for m in page["messages"])
        if characters > MAX_CHARACTERS:
            raise SnapshotTooLarge("本次消息正文过长，请缩小时间范围。")
        total = page["total"]
        messages.extend(page["messages"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    if len(messages) != total:
        raise DigestError("读取期间消息已变化，请重新准备摘要。")
    return messages, page["range"]


def make_batches(messages):
    sources = {}
    by_conversation = OrderedDict()
    for index, message in enumerate(messages, 1):
        ref = "m" + str(index)
        sources[ref] = message
        if message["kind"] in (1, 10000) and message["content"].strip():
            by_conversation.setdefault(message["conversation"], []).append((ref, message))
    batches = []
    speakers = {}
    for conversation, entries in by_conversation.items():
        current, size = [], 0
        for ref, message in entries:
            speaker = ("我" if message["is_self"] is True else "系统" if message["kind"] == 10000 else
                       speakers.setdefault((conversation, message["sender"]), f"发送者{len(speakers) + 1}"))
            text = message["content"]
            # Split long originals into explicit parts; local evidence retains the whole original.
            pieces = [text[i:i + BATCH_CHARACTERS] for i in range(0, len(text), BATCH_CHARACTERS)]
            for part, piece in enumerate(pieces, 1):
                if current and (size + len(piece) > BATCH_CHARACTERS or len(current) >= 40):
                    batches.append({"conversation": conversation, "messages": current})
                    current, size = [], 0
                current.append({"ref": ref, "time": message["sent_at_text"], "speaker": speaker,
                                "text": piece, "part": part, "parts": len(pieces)})
                size += len(piece)
        if current:
            batches.append({"conversation": conversation, "messages": current})
    return sources, batches


class DigestService:
    def __init__(self, reader, private: Path, client_factory=ChatClient):
        self.reader = reader
        self.private = Path(private)
        self.settings = ModelSettings(private)
        self.client_factory = client_factory
        self.lock = threading.RLock()
        self.plans = OrderedDict()
        self.jobs = OrderedDict()

    def brief(self, selection):
        messages, window = read_snapshot(self.reader, selection)
        CollectionSettings(self.private).decorate({"messages": messages}, selection["account"])
        sources = {f"m{i}": message for i, message in enumerate(messages, 1)}
        return {"mode": "offline", "range": window, "account": selection["account"],
                "message_count": len(messages), "brief": summarize(sources), "sources": sources,
                "unparsed_messages": sum(m["kind"] not in (1, 10000) for m in messages)}

    def prepare(self, selection):
        config = self.settings.read()
        messages, window = read_snapshot(self.reader, selection)
        CollectionSettings(self.private).decorate({"messages": messages}, selection["account"])
        sources, batches = make_batches(messages)
        if config["mode"] == "model" and len(batches) > MAX_BATCHES:
            raise DigestError("需要处理的模型批次过多，请缩小时间范围。")
        remote = bool(batches) and config["mode"] == "model" and endpoint_info(config["base_url"])[1]
        plan_id = secrets.token_hex(16)
        plan = {"config": config, "sources": sources, "batches": batches, "range": window,
                "created": time.monotonic(), "job_id": None, "remote": remote,
                "selection": dict(selection), "prepared_at": utc_now()}
        with self.lock:
            self.plans[plan_id] = plan
            while len(self.plans) > 4:
                self.plans.popitem(last=False)
        return {"plan_id": plan_id, "mode": config["mode"], "message_count": len(messages),
                "text_messages": sum(m["kind"] in (1, 10000) and bool(m["content"].strip()) for m in messages),
                "unparsed_messages": sum(m["kind"] not in (1, 10000) for m in messages),
                "request_count": len(batches) if config["mode"] == "model" else 0,
                "remote": remote, "service": config["base_url"] if config["mode"] == "model" else "本机离线整理",
                "model": config["model"] if config["mode"] == "model" else "",
                "prepared_at": plan["prepared_at"], "range": window}

    def start(self, plan_id, allow_remote=False):
        if not isinstance(plan_id, str) or type(allow_remote) is not bool:
            raise DigestError("生成参数无效。")
        with self.lock:
            plan = self.plans.get(plan_id)
            if not plan or time.monotonic() - plan["created"] > 600:
                raise DigestError("准备结果已过期，请重新准备摘要。")
            if plan["job_id"]:
                return {"job_id": plan["job_id"]}
            if plan["config"]["revision"] != self.settings.read()["revision"]:
                raise DigestError("模型配置已变化，请重新准备摘要。")
            if plan["remote"] and not allow_remote:
                raise DigestError("使用外部模型前，需要明确同意发送本次选定消息。")
            if any(j["status"] == "running" for j in self.jobs.values()):
                raise DigestError("已有生成任务正在运行，请等待完成。")
            job_id = secrets.token_hex(16)
            plan["job_id"] = job_id
            self.jobs[job_id] = {"job_id": job_id, "status": "running", "completed_batches": 0,
                                 "total_batches": len(plan["batches"]), "result": None, "error": None}
            while len(self.jobs) > 4:
                self.jobs.popitem(last=False)
            threading.Thread(target=self._run, args=(job_id, plan), daemon=True).start()
            return {"job_id": job_id}

    def job(self, job_id):
        with self.lock:
            if not isinstance(job_id, str) or job_id not in self.jobs:
                raise DigestError("没有这个生成任务，服务重启后请重新准备。")
            return dict(self.jobs[job_id])

    def _run(self, job_id, plan):
        try:
            def progress(index):
                with self.lock:
                    self.jobs[job_id]["completed_batches"] = index

            result = build_result(plan, self.client_factory, progress)
            atomic_json(self.private / "digests" / (job_id + ".json"), result)
            with self.lock:
                self.jobs[job_id].update(status="completed", result=result)
        except Exception as error:
            text = str(error) if isinstance(error, DigestError) else "生成失败，请检查本机配置后重试。"
            with self.lock:
                self.jobs[job_id].update(status="failed", error=text)


def build_result(plan, client_factory, progress):
    groups = []
    client = client_factory(plan["config"]) if plan["config"]["mode"] == "model" else None
    for index, batch in enumerate(plan["batches"] if client else (), 1):
        items = client.summarize(batch["messages"])
        groups.append({"conversation": batch["conversation"], "batch": index,
                       "title": plan["sources"][batch["messages"][0]["ref"]]["conversation_title"],
                       "start": batch["messages"][0]["time"], "end": batch["messages"][-1]["time"],
                       "items": items})
        progress(index)
    if not client:
        progress(len(plan["batches"]))
    result = {"version": 1, "mode": plan["config"]["mode"], "created_at": utc_now(),
              "account": plan["selection"]["account"],
              "prepared_at": plan["prepared_at"], "range": plan["range"],
              "message_count": len(plan["sources"]),
              "unparsed_messages": sum(m["kind"] not in (1, 10000) for m in plan["sources"].values()),
              "brief": summarize(plan["sources"], groups if client else None),
              "groups": groups if client else [], "sources": plan["sources"],
              "note": "模型按批提炼，变更与责任人请核对原文。" if client else
              "本地规则筛选，可能遗漏或误判。"}
    return result
