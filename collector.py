"""Poll selected local WeChat conversations into a private SQLite database."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import time
import traceback

from message_store import MessageStore, utc_now

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / ".private"


def collect_once(source, store: MessageStore, conversations: list[str], on_error=None) -> dict:
    results = []
    for conversation in conversations:
        account = None
        try:
            snapshot = source.read(conversation)
            if snapshot.conversation != conversation:
                raise ValueError("source returned a different conversation")
            account = snapshot.account
            result = store.ingest(snapshot.account, conversation, snapshot.messages)
        except Exception as error:
            store.record_failure(account, conversation, type(error).__name__)
            if on_error:
                on_error(error)
            result = {"status": "failed", "error_code": type(error).__name__}
        # No text, account IDs or real conversation names in public console output.
        results.append(result)
    statuses = [r["status"] for r in results]
    if all(status == "failed" for status in statuses):
        status = "failed"
    elif "failed" in statuses:
        status = "partial_failure"
    elif "source_incomplete" in statuses:
        status = "source_incomplete"
    else:
        status = "ok"
    return {"checked_at": utc_now(), "status": status, "conversations": results}


def main(argv=None) -> int:
    from probe import write_json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="read once and exit")
    parser.add_argument("--interval", type=float, default=60, help="seconds between completed polls (>=5)")
    parser.add_argument("--cycles", type=int, help="stop after this many polls (for validation)")
    parser.add_argument("--conversation", action="append", help="stable username; default filehelper")
    parser.add_argument("--configured", action="store_true", help="reload the account-bound workspace selection each poll")
    parser.add_argument("--upstream", type=Path, default=ROOT.parent / ".tools/wechat-chat-export")
    args = parser.parse_args(argv)
    if args.configured and args.conversation:
        parser.error("--configured cannot be combined with --conversation")
    if not 5 <= args.interval <= 86400 or (args.cycles is not None and args.cycles < 1):
        parser.error("interval must be 5..86400 seconds; cycles must be positive")
    conversations = list(dict.fromkeys(args.conversation or ["filehelper"]))
    if any(not re.fullmatch(r"[\w.@:-]+", name, flags=re.ASCII) for name in conversations):
        parser.error("conversation must be a stable username, not a display name")
    PRIVATE.mkdir(exist_ok=True)
    from wechat_source import WeChatSource
    source = WeChatSource(args.upstream, PRIVATE)
    from collection import CollectionSettings, collect_configured
    settings = CollectionSettings(PRIVATE)
    def log_error(error):
        with (PRIVATE / "collector-errors.log").open("a", encoding="utf-8") as log:
            traceback.print_exception(error, file=log)

    attempts = 0
    last_code = 0
    try:
        with MessageStore(PRIVATE / "messages.sqlite3") as store:
            while True:
                attempts += 1
                try:
                    result = (collect_configured(source, store, settings, on_error=log_error)
                              if args.configured else collect_once(source, store, conversations, on_error=log_error))
                    last_code = (2 if result["status"] in ("failed", "partial_failure")
                                 else 0 if result["status"] == "ok" else 1)
                except Exception as error:
                    log_error(error)
                    result = {"checked_at": utc_now(), "status": "failed",
                              "error_code": type(error).__name__}
                    last_code = 2
                result["retrying"] = not args.once and (
                    args.cycles is None or attempts < args.cycles)
                write_json(PRIVATE / "collector-status.json", result)
                print(json.dumps(result, ensure_ascii=True), flush=True)
                if args.once or (args.cycles is not None and attempts >= args.cycles):
                    return last_code
                time.sleep(args.interval)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
