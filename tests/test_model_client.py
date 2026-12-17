"""Loopback model stub exercises HTTP protocol and response validation."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import URLError

from model_client import ChatClient, DigestError, ModelSettings, endpoint_info, validate_items


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.settings = ModelSettings(Path(self.directory.name))

    def tearDown(self):
        self.directory.cleanup()

    def test_default_is_offline_and_does_not_create_secret_file(self):
        self.assertEqual(self.settings.public()["mode"], "offline")
        self.assertFalse(self.settings.path.exists())

    def test_keys_are_saved_privately_and_not_returned_to_ui(self):
        public = self.settings.save(mode="model", base_url="https://model.example/v1", model="synthetic", api_key="synthetic-secret")
        self.assertTrue(public["has_api_key"])
        self.assertNotIn("synthetic-secret", json.dumps(public))
        self.settings.save(mode="model", base_url="https://model.example/v1", model="renamed")
        self.assertEqual(self.settings.read()["api_key"], "synthetic-secret")

    def test_key_never_written_and_expires_with_the_process(self):
        self.settings.save(mode="model", base_url="https://model.example", model="small", api_key="synthetic-secret")
        self.assertNotIn("synthetic-secret", self.settings.path.read_text(encoding="utf8"))
        self.assertEqual(ModelSettings(self.settings.path.parent).read()["mode"], "offline")

    @patch.dict("os.environ", {"DEEPSEEK_API_KEY": "env-secret-only"})
    def test_environment_key_pinned_to_official_url(self):
        from model_client import DEEPSEEK_URL, DEEPSEEK_MODEL
        for url in (DEEPSEEK_URL + ".example", "http://localhost:1234"):
            if url.startswith("https"):
                with self.assertRaises(DigestError):
                    self.settings.save(mode="model", base_url=url, model=DEEPSEEK_MODEL)
            else:
                self.assertFalse(self.settings.save(mode="model", base_url=url, model=DEEPSEEK_MODEL)["has_api_key"])
        public = self.settings.save(mode="model", base_url=DEEPSEEK_URL, model=DEEPSEEK_MODEL)
        self.assertNotIn("env-secret-only", json.dumps(public) + self.settings.path.read_text(encoding="utf8"))
        self.assertEqual(self.settings.read()["api_key"], "env-secret-only")
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": ""}):
            self.assertEqual(self.settings.read()["mode"], "offline")

    def test_key_is_not_reused_for_a_different_service_address(self):
        self.settings.save(mode="model", base_url="https://one.example/v1", model="synthetic", api_key="synthetic-secret")
        with self.assertRaises(DigestError):
            self.settings.save(mode="model", base_url="https://two.example/v1", model="synthetic")
        self.assertEqual(self.settings.read()["base_url"], "https://one.example/v1")

    def test_clear_key_requires_no_external_model_configuration(self):
        self.settings.save(mode="model", base_url="https://model.example/v1", model="synthetic", api_key="synthetic-secret")
        self.settings.save(mode="offline", clear_key=True)
        self.assertFalse(self.settings.public()["has_api_key"])

    def test_invalid_addresses_and_control_characters_are_rejected(self):
        for url in ["http://external.example/v1", "https://user:password@example.com/v1", "https://example.com/v1?key=secret",
                    "file:///tmp/model", "https://example.com/v1#fragment", "https://exam ple.com/v1"]:
            with self.subTest(url=url), self.assertRaises(DigestError):
                endpoint_info(url)
        with self.assertRaises(DigestError):
            self.settings.save(mode="model", base_url="https://model.example/v1", model="synthetic", api_key="bad\nheader")

    def test_local_and_https_classification(self):
        self.assertFalse(endpoint_info("http://127.0.0.1:11434/v1")[1])
        self.assertFalse(endpoint_info("http://[::1]:11434/v1/")[1])
        self.assertTrue(endpoint_info("https://model.example/v1")[1])

    def test_unknown_citations_and_invalid_schema_are_rejected(self):
        invalid = [{"items": [{"kind": "todo", "text": "synthetic", "evidence": ["invented"]}]},
                   {"items": [{"kind": "todo", "text": "synthetic", "evidence": []}]},
                   {"items": [{"kind": [], "text": "synthetic", "evidence": ["m1"]}]},
                   {"items": [], "extra": "invalid"}]
        for result in invalid:
            with self.subTest(result=result), self.assertRaises(DigestError):
                validate_items(result, {"m1"})
        self.assertEqual(validate_items({"items": []}, {"m1"}), [])

    def test_connection_errors_do_not_echo_sensitive_exception_text(self):
        client = ChatClient({"base_url": "http://127.0.0.1:11434/v1", "model": "synthetic", "api_key": "synthetic-secret"})
        with patch("model_client.build_opener") as factory:
            factory.return_value.open.side_effect = URLError("synthetic-secret")
            with self.assertRaises(DigestError) as error:
                client.summarize([{"ref": "m1", "text": "synthetic"}])
        self.assertNotIn("synthetic-secret", str(error.exception))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.mode = "valid"
        fixture = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fixture.requests.append((self.path, dict(self.headers), body))
                if fixture.mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                    return
                items = {"items": [{"kind": "change", "text": "Synthetic updated deadline", "evidence": ["m2"]}]}
                if fixture.mode == "invented":
                    items["items"][0]["evidence"] = ["unknown"]
                response = {"choices": [{"finish_reason": "length" if fixture.mode == "truncated" else "stop",
                                         "message": {"content": "not json" if fixture.mode == "invalid" else json.dumps(items)}}]}
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(response).encode())
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.client = ChatClient({"base_url": f"http://127.0.0.1:{self.server.server_port}/v1",
                                  "model": "synthetic", "api_key": "test-only-key"})
        self.messages = [{"ref": "m1", "text": "synthetic first deadline"}, {"ref": "m2", "text": "synthetic revision"}]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def test_chat_completions_protocol_and_citations(self):
        result = self.client.summarize(self.messages)
        path, headers, body = self.requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer test-only-key")
        self.assertEqual(body["model"], "synthetic")
        self.assertFalse(body["stream"])
        self.assertEqual(json.loads(body["messages"][1]["content"])["messages"], self.messages)
        self.assertEqual(result[0]["evidence"], ["m2"])

    def test_invalid_truncated_or_unverifiable_results_fail(self):
        for mode in ["invalid", "truncated", "invented"]:
            self.mode = mode
            with self.subTest(mode=mode), self.assertRaises(DigestError):
                self.client.summarize(self.messages)

    def test_redirect_is_not_followed_and_secrets_are_not_forwarded(self):
        self.mode = "redirect"
        with self.assertRaises(DigestError):
            self.client.summarize(self.messages)
        self.assertEqual(len(self.requests), 1)


if __name__ == "__main__":
    unittest.main()
