"""Synthetic identities and temporary files only. No API credential access."""

import json
import os
import unittest
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from life_engine import keepsakes, storage
from life_engine.keepsakes import Keepsakes, StorageError

OWNER = {"id": "00000000-0000-4000-8000-000000000001"}
OTHER = {"id": "00000000-0000-4000-8000-000000000002"}
DAY = date(2028, 2, 29)
SPOKEN = datetime.fromisoformat("2028-02-29T08:12:13.456789+08:00")


def tagged_bytes(data, *, decrypt):
    """Format stub for testing storage logic on any OS. No cryptography."""
    if decrypt:
        if not data.startswith(b"stub:"):
            raise StorageError("invalid fixture")
        return data[5:]
    return b"stub:" + data


class Fixture(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())) / "fixture"
        root.mkdir()
        self.store = storage.Store(root)
        self.store.data.mkdir()
        self.path = self.store.data / "chat-notes.dpapi"
        self.marker = self.store.archive / "chat-notes.revision"


class KeepsakeTests(Fixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(keepsakes, "_dpapi", tagged_bytes))

    def test_writer_required_even_after_open_and_no_files_on_preview(self):
        self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            self.assertEqual(notes.items, ())
            self.assertEqual(notes.due, ())
            self.assertIs(notes.enabled, True)
            self.assertIsNone(notes.last_spoken)
            self.assertEqual(list(self.store.data.iterdir()), [])
            self.assertFalse(self.marker.exists())
        for attr in ("items", "due", "enabled", "last_spoken"):
            self.assertRaises(StorageError, getattr, notes, attr)
        self.assertRaises(StorageError, notes.add, "a")
        self.assertRaises(StorageError, notes.mark_spoken, SPOKEN)
        self.assertRaises(StorageError, notes.set_enabled, False)
        self.assertRaises(StorageError, notes.schedule, 0, "a", DAY)
        self.assertRaises(StorageError, notes.clear)
        self.assertFalse(self.path.exists())

    def test_edit_by_index_and_exact_original_reopens_and_requires_lock(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            for item in ("first", "second", "third"):
                notes.add(item)
            raw, marker = self.path.read_bytes(), self.marker.read_bytes()
            for target in ((-1, "third"), (True, "second"), (3, ""), (0, " first"), (0, "third")):
                self.assertRaises(StorageError, notes.replace, *target, "new")
                self.assertRaises(StorageError, notes.remove, *target)
            for text in (" ", "first", "x" * 161, None):
                self.assertRaises(StorageError, notes.replace, 1, "second", text)
            self.assertTrue(notes.replace(1, "second", "second"))
            self.assertEqual((self.path.read_bytes(), self.marker.read_bytes()), (raw, marker))
            self.assertTrue(notes.replace(1, "second", " new "))
            self.assertEqual(notes.items, ("first", "new", "third"))
            self.assertRaises(StorageError, notes.remove, 1, "second")
            self.assertTrue(notes.remove(0, "first"))
            self.assertRaises(StorageError, notes.remove, 0, "first")
        self.assertRaises(StorageError, notes.replace, 0, "new", "changed")
        self.assertRaises(StorageError, notes.remove, 0, "new")
        with self.store.writer():
            self.assertEqual(Keepsakes(self.store, OWNER).items, ("new", "third"))

    def test_legacy_read_only_migration_and_data_only_rollbacks(self):
        legacy = {"v": 1, "owner": OWNER["id"], "items": ["旧文", "second"]}
        original = b"stub:" + json.dumps(legacy).encode()
        self.path.write_bytes(original)
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            self.assertEqual(notes.items, ("旧文", "second"))
            self.assertEqual(notes.due, (None, None))
            self.assertFalse(self.marker.exists())
            self.assertEqual(self.path.read_bytes(), original)
            notes.replace(0, "旧文", "新文")
            previous = self.path.read_bytes()
            self.assertRegex(self.marker.read_bytes(), rb"^[0-9a-f]{32}$")
            self.assertNotIn("新文".encode(), self.marker.read_bytes())
            notes.remove(0, "新文")
            removed = self.path.read_bytes()
            notes.clear()
            current, marker = self.path.read_bytes(), self.marker.read_bytes()
        with self.store.writer():
            for stale in (original, previous, removed):
                self.path.write_bytes(stale)
                self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
                self.assertEqual(self.path.read_bytes(), stale)
                self.assertEqual(self.marker.read_bytes(), marker)
            self.path.unlink()
            self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
            self.path.write_bytes(current)
            self.assertEqual(Keepsakes(self.store, OWNER).items, ())

    def test_v2_read_only_then_migrate_on_first_schedule_and_reject_rollback(self):
        doc = {"v": 2, "owner": OWNER["id"], "items": ["a", "b"], "revision": "a" * 32}
        raw = b"stub:" + json.dumps(doc).encode()
        self.path.write_bytes(raw)
        self.marker.parent.mkdir(parents=True)
        self.marker.write_bytes(doc["revision"].encode())
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            self.assertEqual(notes.due, (None, None))
            self.assertIs(notes.enabled, True)
            self.assertIsNone(notes.last_spoken)
            self.assertEqual(self.path.read_bytes(), raw)
            notes.schedule(1, "b", DAY)
            migrated = json.loads(tagged_bytes(self.path.read_bytes(), decrypt=True))
            self.assertEqual(migrated["v"], 3)
            self.assertEqual(migrated["due"], [None, "2028-02-29"])
        with self.store.writer():
            self.assertEqual(Keepsakes(self.store, OWNER).due, (None, DAY))
            self.path.write_bytes(raw)
            self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
            self.assertEqual(self.path.read_bytes(), raw)

    def test_dates_follow_exact_notes_through_edits_and_cancellation(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("a", due=DAY)
            notes.add("b")
            notes.add("c", due=DAY)
            self.assertFalse(notes.add("a"))
            self.assertEqual(notes.due, (DAY, None, DAY))
            notes.replace(0, "a", "a")
            notes.replace(1, "b", "d", due=DAY)
            notes.replace(2, "c", "e")
            self.assertEqual(notes.due, (None, DAY, None))
            notes.remove(0, "a")
            self.assertEqual(notes.items, ("d", "e"))
            self.assertEqual(notes.due, (DAY, None))
            notes.schedule(0, "d", None)
            notes.schedule(1, "e", DAY)
            self.assertEqual(notes.due, (None, DAY))
            notes.remove(1, "e")
            self.assertEqual(Keepsakes(self.store, OWNER).due, (None,))

    def test_greeting_only_consumes_selected_date_and_clear_preserves_preferences(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("first", due=DAY)
            notes.add("second", due=DAY)
            notes.mark_spoken(SPOKEN.replace(hour=7))
            self.assertEqual(notes.due, (DAY, DAY))
            notes.mark_spoken(SPOKEN, index=1, expected="second")
            notes.set_enabled(False)
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            self.assertEqual(notes.due, (DAY, None))
            self.assertEqual(notes.last_spoken.isoformat(), SPOKEN.isoformat())
            self.assertIs(notes.enabled, False)
            notes.clear()
            notes = Keepsakes(self.store, OWNER)
            self.assertEqual((notes.items, notes.due), ((), ()))
            self.assertEqual(notes.last_spoken, SPOKEN)
            self.assertIs(notes.enabled, False)
            notes.set_enabled(True)
            self.assertIs(Keepsakes(self.store, OWNER).enabled, True)

    def test_invalid_plan_or_stale_target_leaves_both_files_unchanged(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("a", due=DAY)
            raw, marker = self.path.read_bytes(), self.marker.read_bytes()
            for bad in (True, 0, "2028-02-29", SPOKEN):
                self.assertRaises(StorageError, notes.add, "b", due=bad)
                self.assertRaises(StorageError, notes.replace, 0, "a", "b", due=bad)
                self.assertRaises(StorageError, notes.schedule, 0, "a", bad)
            for bad in (None, DAY, SPOKEN.isoformat(), SPOKEN.replace(tzinfo=None)):
                self.assertRaises(StorageError, notes.mark_spoken, bad)
            for bad in (0, 1, "true", None):
                self.assertRaises(StorageError, notes.set_enabled, bad)
            for index, expected in ((True, "a"), (0, "old"), (None, "a"), (0, None)):
                self.assertRaises(StorageError, notes.schedule, index, expected, None)
                self.assertRaises(
                    StorageError, notes.mark_spoken, SPOKEN, index=index, expected=expected
                )
            self.assertEqual((self.path.read_bytes(), self.marker.read_bytes()), (raw, marker))

    def test_invalid_v3_plan_shape_and_dates_never_rewritten(self):
        with self.store.writer():
            Keepsakes(self.store, OWNER).add("a", due=DAY)
            doc = json.loads(tagged_bytes(self.path.read_bytes(), decrypt=True))
            marker = self.marker.read_bytes()
            for field, bad in (
                ("due", []),
                ("due", [None, None]),
                ("due", [0]),
                ("due", "x"),
                ("due", ["2027-02-29"]),
                ("due", ["20280229"]),
                ("due", [SPOKEN.isoformat()]),
                ("last_spoken", 0),
                ("last_spoken", "2028-02-29T08:00:00"),
                ("enabled", 1),
                ("extra", True),
                ("v", 2),
            ):
                raw = b"stub:" + json.dumps({**doc, field: bad}).encode()
                self.path.write_bytes(raw)
                self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
                self.assertEqual((self.path.read_bytes(), self.marker.read_bytes()), (raw, marker))

    def test_missing_changed_or_invalid_marker_blocks_cached_and_fresh_access(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("test")
            raw = self.path.read_bytes()
            self.marker.unlink()
            for value in (None, b"", b"broken", b"z" * 32, b"c" * 32):
                if value is not None:
                    self.marker.write_bytes(value)
                self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
                with self.assertRaises(StorageError):
                    _ = notes.items
                self.assertRaises(StorageError, notes.remove, 0, "test")
                self.assertRaises(StorageError, notes.set_enabled, False)
                self.assertRaises(StorageError, notes.mark_spoken, SPOKEN)
                self.assertRaises(StorageError, notes.schedule, 0, "test", DAY)
                for attr in ("due", "enabled", "last_spoken"):
                    self.assertRaises(StorageError, getattr, notes, attr)
                self.assertEqual(self.path.read_bytes(), raw)
                self.assertEqual(self.marker.read_bytes() if self.marker.exists() else None, value)

    def test_restore_keeps_identity_snapshots_and_journal_independent(self):
        files = (self.store.state, self.store.previous, self.store.journal)
        for path in files:
            path.write_bytes(b"synthetic-" + path.name.encode())
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("before")
            old = self.path.read_bytes()
            notes.replace(0, "before", "after")
            latest = self.path.read_bytes()
            self.path.write_bytes(old)
            self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
            self.path.write_bytes(latest)
            self.assertEqual(Keepsakes(self.store, OWNER).items, ("after",))
        for path in files:
            self.assertEqual(path.read_bytes(), b"synthetic-" + path.name.encode())

    def test_external_change_between_marker_and_data_writes_preserved(self):
        write = storage.atomic_write

        def external_change(path, content):
            write(path, content)
            if path == self.marker:
                self.path.write_bytes(b"outside")

        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("before")
            with patch.object(storage, "atomic_write", external_change):
                self.assertRaises(StorageError, notes.remove, 0, "before")
            self.assertEqual(self.path.read_bytes(), b"outside")
            self.assertRaises(StorageError, Keepsakes, self.store, OWNER)

    def test_bounds_deduplication_order_and_explicit_clear(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            for text in ("", None, "\t ", "a" * 161, "a\x00b", chr(0xD800)):
                self.assertRaises(StorageError, notes.add, text)
            self.assertFalse(self.path.exists())
            expected = ("春" * 160,) + tuple(str(i) for i in range(23))
            for text in expected:
                self.assertTrue(notes.add(text))
            raw = self.path.read_bytes()
            self.assertFalse(notes.add("  1 "))
            self.assertRaises(StorageError, notes.add, "extra")
            self.assertEqual(notes.items, expected)
            self.assertEqual(self.path.read_bytes(), raw)
            self.assertEqual(Keepsakes(self.store, OWNER).items, expected)
            self.assertRaises(StorageError, Keepsakes, self.store, OTHER)
            self.assertEqual(self.path.read_bytes(), raw)
            notes.clear()
            self.assertTrue(self.path.is_file())
            self.assertEqual(Keepsakes(self.store, OWNER).items, ())

    def test_corrupt_or_wrong_shape_never_replaced(self):
        with self.store.writer():
            bad = [b"", b"raw", b"stub:bad", b"stub:{}", b"x" * 65537]
            for items in ([""], ["x"] * 2, [0], ["x" * 161], [str(i) for i in range(25)]):
                doc = {"v": 1, "owner": OWNER["id"], "items": items}
                bad.append(b"stub:" + json.dumps(doc).encode())
            for data in bad:
                self.path.write_bytes(data)
                self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
                self.assertEqual(self.path.read_bytes(), data)

    def test_outside_change_creation_and_removal_block_writes(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            self.path.write_bytes(b"external")
            self.assertRaises(StorageError, notes.add, "test")
            self.assertEqual(self.path.read_bytes(), b"external")
            self.path.unlink()
            notes.add("keep")
            self.path.write_bytes(b"external")
            self.assertRaises(StorageError, notes.clear)
            self.assertEqual(self.path.read_bytes(), b"external")
            self.path.unlink()
            self.assertRaises(StorageError, notes.add, "test")
            self.assertFalse(self.path.exists())
            with self.assertRaises(StorageError):
                _ = notes.items

    def test_data_write_failure_restores_prior_marker_or_absence(self):
        write = storage.atomic_write

        def fail_data(path, content):
            if path == self.path:
                raise OSError("data write failed")
            write(path, content)

        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            with patch.object(storage, "atomic_write", fail_data):
                self.assertRaises(StorageError, notes.add, "test")
            self.assertFalse(self.marker.exists())
            self.assertFalse(self.path.exists())
            notes.add("test", due=DAY)
            raw, marker = self.path.read_bytes(), self.marker.read_bytes()
            with patch.object(storage, "atomic_write", fail_data):
                self.assertRaises(StorageError, notes.remove, 0, "test")
                self.assertRaises(StorageError, notes.mark_spoken, SPOKEN, index=0, expected="test")
            self.assertEqual((self.path.read_bytes(), self.marker.read_bytes()), (raw, marker))
            self.assertEqual(notes.items, ("test",))
            self.assertEqual(notes.due, (DAY,))
            self.assertIsNone(notes.last_spoken)
            self.assertEqual(Keepsakes(self.store, OWNER).items, notes.items)

    def test_interrupted_commit_never_exposes_previous_text(self):
        write = storage.atomic_write

        def interrupt(path, content):
            write(path, content)
            raise KeyboardInterrupt()

        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("test")
            raw = self.path.read_bytes()
            with patch.object(storage, "atomic_write", interrupt):
                self.assertRaises(KeyboardInterrupt, notes.remove, 0, "test")
            with self.assertRaises(StorageError):
                _ = notes.items
        with self.store.writer():
            self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
            self.assertEqual(self.path.read_bytes(), raw)

    def test_failed_write_does_not_mutate_cache_or_disk(self):
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add("keep")
            raw = self.path.read_bytes()
            for module, name in ((keepsakes, "_dpapi"), (storage, "atomic_write")):
                with patch.object(module, name, side_effect=OSError("simulated")):
                    self.assertRaises(StorageError, notes.clear)
                self.assertEqual(self.path.read_bytes(), raw)
                self.assertEqual(notes.items, ("keep",))
            notes.add("next")
            self.assertEqual(notes.items, ("keep", "next"))


@unittest.skipUnless(os.name == "nt", "Windows DPAPI required")
class WindowsRoundTrip(Fixture):
    def test_current_user_only_synthetic_encrypted_file(self):
        text = "本地测试用的一朵云 ☁"
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            notes.add(text, due=DAY)
            notes.mark_spoken(SPOKEN)
            notes.set_enabled(False)
        raw = self.path.read_bytes()
        self.assertNotIn(text.encode(), raw)
        self.assertNotIn(OWNER["id"].encode(), raw)
        self.assertNotIn(DAY.isoformat().encode(), raw)
        self.assertNotIn(SPOKEN.isoformat().encode(), raw)
        with self.store.writer():
            notes = Keepsakes(self.store, OWNER)
            self.assertEqual(notes.items, (text,))
            self.assertEqual(notes.due, (DAY,))
            self.assertIs(notes.enabled, False)
            self.assertEqual(notes.last_spoken, SPOKEN)
            self.assertRaises(StorageError, Keepsakes, self.store, OTHER)
            broken = raw[:20]
            self.path.write_bytes(broken)
            self.assertRaises(StorageError, Keepsakes, self.store, OWNER)
            self.assertEqual(self.path.read_bytes(), broken)
