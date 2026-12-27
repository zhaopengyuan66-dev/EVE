"""Synthetic bodies, throwaway identities and virtual clocks; no display required."""

import json
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from life_engine import behavior, embodiment, storage
from life_engine.background import Runtime
from life_engine.brain import Brain
from life_engine.companion import Companion
from life_engine.physical import Reading

NOON = datetime(2026, 12, 25, 12, tzinfo=UTC)
READY = Reading(50, 47, 0, 104, 0, 0)


class Body:
    def __init__(self):
        self.queue = []
        self.output = []
        self.closed = False

    def show(self, state, pose):
        self.output.append((state["ticks"], pose))

    def poll(self):
        batch, self.queue = self.queue, []
        return batch

    def close(self):
        self.closed = True


class Adviser:
    status = "idle"

    def __init__(self):
        self.requests = []
        self.pair = None

    def offer(self, *args):
        self.requests.append(args)
        return True

    def invalidate(self):
        self.pair = None

    def close(self):
        self.status = "closed"

    def poll(self, now):
        reply, self.pair = self.pair, None
        return reply


class BackgroundTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "synthetic"
        self.root.mkdir()
        self.store = storage.Store(self.root)
        self.initial = behavior.initial_state("2021-06-30T02:03:04+00:00", storage.VERSION)
        with self.store.writer():
            self.store.birth(self.initial)
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))

    def setup_session(self, life):
        self.body = Body()
        self.api = Adviser()
        self.rt = Runtime(life, self.body, self.api, 0)
        self.m = self.rt.mind
        self.body.queue = [("connected", "COM999"), ("sensor", READY)]
        self.send(0)
        return self.m

    def send(self, t, *keys, start=NOON):
        self.body.queue.extend(("gesture", k) for k in keys)
        with patch("life_engine.companion.time.monotonic", return_value=t):
            self.rt.advance(t, start + timedelta(seconds=t))

    def test_no_gui_import_or_credentials_on_load(self):
        subprocess.run(
            [
                sys.executable,
                "-B",
                "-E",
                "-s",
                "-S",
                "-c",
                "import sys;import life_engine.background;assert 'tkinter' not in sys.modules; assert 'serial' not in sys.modules",
            ],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
        )

    def test_clock_and_exact_order_pending_stop_and_reopen(self):
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(0.5, "hold")
            self.send(2, "touch")
            self.send(4, "play")
            self.assertEqual(self.m.report()["physical"], 3)
            self.assertEqual(life.state["ticks"], 0)
            self.assertEqual(life.state["habits"]["hold>touch"], ["play"])
            self.send(5)
            self.assertEqual(life.state["memory"]["count"], 1)
            self.assertEqual(life.state["memory"]["last"]["stimulus"], "play")
            self.send(90)
            self.assertEqual(life.state["ticks"], 2)
            self.send(92, "touch")
            self.rt.close()
        with Companion(self.root) as life:
            self.assertEqual(storage.identity(life.state), storage.identity(self.initial))
            self.assertEqual(life.state["embodiment"]["recent"], ["hold", "touch", "play", "touch"])
            self.assertEqual(life.state["ticks"], 3)
            self.assertEqual(life.state["memory"]["count"], 2)
            self.assertFalse(life.pending)
            self.assertTrue(self.body.closed)
        self.assertEqual(self.store.journal.read_text(encoding="utf-8").count('"birth"'), 1)

    def test_idle_recovery_crosses_play_threshold_and_is_interruptible(self):
        rng = random.Random(12)
        state = behavior.sample_state()
        state["energy"] = 24
        behavior.evolve(state, rng=rng)
        self.assertTrue(behavior.recovering(state))
        # The next action depends only on saved state and the input.
        for _ in range(40):
            if not behavior.recovering(state):
                break
            reloaded = json.loads(json.dumps(state))
            behavior.evolve(reloaded, rng=rng)
            self.assertGreater(reloaded["energy"], state["energy"])
            state = reloaded
        self.assertGreaterEqual(state["energy"], 70)
        self.assertEqual(state["memory"]["count"], 0)
        state["energy"] = 42
        behavior.evolve(state, "touch", rng)
        self.assertNotEqual(state["last_action"], "resting")
        self.assertEqual(state["memory"]["count"], 1)

    def test_offline_sensor_loss_and_reconnect_no_cross_gap_prediction(self):
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(1, "touch")
            self.body.queue = [("disconnected", "断开")]
            self.send(2, "hold")
            self.assertFalse(self.m.connected)
            self.body.queue = [("connected", "COM999"), ("sensor", READY._replace(imu=0))]
            self.send(3, "play", "hold", "call")
            self.assertFalse(self.api.requests)
            self.assertFalse(life.state["habits"]["touch"])
            self.assertEqual(life.state["embodiment"]["recent"], ["touch", "hold"])
            self.body.queue = [("sensor", READY._replace(speed=55))]
            self.send(8)
            self.assertEqual(self.m.scene, "正在转动")
            self.send(11)
            self.assertEqual(life.state["embodiment"]["counts"]["play"], 0)

    def test_continuation_is_a_real_input_not_a_generated_one(self):
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(1, "hold")
            self.send(6)
            self.send(46)
            self.assertEqual(self.m.expression, "listen")
            self.assertEqual(life.state["embodiment"]["responded"], [])
            self.send(48, "touch")
            self.assertEqual(life.state["embodiment"]["responded"], ["touch"])
            self.send(53)
            self.send(115)
            self.assertIsNone(self.m.invited_until)
            self.assertEqual(life.state["memory"]["count"], 2)
            self.assertEqual(life.state["embodiment"]["counts"]["touch"], 1)
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(121, "touch")
            self.send(127)
            self.send(182)
            self.assertIsNone(self.m.invited_until)

    def test_no_repeat_no_answer_or_disclosure_of_personal_data(self):
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(1, "play")
            for i in range(5, 3000, 10):
                self.send(i)
            self.assertEqual(life.state["embodiment"]["responded"], [])
            self.assertEqual(life.state["embodiment"]["counts"]["play"], 1)
            self.assertEqual(life.state["memory"]["count"], 1)
            self.assertEqual(self.api.requests, [])
            report = json.dumps(self.m.report())
            for field in ("id", "born"):
                self.assertNotIn(life.state[field], report)

    def test_immediate_then_remote_then_interrupt_and_limit_across_restart(self):
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(1, "touch")
            self.send(3, "hold")
            self.assertEqual(self.api.requests, [("hold", 82, 61, 3)])
            self.api.pair = ("curious", "listen")
            self.send(3.5)
            self.assertEqual(self.m.expression, "calm")
            self.send(4.8)
            self.assertEqual(self.m.expression, "curious")
            self.send(6.6)
            self.assertEqual(self.m.expression, "listen")
            self.send(6.7, "touch")
            self.assertEqual(self.m.expression, "happy")
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(9, "touch")
            self.send(10, "hold")
            self.assertFalse(self.api.requests)
            self.send(320, "touch")
            self.send(322, "play")
            self.assertEqual(len(self.api.requests), 1)

    def test_quiet_hours_no_hidden_invites_or_advice(self):
        with Companion(self.root) as life:
            self.setup_session(life)
            late = NOON.replace(hour=23)
            self.send(1, "touch", start=late)
            self.send(2, "hold", start=late)
            self.send(60, start=late)
            self.assertEqual(self.m.expression, "sleep")
            self.assertFalse(self.api.requests)
            self.assertIsNone(self.m.invited_until)

    def test_double_hold_quiet_and_hardware_motion_memory(self):
        with Companion(self.root) as life:
            self.setup_session(life)
            self.send(1, "hold")
            self.send(4, "hold")
            self.send(25, "touch")
            self.send(28, "play")
            self.send(90)
            self.assertEqual(self.m.expression, "sleep")
            self.assertFalse(self.api.requests)
            self.assertIsNone(self.m.invited_until)
            self.send(607, "touch")
            self.send(609, "play")
            self.assertEqual(len(self.api.requests), 1)

    def test_real_vs_virtual_and_long_term_preference(self):
        with Companion(self.root) as life:
            brain = Brain(life, now=0)
            brain.gesture("play", 1, virtual=True)
            self.assertNotIn("embodiment", life.state)
            for i in range(6):
                brain.gesture("play", now=5 + i)
        with Companion(self.root) as life:
            self.setup_session(life)
            self.assertEqual(self.m._preference(), "play")
            self.m.imu = False
            self.assertNotEqual(self.m._preference(), "play")
            self.m.imu = True
            life.state["energy"] = 20
            self.assertNotEqual(self.m._preference(), "play")

    def test_body_does_not_use_up_text_plans(self):
        with Companion(self.root) as life:
            life.keepsakes.add("我明天有考试", due=NOON.date())
            self.setup_session(life)
            self.send(1, "hold")
            self.send(60, start=NOON.replace(hour=19))
            self.assertEqual(life.keepsakes.due, (NOON.date(),))
            self.assertIsNone(life.keepsakes.last_spoken)
            self.assertFalse(self.m.brain.chat.pairs)
            self.assertFalse(self.api.requests)

    def test_invalid_physical_data_never_repaired(self):
        for k, bad in (
            ("counts", {}),
            ("recent", ["touch"]),
            ("last_advice", True),
            ("last_bid", -1),
            ("responded", ["invalid"]),
        ):
            history = embodiment.blank()
            history[k] = bad
            with self.assertRaises(storage.StorageError):
                storage.validate(dict(self.initial, embodiment=history))
