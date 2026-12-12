"""Synthetic metadata, account switches and selected/all collection plans."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from collection import CollectionError, CollectionService, CollectionSettings, atomic_json, collect_configured
from message_store import MessageStore
from wechat_source import SourceSession, discover_conversations
from test_message_store import message


def catalog(account="synthetic-account", names=("filehelper", "friend", "group@chatroom"), identifier="catalog-1"):
    return {"version": 1, "account": account, "catalog_id": identifier, "checked_at": "2026-12-12T00:00:00+00:00",
            "unresolved_tables": 0, "metadata_warnings": 0,
            "conversations": [{"username": n, "title": "Synthetic " + n,
                               "kind": "group" if n.endswith("@chatroom") else "private", "last_message": 100}
                              for n in names]}


class SyntheticSource:
    def __init__(self):
        self.catalog = catalog()
        self.reads = []
        self.sessions = 0

    @contextmanager
    def session(self):
        self.sessions += 1
        yield self

    def discover(self):
        return self.catalog

    def read(self, conversation):
        self.reads.append(conversation)
        return SimpleNamespace(account=self.catalog["account"], conversation=conversation, messages=[message()])


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.private = Path(self.directory.name)
        self.settings = CollectionSettings(self.private)
        self.source = SyntheticSource()
        atomic_json(self.settings.catalog_path, self.source.catalog)

    def tearDown(self):
        self.directory.cleanup()

    def save(self, mode="selected", names=None, **values):
        return self.settings.save_plan(account=values.get("account", "synthetic-account"),
                                       catalog_id=values.get("catalog_id", "catalog-1"), mode=mode,
                                       conversations=["filehelper"] if names is None else names)

    def test_selected_plan_is_private_atomic_and_deduplicated(self):
        self.save(names=["friend", "friend"])
        self.assertEqual(self.settings.status()["plan"]["conversations"], ["friend"])
        self.assertEqual(list(self.private.glob("*.tmp")), [])
        before = self.settings.plan_path.read_bytes()
        with self.assertRaises(CollectionError):
            self.save(names=["not-in-catalog"])
        self.assertEqual(self.settings.plan_path.read_bytes(), before)

    def test_stale_catalog_and_account_mismatch_are_rejected(self):
        for values in [dict(account="another-account"), dict(catalog_id="old-catalog")]:
            with self.subTest(values=values), self.assertRaises(CollectionError):
                self.save(**values)

    def test_empty_or_inconsistent_scope_is_rejected(self):
        for mode, names in [("selected", []), ("all", ["friend"]), ("invalid", [])]:
            with self.subTest(mode=mode), self.assertRaises(CollectionError):
                self.save(mode, names)

    def test_all_scope_includes_newly_discovered_conversations(self):
        plan = self.save("all", [])
        fresh = catalog(names=("filehelper", "new-friend"))
        self.assertEqual(self.settings.resolve(plan, fresh), ["filehelper", "new-friend"])

    def test_selected_scope_does_not_expand_after_new_discovery(self):
        plan = self.save()
        self.assertEqual(self.settings.resolve(plan, catalog(names=("filehelper", "new-friend"))), ["filehelper"])

    def test_missing_selected_conversation_is_not_silently_dropped(self):
        plan = self.save(names=["friend", "filehelper"])
        with self.assertRaises(CollectionError):
            self.settings.resolve(plan, catalog(names=("filehelper",)))

    def test_account_switch_does_not_read_or_write_messages(self):
        self.save()
        self.source.catalog = catalog(account="another-account")
        with MessageStore(self.private / "messages.sqlite3") as store:
            with self.assertRaises(CollectionError):
                collect_configured(self.source, store, self.settings)
            self.assertEqual(store.history(), [])
        self.assertEqual(self.source.reads, [])

    def test_one_fresh_session_is_shared_by_multiple_selected_conversations(self):
        self.save(names=["friend", "group@chatroom"])
        with MessageStore(self.private / "messages.sqlite3") as store:
            result = collect_configured(self.source, store, self.settings)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(len(store.history()), 2)
        self.assertEqual(self.source.sessions, 1)
        self.assertEqual(self.source.reads, ["friend", "group@chatroom"])

    def test_missing_plan_requires_explicit_configuration(self):
        with MessageStore(self.private / "messages.sqlite3") as store:
            with self.assertRaises(CollectionError):
                collect_configured(self.source, store, self.settings)
        self.assertEqual(self.source.sessions, 0)

    def test_scan_does_not_read_message_bodies(self):
        service = CollectionService(self.private, source_factory=lambda: self.source)
        result = service.perform("scan")
        self.assertEqual(len(result["catalog"]["conversations"]), 3)
        self.assertEqual(self.source.reads, [])
        self.assertFalse((self.private / "messages.sqlite3").exists())

    def test_titles_are_bound_to_account(self):
        data = {"accounts": [{"id": "other", "conversations": [{"conversation": "friend", "title": "original"}]},
                             {"id": "synthetic-account", "conversations": [{"conversation": "friend", "title": "original"}]}]}
        decorated = self.settings.decorate(data)
        self.assertEqual(decorated["accounts"][0]["conversations"][0]["title"], "original")
        self.assertEqual(decorated["accounts"][1]["conversations"][0]["title"], "Synthetic friend")

    def test_overlapping_source_operations_are_rejected(self):
        service = CollectionService(self.private, source_factory=lambda: self.source)
        with service.lock, self.assertRaises(CollectionError):
            service.perform("scan")

    def test_malformed_all_plan_cannot_widen_scope(self):
        with self.assertRaises(CollectionError):
            self.settings.resolve({"account": "synthetic-account", "mode": "all", "conversations": ["friend"]}, catalog())


class DiscoveryTests(unittest.TestCase):
    def test_group_prefix_stripping_requires_resolved_sender_evidence(self):
        row = {"server_id": 42, "local_id": 1, "_db_rel": "synthetic.db", "local_type": 1,
               "message_content": "member:\nsynthetic text", "create_time": 100}
        for resolved in [True, False]:
            calls = []
            def resolve(_row, group, username, title, names, self_username):
                self.assertTrue(group)
                return {"sender_username": "member" if resolved else None, "sender": "Synthetic member",
                        "sender_status": "resolved" if resolved else "unmapped", "is_self": False}, resolved
            def parse(_kind, content, _compressed, group_prefix_strip):
                calls.append(group_prefix_strip)
                return content.split("\n", 1)[1] if group_prefix_strip else content
            core = SimpleNamespace(load_rows=lambda _db, _chat: [row], low_type=int,
                                   resolve_sender=resolve, parse_content=parse, _normalize_timestamp=int)
            with self.subTest(resolved=resolved):
                item = SourceSession(core, SimpleNamespace(account="synthetic", wxid="self")).read("group@chatroom")
                self.assertEqual(calls, [resolved])
                self.assertEqual(item.messages[0].content, "synthetic text" if resolved else row["message_content"])

    def test_message_tables_are_mapped_via_exact_metadata_with_unknowns_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with sqlite3.connect(root / "contact.db") as db:
                db.executescript("CREATE TABLE contact(username,nick_name,remark);")
                db.executemany("INSERT INTO contact VALUES (?,?,?)", [
                    ("friend", "Nickname", "Remark"), ("group@chatroom", "Study group", ""),
                    ("self", "Me", ""), ("gh_service", "Official account", "")])
            db.close()
            with sqlite3.connect(root / "session.db") as db:
                db.executescript("CREATE TABLE SessionTable(username,last_timestamp,is_hidden);")
                db.execute("INSERT INTO SessionTable VALUES ('friend',200,0)")
            db.close()
            class DB:
                account = "synthetic-account-dir"
                wxid = "self"
                _db_files = [("contact.db", root / "contact.db"), ("session.db", root / "session.db")]
                def _open(self, rel):
                    return sqlite3.connect(root / rel)
            known = {hashlib.md5(n.encode()).hexdigest() for n in
                     ["friend", "group@chatroom", "self", "gh_service", "filehelper", "unmapped"]}
            core = SimpleNamespace(_batch_message_hashes=lambda _db: known,
                                   _normalize_timestamp=int, _BATCH_SPECIAL_EXACT={"filehelper"},
                                   _BATCH_SPECIAL_PREFIXES=("gh_",))
            result = discover_conversations(core, DB())
            by_name = {c["username"]: c for c in result["conversations"]}
            self.assertEqual(set(by_name), {"friend", "group@chatroom", "filehelper"})
            self.assertEqual(by_name["friend"]["title"], "Remark")
            self.assertEqual(by_name["group@chatroom"]["kind"], "group")
            self.assertEqual(by_name["filehelper"]["title"], "文件传输助手")
            self.assertEqual(result["unresolved_tables"], 1)
            self.assertEqual(result["metadata_warnings"], 0)
            self.assertNotIn(DB.account, result["account"])


if __name__ == "__main__":
    unittest.main()
