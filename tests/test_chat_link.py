"""Only fake displays. No live serial access, Tk, conversation or storage."""

import threading
import unittest
from queue import Queue
from unittest.mock import patch

from life_engine.chat_link import EyeLink


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.out = Queue()
        self.factory = self.enterContext(patch("life_engine.chat_link.ChatEyes"))
        self.eyes = self.factory.return_value
        self.eyes.connect.return_value = "COM6"
        self.eyes.heartbeat.return_value = []
        self.enterContext(patch("life_engine.chat_link.HEARTBEAT_SECONDS", 0.02))
        self.link = EyeLink(self.out, "COM6")
        self.addCleanup(self.shutdown)

    def shutdown(self):
        self.link.close()
        if self.link._thread is not None:
            self.link._thread.join(timeout=2)
            self.assertFalse(self.link._thread.is_alive())

    def next_event(self):
        return self.out.get(timeout=2)

    def test_one_daemon_all_serial_calls_and_ordered_events(self):
        calls = []

        def record(result=None):
            def run(*args):
                calls.append(threading.current_thread())
                return result

            return run

        self.factory.side_effect = record(self.eyes)
        self.eyes.connect.side_effect = record("COM6")
        self.eyes.show.side_effect = record()
        self.eyes.heartbeat.side_effect = record(["touch", "hold", "play", "call"])
        self.eyes.close.side_effect = record()
        self.link.show("listen")
        self.link.show("happy")
        self.link.start()
        self.link.start()
        self.assertEqual(self.next_event(), ("connected", "COM6"))
        self.assertEqual(
            [self.next_event() for _ in range(4)],
            [("gesture", k) for k in ("touch", "hold", "play", "call")],
        )
        self.shutdown()
        self.factory.assert_called_once_with("COM6")
        self.eyes.show.assert_called_once_with("happy")
        self.eyes.close.assert_called_once()
        self.assertTrue(self.link._thread.daemon)
        self.assertEqual(set(calls), {self.link._thread})

    def test_close_during_handshake_suppresses_late_events(self):
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def connect():
            entered.set()
            release.wait(2)
            return "COM6"

        self.eyes.connect.side_effect = connect
        self.link.start()
        self.assertTrue(entered.wait(1))
        self.link.show("listen")
        self.link.close()
        self.link.close()
        self.assertTrue(self.out.empty())
        release.set()
        self.assertEqual(self.next_event()[0], "disconnected")
        self.eyes.close.assert_called_once()
        self.eyes.show.assert_not_called()

    def test_failed_handshake_does_not_retry(self):
        self.eyes.connect.side_effect = OSError("mock")
        self.link.start()
        self.assertEqual(self.next_event()[0], "disconnected")
        self.link.start()
        self.eyes.connect.assert_called_once()
        self.eyes.close.assert_called_once()

    def test_heartbeat_failure_releases_device_before_notification(self):
        self.eyes.heartbeat.side_effect = OSError("mock")
        self.link.start()
        self.assertEqual(self.next_event()[0], "connected")
        kind, message = self.next_event()
        self.assertEqual(kind, "disconnected")
        self.assertIn("中断", message)
        self.eyes.close.assert_called_once()

    def test_pose_failure_and_manual_close(self):
        self.eyes.show.side_effect = OSError("mock")
        self.link.start()
        self.assertEqual(self.next_event()[0], "connected")
        self.link.show("sleep")
        self.assertEqual(self.next_event()[0], "disconnected")
        self.link.close()
        self.link.show("curious")
        self.eyes.show.assert_called_once_with("sleep")
        self.eyes.close.assert_called_once()
