"""Synthetic rows only; tests never open WeChat or read personal files."""
import unittest

from probe import compare, message_key, snapshot


def row(local=1, server=0, shard="message_0.db", text="hello", stamp=10):
    return {"local_id": local, "server_id": server, "_db_rel": shard,
            "local_type": 1, "create_time": stamp, "message_content": text,
            "_sender_status": "resolved"}


def read(rows):
    return snapshot(rows, lambda _kind, text, _compressed: text)


class ProbeTests(unittest.TestCase):
    def test_same_time_messages_are_both_new(self):
        old = read([row()])
        new = read([row(), row(2), row(3)])
        self.assertEqual(compare(old, new)["new_messages"], 2)

    def test_same_local_id_in_different_shards_is_distinct(self):
        state = read([row(shard="a.db"), row(shard="b.db")])
        self.assertEqual(state["unique_messages"], 2)

    def test_stable_server_id_deduplicates_across_shards(self):
        state = read([row(server=123, shard="a.db"), row(server=123, shard="b.db")])
        self.assertEqual(state["raw_rows"], 2)
        self.assertEqual(state["unique_messages"], 1)

    def test_changed_existing_is_not_a_new_message(self):
        result = compare(read([row()]), read([row(text="changed")]))
        self.assertEqual(result["changed_existing"], 1)
        self.assertEqual(result["new_messages"], 0)

    def test_repeated_snapshot_has_no_new_messages(self):
        state = read([row(), row(2)])
        self.assertEqual(compare(state, read([row(), row(2)]))["new_messages"], 0)

    def test_missing_existing_messages_are_reported(self):
        result = compare(read([row(), row(2)]), read([row()]))
        self.assertEqual(result["missing_existing"], 1)

    def test_state_has_no_raw_message_text_or_sender(self):
        state = read([row(text="private text")])
        self.assertNotIn("private text", str(state))
        self.assertTrue(all(len(key) == 64 for key in state["identities"]))

    def test_markers_must_be_new_and_match_the_start(self):
        before = read([row(text="WD-20261208-A old")])
        after = read([row(text="WD-20261208-A old"), row(2, text="WD-20261208-B test"),
                      row(3, text="quoted WD-20261208-C")])
        marks = compare(before, after)["new_test_markers"]
        self.assertEqual(list(marks.values()), [0, 1, 0])

    def test_conflicting_duplicate_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            read([row(server=123), row(server=123, text="different")])

    def test_missing_identity_is_rejected_and_blob_ids_work(self):
        with self.assertRaises(ValueError):
            message_key({})
        self.assertNotEqual(message_key(row(server=b"id1")), message_key(row(server=b"id2")))


if __name__ == "__main__":
    unittest.main()
