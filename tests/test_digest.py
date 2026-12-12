"""Synthetic snapshots and injected models; no real model or message service."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from digest import DigestService, make_batches
from message_query import MessageQuery, QueryChanged, parse_time
from message_store import MessageStore
from model_client import DigestError
from test_message_store import message


class DigestTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.private = Path(self.directory.name)
        self.path = self.private / "messages.sqlite3"
        self.store = MessageStore(self.path)
        self.stamp = parse_time("2026-12-09T12:00:00")
        self.store.ingest("a", "filehelper", [message(1, self.stamp, content="First synthetic message"),
                                             message(2, self.stamp + 1, content="Updated synthetic message")])
        self.store.ingest("b", "private-chat", [message(1, self.stamp, content="other account text")])
        self.reader = MessageQuery(self.path)
        self.service = DigestService(self.reader, self.private)
        self.selection = dict(account="a", mode="all", conversation="", start="2026-12-09T00:00:00",
                              end="2026-12-10T00:00:00")

    def tearDown(self):
        self.store.connection.close()
        self.directory.cleanup()

    def finish(self, job_id):
        until = time.monotonic() + 5
        while time.monotonic() < until:
            job = self.service.job(job_id)
            if job["status"] != "running":
                return job
            time.sleep(0.01)
        self.fail("synthetic job did not finish")

    def test_offline_mode_generates_cited_originals_without_creating_a_model_client(self):
        before = self.path.read_bytes()
        with patch.object(self.service, "client_factory", side_effect=AssertionError("no model allowed")):
            preview = self.service.prepare(self.selection)
            self.assertEqual((preview["message_count"], preview["request_count"], preview["remote"]), (2, 0, False))
            job_id = self.service.start(preview["plan_id"])["job_id"]
            job = self.finish(job_id)
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"]["mode"], "offline")
        self.assertEqual(len(job["result"]["sources"]), 2)
        self.assertNotIn("other account text", str(job["result"]))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue((self.private / "digests" / (job_id + ".json")).exists())

    def test_external_model_requires_explicit_boolean_consent(self):
        self.service.settings.save(mode="model", base_url="https://model.example/v1", model="synthetic", api_key="test-only-key")
        preview = self.service.prepare(self.selection)
        self.assertTrue(preview["remote"])
        with patch.object(self.service, "client_factory", side_effect=AssertionError("no calls")):
            for consent in [False, "true"]:
                with self.subTest(consent=consent), self.assertRaises(DigestError):
                    self.service.start(preview["plan_id"], consent)
        self.assertEqual(len(self.service.jobs), 0)

    def test_model_job_uses_only_snapshot_and_preserves_citations(self):
        received = []
        class Client:
            def summarize(_self, messages):
                received.extend(messages)
                return [{"kind": "change", "text": "Synthetic change", "evidence": [messages[-1]["ref"]]}]
        self.service.client_factory = lambda _config: Client()
        self.service.settings.save(mode="model", base_url="http://127.0.0.1:11434/v1", model="synthetic")
        preview = self.service.prepare(self.selection)
        self.store.ingest("a", "filehelper", [message(3, self.stamp + 2, content="after prepared snapshot")])
        job_id = self.service.start(preview["plan_id"])["job_id"]
        result = self.finish(job_id)["result"]
        self.assertEqual(len(received), 2)
        self.assertNotIn("after prepared snapshot", str(result))
        for group in result["groups"]:
            for item in group["items"]:
                self.assertTrue(set(item["evidence"]) <= result["sources"].keys())

    def test_repeated_start_returns_same_job_without_duplicate_requests(self):
        preview = self.service.prepare(self.selection)
        first = self.service.start(preview["plan_id"])
        second = self.service.start(preview["plan_id"])
        self.assertEqual(first, second)
        self.finish(first["job_id"])
        self.assertEqual(len(list((self.private / "digests").glob("*.json"))), 1)

    def test_changed_model_settings_invalidate_prepared_plan(self):
        preview = self.service.prepare(self.selection)
        self.service.settings.save(mode="offline")
        with self.assertRaises(DigestError):
            self.service.start(preview["plan_id"])

    def test_expired_and_evicted_plans_cannot_generate(self):
        first = self.service.prepare(self.selection)
        self.service.plans[first["plan_id"]]["created"] -= 601
        with self.assertRaises(DigestError):
            self.service.start(first["plan_id"])
        for _ in range(4):
            self.service.prepare(self.selection)
        with self.assertRaises(DigestError):
            self.service.start(first["plan_id"])

    def test_failure_is_not_reported_as_success_or_saved_as_a_complete_digest(self):
        class Client:
            def summarize(_self, _messages):
                raise DigestError("synthetic model failure")
        self.service.client_factory = lambda _config: Client()
        self.service.settings.save(mode="model", base_url="http://127.0.0.1:11434/v1", model="synthetic")
        preview = self.service.prepare(self.selection)
        job_id = self.service.start(preview["plan_id"])["job_id"]
        job = self.finish(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIsNone(job["result"])
        self.assertFalse((self.private / "digests" / (job_id + ".json")).exists())

    def test_media_is_counted_but_not_sent_to_model(self):
        self.store.ingest("a", "filehelper", [replace(message(3, self.stamp, content="unparsed media"), kind=3)])
        preview = self.service.prepare(self.selection)
        plan = self.service.plans[preview["plan_id"]]
        self.assertEqual(preview["unparsed_messages"], 1)
        self.assertNotIn("unparsed media", str(plan["batches"]))
        self.assertEqual(len(plan["sources"]), 3)

    def test_large_selection_fails_explicitly_without_silent_truncation(self):
        with patch("digest.MAX_MESSAGES", 1), self.assertRaises(DigestError):
            self.service.prepare(self.selection)
        with patch("digest.MAX_CHARACTERS", 1), self.assertRaises(DigestError):
            self.service.prepare(self.selection)
        with patch("digest.MAX_BATCHES", 0):
            self.assertEqual(self.service.prepare(self.selection)["request_count"], 0)
            self.service.settings.save(mode="model", base_url="http://127.0.0.1:11434/v1", model="synthetic")
            with self.assertRaises(DigestError):
                self.service.prepare(self.selection)

    def test_long_messages_are_split_without_losing_original_text(self):
        self.store.ingest("a", "filehelper", [message(3, self.stamp, content="x" * 14000)])
        preview = self.service.prepare(self.selection)
        plan = self.service.plans[preview["plan_id"]]
        original_ref = next(ref for ref, value in plan["sources"].items() if len(value["content"]) == 14000)
        pieces = [m["text"] for batch in plan["batches"] for m in batch["messages"] if m["ref"] == original_ref]
        self.assertEqual("".join(pieces), "x" * 14000)
        self.assertTrue(all(sum(len(m["text"]) for m in batch["messages"]) <= 6000 for batch in plan["batches"]))

    def test_provider_input_uses_local_reference_ids_and_sender_aliases(self):
        self.store.ingest("a", "filehelper", [replace(message(3, self.stamp), sender_label="Sensitive display name")])
        preview = self.service.prepare(self.selection)
        payload = json.dumps(self.service.plans[preview["plan_id"]]["batches"])
        self.assertNotIn("Sensitive display name", payload)
        self.assertNotIn("server_id", payload)
        self.assertNotIn("source_db", payload)

    def test_only_one_generation_runs_at_a_time(self):
        started, release = threading.Event(), threading.Event()
        class Client:
            def summarize(_self, messages):
                started.set()
                release.wait(timeout=3)
                return [{"kind": "other", "text": "synthetic", "evidence": [messages[0]["ref"]]}]
        self.service.client_factory = lambda _config: Client()
        self.service.settings.save(mode="model", base_url="http://127.0.0.1:11434/v1", model="synthetic")
        one = self.service.prepare(self.selection)
        two = self.service.prepare(self.selection)
        first = self.service.start(one["plan_id"])
        try:
            self.assertTrue(started.wait(timeout=2))
            with self.assertRaises(DigestError):
                self.service.start(two["plan_id"])
        finally:
            release.set()
            self.finish(first["job_id"])

    def test_consented_model_result_does_not_persist_configuration_secret(self):
        class Client:
            def summarize(_self, messages):
                return [{"kind": "other", "text": "synthetic", "evidence": [messages[0]["ref"]]}]
        self.service.client_factory = lambda _config: Client()
        self.service.settings.save(mode="model", base_url="https://model.example/v1", model="synthetic", api_key="synthetic-secret")
        preview = self.service.prepare(self.selection)
        job_id = self.service.start(preview["plan_id"], allow_remote=True)["job_id"]
        result = self.finish(job_id)
        self.assertEqual(result["status"], "completed")
        self.assertNotIn("synthetic-secret", json.dumps(result))
        self.assertNotIn("synthetic-secret", (self.private / "digests" / (job_id + ".json")).read_text(encoding="utf-8"))

    def test_changed_data_during_snapshot_does_not_prepare_a_mixed_plan(self):
        first_page = self.reader.query(**self.selection, limit=1)
        with patch.object(self.reader, "query", side_effect=[first_page, QueryChanged("synthetic change")]):
            with self.assertRaises(QueryChanged):
                self.service.prepare(self.selection)
        self.assertFalse(self.service.plans)


if __name__ == "__main__":
    unittest.main()
