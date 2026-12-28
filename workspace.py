"""Read a user-selected WeChat Digest store without opening a WeChat database."""
import argparse
import hashlib
import os
from pathlib import Path
import secrets
import threading
import webbrowser

from app import QueryServer
from collection import CollectionError, CollectionSettings, atomic_json, load_json
from digest import DigestService
from message_query import MessageQuery, StorageUnavailable


class LocalReports:
    def __init__(self, root, reader):
        self.settings = CollectionSettings(root)
        self.reader = reader
        self.lock = threading.Lock()

    def catalog(self):
        accounts = self.reader.catalog()["accounts"]
        if len(accounts) != 1:
            raise CollectionError("本地日报需要消息库中恰好有一个账号。多账号可分别手动查询。")
        account = accounts[0]
        return dict(version=1, account=account["id"], catalog_id=secrets.token_hex(16),
                    unresolved_tables=0, metadata_warnings=0,
                    conversations=[dict(username=c["conversation"], title=c["title"], kind="local")
                                   for c in account["conversations"]])

    def perform(self, operation, values=None):
        with self.lock:
            if operation == "save":
                return {"plan": self.settings.save_plan(**values)}
            if operation == "scan":
                atomic_json(self.settings.catalog_path, self.catalog())
                return self.settings.status()
            if operation == "daily" and values and values == load_json(self.settings.plan_path):
                return dict(status="ok", included=self.settings.resolve(values, self.catalog()))
            raise CollectionError("本地库模式不启动微信采集，请检查日报范围。")


def workspace_server(database, home):
    database = Path(database).resolve(strict=True)
    reader = MessageQuery(database)
    reader.catalog()
    key = hashlib.sha256(os.fsencode(database)).hexdigest()
    root = Path(home) / key
    root.mkdir(parents=True, exist_ok=True)
    service = LocalReports(root, reader)
    server = QueryServer(("127.0.0.1", 0), reader, service, DigestService(reader, root))
    server.local_store = True
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    home = Path(os.environ["LOCALAPPDATA"]) / "WeChat-Digest" / "reports"
    try:
        with workspace_server(args.database, home) as server:
            print(server.origin, flush=True)
            worker = threading.Thread(target=server.daily.run, daemon=True)
            worker.start()
            try:
                if args.open:
                    webbrowser.open(server.origin)
                server.serve_forever()
            finally:
                server.daily.stop.set()
                worker.join(timeout=10)
    except KeyboardInterrupt:
        return 0
    except (OSError, StorageUnavailable):
        print("Cannot open store. Select a valid WeChat Digest messages.sqlite3 file.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
