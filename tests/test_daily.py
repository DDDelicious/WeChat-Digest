from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from collection import CollectionError, CollectionService, atomic_json, load_json
from daily import Daily
from message_query import MessageQuery, parse_time
from message_store import MessageStore
from test_message_store import message


class DailyTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.reader = MessageQuery(self.root / "messages.sqlite3")
        self.service = CollectionService(self.root, lambda: self)
        self.daily = Daily(self.reader, self.service)
        self.now = datetime.fromisoformat("2026-12-13T00:00:00+00:00")
        self.account = "test"
        self.calls = []
        self.plan = dict(version=1, account="test", mode="selected", conversations=["a"])
        atomic_json(self.service.settings.plan_path, self.plan)
        start = parse_time("2026-12-12T00:00")
        self.rows = [message(1, start - 1), message(2, start), message(3, start + 86399),
                     message(4, start + 86400)]
        self.daily.configure(True, "08:00", self.now)

    @contextmanager
    def session(self):
        yield self

    def discover(self):
        return dict(version=1, account=self.account,
                    conversations=[dict(username=c, title=c) for c in ["a", "b"]])

    def read(self, conversation):
        self.calls.append(conversation)
        if self.rows is None:
            raise RuntimeError("private source error")
        return SimpleNamespace(account=self.account, conversation=conversation, messages=self.rows)

    def latest(self):
        return self.daily.report(self.daily.status()["reports"][0])

    def test_window_scope_and_no_model(self):
        with MessageStore(self.reader.path) as store:
            store.ingest("test", "excluded", self.rows)
            store.ingest("other", "a", self.rows)
        (self.root / "model.json").write_text("invalid config", encoding="utf8")
        self.daily.tick(self.now - timedelta(seconds=1))
        self.assertFalse(self.calls)
        self.daily.tick(self.now)
        result = self.latest()
        self.assertEqual(result["mode"], "offline")
        self.assertEqual(result["message_count"], 2)
        self.assertEqual([m["sent_at"] for m in result["sources"].values()],
                         [m.sent_at for m in self.rows[1:3]])
        self.assertEqual(self.calls, ["a"])

    def test_daily_uses_rules_and_upgrades_old_reports_in_memory(self):
        self.rows = [message(1, self.rows[1].sent_at, "今晚截止，请提交作业。")]
        self.daily.tick(self.now)
        report = self.latest()
        self.assertEqual(report["brief"]["items"][0]["kind"], "urgent")
        brief = report.pop("brief")
        path = self.daily.folder / (self.daily.status()["reports"][0] + ".json")
        atomic_json(path, report)
        self.assertEqual(self.latest()["brief"], brief)
        self.assertNotIn("brief", load_json(path))

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture-only"})
    @patch("daily.ChatClient")
    def test_cloud_requires_bound_grant_and_does_not_save_key(self, client):
        from model_client import ModelSettings, DEEPSEEK_URL, DEEPSEEK_MODEL
        settings = ModelSettings(self.root)
        settings.save(mode="model", base_url=DEEPSEEK_URL, model=DEEPSEEK_MODEL)
        offer = self.daily.status()["offer"]
        with self.assertRaises(CollectionError):
            self.daily.configure(True, "08:00", self.now, consent=dict(offer, scope="other"))
        self.daily.configure(True, "08:00", self.now, consent=offer)
        client.return_value.summarize.return_value = []
        self.daily.tick(self.now)
        self.assertEqual(self.latest()["mode"], "model")
        self.assertNotIn("fixture-only", str(self.latest()) + str(self.daily.status()))
        client.return_value.summarize.assert_called_once()
        settings.save(mode="model", base_url=DEEPSEEK_URL, model=DEEPSEEK_MODEL)
        self.daily.tick(self.now + timedelta(days=1))
        self.assertEqual(self.latest()["mode"], "offline")
        client.return_value.summarize.assert_called_once()

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "fixture-only"})
    @patch("daily.ChatClient")
    def test_model_failure_preserves_offline_report_and_no_duplicate_calls(self, client):
        from model_client import ModelSettings, DEEPSEEK_URL, DEEPSEEK_MODEL
        ModelSettings(self.root).save(mode="model", base_url=DEEPSEEK_URL, model=DEEPSEEK_MODEL)
        self.daily.configure(True, "08:00", self.now, consent=self.daily.cloud_offer())
        client.return_value.summarize.side_effect = RuntimeError("fixture-only")
        self.daily.tick(self.now)
        self.daily.tick(self.now)
        self.assertEqual(self.latest()["mode"], "offline")
        client.return_value.summarize.assert_called_once()
        self.assertNotIn("fixture-only", str(self.daily.status()))

    def test_all_uses_fresh_catalog(self):
        self.plan.update(mode="all", conversations=[])
        atomic_json(self.service.settings.plan_path, self.plan)
        self.daily.configure(True, "08:00", self.now)
        self.daily.tick(self.now)
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(self.latest()["message_count"], 4)

    def test_offline_days_catch_up_and_restart(self):
        for _ in range(4):
            Daily(self.reader, self.service).tick(self.now + timedelta(days=2))
        self.assertEqual(len(self.calls), 3)
        self.assertEqual([key[:10] for key in self.daily.status()["reports"]],
                         ["2026-12-14", "2026-12-13", "2026-12-12"])

    def test_restart_after_report_before_checkpoint(self):
        before = load_json(self.daily.path)
        self.daily.tick(self.now)
        atomic_json(self.daily.path, before)
        self.daily.tick(self.now)
        self.assertEqual(self.calls, ["a"])
        self.assertEqual(self.daily.status()["due"], "2026-12-14")

    def test_scope_change_pauses_before_read(self):
        atomic_json(self.service.settings.plan_path, dict(self.plan, conversations=["b"]))
        self.daily.tick(self.now)
        self.assertFalse(self.daily.status()["enabled"])
        self.assertFalse(self.calls)

    def test_wrong_login_blocks_read(self):
        self.account = "other"
        self.daily.tick(self.now)
        self.assertFalse(self.calls)
        self.assertFalse(self.daily.status()["reports"])

    def test_failure_backoff_and_empty_recovery(self):
        self.rows = None
        self.daily.tick(self.now)
        self.assertNotIn("private source", self.daily.status()["status"])
        self.assertFalse(self.daily.status()["reports"])
        self.rows = []
        self.daily.tick(self.now + timedelta(minutes=14))
        self.assertEqual(self.calls, ["a"])
        self.daily.tick(self.now + timedelta(minutes=15))
        self.assertEqual(self.latest()["message_count"], 0)

    @patch("digest.MAX_CHARACTERS", 240000)
    def test_oversized_day_does_not_block_following_day(self):
        self.rows = [message(1, self.rows[1].sent_at, content="x" * 240001)]
        self.daily.tick(self.now)
        self.assertFalse(self.daily.status()["reports"])
        self.daily.tick(self.now + timedelta(days=1))
        self.assertEqual(self.daily.status()["oversized"], ["2026-12-12"])
        self.assertEqual(self.latest()["message_count"], 0)

    def test_concurrent_workers(self):
        with self.daily.exclusive(), self.assertRaises(CollectionError):
            Daily(self.reader, self.service).tick(self.now)
        self.assertFalse(self.calls)

    def test_disabled_and_invalid_settings(self):
        for enabled, at in [(True, "24:00"), (True, "08:61"), (1, "08:00")]:
            with self.assertRaises(CollectionError):
                self.daily.configure(enabled, at)
        self.daily.configure(False, "08:00", self.now)
        self.daily.tick(self.now)
        self.assertFalse(self.calls)
        with self.assertRaises(CollectionError):
            self.daily.report("../collection")
