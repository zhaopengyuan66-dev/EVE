"""All writes and process launches target a temporary copy with a private archive."""

import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from life_engine import body_check, main, storage
from life_engine.storage import StorageError, Store, identity


def synthetic():
    return main.initial_state("2020-01-01T00:00:00+00:00", storage.VERSION)


class EngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="eve-tests-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "copy"
        self.root.mkdir()
        self.store = Store(self.root)
        shutil.copytree(
            Path(main.__file__).parent,
            self.root / "life_engine",
            ignore=shutil.ignore_patterns("__pycache__"),
        )

    def cli(self, *args, ok=True, driver=None):
        program = ["-m", "life_engine.main"] if driver is None else ["-c", driver]
        cmd = [sys.executable, "-E", "-s", "-S", "-B", "-X", "utf8", *program, *args]
        result = subprocess.run(
            cmd, cwd=self.root, capture_output=True, encoding="utf8", timeout=15, check=False
        )
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr + result.stdout)
        return result.stdout + result.stderr

    def events(self):
        return [
            json.loads(line)["event"]
            for line in self.store.journal.read_text(encoding="utf8").splitlines()
        ]

    def test_unborn(self):
        self.assertIn("Unborn", self.cli("--status"))
        self.assertFalse((self.root / ".eve-engine.lock").exists())
        self.assertIn("No snapshot", self.cli("--steps", "1", ok=False))
        self.assertFalse(self.store.data.exists())
        self.assertFalse(self.store.archive.exists())

    def test_restart_and_backup(self):
        s = self.store
        self.cli("--birth")
        first = s.inspect()[0]
        self.assertEqual(first["ticks"], 0)
        self.assertEqual(s.origin.read_bytes(), s.state.read_bytes())
        self.assertFalse(s.origin.is_relative_to(self.root))
        self.cli("--birth", ok=False)
        for tick in (3, 6):
            self.cli("--steps", "3", "--interval", "0.5")
            state = s.inspect()[0]
            self.assertEqual(identity(first), identity(state))
            self.assertEqual(state["ticks"], tick)
            self.assertEqual(storage.decode(s.previous.read_bytes())["ticks"], tick - 1)
        self.assertEqual(self.events(), ["birth"] + (["autonomous_action"] * 3 + ["shutdown"]) * 2)
        self.assertEqual(storage.decode(s.origin.read_bytes()), first)

    def test_signal_stops_after_whole_tick(self):
        self.cli("--birth")
        self.cli(
            driver="""
from life_engine import main
import signal
step = main.evolve
def interrupt(s):
    signal.raise_signal(signal.SIGINT)
    return step(s)
main.evolve = interrupt
main.main()
"""
        )
        self.assertEqual(self.store.inspect()[0]["ticks"], 1)
        self.assertEqual(self.events(), ["birth", "autonomous_action", "shutdown"])

    def test_second_process_blocked(self):
        self.cli("--birth")
        with self.store.writer():
            self.assertIn("lock unavailable", self.cli("--steps", "1", ok=False))
            self.assertEqual(self.events(), ["birth"])
        self.cli("--steps", "1")
        self.assertEqual(self.store.inspect()[0]["ticks"], 1)

    def test_old_format_is_archived_before_upgrade(self):
        s = self.store
        s.data.mkdir()
        state = synthetic()
        state.pop("schema_version")
        state.pop("memory")
        state.pop("habits")
        state["ticks"] = 52
        raw = json.dumps(state).encode()
        s.state.write_bytes(raw)
        (s.data / "notes.txt").write_bytes(b"old")
        self.cli("--status")
        self.assertEqual(s.state.read_bytes(), raw)
        self.assertFalse(s.archive.exists())
        with s.writer():
            upgraded = s.load()
        self.assertEqual(upgraded, {**state, "schema_version": 3, "memory": storage.empty_memory(),
                                    "habits": storage.empty_habits()})
        self.assertEqual(s.origin.read_bytes(), raw)
        self.assertEqual((s.origin.parent / "notes.txt").read_bytes(), b"old")
        self.cli("--steps", "1")
        self.assertEqual(s.inspect()[0]["ticks"], 53)
        self.assertNotIn("birth", self.events())

    def test_invalid_snapshots_unchanged(self):
        s = self.store
        self.cli("--birth")
        original, raw = s.inspect()
        invalid = [
            b"not json",
            b"[]",
            b'{"id":1,"id":2}',
            b"\xff",
            b"{}",
            json.dumps({k: v for k, v in original.items() if k != "id"}).encode(),
        ]
        for k, v in [
            ("id", "invalid"),
            ("id", synthetic()["id"]),
            ("born", "bad"),
            ("born", "2022-01-01T00:00:00+00:00"),
            ("form_seed", 10000),
            ("ticks", True),
            ("ticks", -1),
            ("energy", float("nan")),
            ("activity", None),
            ("curiosity", 101),
            ("mood", "a|b"),
            ("last_action", []),
            ("schema_version", 99),
            ("schema_version", True),
        ]:
            invalid.append(json.dumps({**original, k: v}).encode())
        for blob in invalid:
            with self.subTest(blob=blob), s.writer():
                s.state.write_bytes(blob)
                self.assertRaises(StorageError, s.load)
                self.assertEqual(s.state.read_bytes(), blob)
                self.assertEqual(s.previous.read_bytes(), raw)
        self.assertEqual(self.events(), ["birth"])

    def test_recovery_only_when_requested(self):
        s = self.store
        self.cli("--birth")
        self.cli("--steps", "2", "--interval", "0.5")
        self.cli("--recover", ok=False)
        backup = s.previous.read_bytes()
        s.state.write_bytes(b'{"incomplete"')
        self.cli("--steps", "1", ok=False)
        self.cli("--birth", ok=False)
        self.assertEqual(s.state.read_bytes(), b'{"incomplete"')
        self.cli("--recover")
        self.assertEqual(s.state.read_bytes(), backup)
        (archive,) = s.archive.glob("before-recovery-*")
        self.assertEqual((archive / s.state.name).read_bytes(), b'{"incomplete"')
        self.assertEqual(self.events().count("birth"), 1)
        self.assertEqual(self.events()[-1], "recovery")
        self.cli("--steps", "1")
        self.assertEqual(s.inspect()[0]["ticks"], 2)

    def test_missing_snapshot_and_mixed_backup(self):
        s = self.store
        self.cli("--birth")
        s.state.unlink()
        self.cli("--steps", "1", ok=False)
        self.cli("--birth", ok=False)
        self.cli("--recover")
        self.assertEqual(s.state.read_bytes(), s.origin.read_bytes())
        s.state.unlink()
        s.previous.write_bytes(storage.encode(synthetic()))
        self.cli("--recover", ok=False)
        self.assertFalse(s.state.exists())

    def test_external_origin_prevents_second_birth(self):
        self.cli("--birth")
        self.store.data.rename(self.root / "misplaced")
        self.cli("--birth", ok=False)
        self.assertFalse(self.store.data.exists())

    def test_external_edit_during_cycle(self):
        with self.store.writer() as s:
            state = synthetic()
            s.birth(state)
            main.evolve(state)
            s.state.write_bytes(b"external edit")
            self.assertRaises(StorageError, s.save, state)
            self.assertEqual(s.state.read_bytes(), b"external edit")

    def test_failed_replace_retains_last_commit(self):
        with self.store.writer() as s:
            state = synthetic()
            s.birth(state)
            main.evolve(state)
            s.save(state)
            raw = s.state.read_bytes()
            main.evolve(state)
            replace = os.replace

            def fail_primary(src, dst):
                if dst == s.state:
                    raise OSError("simulated disk failure")
                replace(src, dst)

            with patch.object(os, "replace", side_effect=fail_primary):
                self.assertRaises(OSError, s.save, state)
            self.assertEqual(s.state.read_bytes(), raw)
            self.assertEqual(s.previous.read_bytes(), raw)
            self.assertEqual(len(list(s.data.iterdir())), 3)

    def test_snapshot_cannot_change_identity_or_skip_ticks(self):
        with self.store.writer() as s:
            initial = synthetic()
            s.birth(initial)
            self.assertRaises(StorageError, s.save, {**initial, "ticks": 2})
            self.assertRaises(StorageError, s.save, {**synthetic(), "ticks": 1})
            self.assertEqual(s.inspect()[0], initial)

    def test_reviewed_action_boundaries(self):
        rows = json.loads(Path(__file__).with_name("actions.json").read_text())
        self.assertEqual(len(rows), 11)
        expected = {
            "rest": "resting",
            "settle": "settling",
            "explore": ["scanning", "wondering", "shifting"],
            "normal": ["observing", "drifting", "pulsing", "listening"],
        }
        with patch("random.choice", side_effect=lambda actions: actions):
            for e, c, a, group in rows:
                self.assertEqual(
                    main.choose_action({"energy": e, "curiosity": c, "activity": a}),
                    expected[group],
                )

    def test_bounds_and_actual_frames(self):
        random.seed(88)
        state = synthetic()
        for _ in range(1000):
            main.evolve(state)
            storage.validate(state)
        stream = io.BytesIO()
        for e, c, a, mood, action in [
            (10, 20, 30, "quiet", "resting"),
            (90, 85, 60, "active", "pulsing"),
        ]:
            main.send_to_device(
                stream,
                {
                    "energy": e,
                    "curiosity": c,
                    "activity": a,
                    "mood": mood,
                    "last_action": action,
                    "form_seed": 1234,
                },
            )
        self.assertEqual(
            stream.getvalue(),
            b"EVE|10|20|30|quiet|resting|1234\nEVE|90|85|60|active|pulsing|1234\n",
        )

    def test_body_waits_for_exact_ready(self):
        body_check.wait_ready(io.BytesIO(b"boot\nEVE_BODY_READY\r\n"))
        self.assertRaises(RuntimeError, body_check.wait_ready, io.BytesIO(b"OLED_INIT_FAILED\n"))
        self.assertRaises(
            RuntimeError, body_check.wait_ready, io.BytesIO(b"NOT_EVE_BODY_READY\n"), 0.01
        )

    def test_preview_frames_without_identity(self):
        with patch("uuid.uuid4", side_effect=AssertionError("Unexpected birth")):
            frames = list(body_check.samples())
        self.assertEqual(len(frames), 5)
        self.assertEqual(
            frames[:2],
            [b"EVE|10|20|30|quiet|resting|1234\n", b"EVE|90|85|60|active|pulsing|1234\n"],
        )
        for frame in frames:
            self.assertTrue(frame.endswith(b"|1234\n"))
            self.assertEqual(len(frame.split(b"|")), 7)
