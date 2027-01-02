"""Compare expected synthetic messages with the stored previews, without using WeChat."""
import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from message_store import MessageStore
from notification_feed import Feed
from visible_row import RowGroup


def replay(root):
    start = 1767300000000
    stream = ["first", "second", "third"]
    with MessageStore(root / "rows.sqlite3") as store:
        for title, observations in [
            ("stable", ["first", "first", "second", "second", "third", "third"]),
            ("burst", ["first", "second", "third", "third"]),
            ("burst_agree", ["first", "second", "third", "third"]),
            ("covered", ["first", "first", None, None, "third", "third"]),
        ]:
            reader = RowGroup([title])
            for index, text in enumerate(["baseline", "baseline", *observations]):
                pair = [title, text] if text is not None else []
                if title == "burst_agree":
                    pair = {"lines": pair, "confirmed": True}
                reader.sample(store, [pair], start + index * 1500)
            yield compare(store, title, stream)
    with MessageStore(root / "toast.sqlite3") as store:
        for title, indexes in [("notifications", [1, 2, 3]), ("muted", [])]:
            feed = Feed(store)
            rows = [dict(id=str(i), time=start + i, title=title, body=stream[i-1]) for i in indexes]
            feed.accept(rows)
            feed.accept(rows)
            yield compare(store, title, stream)


def compare(store, title, expected):
    records = store.connection.execute("SELECT content FROM messages WHERE conversation=?", (title,))
    stored = Counter(row[0] for row in records)
    wanted = Counter(expected)
    return title, len(expected), sum(stored.values()), sum((wanted - stored).values()), sum((stored - wanted).values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-complete", action="store_true", help="exit 1 for any missing or extra records")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        results = list(replay(Path(directory)))
    print("scenario        expected  stored  missing  extra")
    for title, expected, stored, missing, extra in results:
        print(f"{title:15} {expected:8} {stored:7} {missing:8} {extra:6}")
    incomplete = any(missing or extra for _, _, _, missing, extra in results)
    print("Synthetic previews only. A real source needs separate end-to-end validation.")
    return int(args.require_complete and incomplete)


if __name__ == "__main__":
    raise SystemExit(main())
