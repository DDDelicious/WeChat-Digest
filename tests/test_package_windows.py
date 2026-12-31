"""All package checks use generated fixtures, never local account data."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from package_windows import FILES, verify_archive, write_archive


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "preview.zip"
        self.inputs = {"demo.py": b"example", "LICENSE": b"permitted"}

    def test_allowlist_has_only_distribution_files(self):
        for name in FILES:
            self.assertFalse(name.startswith("."))
            self.assertNotIn("..", Path(name).parts)
            self.assertNotIn(Path(name).suffix.lower(),
                             {".db", ".sqlite", ".sqlite3", ".log", ".env", ".key", ".pem", ".json"})
        self.assertFalse(set(FILES) & {"wechat_source.py", "probe.py", "Start-Collector.cmd"})

    def test_swapped_path_and_same_length_tampering_are_rejected(self):
        for name, body in [(".private/messages.sqlite3", b"example"), ("demo.py", b"altered")]:
            with zipfile.ZipFile(self.path, "w") as archive:
                archive.writestr("WeChat-Digest/" + name, body)
                archive.writestr("WeChat-Digest/LICENSE", b"permitted")
            with self.assertRaises(ValueError):
                verify_archive(self.path, self.inputs)

    def test_failure_preserves_previous_verified_archive(self):
        write_archive(self.path, self.inputs)
        before = self.path.read_bytes()
        token = "local-only-synthetic-value"
        with patch.dict(os.environ, DEEPSEEK_API_KEY=token):
            with self.assertRaises(ValueError) as error:
                write_archive(self.path, {**self.inputs, "extra.txt": token.encode()})
        self.assertNotIn(token, str(error.exception))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        verify_archive(self.path, self.inputs)
