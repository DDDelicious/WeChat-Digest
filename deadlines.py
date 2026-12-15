"""Conservative Chinese deadline extraction. Resolve dates at message time."""
from datetime import datetime, timedelta
import re

from message_query import BEIJING

DATE = re.compile(
    r"(?<!大)(?:今天|今日|今晚|明天|明日|明晚|后天)|"
    r"(?<![上下])(?:本|这|下)?(?:周|星期)[一二三四五六日天]|"
    r"(?<!\d)(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]")
TIME = re.compile(
    r"(?<![\d:：])(?P<period>凌晨|早上|上午|中午|下午|晚上|晚间)?\s*"
    r"(?P<hour>\d{1,2}|[零一二两三四五六七八九十]{1,3})"
    r"(?:[:：](?P<minute>\d{2})(?![\d:：])|点(?P<part>半|\d{1,2}分?)?(?![\d一二三四五六七八九十刻]))")
LIMIT = re.compile(r"截止|截至|最晚|最后期限|不晚于")
AMBIGUOUS = re.compile(r"取消|无需|不用|不必|暂定|待定|可能|已截止|已结束|[?？]|昨天|上周|下下周|大后天|北京时间以外|美东|当地时间|UTC|GMT")


def hour_number(value):
    if value.isdecimal():
        return int(value)
    value = value.replace("两", "二")
    digits = "零一二三四五六七八九"
    if len(value) == 1 and value in digits:
        return digits.index(value)
    if re.fullmatch(r"[一二]?十[一二三四五六七八九]?", value):
        high, low = value.split("十")
        return (digits.index(high) if high else 1) * 10 + (digits.index(low) if low else 0)
    return None


def deadline(text, sent_at):
    if AMBIGUOUS.search(text) or text.endswith("…"):
        return None
    dates, times = list(DATE.finditer(text)), list(TIME.finditer(text))
    if len(dates) != 1 or len(times) != 1:
        return None
    date, clock = dates[0], times[0]
    if date.end() > clock.start() or text[date.end():clock.start()].strip(" 的，,"):
        return None
    if not LIMIT.search(text) and not re.match(r"\s*(?:之|以)?前(?!往|提条件|后|台|进)", text[clock.end():]):
        return None
    token = date[0]
    base = datetime.fromtimestamp(sent_at, BEIJING).date()
    if date[2]:
        try:
            day = base.replace(year=int(date[1] or base.year), month=int(date[2]), day=int(date[3]))
        except ValueError:
            return None
        if not date[1] and abs((day - base).days) > 180:
            return None
    elif "周" in token or "星期" in token:
        weekday = "一二三四五六日".index(token[-1].replace("天", "日"))
        if weekday < base.weekday() and not token.startswith(("本", "这", "下")):
            return None
        day = base + timedelta(days=weekday - base.weekday() + (7 if token.startswith("下") else 0))
    else:
        day = base + timedelta(days={"今": 0, "明": 1, "后": 2}[token[0]])

    period = clock["period"] or ("晚上" if token.endswith("晚") else "")
    hour = hour_number(clock["hour"])
    part = clock["part"] or ""
    minute = 30 if part == "半" else int(clock["minute"] or part.rstrip("分") or 0)
    if hour is None or hour > 23 or minute > 59:
        return None
    if not period and not clock["minute"] and 1 <= hour <= 11:
        return None  # “明天三点” does not distinguish AM and PM.
    if period == "中午" and hour not in (11, 12, 13):
        return None
    if period in ("下午", "晚上", "晚间", "中午"):
        if 1 <= hour < 12 and period != "中午":
            hour += 12
        elif hour == 12 and period != "中午":
            return None
    if period in ("凌晨", "上午", "早上") and hour >= 12:
        return None
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=BEIJING).isoformat(timespec="minutes")
