"""Synthetic serial traffic only. No hardware, model calls or personal state."""

import unittest
from collections import deque
from unittest.mock import patch

from life_engine.chat_eyes import ChatEyes
from life_engine.physical import QUERY

OK = b"EVE_SENSE|1200|1201|0|0|0|0\r\n"
ALL = b"EVE_SENSE|1200|1201|0|104|20|1\r\n"
BOOT = b"EVE_BODY_READY\n"
CAL = b"EVE_SENSE|1200|0|0|0|0|0\n"


class Board:
    port = "COM6"

    def __init__(self):
        self.lines = deque()
        self.sent = []
        self.closed = 0
        self.now = 0

    @property
    def in_waiting(self):
        return len(self.lines)

    def read_until(self, end, size):
        self.now += 0.2
        return self.lines.popleft() if self.lines else b""

    def write(self, data):
        self.sent.append(data)
        return len(data)

    def close(self):
        self.closed += 1


class EyeTests(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.eyes = ChatEyes()
        self.open = self.enterContext(
            patch("life_engine.session.open_board", return_value=self.board)
        )
        self.enterContext(
            patch("life_engine.chat_eyes.time.monotonic", side_effect=lambda: self.board.now)
        )
        self.enterContext(patch("life_engine.physical.Store", side_effect=AssertionError))
        self.enterContext(patch("life_engine.physical.advance", side_effect=AssertionError))
        self.addCleanup(self.eyes.close)

    def test_confirm_then_display_fixed_frames(self):
        self.board.lines.extend([BOOT, CAL, b"EVE_IN|touch\n", OK])
        self.assertEqual(self.eyes.connect(), "COM6")
        self.open.assert_called_once_with(None)
        for key in ("listen", "happy", "sleep", "curious"):
            self.eyes.show(key)
        self.assertEqual(
            self.board.sent,
            [
                QUERY,
                b"EVE_FACE|TEST\n",
                b"EVE|82|61|24|calm|observing|1234\n",
                b"EVE|82|61|24|calm|listening|1234\n",
                b"EVE|82|61|24|active|pulsing|1234\n",
                b"EVE|82|61|24|quiet|resting|1234\n",
                b"EVE|82|61|24|curious|wondering|1234\n",
            ],
        )
        with self.assertRaises(OSError):
            self.eyes.show("hello\nEVE_DIAG")
        self.assertEqual(len(self.board.sent), 7)

    def test_order_and_peripheral_filter(self):
        self.board.lines.extend(
            [
                OK,
                b"EVE_IN|play\n",
                b"EVE_IN|call\n",
                b"EVE_IN|touch\n",
                b"EVE_IN|unknown\n",
                ALL,
                b"EVE_IN|play\r\n",
                b"EVE_IN|hold\n",
                b"EVE_IN|call\n",
                b"EVE_IN|touch\n",
            ]
        )
        self.eyes.connect()
        self.assertEqual(self.eyes.heartbeat(), ["touch", "play", "hold", "call", "touch"])
        self.board.lines.append(OK)
        self.assertEqual(self.eyes.heartbeat(), [])
        self.assertEqual(self.board.sent[-2:], [QUERY, QUERY])

    def test_disconnected_or_missing_library(self):
        self.assertRaises(OSError, self.eyes.heartbeat)
        self.assertRaises(OSError, self.eyes.show, "calm")
        self.open.side_effect = ImportError
        self.assertRaises(OSError, self.eyes.connect)

    def test_timeout_does_not_send_a_face(self):
        self.board.lines.extend([BOOT, b"EVE_SENSE|WRONG\n", CAL])
        self.assertRaises(OSError, self.eyes.connect)
        self.assertGreater(len(self.board.sent), 1)
        self.assertEqual(set(self.board.sent), {QUERY})
        self.assertEqual(self.board.closed, 1)

    def test_restart_loss_and_bad_calibration_stop_heartbeats(self):
        for n, line in enumerate((BOOT, CAL, b"OLED_INIT_FAILED\n", b"garbage\n"), 1):
            self.board.lines.extend([OK, line])
            self.eyes.connect()
            self.assertRaises(OSError, self.eyes.heartbeat)
            self.eyes.close()
            self.assertEqual(self.board.closed, n)

    def test_short_write_releases_port(self):
        self.board.lines.append(OK)
        self.eyes.connect()
        self.board.write = lambda data: len(data) - 1
        self.assertRaises(OSError, self.eyes.show, "listen")
        self.assertEqual(self.board.closed, 1)
