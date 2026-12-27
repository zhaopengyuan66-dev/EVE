"""Synthetic transfer with real DPAPI on Windows and a temporary Linux key only."""

import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from life_engine import behavior, embodiment, journey, keepsakes, portable, storage
from life_engine.main import advance
from life_engine.storage import StorageError, Store

PHRASE = "synthetic test fixture only!"
NOTE = "这是测试生成的临时小岛。"


def tree(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class OptionalDependency(unittest.TestCase):
    def test_missing_extra_fails_before_prompt_or_access(self):
        with (
            patch.object(portable, "Fernet", None),
            patch("getpass.getpass", side_effect=AssertionError),
            redirect_stdout(StringIO()) as output,
        ):
            self.assertEqual(portable.main(["export", "unreachable.evepack"]), 1)
        self.assertIn("requirements-portable.txt", output.getvalue())


@unittest.skipUnless(portable.Fernet is not None, "optional cryptography dependency")
class PortableTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.folder))
        self.old = self.folder / "old"
        self.new = self.folder / "new"
        self.old.mkdir()
        self.new.mkdir()
        self.source = Store(self.old)
        self.target = Store(self.new)
        self.pack = self.folder / "路途.evepack"
        state = behavior.initial_state("2000-02-01T00:01:00+00:00", storage.VERSION)
        with self.source.writer():
            self.source.birth(state)
            state["embodiment"] = embodiment.blank()
            embodiment.observe(state, "hold", reply=True)
            advance(self.source, state, "hold")
            self.source.log("shutdown", state)

    def test_round_trip_to_different_key_preserves_complete_state(self):
        with self.source.writer():
            saved = self.source.load()
            vault = keepsakes.Keepsakes(self.source, saved)
            vault.add(NOTE)
            progress = vault.journey
            journey.resolve(progress, journey.next_card(progress, "story"), 1)
            vault.save_journey(progress)
            self.source.log("shutdown", saved, "x" * (portable.CHUNK + 10))
        (self.source.data / ".env").write_text("example fixture")
        (self.source.data / "deepseek.dpapi").write_bytes(b"excluded")
        before = tree(self.old), tree(self.source.archive)
        self.assertEqual(portable.export_pack(self.old, self.pack, PHRASE), 1)
        self.assertEqual(portable.verify_pack(self.old, self.pack, PHRASE), 1)
        blob = self.pack.read_bytes()
        for private in (NOTE, saved["id"], saved["born"], PHRASE):
            self.assertNotIn(private.encode(), blob)
        self.assertEqual(before, (tree(self.old), tree(self.source.archive)))
        destination_key = portable.Fernet.generate_key()
        with (
            patch.object(sys, "platform", "linux"),
            patch.object(portable, "_runtime_key", return_value=destination_key),
            patch.object(keepsakes, "os", SimpleNamespace(name="posix")),
        ):
            self.assertEqual(portable.import_pack(self.new, self.pack, PHRASE), 1)
            self.assertEqual(portable.verify_pack(self.new, self.pack, PHRASE), 1)
            with self.target.writer():
                self.assertEqual(self.target.inspect()[0], saved)
                self.assertEqual(saved["embodiment"]["responded"], ["hold"])
                encrypted = keepsakes.Keepsakes(self.target, saved)
                self.assertEqual(encrypted.items, (NOTE,))
                self.assertEqual(encrypted.journey, progress)
            with (
                patch.object(portable, "_runtime_key", return_value=portable.Fernet.generate_key()),
                self.target.writer(),
                self.assertRaises(StorageError),
            ):
                keepsakes.Keepsakes(self.target, saved)
        self.assertFalse((self.target.data / "deepseek.dpapi").exists())
        self.assertFalse((self.target.data / ".env").exists())
        self.assertFalse(list(self.folder.glob(".eve-transfer-*")))
        for name, target in portable._paths(self.target).items():
            source = portable._paths(self.source)[name]
            if name == "notes":
                self.assertNotEqual(target.read_bytes(), source.read_bytes())
                self.assertNotIn(NOTE.encode(), target.read_bytes())
            else:
                self.assertEqual(target.read_bytes(), source.read_bytes())
        self.assertEqual(before, (tree(self.old), tree(self.source.archive)))

    def test_wrong_passphrase_changed_frame_truncation_and_trailing_data(self):
        portable.export_pack(self.old, self.pack, PHRASE)
        content = self.pack.read_bytes()
        for changed, phrase in (
            (content, PHRASE + "wrong"),
            (content[:-5], PHRASE),
            (content + b"!", PHRASE),
            (content[:-16] + b"*" + content[-15:], PHRASE),
        ):
            self.pack.write_bytes(changed)
            with self.assertRaises(StorageError):
                portable.import_pack(self.new, self.pack, phrase)
            self.assertFalse(self.target.data.exists())
            self.assertFalse(self.target.archive.exists())
            self.assertFalse(list(self.folder.glob(".eve-transfer-*")))

    def test_no_overwrite_busy_source_or_second_activation(self):
        with self.source.writer(), self.assertRaisesRegex(StorageError, "lock unavailable"):
            portable.export_pack(self.old, self.pack, PHRASE)
        self.assertFalse(self.pack.exists())
        with self.assertRaises(StorageError):
            portable.export_pack(self.old, self.old / "no.evepack", PHRASE)
        with self.assertRaises(StorageError):
            portable.export_pack(self.old, self.pack, "too short")
        self.pack.write_bytes(b"untouched")
        with self.assertRaises(FileExistsError):
            portable.export_pack(self.old, self.pack, PHRASE)
        self.assertEqual(self.pack.read_bytes(), b"untouched")
        self.target.archive.mkdir(parents=True)
        with self.assertRaisesRegex(StorageError, "data"):
            portable.import_pack(self.new, self.pack, PHRASE)
        self.target.archive.rmdir()
        self.target.data.mkdir()
        with self.assertRaisesRegex(StorageError, "data"):
            portable.import_pack(self.new, self.pack, PHRASE)
        with self.target.writer(), self.assertRaisesRegex(StorageError, "lock unavailable"):
            portable.import_pack(self.new, self.pack, PHRASE)

    def test_no_notes_transfer_and_detect_divergence(self):
        portable.export_pack(self.old, self.pack, PHRASE)
        with patch.object(keepsakes, "_dpapi", side_effect=AssertionError):
            portable.import_pack(self.new, self.pack, PHRASE)
        self.assertFalse((self.target.data / "chat-notes.dpapi").exists())
        before = tree(self.new)
        with self.assertRaises(StorageError):
            portable.import_pack(self.new, self.pack, PHRASE)
        self.assertEqual(tree(self.new), before)
        with self.target.writer():
            advance(self.target, self.target.load())
        with self.assertRaisesRegex(StorageError, "不同"):
            portable.verify_pack(self.new, self.pack, PHRASE)

    def test_refuse_damaged_journal_key_like_text_or_mismatched_origin(self):
        with self.source.writer():
            self.source.log("shutdown", self.source.inspect()[0], "sk-synthetic-placeholder-only")
        with self.assertRaisesRegex(StorageError, "疑似"):
            portable.export_pack(self.old, self.pack, PHRASE)
        self.source.journal.write_bytes(b"invalid\n")
        with self.assertRaises(StorageError):
            portable.export_pack(self.old, self.pack, PHRASE)
        self.source.origin.write_bytes(
            storage.encode(behavior.initial_state("2000-01-01T00:00:00+00:00", storage.VERSION))
        )
        with self.assertRaisesRegex(StorageError, "Identity"):
            portable.export_pack(self.old, self.pack, PHRASE)
        self.assertFalse(self.pack.exists())

    def test_secret_prompt_mismatch_never_prints_or_exports(self):
        with (
            patch("getpass.getpass", side_effect=[PHRASE, "different"]),
            redirect_stdout(StringIO()) as output,
        ):
            self.assertEqual(portable.main(["export", str(self.pack)], self.old), 1)
        self.assertNotIn(PHRASE, output.getvalue())
        self.assertFalse(self.pack.exists())

    @unittest.skipUnless(sys.platform == "linux", "native Linux file permissions")
    def test_native_key_owner_permissions_and_loss(self):
        blob = portable.runtime_crypt(b"hello", decrypt=False)
        key = self.folder / ".eve-private" / "keepsakes.key"
        self.assertEqual(key.stat().st_mode & 0o777, 0o600)
        self.assertEqual(key.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(portable.runtime_crypt(blob, decrypt=True), b"hello")
        key.chmod(0o644)
        with self.assertRaises(StorageError):
            portable.runtime_crypt(blob, decrypt=True)
        key.unlink()
        with self.assertRaises(StorageError):
            portable.runtime_crypt(blob, decrypt=True)
        self.assertFalse(key.exists())
