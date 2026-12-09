"""Collector orchestration tests with an injected source and real local storage."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from collector import collect_once, main
from message_store import MessageStore
from test_message_store import message


class FakeSource:
    def __init__(self, values):
        self.values = values
        self.reads = []

    def read(self, conversation):
        self.reads.append(conversation)
        value = self.values[conversation]
        if isinstance(value, Exception):
            raise value
        return value


def snapshot(chat="chat", account="synthetic-account", messages=None):
    return SimpleNamespace(account=account, conversation=chat,
                           messages=[message()] if messages is None else messages)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "messages.sqlite3"
        self.store = MessageStore(self.path)

    def tearDown(self):
        self.store.connection.close()
        self.directory.cleanup()

    def test_one_failed_conversation_does_not_block_the_next(self):
        source = FakeSource({"bad": OSError("private diagnostic must not be printed"),
                             "good": snapshot("good")})
        errors = []
        result = collect_once(source, self.store, ["bad", "good"], errors.append)
        self.assertEqual(source.reads, ["bad", "good"])
        self.assertEqual(result["status"], "partial_failure")
        self.assertEqual(result["conversations"][1]["inserted"], 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual([row["status"] for row in self.store.history()], ["failed", "ok"])
        self.assertNotIn("private diagnostic", json.dumps(result))

    def test_failed_read_is_durable_and_recovery_retries_without_data_loss(self):
        source = FakeSource({"chat": snapshot()})
        collect_once(source, self.store, ["chat"])
        source.values["chat"] = ConnectionError("synthetic disconnect")
        self.assertEqual(collect_once(source, self.store, ["chat"])["status"], "failed")
        self.store.connection.close()
        self.store = MessageStore(self.path)
        self.assertEqual(self.store.history()[-1]["error_code"], "ConnectionError")
        source.values["chat"] = snapshot(messages=[message(), message(2)])
        result = collect_once(source, self.store, ["chat"])
        self.assertEqual(result["conversations"][0]["inserted"], 1)

    def test_wrong_conversation_is_rejected_before_writing(self):
        result = collect_once(FakeSource({"chat": snapshot("wrong")}), self.store, ["chat"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.store.messages("synthetic-account", "chat"), [])
        self.assertIsNone(self.store.history()[0]["account"])

    def test_conflicting_snapshot_marks_bound_account_failed(self):
        source = FakeSource({"chat": snapshot()})
        collect_once(source, self.store, ["chat"])
        state = self.store.state("synthetic-account", "chat")
        source.values["chat"] = snapshot(messages=[message(2), message(2, content="conflict")])
        result = collect_once(source, self.store, ["chat"])
        self.assertEqual(result["status"], "failed")
        after = self.store.state("synthetic-account", "chat")
        self.assertEqual(after["last_success"], state["last_success"])
        self.assertEqual(after["status"], "failed")
        self.assertEqual(len(self.store.messages("synthetic-account", "chat")), 1)

    def test_success_output_contains_counts_not_private_content_or_identity(self):
        private = message(content="synthetic private content")
        result = collect_once(FakeSource({"chat": snapshot(messages=[private])}), self.store, ["chat"])
        output = json.dumps(result)
        self.assertEqual(result["status"], "ok")
        for secret in [private.content, private.key, "synthetic-account"]:
            self.assertNotIn(secret, output)

    def test_missing_old_messages_are_reported_as_incomplete(self):
        source = FakeSource({"chat": snapshot(messages=[message(), message(2)])})
        collect_once(source, self.store, ["chat"])
        source.values["chat"] = snapshot()
        result = collect_once(source, self.store, ["chat"])
        self.assertEqual(result["status"], "source_incomplete")
        self.assertEqual(result["conversations"][0]["stored_total"], 2)

    def test_invalid_cli_flags_fail_before_accessing_wechat(self):
        for args in [["--interval", "0"], ["--cycles", "0"], ["--conversation", "display name"]]:
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(args)
            self.assertEqual(error.exception.code, 2)

    def test_bounded_loop_stops_and_marks_the_final_poll_without_retry(self):
        source = FakeSource({"chat": snapshot()})
        output = io.StringIO()
        with patch("collector.PRIVATE", self.path.parent), \
                patch("wechat_source.WeChatSource", return_value=source), \
                patch("collector.time.sleep") as pause, redirect_stdout(output):
            code = main(["--cycles", "2", "--interval", "5", "--conversation", "chat"])
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([r["conversations"][0]["inserted"] for r in results], [1, 0])
        self.assertEqual([r["retrying"] for r in results], [True, False])
        pause.assert_called_once_with(5)

    def test_loop_recovers_after_failed_poll(self):
        source = FakeSource({"chat": ConnectionError("synthetic disconnect")})
        def reconnect(_seconds):
            source.values["chat"] = snapshot()
        output = io.StringIO()
        with patch("collector.PRIVATE", self.path.parent), \
                patch("wechat_source.WeChatSource", return_value=source), \
                patch("collector.time.sleep", side_effect=reconnect), redirect_stdout(output):
            code = main(["--cycles", "2", "--interval", "5", "--conversation", "chat"])
        results = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([r["status"] for r in results], ["failed", "ok"])
        self.assertEqual([r["status"] for r in self.store.history()], ["failed", "ok"])


if __name__ == "__main__":
    unittest.main()
