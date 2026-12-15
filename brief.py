"""Rank local signals and validated model items without sending any data."""
import re
from hashlib import sha256

from deadlines import deadline

ORDER = ("urgent", "change", "todo", "uncertain", "decision", "other")
DEADLINE = re.compile(r"截止|截至|最晚|不晚于|最后期限|务必|紧急|尽快|抓紧|限时|(?:前|之前)(?:请|务必)?(?:交|提交|完成|回复|报名|确认|上交|发)")
CHANGE = re.compile(r"改[成为到至]|调整[到为至]|推迟|提前至|延期|取消|变更|更正|以此为准|以这条为准")
ASK = re.compile(r"待确认|待定|尚未确定|还没定|可能|暂定|是否|能否|[?？]|吗[。！]?$")
ACTION = re.compile(r"提交|上交|交(?:实验|报告|作业|材料)|请.{0,12}(?:回复|确认|填写|参加|查收|登记|完成|反馈|发送|报名|提供|转发)|记得|需要|待补充|待处理|别忘|补交|报名参加|麻烦|务必")
DONE = re.compile(r"已经?(?:提交|上交|完成|回复|报名|交了)|不用|无需|不必|不用再|不需要|已截止|已结束")
INFO = re.compile(r"通知|公告|已确认|确定|决定|定于|公布|发布|安排|开会|开课|选课|讲座|考试|答辩|组会|会议|面试|比赛|培训")
TOPIC = re.compile(r"实验报告|组会|会议|面试|答辩|考试|讲座|培训|比赛|作业|选课|报名")
CLOCK = re.compile(r"\d{1,2}[:：]\d{2}|[零一二两三四五六七八九十\d]{1,3}点|周[一二三四五六日天]|今天|今晚|明天|后天|\d+月\d+日")
BARE = re.compile(r"^(?:时间|地点|计划)?(?:改[成为到至]|调整[到为至]|推迟|提前至|延期|更正)")


def classify(text):
    if ASK.search(text):
        return "uncertain" if any(p.search(text) for p in (ACTION, INFO, CHANGE, DEADLINE, TOPIC)) else None
    if re.search(r"不(?:再)?(?:取消|延期|变更|调整|改为)|没有取消", text):
        return "decision"
    if CHANGE.search(text):
        return "change"
    if DONE.search(text):
        return "decision"
    if DEADLINE.search(text):
        return "urgent"
    if ACTION.search(text):
        return "todo"
    if INFO.search(text) or (CLOCK.search(text) and TOPIC.search(text)):
        return "decision"
    return None


def candidates(sources, groups):
    if groups is not None:
        for group in groups:
            for item in group["items"]:
                kind = item["kind"]
                if kind == "todo" and DEADLINE.search(item["text"]):
                    kind = "urgent"
                yield kind, item["text"], item["evidence"]
        return
    for ref, source in sources.items():
        if source["kind"] not in (1, 10000):
            continue
        for line in re.split(r"(?<=[。！？!?；;])|\n+", source["content"]):
            line = line.strip()
            kind = classify(line)
            if kind:
                yield kind, line, [ref]


def summarize(sources, groups=None):
    items, recent, repeats = [], {}, {}
    for kind, text, refs in candidates(sources, groups):
        refs = sorted(refs, key=lambda ref: sources[ref]["sent_at"])
        source = sources[refs[-1]]
        chat, stamp = source["conversation"], source["sent_at"]
        day = source["sent_at_text"][:10]
        normalized = " ".join(text.strip(" 。！!").split())
        # A subject-free correction can refer to a different event each time.
        key = chat, day, kind, normalized, refs[-1] if BARE.match(text) else None
        old = repeats.get(key)
        if old and not old.get("superseded"):
            old["evidence"].update(dict.fromkeys(refs))
            old["stamp"] = max(stamp, old["stamp"])
            continue

        topics = set(TOPIC.findall(text))
        topic = next(iter(topics)) if len(topics) == 1 else ""
        evidence = {}
        # Only replace one unambiguous same-chat notice. Never discard its evidence.
        if kind == "change" and (topic or BARE.match(text)):
            choices = [row for row in recent.get((chat, day, topic), [])
                       if not row.get("superseded")
                       and 0 < stamp - row["stamp"] <= (7200 if topic else 300)]
            prior = choices[0] if len(choices) == 1 else None
            if (prior and prior["topic"] and source["sender"] == prior["sender"]
                    and source["sender_status"] in ("resolved", "system")
                    and prior["kind"] != "uncertain" and CLOCK.search(prior["text"])
                    and (CLOCK.search(text) or "取消" in text or "延期" in text)):
                prior["superseded"] = True
                evidence.update(prior["evidence"])
                if not topic:
                    topic = prior["topic"]
                    text = (topic or "上一条安排") + " · " + text
        evidence.update(dict.fromkeys(refs))
        item = dict(kind=kind, text=text[:140] + ("…" if len(text) > 140 else ""),
                    evidence=evidence, stamp=stamp, topic=topic, sender=source["sender"])
        items.append(item)
        repeats[key] = item
        if kind in ("decision", "change", "todo", "urgent", "uncertain"):
            for subject in {topic, ""}:
                bucket = recent.setdefault((chat, day, subject), [])
                bucket.append(item)
                # Two distinct candidates suffice to suppress an ambiguous match.
                if len(bucket) > 3:
                    del bucket[0]

    rows, covered = [], set()
    for item in items:
        if item.get("superseded"):
            continue
        refs = sorted(item["evidence"], key=lambda ref: sources[ref]["sent_at"])
        covered.update(refs)
        source = sources[refs[-1]]
        identity = f"{source['conversation']}\0{source['id']}\0{item['text']}"
        due = None
        if item["kind"] in ("urgent", "todo", "change"):
            due = deadline(item["text"], source["sent_at"])
            if due and groups is not None:
                # Model text alone must never create a deadline.
                if deadline(source["content"], source["sent_at"]) != due:
                    due = None
        rows.append(dict(kind=item["kind"], due=due, text=item["text"], evidence=refs,
                         key=sha256(identity.encode()).hexdigest(), stamp=item["stamp"]))
    rows.sort(key=lambda row: (ORDER.index(row["kind"]), -row["stamp"]))
    return dict(items=rows, conversations=len({s["conversation"] for s in sources.values()}),
                folded=len(sources) - len(covered))
