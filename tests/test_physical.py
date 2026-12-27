import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from life_engine import behavior, physical, storage
from life_engine.session import board_port


OK = b"EVE_SENSE|1734|1733|20|0|0|0\r\n"
ALL = b"EVE_SENSE|1734|1733|4095|104|61|1\n"
TOUCH = b"EVE_IN|touch\n"
BOOT = b"EVE_BODY_READY\r\n"
CAL = b"EVE_SENSE|1001|0|200|0|0|0\n"


class Port:
    def __init__(self, messages):
        self.messages = iter(messages)
        self.elapsed = 0
        self.stop = threading.Event()
        self.sent = []
        self.output = []

    def write(self, data):
        self.sent.append(data)
        return len(data)

    def read_until(self, terminator, size):
        self.elapsed += 0.5
        frame = next(self.messages, None)
        if frame is None:
            self.stop.set()
            return b""
        return frame

    def run(self, store=None, seconds=None):
        physical.run(self, self.stop, store=store, seconds=seconds,
                     clock=lambda: self.elapsed, report=self.output.append)


class BoardDiscovery(unittest.TestCase):
    def test_changed_port_and_unrelated_device(self):
        other = SimpleNamespace(device="COM3", vid=None, pid=None)
        ch = SimpleNamespace(device="COM6", vid=0x1A86, pid=0x7523)
        self.assertEqual(board_port([other, ch]), "COM6")
        with self.assertRaises(OSError):
            board_port([other, ch], "COM3")
        with self.assertRaises(OSError):
            board_port([other])

    def test_ambiguous_requires_explicit_selection(self):
        devices = [SimpleNamespace(device=f"COM{n}", vid=0x1A86, pid=0x7523) for n in (3, 6)]
        with self.assertRaises(OSError):
            board_port(devices)
        self.assertEqual(board_port(devices, "com6"), "COM6")


class Protocol(unittest.TestCase):
    def test_invalid_readings(self):
        for line in (b"noise", b"", b"EVE_SENSE|1|2|3|4|5",
                     b"EVE_SENSE|1|1|0|0|1|0", b"EVE_SENSE|0|0|4096|0|0|0",
                     b"EVE_SENSE|1|1|0|103|0|0", b"EVE_SENSE|1|1|0|105|251|0",
                     b"EVE_SENSE|-1|2|0|104|0|1", b"EVE_SENSE|1|1|0|104|0|2",
                     b"EVE_SENSE|1|1|0|104|0|1|2", b"EVE_SENSE|65536|1|1|0|0|1"):
            self.assertIsNone(physical.parse_reading(line), line)
        self.assertEqual(physical.parse_reading(ALL.strip()).imu, 104)

    def test_framing(self):
        port = Port([b"x" * 96, TOUCH, b"EVE_IN|to", b"uch\r\n"])
        stream = physical.frames(port)
        self.assertEqual([next(stream) for _ in range(4)], [b"", b"", b"", TOUCH.strip()])

    def test_default_is_disposable_and_time_limited(self):
        port = Port([BOOT, CAL, OK, TOUCH] + [OK] * 23)
        with patch.object(physical, "Store", side_effect=AssertionError("disk access")):
            port.run(seconds=7)
        self.assertEqual(port.sent[0], physical.QUERY)
        self.assertIn(b"EVE_FACE|TEST\n", port.sent)
        self.assertNotIn(b"EVE_FACE|LIVE\n", port.sent)
        self.assertEqual(sum(p.startswith(b"EVE|") for p in port.sent), 2)
        self.assertTrue(any("输入 touch" in msg for msg in port.output))
        self.assertGreater(port.sent.count(physical.QUERY), 1)

    def test_no_compatible_firmware(self):
        with self.assertRaises(OSError):
            Port([BOOT] + [CAL] * 21).run()
        with self.assertRaises(OSError):
            Port([b"OLED_INIT_FAILED\n"]).run()

    def test_motion_and_contact_use_the_same_disposable_session(self):
        rest = b"EVE_SENSE|1000|1000|0|104|4|0\n"
        peak = b"EVE_SENSE|1000|1000|0|104|95|0\n"
        play = b"EVE_IN|play\n"
        trace = [rest, b"EVE_IMU|0x68|0x70|4\n", play, peak] + [rest]*7
        port = Port(trace + [TOUCH] + [rest]*9 + [OK,play] + [OK]*8)
        port.run()
        ticks = [m for m in port.output if m.startswith("周期")]
        self.assertEqual(len(ticks), 3)
        for tick, key in zip(ticks, ("play", "touch", "-")):
            self.assertIn("输入 " + key, tick)
        self.assertEqual(sum("收到 play" in m for m in port.output), 1)


class SyntheticStore(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "test"
        root.mkdir()
        self.store = storage.Store(root)
        self.initial = behavior.initial_state("2020-01-01T00:00:00+00:00", storage.VERSION)
        with self.store.writer():
            self.store.birth(self.initial)

    def test_last_event_once_then_reload(self):
        port = Port([BOOT, TOUCH, CAL, ALL, TOUCH, ALL, b"EVE_IN|play\n"] + [ALL]*8)
        port.run(self.store)
        self.assertIn(b"EVE_FACE|LIVE\n", port.sent)
        state, _ = self.store.inspect()
        self.assertEqual(storage.identity(self.initial), storage.identity(state))
        self.assertEqual(state["ticks"], 1)
        self.assertEqual(state["memory"]["count"], 1)
        self.assertEqual(state["memory"]["last"]["stimulus"], "play")
        Port([ALL, b"EVE_IN|call\n"] + [ALL]*10).run(self.store)
        state, _ = self.store.inspect()
        self.assertEqual(state["ticks"], 2)
        self.assertEqual(state["memory"]["count"], 2)
        log = [json.loads(line) for line in self.store.journal.read_bytes().splitlines()]
        self.assertEqual([r["stimulus"] for r in log if r["event"] == "interaction"],
                         ["play", "call"])
        self.assertEqual(sum(r["event"] == "birth" for r in log), 1)

    def test_ignore_uncalibrated_or_absent_hardware_and_noise(self):
        Port([TOUCH, CAL, TOUCH, OK, b"EVE_IN|play\n", OK, b"EVE_IN|call\n",
              b"EVE_IN|touch|extra\n"] + [OK]*9).run(self.store)
        state, _ = self.store.inspect()
        self.assertEqual(state["ticks"], 1)
        self.assertEqual(state["memory"]["count"], 0)
        self.assertFalse(any(state["habits"].values()))

    def test_within_tick_pairs_learn_but_do_not_add_ticks(self):
        pair = [TOUCH, b"EVE_IN|play\n", ALL]
        port = Port([ALL] + pair*3 + [ALL] + [TOUCH] + [ALL]*9)
        port.run(self.store)
        s, _ = self.store.inspect()
        self.assertEqual(s["habits"]["touch"], ["play"]*3)
        self.assertEqual(s["ticks"], 2)
        self.assertEqual(s["memory"]["count"], 2)
        self.assertEqual(s["last_action"], "pulsing")
        self.assertTrue(any("预计玩耍" in msg for msg in port.output))

    def test_interrupted_pair_never_reaches_snapshot(self):
        Port([ALL, TOUCH, b"EVE_IN|hold\n", ALL]).run(self.store)
        self.assertEqual(self.store.inspect()[0], self.initial)

    def test_link_loss_does_not_tick_or_replay(self):
        for last in ([b""]*5, [BOOT], [CAL]):
            with self.assertRaises(OSError):
                Port([OK]*8 + [TOUCH] + last).run(self.store)
        self.assertEqual(self.store.inspect()[0], self.initial)
        Port([OK]*11).run(self.store)
        self.assertEqual(self.store.inspect()[0]["memory"]["count"], 0)

    def test_stop_before_tick_cancels_touch_and_releases_lock(self):
        Port([OK, TOUCH]).run(self.store)
        self.assertEqual(self.store.inspect()[0], self.initial)
        Port([OK, TOUCH] + [OK]*10).run(self.store)
        self.assertEqual(self.store.inspect()[0]["memory"]["bias"], -0.07)

    def test_short_write_stops_before_tick(self):
        port = Port([OK]*12)
        port.write = lambda msg: len(msg) - int(msg.startswith(b"EVE_FACE|"))
        with self.assertRaises(OSError):
            port.run(self.store)
        self.assertEqual(self.store.inspect()[0], self.initial)

    def test_long_touch_logged_once_with_v2_memory(self):
        Port([OK, b"EVE_IN|hold\r\n"] + [OK]*11).run(self.store)
        state, _ = self.store.inspect()
        self.assertEqual(state["memory"]["count"], 1)
        self.assertEqual(state["memory"]["last"]["stimulus"], "touch")
        log = [json.loads(line) for line in self.store.journal.read_bytes().splitlines()]
        self.assertEqual([r["stimulus"] for r in log if r["event"] == "interaction"], ["hold"])

    def test_hold_has_more_immediate_soothing_without_double_training(self):
        a, b = behavior.sample_state(), behavior.sample_state()
        self.assertEqual(behavior.perceive(a, "touch"), behavior.perceive(b, "hold"))
        self.assertEqual(a["activity"] - b["activity"], 6)
