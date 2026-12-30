"""Loopback HTTP tests with synthetic messages; no browser or real WeChat data."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode

from app import QueryServer
from message_query import MessageQuery, parse_time
from message_store import MessageStore
from test_message_store import message


class AppTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "messages.sqlite3"
        with MessageStore(self.path) as store:
            store.ingest("synthetic-account", "filehelper", [
                message(1, parse_time("2026-12-09T12:00:00"), content='<script>alert("untrusted")</script>'),
                message(2, parse_time("2026-12-09T12:00:00"))])
        self.server = QueryServer(("127.0.0.1", 0), MessageQuery(self.path))
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.directory.cleanup()

    def request(self, path, *, method="GET", headers=None, authenticated=True, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        values = {"X-Digest-Token": self.server.token} if authenticated else {}
        values.update(headers or {})
        try:
            connection.request(method, path, headers=values, body=body)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def query_url(self, **overrides):
        params = dict(account="synthetic-account", mode="all", start="2026-12-09T00:00:00",
                      end="2026-12-10T00:00:00")
        params.update(overrides)
        return "/api/messages?" + urlencode(params)

    def test_preview_status_needs_auth_and_flags_stalled_reader(self):
        path = "/api/preview-status"
        self.server.preview_status = dict(regions=[], changes=0, checked=time.monotonic())
        self.assertEqual(self.request(path, authenticated=False)[0], 403)
        self.assertEqual(json.loads(self.request(path)[2]), dict(regions=[], changes=0))
        self.server.preview_status["checked"] -= 21
        self.assertIn("error", json.loads(self.request(path)[2]))
        self.assertNotIn("error", self.server.preview_status)

    def test_daily_settings_and_history_are_private(self):
        from collection import atomic_json
        path = "/api/daily"
        self.assertEqual(self.request(path, authenticated=False)[0], 403)
        self.assertFalse(json.loads(self.request(path)[2])["enabled"])
        opts = dict(method="POST", headers={"Content-Type": "application/json"},
                    body=json.dumps(dict(enabled=True, at="08:00")))
        self.assertEqual(self.request(path, **opts)[0], 400)
        atomic_json(self.server.collection.settings.plan_path,
                    dict(version=1, account="synthetic-account", mode="selected", conversations=["filehelper"]))
        self.assertEqual(self.request(path, authenticated=False, **opts)[0], 403)
        self.assertTrue(json.loads(self.request(path, **opts)[2])["enabled"])
        self.assertEqual(self.request(path + "/../collection")[0], 400)
        key = "2026-12-12-" + "a" * 64
        atomic_json(self.server.daily.folder / (key + ".json"), dict(version=1, sources={}))
        self.assertEqual(json.loads(self.request(path)[2])["reports"], [key])
        self.assertEqual(self.request(path + "/" + key, authenticated=False)[0], 403)
        self.assertEqual(self.request(path + "/" + key)[0], 200)

    def test_home_and_assets_are_local_and_uncached(self):
        status, headers, body = self.request("/", authenticated=False)
        self.assertEqual(status, 200)
        self.assertIn(self.server.token.encode(), body)
        self.assertNotIn(b"__SESSION_TOKEN__", body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for path, mime in [("/app.js", "text/javascript"), ("/collection.js", "text/javascript"), ("/digest.js", "text/javascript"), ("/styles.css", "text/css"),
                           ("/favicon.svg", "image/svg+xml")]:
            with self.subTest(path=path):
                code, asset_headers, asset = self.request(path, authenticated=False)
                self.assertEqual(code, 200)
                self.assertTrue(asset_headers["Content-Type"].startswith(mime))
                self.assertTrue(asset)

    def test_catalog_and_range_query_return_synthetic_data(self):
        code, _, body = self.request("/api/catalog")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["accounts"][0]["total"], 2)
        code, headers, body = self.request(self.query_url())
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        result = json.loads(body)
        self.assertEqual(result["total"], 2)
        self.assertIn('<script>alert("untrusted")</script>', [m["content"] for m in result["messages"]])

    def test_api_requires_current_launch_token(self):
        for headers in [{}, {"X-Digest-Token": "wrong"}, {"X-Digest-Token": "\u00e9"}]:
            with self.subTest(headers=headers):
                code, _, _ = self.request("/api/catalog", authenticated=False, headers=headers)
                self.assertEqual(code, 403)

    def test_cross_origin_and_untrusted_host_are_rejected(self):
        for headers in [{"Origin": "https://example.com"}, {"Host": "example.com"},
                        {"Host": "localhost:" + str(self.server.server_port)}]:
            with self.subTest(headers=headers):
                self.assertEqual(self.request("/", headers=headers)[0], 403)
        self.assertEqual(self.request("/api/catalog", headers={"Origin": self.server.origin})[0], 200)

    def test_server_refuses_non_loopback_binding(self):
        with self.assertRaises(ValueError):
            QueryServer(("0.0.0.0", 0), MessageQuery(self.path))

    def test_private_files_and_traversal_are_not_served(self):
        for path in ["/.private/messages.sqlite3", "/../message_store.py", "/..%2fmessage_store.py", "/missing"]:
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 404)

    def test_unknown_duplicate_or_missing_parameters_are_rejected(self):
        for path in ["/api/messages", self.query_url() + "&account=other",
                     self.query_url(unexpected="value"), self.query_url(limit="no"),
                     self.query_url(start="bad date"), self.query_url(account="other")]:
            with self.subTest(path=path):
                code, _, _ = self.request(path)
                self.assertEqual(code, 400)

    def test_http_paging_and_changed_data_conflict(self):
        code, _, body = self.request(self.query_url(limit=1))
        self.assertEqual(code, 200)
        first = json.loads(body)
        code, _, body = self.request(self.query_url(limit=1, cursor=first["next_cursor"]))
        self.assertEqual(code, 200)
        self.assertNotEqual(json.loads(body)["messages"][0]["id"], first["messages"][0]["id"])
        with MessageStore(self.path) as store:
            store.ingest("synthetic-account", "filehelper", [message(3, parse_time("2026-12-09T11:00:00"))])
        self.assertEqual(self.request(self.query_url(limit=1, cursor=first["next_cursor"]))[0], 409)

    def test_read_endpoints_do_not_write_database_or_collection_state(self):
        before = self.path.read_bytes()
        self.request("/api/catalog")
        self.request(self.query_url())
        self.request(self.query_url())
        self.assertEqual(self.path.read_bytes(), before)

    def test_write_methods_are_not_available(self):
        before = self.path.read_bytes()
        for method in ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"]:
            self.assertEqual(self.request("/api/messages", method=method)[0], 405)
        self.assertEqual(self.path.read_bytes(), before)

    def test_missing_store_returns_empty_catalog_without_creating_database(self):
        missing = self.path.parent / "not-created/messages.sqlite3"
        self.server.reader = MessageQuery(missing)
        code, _, body = self.request("/api/catalog")
        self.assertEqual(code, 200)
        self.assertFalse(json.loads(body)["available"])
        self.assertEqual(self.request(self.query_url())[0], 503)
        self.assertFalse(missing.parent.exists())

    def test_scan_save_and_collect_flow_uses_only_saved_scope(self):
        from collection import CollectionService
        from test_collection import SyntheticSource
        source = SyntheticSource()
        self.server.collection = CollectionService(self.path.parent, source_factory=lambda: source)
        before = self.path.read_bytes()
        headers = {"Content-Type": "application/json"}
        code, _, _ = self.request("/api/source/scan", method="POST", headers=headers, body="{}")
        self.assertEqual(code, 200)
        self.assertEqual(self.path.read_bytes(), before)
        plan = {"account": "synthetic-account", "catalog_id": "catalog-1", "mode": "selected", "conversations": ["friend"]}
        self.assertEqual(self.request("/api/source/plan", method="POST", headers=headers, body=json.dumps(plan))[0], 200)
        code, _, body = self.request("/api/source/collect", method="POST", headers=headers, body="{}")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["conversations"][0]["inserted"], 1)
        self.assertEqual(source.reads, ["friend"])

    def test_source_mutations_require_token_and_json(self):
        for _ in range(10):
            self.assertEqual(self.request("/api/source/scan", method="POST", authenticated=False,
                                          headers={"Content-Type": "application/json"}, body="{}")[0], 403)
        self.assertEqual(self.request("/api/source/scan", method="POST", body="{}")[0], 400)
        self.assertEqual(self.request("/api/source/plan", method="POST",
                                      headers={"Content-Type": "application/json"}, body="{}")[0], 400)

    def test_brief_is_private_and_uses_all_pages_without_model_or_saved_job(self):
        with MessageStore(self.path) as store:
            stamp = parse_time("2026-12-09T14:00")
            store.ingest("synthetic-account", "lab", [message(i, stamp+i, "收到") for i in range(1, 240)]
                         + [message(240, stamp+240, "请提交实验报告。")])
        self.server.digest.settings.save(mode="model", base_url="https://example.org/v1",
                                         model="synthetic", api_key="never-send")
        selection = dict(account="synthetic-account", mode="conversation", conversation="lab",
                         start="2026-12-09T00:00", end="2026-12-10T00:00")
        opts = dict(method="POST", headers={"Content-Type": "application/json"},
                    body=json.dumps({"selection": selection}))
        self.assertEqual(self.request("/api/brief", authenticated=False, **opts)[0], 403)
        code, _, body = self.request("/api/brief", **opts)
        self.assertEqual(code, 200)
        result = json.loads(body)
        self.assertEqual(result["mode"], "offline")
        self.assertEqual(result["brief"]["items"][0]["evidence"], ["m240"])
        self.assertEqual(result["brief"]["folded"], 239)
        self.assertNotIn(b"never-send", body)
        self.assertFalse(self.server.digest.plans)
        self.assertFalse((self.path.parent / "digests").exists())

    def test_offline_digest_preview_generate_and_poll(self):
        headers = {"Content-Type": "application/json"}
        selection = dict(account="synthetic-account", mode="all", conversation="",
                         start="2026-12-09T00:00:00", end="2026-12-10T00:00:00")
        code, _, body = self.request("/api/digest/preview", method="POST", headers=headers,
                                      body=json.dumps({"selection": selection}))
        self.assertEqual(code, 200)
        preview = json.loads(body)
        self.assertEqual(preview["request_count"], 0)
        code, _, body = self.request("/api/digest/generate", method="POST", headers=headers,
                                      body=json.dumps({"plan_id": preview["plan_id"], "allow_remote": False}))
        self.assertEqual(code, 202)
        job_id = json.loads(body)["job_id"]
        until = time.monotonic() + 5
        while time.monotonic() < until:
            code, _, body = self.request("/api/digest/job?job_id=" + job_id)
            result = json.loads(body)
            if result["status"] != "running":
                break
            time.sleep(0.01)
        self.assertEqual(code, 200)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["result"]["message_count"], 2)

    def test_model_settings_never_return_the_secret(self):
        value = dict(mode="model", base_url="https://model.example/v1", model="synthetic",
                     api_key="test-only-sensitive-key", clear_key=False)
        code, _, body = self.request("/api/model/settings", method="POST",
                                      headers={"Content-Type": "application/json"}, body=json.dumps(value))
        self.assertEqual(code, 200)
        self.assertNotIn(b"test-only-sensitive-key", body)
        code, _, body = self.request("/api/model/settings")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["has_api_key"])
        self.assertNotIn(b"test-only-sensitive-key", body)


if __name__ == "__main__":
    unittest.main()
