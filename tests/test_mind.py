from copy import deepcopy
import json
from pathlib import Path
from random import Random
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from life_engine import behavior, habit_trial, mind, storage
from life_engine.main import advance
from life_engine.session import Session


class Expectation(unittest.TestCase):
    def test_requires_support_and_recent_majority(self):
        s = behavior.sample_state()
        for row in ([], ["play"]*2, ["play"]*3 + ["hold"]*2, ["play"]*5 + ["hold"]*3,
                    ["hold"]*4 + ["play"]*4, ["play"]*3 + ["hold"]*2 + ["call"]):
            s["habits"]["touch"] = row
            self.assertIsNone(mind.plan(s, "touch").action)
        s["habits"]["touch"] = ["play"]*3
        self.assertEqual(mind.plan(s, "touch").action, "pulsing")
        self.assertIsNone(mind.plan(s, "hold").action)
        s["habits"]["touch"] = ["call"]*4
        self.assertEqual(mind.plan(s, "touch").action, "listening")

    def test_recent_history_can_replace_an_old_pattern(self):
        state = behavior.sample_state()
        events = mind.Encounters()
        for i in range(16):
            events.observe(state, "touch", 30*i)
            events.observe(state, "play" if i < 8 else "hold", 30*i+3)
            if i == 7:
                self.assertEqual(mind.plan(state, "touch").prediction, "play")
        self.assertEqual(state["habits"]["touch"], ["hold"]*8)
        self.assertEqual(mind.plan(state, "touch").action, "observing")
        self.assertEqual(state["habits"]["play"], [])

    def test_gaps_silence_and_invalid_events(self):
        state = behavior.sample_state()
        events = mind.Encounters()
        events.observe(state, "touch", 0)
        events.observe(state, "play", 10)
        events.observe(state, "hold", 20.01)
        self.assertEqual(state["habits"]["touch"], ["play"])
        self.assertEqual(state["habits"]["play"], [])
        before = deepcopy(state["habits"])
        with self.assertRaises(ValueError):
            events.observe(state, "pulsing", 21)
        for i in range(100):
            behavior.evolve(state, rng=Random(i))
        self.assertEqual(before, state["habits"])

    def test_tired_or_overstimulated_overrides_expected_play(self):
        state = behavior.sample_state()
        state["habits"]["touch"] = ["play"]*6
        for energy, activity, action in ((80, 30, "pulsing"), (26, 30, "resting"),
                                         (15, 95, "resting"), (80, 70, "settling")):
            state.update(energy=energy, activity=activity)
            decision = mind.plan(state, "touch")
            self.assertEqual(decision.prediction, "play")
            self.assertEqual(decision.action, action)

    def test_order_trial_and_controls(self):
        result = habit_trial.run()
        self.assertEqual(result["cleared_matches_new"], 32)
        self.assertEqual(result["groups"]["balanced"]["predict_none"], 32)
        self.assertEqual(result["expected_pair"], 13)
        self.assertEqual(result["low_energy_rest"], 32)
        self.assertEqual(result["after_eight_hold_first"], 32)

    def test_preceding_gesture_changes_forecast_and_output(self):
        state, stream = behavior.sample_state(), mind.Encounters()
        for n in range(8):
            first, last = ("play", "hold") if n % 2 else ("hold", "play")
            for j, event in enumerate((first, "touch", last)):
                stream.observe(state, event, n*30+j*3)
        self.assertIsNone(mind.plan(state, "touch").prediction)
        for first, expected in (("hold", "pulsing"), ("play", "observing")):
            subject = deepcopy(state)
            seq = mind.Encounters()
            seq.observe(subject, first, 0)
            previous = seq.observe(subject, "touch", 5)
            self.assertEqual(behavior.evolve(subject, "touch", Random(5), previous=previous),
                             expected)
            self.assertEqual(seq.observe(subject, "touch", 16), None)

    def test_reliable_long_context_overrides_and_ambiguous_context_vetoes(self):
        state = behavior.sample_state()
        state["habits"]["touch"] = ["play"]*8
        row = state["habits"]["play>touch"]
        row.extend(["hold"]*2)
        self.assertEqual(mind.plan(state, "touch", "play").prediction, "play")
        row.append("hold")
        self.assertEqual(mind.plan(state, "touch", "play").prediction, "hold")
        row.extend(["play"]*3)
        self.assertIsNone(mind.plan(state, "touch", "play").prediction)

    def test_forecasts_precede_outcomes_in_noisy_trials(self):
        predictable = habit_trial.future_test(0)
        self.assertEqual(predictable["two"]["correct"], 2048)
        self.assertLess(predictable["one"]["correct"], 256)
        noisy = habit_trial.future_test(0.1)["two"]
        self.assertGreater(noisy["accuracy_when_predicted_pct"], 85)
        self.assertGreater(noisy["coverage_pct"], 70)
        random_guess = habit_trial.future_test(0.5)["two"]
        self.assertGreater(random_guess["abstain"], 1800)
        self.assertGreater(random_guess["wrong"], 0)
        self.assertEqual(habit_trial.reversal(), ["play"]*2 + [None]*5 + ["hold"])


class HabitStore(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "subject"
        self.root.mkdir()
        self.store = storage.Store(self.root)
        s = behavior.initial_state("2020-01-01T00:00:00+00:00", storage.VERSION)
        with self.store.writer():
            self.store.birth(s)

    def test_exact_v2_migration_with_old_memory_and_no_guessed_history(self):
        s = self.store
        state, _ = s.inspect()
        del state["habits"]
        state["schema_version"] = 2
        s.origin.write_bytes(storage.encode(state))
        for i, event in enumerate(["touch", "play"]):
            behavior.evolve(state, event, Random(i))
            (s.previous if not i else s.state).write_bytes(storage.encode(state))
        before, raw = s.inspect()
        view = Session(self.root)
        self.assertEqual(s.state.read_bytes(), raw)
        expected = dict(before, schema_version=3, habits=mind.empty_habits())
        self.assertEqual(view.state, expected)
        for _ in range(2):
            with s.writer():
                self.assertEqual(s.load(), expected)
        (saved,) = s.archive.glob("before-v3-*")
        self.assertEqual((saved/s.state.name).read_bytes(), raw)
        self.assertEqual(s.inspect()[0], expected)

    def test_invalid_histories_fail_closed(self):
        s = self.store
        initial, _ = s.inspect()
        for bad in (None, {}, {"touch": []}, dict(mind.empty_habits(), play=["bad"]),
                    dict(mind.empty_habits(), hold=["touch"]*9),
                    dict(mind.empty_habits(), touch="play")):
            raw = json.dumps(dict(initial, habits=bad)).encode()
            s.state.write_bytes(raw)
            with s.writer(), self.assertRaises(storage.StorageError):
                s.load()
            self.assertEqual(s.state.read_bytes(), raw)

    def test_real_process_restart_predicts_without_linking_sessions(self):
        shutil.copytree(Path(mind.__file__).parent, self.root/"life_engine",
                        ignore=shutil.ignore_patterns("__pycache__"))
        with self.store.writer():
            s = self.store.load()
            events = mind.Encounters()
            for t, gesture in enumerate(["touch", "play"]*3):
                events.observe(s, gesture, t*4)
                advance(self.store, s, gesture)
        before = self.store.inspect()[0]
        subprocess.run([sys.executable, "-B", "-E", "-s", "-S", "-c",
                        "from pathlib import Path; from life_engine.session import Session; "
                        "s=Session(Path.cwd());s.start();s.queue('touch');s.step();s.pause()"],
                       cwd=self.root, check=True, timeout=12)
        after, _ = self.store.inspect()
        self.assertEqual(storage.identity(before), storage.identity(after))
        self.assertEqual(after["habits"], before["habits"])
        self.assertEqual(after["last_action"], "pulsing")
        self.assertEqual(after["ticks"], 7)
        rows = [json.loads(line) for line in self.store.journal.read_bytes().splitlines()]
        self.assertEqual(rows[-2]["forecast"]["prediction"], "play")
        self.assertEqual(sum(r["event"]=="birth" for r in rows), 1)
