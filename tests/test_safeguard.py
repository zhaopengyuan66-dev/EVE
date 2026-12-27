"""All lives, external anchors and restores here are disposable fixtures."""

import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from life_engine import behavior, journey, storage
from life_engine import safeguard as safe
from life_engine.keepsakes import Keepsakes
from life_engine.main import advance
from life_engine.storage import StorageError, Store


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class SafeguardTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.folder / "隔离"
        self.root.mkdir()
        self.live = Store(self.root)
        self.initial = behavior.initial_state("2000-01-01T00:00:00+00:00", storage.VERSION)
        with self.live.writer():
            self.live.birth(self.initial)
            state = self.live.load()
            advance(self.live, state, "touch")
            self.live.log("shutdown", state)

    def cli(self, *args, code=0):
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(safe.main(args, self.root), code)
        return output.getvalue()

    def test_check_does_not_boot_or_create_data(self):
        other = self.folder / "empty"
        other.mkdir()
        with self.assertRaises((StorageError, OSError)):
            safe.create(other)
        self.assertEqual(list(other.iterdir()), [])
        before = files(self.folder)
        text = self.cli()
        self.assertIn("出生 1 次", text)
        self.assertIn("第 1 周期", text)
        self.assertNotIn(self.initial["id"], text)
        self.assertEqual(files(self.folder), before)

    def test_preserve_previous_engine_manifest_without_accepting_unknowns(self):
        with patch.object(safe, "ENGINE", "0.8"):
            old = safe.create(self.root)
        self.assertEqual(safe.check(self.root, old.name)["engine"], "0.8")
        restored = safe.create(self.root, old.name)
        self.assertEqual(files(old), files(restored))
        self.assertEqual(safe.check(self.root)["engine"], "0.9")
        manifest = old / safe.MANIFEST
        manifest.write_bytes(manifest.read_bytes().replace(b"0.8", b"9.9"))
        with self.assertRaises(StorageError):
            safe.check(self.root, old.name)

    def test_backup_covers_empty_directories_and_nested_extra_files(self):
        extra = self.live.data / "资料"
        (extra / "空目录").mkdir(parents=True)
        (extra / "note").write_text("海边的秘密", encoding="utf-8")
        before = files(self.live.data)
        a = safe.create(self.root)
        b = safe.create(self.root)
        self.assertNotEqual(a, b)
        self.assertTrue(a.is_relative_to(self.live.archive))
        self.assertFalse(a.is_relative_to(self.root))
        self.assertTrue((a / "data" / "资料" / "空目录").is_dir())
        self.assertEqual(files(a / "data"), before)
        self.assertEqual(files(self.live.data), before)
        row = (a / safe.MANIFEST).read_text(encoding="utf-8")
        self.assertNotIn("海边的秘密", row)
        self.assertNotIn(self.initial["id"], row)
        self.assertEqual(safe.check(self.root, a.name), json.loads(row))
        (a / "data" / "资料" / "空目录").rmdir()
        with self.assertRaises(StorageError):
            safe.create(self.root, a.name)

    @unittest.skipUnless(os.name == "nt", "Requires Windows DPAPI")
    def test_encrypted_data_and_marker_staged_without_auto_restore(self):
        with self.live.writer():
            vault = Keepsakes(self.live, self.initial)
            vault.add("测试用的秘密地点")
            progress = vault.journey
            journey.resolve(progress, journey.next_card(progress, "story"), 1)
            vault.save_journey(progress)
        pack = safe.create(self.root)
        marker = self.live.archive / safe.MARKER
        self.assertEqual((pack / safe.MARKER).read_bytes(), marker.read_bytes())
        self.assertNotIn("测试用的秘密地点", self.cli("--verify", pack.name))
        marker.write_bytes(b"broken")
        self.live.state.write_bytes(b"{broken")
        damaged = files(self.live.data)
        restore = safe.create(self.root, pack.name)
        self.assertEqual(files(restore), files(pack))
        self.assertEqual(files(self.live.data), damaged)
        self.assertEqual(marker.read_bytes(), b"broken")
        with patch("builtins.input", return_value=""):
            self.assertIn("请勿运行", self.cli("--hold", restore.name, code=1))
        self.assertEqual(files(self.live.data), damaged)

        def human(_):
            with (
                self.assertRaisesRegex(StorageError, "lock unavailable"),
                Store(self.root).writer(),
            ):
                self.fail("Writer must be locked during manual recovery")
            self.live.data.rename(self.folder / "quarantined")
            marker.rename(self.folder / "old-marker")
            shutil.copytree(restore / "data", self.live.data)
            shutil.copy2(restore / safe.MARKER, marker)
            return ""

        with patch("builtins.input", side_effect=human):
            self.assertIn("核对一致", self.cli("--hold", restore.name))
        self.assertEqual(files(self.folder / "quarantined"), damaged)
        self.assertIn("加密记忆可读", self.cli("--check"))
        with self.live.writer():
            recovered = Keepsakes(self.live, self.initial)
            self.assertEqual(recovered.journey, progress)
            self.assertEqual(recovered.items, ("测试用的秘密地点",))

    def test_malformed_history_missing_birth_and_duplicate_birth_rejected(self):
        old = self.live.journal.read_bytes()
        for event in (
            b"",
            old + old,
            old[:-1],
            old + b"not JSON\n",
            old.split(b"\n", 1)[1],
            old.replace(b'"ticks": 1', b'"ticks": 2'),
            old.replace(b'"ticks": 0,', b""),
        ):
            with self.subTest(row=event[:8]):
                self.live.journal.write_bytes(event)
                with self.assertRaises(StorageError):
                    safe.create(self.root)
        self.assertFalse(list(self.live.archive.glob("backup-*")))

    def test_recovery_branch_and_unticked_legacy_prefix(self):
        self.live.state.write_bytes(b"{bad")
        with self.live.writer():
            recovered, _ = self.live.recover()
        self.assertEqual(recovered["ticks"], 0)
        self.assertEqual(safe.check(self.root)["ticks"], 0)
        legacy = dict(self.initial)
        for k in ("schema_version", "memory", "habits"):
            del legacy[k]
        self.live.origin.write_bytes(storage.encode(legacy))
        rows = self.live.journal.read_text(encoding="utf8").splitlines()
        old = json.loads(rows[0])
        del old["ticks"]
        rows[0] = json.dumps(old)
        self.live.journal.write_text("\n".join(rows) + "\n", encoding="utf8")
        self.assertEqual(safe.check(self.root)["ticks"], 0)

    def test_locks_and_menu(self):
        with patch("builtins.input", side_effect=["2"]):
            self.assertIn("已核对并备份", self.cli("--menu"))
        (pack,) = self.live.archive.glob("backup-*")
        with self.live.writer():
            for args in ([], ["--verify", pack.name], ["--stage", pack.name], ["--backup"]):
                self.assertIn("持锁", self.cli(*args, code=1))
        self.assertFalse(list(self.live.archive.glob("restore-*")))
        with patch("builtins.input", side_effect=["3", "1"]):
            self.assertIn("核验通过", self.cli("--menu"))

    def test_tampered_version_unlisted_files_and_paths_rejected(self):
        pack = safe.create(self.root)
        for name in ("../" + pack.name, str(pack), "", "origin", pack.name + "/data"):
            with self.assertRaises(StorageError):
                safe.check(self.root, name)
        outsider = pack / "unexpected"
        outsider.write_bytes(b"extra")
        with self.assertRaises(StorageError):
            safe.check(self.root, pack.name)
        outsider.unlink()
        manifest = pack / safe.MANIFEST
        report = json.loads(manifest.read_bytes())
        report["engine"] = "0.7"
        manifest.write_bytes(safe._bytes(report))
        with self.assertRaises(StorageError):
            safe.create(self.root, pack.name)

    def test_foreign_live_identity_and_unknown_schema_refuse_staging(self):
        pack = safe.create(self.root)
        orig = self.live.state.read_bytes()
        self.live.state.write_bytes(
            storage.encode(behavior.initial_state(self.initial["born"], storage.VERSION))
        )
        with self.assertRaises(StorageError):
            safe.create(self.root, pack.name)
        self.live.state.write_bytes(json.dumps(dict(json.loads(orig), schema_version=99)).encode())
        with self.assertRaises(StorageError):
            safe.create(self.root, pack.name)
        self.live.state.write_bytes(orig)
        self.live.origin.write_bytes(
            storage.encode(behavior.initial_state(self.initial["born"], storage.VERSION))
        )
        with self.assertRaises(StorageError):
            safe.check(self.root, pack.name)

    def test_external_edit_during_copy_cannot_publish_a_valid_backup(self):
        original = shutil.copytree

        def interrupt(*args, **kwargs):
            original(*args, **kwargs)
            (self.live.data / "changed").write_bytes(b"late")

        with (
            patch.object(safe.shutil, "copytree", side_effect=interrupt),
            self.assertRaises(StorageError),
        ):
            safe.create(self.root)
        self.assertFalse(list(self.live.archive.glob("backup-*")))
        self.assertEqual((self.live.data / "changed").read_bytes(), b"late")
