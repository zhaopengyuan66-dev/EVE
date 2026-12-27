"""Companion contract tests. All snapshots and archives live in a temporary tree."""

import json
import unittest
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import patch

from life_engine import behavior, mind, storage
from life_engine.companion import Companion


class TestCompanion(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="eve-companion-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "synthetic"
        self.root.mkdir()
        self.store = storage.Store(self.root)
        self.initial = behavior.initial_state("2020-01-01T00:00:00+00:00", storage.VERSION)
        with self.store.writer():
            self.store.birth(self.initial)

    def records(self, event):
        rows = map(json.loads, self.store.journal.read_bytes().splitlines())
        return [row for row in rows if row["event"] == event]

    def test_missing_snapshot_never_creates_a_subject(self):
        other = self.root.parent / "empty"
        other.mkdir()
        with self.assertRaises(storage.StorageError), Companion(other):
            self.fail("Started without an existing identity")
        missing = storage.Store(other)
        self.assertFalse(missing.data.exists())
        self.assertFalse(missing.archive.exists())
        with missing.writer():
            pass  # A failed enter must also release the lock.

    def test_corrupt_snapshot_not_replaced(self):
        raw = b'{"ticks":'
        self.store.state.write_bytes(raw)
        with self.assertRaises(storage.StorageError), Companion(self.root):
            self.fail("Started with a damaged snapshot")
        self.assertEqual(self.store.state.read_bytes(), raw)
        self.assertEqual(len(self.records("birth")), 1)

    def test_exclusive_writer_and_idle_restart(self):
        with Companion(self.root) as life:
            with self.assertRaises(storage.StorageError), Companion(self.root):
                self.fail("Second writer obtained access")
            life.step()
            saved = self.store.inspect()[0]
            self.assertEqual(saved, life.state)
            self.assertEqual(saved["ticks"], 1)
        with Companion(self.root) as restarted:
            self.assertEqual(restarted.state, saved)
        self.assertEqual(self.store.inspect()[0], saved)
        self.assertEqual(storage.identity(saved), storage.identity(self.initial))
        self.assertEqual(len(self.records("birth")), 1)
        self.assertEqual(len(self.records("autonomous_action")), 1)

    def test_order_is_immediate_but_only_last_gesture_advances_state(self):
        with Companion(self.root) as life:
            for gesture in ("touch", "play", "hold"):
                life.interact(gesture)
            self.assertEqual(life.state["ticks"], 0)
            self.assertEqual(life.state["memory"]["count"], 0)
            self.assertEqual(life.state["habits"]["touch"], ["play"])
            self.assertEqual(life.state["habits"]["touch>play"], ["hold"])
            self.assertEqual(self.store.inspect()[0], self.initial)
            life.step()
            saved = self.store.inspect()[0]
            self.assertEqual(saved["ticks"], 1)
            self.assertEqual(saved["memory"]["count"], 1)
        self.assertEqual(self.store.inspect()[0], saved)
        self.assertEqual([row["stimulus"] for row in self.records("interaction")], ["hold"])
        with Companion(self.root) as life:
            life.interact("call")
        final = self.store.inspect()[0]
        self.assertEqual(final["habits"], saved["habits"])
        self.assertEqual(final["ticks"], 2)
        self.assertEqual(final["memory"]["count"], 2)
        self.assertEqual(storage.identity(final), storage.identity(self.initial))
        self.assertEqual([r["stimulus"] for r in self.records("interaction")], ["hold", "call"])
        self.assertEqual(len(self.records("birth")), 1)

    def test_exit_commits_one_pending_batch_exactly_once(self):
        with Companion(self.root) as life:
            life.step()
            life.interact("touch")
            life.interact("play")
        saved = self.store.inspect()[0]
        self.assertEqual(saved["ticks"], 2)
        self.assertEqual(saved["memory"]["count"], 1)
        self.assertEqual(saved["habits"]["touch"], ["play"])
        self.assertEqual([row["stimulus"] for row in self.records("interaction")], ["play"])
        self.assertEqual(storage.decode(self.store.previous.read_bytes())["ticks"], 1)

    def test_exception_discards_pending_batch_only(self):
        with (
            self.assertRaisesRegex(RuntimeError, "test interruption"),
            Companion(self.root) as life,
        ):
            life.interact("call")
            life.step()
            committed = self.store.state.read_bytes()
            life.interact("touch")
            life.interact("hold")
            raise RuntimeError("test interruption")
        self.assertEqual(self.store.state.read_bytes(), committed)
        self.assertEqual([r["stimulus"] for r in self.records("interaction")], ["call"])
        with Companion(self.root) as life:
            self.assertEqual(life.state, storage.decode(committed))
            self.assertEqual(life.state["habits"], mind.empty_habits())

    def test_failed_journal_after_snapshot_cannot_replay_a_tick_on_close(self):
        with Companion(self.root) as life:
            life.interact("play")
            with (
                patch.object(life.store, "log", side_effect=OSError("disk full")),
                self.assertRaisesRegex(OSError, "disk full"),
            ):
                life.step()
            with self.assertRaises(storage.StorageError):
                life.step()
        with Companion(self.root) as resumed:
            self.assertEqual(resumed.state["ticks"], 1)
            self.assertEqual(resumed.state["memory"]["count"], 1)
        self.assertEqual(self.records("interaction"), [])
        self.assertEqual(len(self.records("birth")), 1)

    def test_v2_backup_and_migration_preserve_identity_memory_and_ticks(self):
        store = self.store
        old = dict(self.initial, schema_version=2)
        del old["habits"]
        store.origin.write_bytes(storage.encode(old))
        behavior.evolve(old, "call", Random(23))
        store.previous.write_bytes(storage.encode(old))
        behavior.evolve(old, "touch", Random(21))
        raw = storage.encode(old)
        store.state.write_bytes(raw)
        expected = dict(old, schema_version=storage.VERSION, habits=mind.empty_habits())
        for _ in range(2):
            with Companion(self.root) as life:
                self.assertEqual(life.state, expected)
        self.assertEqual(store.inspect()[0], expected)
        (saved,) = store.archive.glob("before-v3-*")
        self.assertEqual((saved / store.state.name).read_bytes(), raw)
        self.assertEqual(len(self.records("birth")), 1)
