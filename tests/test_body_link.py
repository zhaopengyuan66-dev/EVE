"""Exercise the actual serial worker with synthetic streams, never real ports."""

import threading
import time
import unittest
from queue import Empty, Queue
from types import SimpleNamespace
from unittest.mock import call, patch

from life_engine import body_link, physical, session
from life_engine.body_link import BodyLink

READY = b"EVE_BODY_READY\n"
CAL = b"EVE_SENSE|900|0|0|0|0|0\n"
OK = b"EVE_SENSE|900|910|0|0|0|0\r\n"
IMU = b"EVE_SENSE|901|910|0|104|33|1\n"
LIVE = b"EVE_FACE|LIVE\n"
STATE = {
    "energy": 72.3,
    "curiosity": 61.8,
    "activity": 31,
    "mood": "tired",
    "last_action": "drifting",
    "form_seed": 3978,
    "id": "must-stay-local",
    "memory": {"private": "also-local"},
}
REAL = b"EVE|72|62|31|tired|drifting|3978\n"


class Board:
    port = "COM42"

    def __init__(self, *lines):
        self.inbox = Queue()
        self.feed(*lines)
        self.sent = []
        self.closed = 0
        self.cancelled = threading.Event()
        self.blocked = threading.Event()
        self.short = None

    def feed(self, *lines):
        for line in lines:
            self.inbox.put(line)

    def write(self, payload):
        self.sent.append(payload)
        return len(payload) - int(self.short == payload)

    def read_until(self, end, size):
        try:
            line = self.inbox.get(timeout=0.01)
        except Empty:
            return b""
        if line is None:
            self.blocked.set()
            self.cancelled.wait(3)
            return b""
        if isinstance(line, Exception):
            raise line
        return line

    def cancel_read(self):
        self.cancelled.set()
        self.feed(b"")

    def close(self):
        self.closed += 1


class BodyLinkTests(unittest.TestCase):
    def setUp(self):
        self.open = self.enterContext(patch.object(session, "open_board", side_effect=OSError))
        self.enterContext(patch.object(body_link, "RETRY_MIN", 0.01))
        self.enterContext(patch.object(physical, "Store", side_effect=AssertionError))
        self.link = BodyLink()
        self.addCleanup(self.link.close)
        self.events = []

    def wait_for(self, condition):
        end = time.monotonic() + 2
        while time.monotonic() < end:
            self.events.extend(self.link.poll())
            if condition():
                return
            time.sleep(0.003)
        self.fail(f"Timed out, observed {self.events!r}")

    def test_calibrated_live_only_and_true_state_before_and_after_override(self):
        board = Board(READY, CAL, b"EVE_IN|touch\n", b"EVE_SENSE|1|1|0|99|0|0\n")
        self.open.side_effect = [board]
        state = dict(STATE)
        self.link.show(state)
        state.update(energy=8, mood="calm", form_seed=9999)
        self.link.start()
        self.link.start()
        self.wait_for(lambda: board.inbox.empty())
        self.assertEqual(board.sent, [physical.QUERY])
        self.assertEqual(self.events, [])
        board.feed(OK[:10], b"", OK[10:])
        self.wait_for(lambda: REAL in board.sent and len(self.events) >= 2)
        self.assertEqual(board.sent, [physical.QUERY, LIVE, REAL])
        self.assertEqual(self.events[0], ("connected", "COM42"))
        self.assertEqual(self.events[1], ("sensor", physical.Reading(900, 910, 0, 0, 0, 0)))
        self.open.assert_called_once_with(None)
        for pose, flags in (
            ("calm", "calm|observing"),
            ("listen", "calm|listening"),
            ("happy", "active|pulsing"),
            ("sleep", "quiet|resting"),
            ("curious", "curious|wondering"),
            (None, "tired|drifting"),
        ):
            self.link.show(STATE, pose)
            expected = f"EVE|72|62|31|{flags}|3978\n".encode()
            self.wait_for(lambda expected=expected: board.sent[-1] == expected)
        self.assertEqual(STATE["mood"], "tired")
        self.assertNotIn(b"local", b"".join(board.sent))

    def test_valid_gestures_do_not_wait_for_next_sensor_report(self):
        board = Board(
            OK,
            b"EVE_IN|play\n",
            b"EVE_IN|touch\n",
            b"EVE_IN|hold\n",
            IMU,
            b"EVE_IN|call\n",
            b"EVE_IN|play\r\n",
            b"EVE_IN|unknown\n",
            None,
        )
        self.open.side_effect = [board]
        self.link.start()
        self.assertTrue(board.blocked.wait(1))
        self.assertEqual(
            self.link.poll()[2:],
            [
                ("gesture", "touch"),
                ("gesture", "hold"),
                ("sensor", physical.Reading(901, 910, 0, 104, 33, 1)),
                ("gesture", "play"),
            ],
        )
        self.assertEqual(self.link.poll(), [])
        self.link.close()
        self.link.close()
        self.assertTrue(board.cancelled.is_set())
        self.assertEqual(board.closed, 1)
        self.assertFalse(self.link._thread.is_alive())

    def test_automatic_reconnect_revalidates_each_board_and_replays_latest_only(self):
        first = Board(OK, READY)
        second = Board(OK, CAL)
        third = Board(OK, OSError("sensitive details"))
        final = Board(CAL, b"EVE_IN|hold\n")
        self.open.side_effect = [first, second, third, final]
        self.link.show(STATE)
        self.link.start()
        self.wait_for(lambda: final.sent and final.inbox.empty())
        self.assertEqual([first.closed, second.closed, third.closed], [1, 1, 1])
        self.assertEqual(final.sent, [physical.QUERY])
        self.link.show(STATE, "happy")
        self.link.show(STATE, "sleep")
        final.feed(IMU)
        self.wait_for(
            lambda: len(final.sent) >= 3 and self.events.count(("connected", "COM42")) == 4
        )
        self.assertEqual(final.sent, [physical.QUERY, LIVE, b"EVE|72|62|31|quiet|resting|3978\n"])
        self.assertEqual(
            [v for k, v in self.events if k == "disconnected"],
            ["板卡已重启", "触摸校准中断", "USB 连接中断"],
        )
        self.assertEqual(self.events.count(("connected", "COM42")), 4)
        self.assertNotIn(("gesture", "hold"), self.events)

    def test_failed_oled_and_partial_handshake_do_not_claim_connection(self):
        failed, short, good = Board(b"OLED_INIT_FAILED\n"), Board(OK), Board(OK)
        short.short = LIVE
        self.open.side_effect = [failed, short, good]
        self.link.start()
        self.wait_for(lambda: ("connected", "COM42") in self.events)
        self.assertEqual(
            self.events[:2],
            [
                ("disconnected", "小屏初始化失败"),
                ("disconnected", "串口发送不完整"),
            ],
        )
        self.assertEqual(failed.sent, [physical.QUERY])
        self.assertEqual((failed.closed, short.closed), (1, 1))

    def test_silence_times_out_and_queries_continue_while_connected(self):
        self.enterContext(patch.object(body_link, "CALIBRATION_TIMEOUT", 0.08))
        self.enterContext(patch.object(body_link, "SENSOR_TIMEOUT", 0.08))
        self.enterContext(patch.object(body_link, "QUERY_INTERVAL", 0.02))
        silent, stalled, good = Board(CAL), Board(OK), Board(IMU)
        self.open.side_effect = [silent, stalled, good]
        self.link.start()
        self.wait_for(lambda: self.events.count(("connected", "COM42")) == 2)
        self.assertNotIn(LIVE, silent.sent)
        self.assertGreaterEqual(stalled.sent.count(physical.QUERY), 2)
        self.assertEqual((silent.closed, stalled.closed), (1, 1))

    def test_only_matching_ch340_and_interruptible_offline_retry(self):
        ports = [
            SimpleNamespace(device="COM8", vid=0x1A86, pid=0x7523),
            SimpleNamespace(device="COM9", vid=0x1A86, pid=0x7523),
            SimpleNamespace(device="COM4", vid=1, pid=2),
        ]
        self.enterContext(patch.object(body_link, "RETRY_MIN", 30))
        self.open.side_effect = lambda requested: session.board_port(ports, requested)
        self.link.start()
        self.wait_for(lambda: bool(self.events))
        self.assertEqual(self.events[0][0], "disconnected")
        self.link.close()
        self.assertFalse(self.link._thread.is_alive())
        port = Board(OK)
        self.open.side_effect = [port]
        with self.subTest("explicit CH340"):
            self.link = BodyLink("COM8")
            self.addCleanup(self.link.close)
            self.link.start()
            self.wait_for(lambda: LIVE in port.sent)
            self.assertEqual(self.open.call_args_list, [call(None), call("COM8")])

    def test_burst_is_bounded_without_losing_connection_notification(self):
        board = Board(OK, *([b"EVE_IN|touch\n", OK] * 100), b"EVE_IN|hold\n", None)
        self.open.side_effect = [board]
        self.link.start()
        self.assertTrue(board.blocked.wait(1))
        events = self.link.poll()
        self.assertLessEqual(len(events), body_link.MAX_PENDING)
        self.assertEqual(events[0], ("connected", "COM42"))
        self.assertEqual(events[-1], ("gesture", "hold"))

    def test_invalid_display_values_never_reach_worker(self):
        for field, value in (
            ("form_seed", "1234\nEVE_DIAG"),
            ("energy", float("nan")),
            ("activity", -1),
            ("mood", "active|injected"),
            ("last_action", "resting\nEVE_DIAG"),
        ):
            self.assertRaises(ValueError, self.link.show, {**STATE, field: value})
        self.assertRaises(ValueError, self.link.show, STATE, "other")
        self.link.close()
        self.link.start()
        self.open.assert_not_called()
