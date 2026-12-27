import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from life_engine import behavior, experiment, storage
from life_engine.session import Session


class Preference(unittest.TestCase):
    def test_idle_and_neutral(self):
        state = behavior.sample_state()
        for i in range(200):
            behavior.evolve(state, rng=Random(i))
        self.assertEqual(state["memory"], behavior.empty_memory())
        self.assertEqual(behavior.threshold(state), 72)

    def test_low_energy_and_repetition(self):
        low = behavior.sample_state()
        low.update(energy=12)
        self.assertEqual(behavior.evolve(low, "play", Random(4)), "resting")
        self.assertLess(low["memory"]["bias"], 0)
        healthy = behavior.sample_state()
        behavior.evolve(healthy, "play", Random(4))
        self.assertAlmostEqual(healthy["memory"]["bias"], 0.1)
        behavior.evolve(healthy, "play", Random(4))
        self.assertAlmostEqual(healthy["memory"]["bias"], 0.145)
        bias = healthy["memory"]["bias"]
        for i in range(200):
            behavior.evolve(healthy, rng=Random(i))
        self.assertEqual(healthy["memory"]["bias"], bias)

    def test_no_input_injection_or_tick_acceleration(self):
        with (
            patch("life_engine.session.Store", side_effect=AssertionError),
            patch("life_engine.session.open_board", side_effect=AssertionError),
        ):
            demo = Session(None, "COM3")
            demo.start()
            self.assertRaises(ValueError, demo.queue, "invalid")
            for _ in range(100):
                demo.queue("play")
            demo.queue("touch")
            self.assertEqual(demo.state["ticks"], 0)
            demo.step()
            self.assertEqual(demo.state["memory"]["count"], 1)
            self.assertLess(demo.state["memory"]["bias"], 0)
            demo.queue("call")
            demo.queue(None)
            demo.step()
            self.assertEqual(demo.state["memory"]["count"], 1)
            demo.queue("touch")
            demo.pause()
            self.assertIsNone(demo.pending)
            self.assertRaises(RuntimeError, demo.step)
            self.assertNotIn("id", demo.state)

    def test_stimuli_and_validation(self):
        state = behavior.sample_state()
        self.assertRaises(ValueError, behavior.evolve, state, "bad")
        self.assertEqual(state["ticks"], 0)
        for index in range(2000):
            behavior.evolve(state, behavior.INPUTS[index % 3], Random(index))
            storage.validate_memory(state["memory"], index + 1)
            self.assertTrue(all(0 <= state[k] <= 100 for k in ("energy", "curiosity", "activity")))

    def test_matched_experiment_and_reset(self):
        result = experiment.run(6, 100)
        self.assertEqual(result["reset_matches_control"], 6)
        self.assertEqual(result["touch_below_control"], 6)
        self.assertEqual(result["short_play_above_control"], 6)
        self.assertEqual(result, experiment.run(6, 100))


class SavedInteraction(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="eve-interaction-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name) / "subject"
        self.base.mkdir()
        self.store = storage.Store(self.base)
        initial = behavior.initial_state("2020-01-01T00:00:00+00:00", storage.VERSION)
        with self.store.writer():
            self.store.birth(initial)
        self.original = storage.identity(initial)

    def test_preview_then_migrate_v1(self):
        store = self.store
        for folder in (store.data, store.origin.parent):
            for path in folder.glob("*.json"):
                s = json.loads(path.read_bytes())
                s["schema_version"] = 1
                del s["memory"]
                del s["habits"]
                if folder == store.data:
                    s["ticks"] = 5 if path == store.previous else 6
                path.write_text(json.dumps(s), encoding="utf-8")
        raw = store.state.read_bytes()
        view = Session(self.base)
        self.assertEqual(raw, store.state.read_bytes())
        self.assertEqual(view.state["ticks"], 6)
        self.assertEqual(view.state["memory"], behavior.empty_memory())
        view.start()
        self.addCleanup(view.pause)
        self.assertEqual(storage.identity(view.state), self.original)
        self.assertEqual(view.state["ticks"], 6)
        (folder,) = store.archive.glob("before-v3-*")
        self.assertEqual((folder / store.state.name).read_bytes(), raw)
        self.assertEqual((folder / store.journal.name).read_bytes(), store.journal.read_bytes())
        self.assertEqual(storage.decode(store.previous.read_bytes())["ticks"], 5)
        view.queue("call")
        view.step()
        view.pause()
        view.start()
        self.assertEqual(view.state["ticks"], 7)
        self.assertEqual(view.state["memory"]["count"], 1)
        self.assertEqual(len(list(store.archive.glob("before-v3-*"))), 1)

    def test_new_process_reloads_and_uses_preference(self):
        shutil.copytree(
            Path(behavior.__file__).parent,
            self.base / "life_engine",
            ignore=shutil.ignore_patterns("__pycache__"),
        )

        def execute(body):
            return subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-E",
                    "-s",
                    "-S",
                    "-c",
                    "from pathlib import Path\nfrom life_engine.session import Session\n"
                    "from life_engine.behavior import choose_action\n"
                    "v=Session(Path.cwd())\nv.start()\n" + body + "\nv.pause()",
                ],
                cwd=self.base,
                timeout=10,
                text=True,
            )

        execute("v.queue('touch')\nv.step()")
        out = execute(
            "s=dict(v.state,energy=80,curiosity=72.5,activity=0)\n"
            "print(s['memory']['count'],choose_action(s) in ('scanning','wondering','shifting'))\n"
            "v.step()"
        )
        self.assertEqual(out.strip(), "1 False")
        state = self.store.inspect()[0]
        self.assertEqual(storage.identity(state), self.original)
        self.assertEqual(state["ticks"], 2)
        self.assertEqual(state["memory"]["bias"], -0.07)
        records = [json.loads(line) for line in self.store.journal.read_text().splitlines()]
        self.assertEqual(
            [r["event"] for r in records],
            ["birth", "interaction", "shutdown", "autonomous_action", "shutdown"],
        )
        self.assertEqual(records[1]["stimulus"], "touch")
        self.assertEqual(records[1]["bias_before"], 0)
        self.assertEqual(records[1]["bias_after"], -0.07)

    def test_malformed_memory_is_not_reset(self):
        state, _ = self.store.inspect()
        for bad in (
            None,
            {},
            {"count": 0, "bias": 0.6, "last": None},
            {"count": 1, "bias": 0, "last": None},
            {"count": 0, "bias": float("nan"), "last": None},
        ):
            raw = json.dumps(dict(state, memory=bad)).encode()
            self.store.state.write_bytes(raw)
            self.assertRaises(storage.StorageError, Session, self.base)
            self.assertEqual(self.store.state.read_bytes(), raw)

    def test_serial_and_lock(self):
        device = io.BytesIO()
        with patch("life_engine.session.open_board", return_value=device):
            one = Session(self.base, "COM3")
            one.start()
            self.addCleanup(one.pause)
            self.assertRaises(storage.StorageError, Session(self.base).start)
            one.queue("play")
            one.step()
            frame = device.getvalue()
            self.assertTrue(frame.startswith(b"EVE|") and frame.endswith(b"\n"))
            self.assertEqual(len(frame.split(b"|")), 7)
            one.pause()
            self.assertTrue(device.closed)

    def test_no_serial_falls_back(self):
        with patch("life_engine.session.open_board", side_effect=OSError):
            session = Session(self.base, "COM3")
            session.start()
            self.addCleanup(session.pause)
            session.step()
            self.assertIn("仅电脑", session.link)
            self.assertEqual(session.state["ticks"], 1)


class WindowTests(unittest.TestCase):
    def test_keys_clicks_and_pause(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("No Tk installed")
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("No display")
        root.withdraw()
        self.addCleanup(root.destroy)
        from life_engine.desktop import Window

        demo = Session()
        window = Window(root, demo)
        for n, kind in enumerate(behavior.INPUTS, 1):
            window.key(SimpleNamespace(keysym=str(n)))
            self.assertEqual(demo.pending, kind)
        window.key(SimpleNamespace(keysym="Escape"))
        self.assertIsNone(demo.pending)
        window.click(SimpleNamespace(x=122, y=490))
        self.assertEqual(demo.pending, "touch")
        window.deadline = 0
        window.animate()
        self.assertEqual(demo.state["ticks"], 1)
        self.assertIn("0.070", demo.reaction)
        window.key(SimpleNamespace(keysym="space"))
        self.assertFalse(demo.playing)
        x, y, right, bottom = window.c.bbox("all")
        self.assertTrue(0 <= x < right <= 912 and 0 <= y < bottom <= 592)
