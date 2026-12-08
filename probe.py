"""Read only the filehelper test conversation and compare fresh snapshots.

Private state contains hashes, never message text. No UI automation, send calls,
external model requests or scheduled jobs are used by this probe.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import hashlib
import importlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / ".private"
UPSTREAM_COMMIT = "2c49469a91e2f3b0c73a581e15a8ad2db25b7923"
CONVERSATION = "filehelper"
MARKERS = ("WD-20261208-A", "WD-20261208-B", "WD-20261208-C")


def digest(value) -> str:
    data = json.dumps(value, sort_keys=True, ensure_ascii=False,
                      default=lambda b: {"bytes": b.hex()} if isinstance(b, bytes) else str(b))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def message_key(row: dict) -> str:
    server = row.get("server_id")
    if server not in (None, "", 0, "0", b""):
        return digest([CONVERSATION, "server", server])
    if row.get("_db_rel") and row.get("local_id") is not None:
        return digest([CONVERSATION, "local", row["_db_rel"], row["local_id"]])
    raise ValueError("message has neither a server ID nor a shard/local ID")


def snapshot(rows: list[dict], parse_content) -> dict:
    identities = {}
    markers = {marker: set() for marker in MARKERS}
    sender_states = Counter()
    timestamped = 0
    for row in rows:
        key = message_key(row)
        fingerprint = digest({field: row.get(field) for field in (
            "local_type", "create_time", "message_content", "compress_content",
            "real_sender_id", "_sender_username",
        )})
        if key in identities and identities[key] != fingerprint:
            raise ValueError("conflicting rows share a message identity")
        identities[key] = fingerprint
        sender_states[row.get("_sender_status", "missing")] += 1
        timestamped += int(bool(row.get("create_time")))
        if int(row.get("local_type") or 0) & 0xFFFFFFFF == 1:
            text = parse_content(row.get("local_type"), row.get("message_content"),
                                 row.get("compress_content"))
            for marker in MARKERS:
                if text.strip().startswith(marker):
                    markers[marker].add(key)
    return {
        "identities": identities,
        "raw_rows": len(rows),
        "unique_messages": len(identities),
        "timestamped_rows": timestamped,
        "sender_states": dict(sender_states),
        "markers": {marker: sorted(keys) for marker, keys in markers.items()},
    }


def compare(before: dict, after: dict) -> dict:
    old, new = before["identities"], after["identities"]
    added = new.keys() - old.keys()
    return {
        "baseline_messages": len(old), "current_messages": len(new),
        "new_messages": len(added),
        "changed_existing": sum(old[k] != new[k] for k in old.keys() & new.keys()),
        "missing_existing": len(old.keys() - new.keys()),
        "new_test_markers": {marker: len(set(keys) & added)
                             for marker, keys in after["markers"].items()},
    }


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def wechat_version() -> str:
    script = (
        "$p = Get-Process -Name Weixin -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Path } | Select-Object -First 1; "
        "if ($p) { (Get-Item -LiteralPath $p.Path).VersionInfo.FileVersion }"
    )
    result = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                            capture_output=True, text=True, check=True,
                            timeout=30)
    value = result.stdout.strip()
    if not value:
        raise ValueError("running Weixin executable version could not be read")
    return value


def read_filehelper(upstream: Path) -> dict:
    actual = subprocess.run(["git", "-C", str(upstream), "rev-parse", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    if actual != UPSTREAM_COMMIT:
        raise ValueError("reference project is not at the reviewed commit")
    dirty = subprocess.run(["git", "-C", str(upstream), "status", "--porcelain",
                            "--untracked-files=no"], capture_output=True,
                           text=True, check=True).stdout.strip()
    if dirty:
        raise ValueError("reviewed reference source has local modifications")
    if version("wechatauto-replica") != "1.2.4.4":
        raise ValueError("unexpected database dependency version")
    sys.path.insert(0, str(upstream.resolve()))
    # All dependency diagnostics are private, including account paths.
    with (PRIVATE / "upstream.log").open("a", encoding="utf-8") as log:
        with redirect_stdout(log), redirect_stderr(log):
            core = importlib.import_module("exporter_core")
            with tempfile.TemporaryDirectory(prefix="read-", dir=PRIVATE) as directory:
                workdir = Path(directory).resolve()
                if not workdir.is_relative_to(PRIVATE.resolve()):
                    raise ValueError("temporary directory escaped private storage")
                with core._upstream_sensitive_sandbox(workdir):
                    db = core.WeChatDB(workdir=str(workdir))
                    # Exact stable username: never enumerate/export other conversations.
                    rows = core.load_rows(db, CONVERSATION)
                    result = snapshot(rows, core.parse_content)
                    del rows, db
            return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("baseline", "compare"))
    parser.add_argument("--advance", action="store_true",
                        help="after a successful comparison, save the latest identity checkpoint")
    parser.add_argument("--upstream", type=Path,
                        default=ROOT.parent / ".tools" / "wechat-chat-export")
    args = parser.parse_args(argv)
    if args.advance and args.phase != "compare":
        parser.error("--advance requires compare")
    PRIVATE.mkdir(exist_ok=True)
    report = {
        "schema_version": 1, "conversation": CONVERSATION,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "upstream_commit": UPSTREAM_COMMIT, "dependency": "wechatauto-replica==1.2.4.4",
        "phase": args.phase, "status": "failed",
    }
    try:
        state_path = PRIVATE / "baseline.json"
        checkpoint_path = PRIVATE / "checkpoint.json"
        if args.phase == "baseline" and state_path.exists():
            raise ValueError("baseline already exists; use a separate project copy for a new test")
        if args.phase == "compare" and not state_path.is_file():
            raise ValueError("capture a baseline first")
        report["wechat_version"] = wechat_version()
        current = read_filehelper(args.upstream)
        if not current["raw_rows"]:
            raise ValueError("filehelper has no readable messages")
        report.update({k: current[k] for k in ("raw_rows", "unique_messages",
                                              "timestamped_rows", "sender_states")})
        if args.phase == "baseline":
            write_json(state_path, current)
            report["status"] = "baseline_verified"
        else:
            previous_path = checkpoint_path if checkpoint_path.exists() else state_path
            before = json.loads(previous_path.read_text(encoding="utf-8"))
            report.update(compare(before, current))
            report["status"] = ("incremental_verified" if all(
                count == 1 for count in report["new_test_markers"].values()
            ) and report["missing_existing"] == 0 else "awaiting_test_markers")
            if report["new_messages"] == 0 and report["missing_existing"] == 0:
                report["status"] = "no_new_messages"
            if args.advance and report["missing_existing"] == 0:
                write_json(checkpoint_path, current)
                report["checkpoint_advanced"] = True
        write_json(PRIVATE / f"{args.phase}-result.json", report)
        print(json.dumps(report, ensure_ascii=True, indent=2))
        return 0
    except Exception as error:
        # Do not expose library errors containing account names/paths/keys.
        with (PRIVATE / "failure.log").open("a", encoding="utf-8") as log:
            import traceback
            traceback.print_exc(file=log)
        report["error_type"] = type(error).__name__
        report["error_details"] = "Local diagnostics: .private/failure.log and .private/upstream.log"
        write_json(PRIVATE / f"{args.phase}-result.json", report)
        print(json.dumps(report, ensure_ascii=True, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
