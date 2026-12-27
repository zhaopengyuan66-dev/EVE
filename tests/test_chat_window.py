"""Exercise the actual Tk controller without network, keys, serial, or personal data."""

import gc
import json
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from life_engine import chat
from life_engine.conversation import ChatError, Reply


class ChatTest(unittest.TestCase):
    def setUp(self):
        # Reclaim Tk reference cycles on the UI thread before starting mock workers.
        gc.collect()
        self.enterContext(patch("life_engine.storage.Store", side_effect=AssertionError))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch("life_engine.session.open_board", side_effect=AssertionError))
        self.enterContext(patch.object(chat.service, "load_key", return_value=""))
        self.api = self.enterContext(patch.object(chat.service, "request"))
        self.enterContext(patch.object(chat.messagebox, "askyesno", return_value=True))
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        root.withdraw()
        self.ui = chat.ChatWindow(root, "fake_key_for_mock_tests")
        self.addCleanup(self.ui.close)
        self.errors = []
        root.report_callback_exception = lambda *info: self.errors.append(info)
        root.update()

    def wait_for(self, ready):
        until = time.monotonic() + 3
        while not ready() and time.monotonic() < until:
            self.ui.root.update()
            time.sleep(0.01)
        self.assertTrue(ready())
        self.assertFalse(self.errors)

    def test_keyboard_and_local_companion(self):
        ui = self.ui
        ui.toggle_mode()
        ui.touch()
        ui.fill("我点了几次")
        ui.on_return(type("Event", (), {"state": 1})())
        self.assertIn("\n", ui.text())
        ui.send()
        self.wait_for(lambda: not ui.pending)
        self.assertIn("眼睛 1 次", ui.transcript.rows[-1][1])
        self.assertFalse(ui.chat.pairs)
        ui.toggle_mode()
        self.assertTrue(ui.online)
        self.assertFalse(ui.chat.events)
        self.assertEqual(len(ui.transcript.rows), 1)
        self.api.assert_not_called()

    def test_inflight_clear_cannot_restore_old_history(self):
        started, release = threading.Event(), threading.Event()

        def respond(*_):
            started.set()
            release.wait(3)
            return Reply("这条已经清空", "sleep")

        self.api.side_effect = respond
        ui = self.ui
        ui.fill("晚安")
        ui.send()
        old_queue = ui.answers
        self.assertTrue(started.wait(2))
        ui.fill("新草稿")
        ui.send()
        ui.clear()
        release.set()
        self.wait_for(lambda: not old_queue.empty())
        ui.root.update()
        self.assertEqual(self.api.call_count, 1)
        self.assertFalse(ui.pending)
        self.assertFalse(ui.chat.pairs)
        self.assertFalse(ui.text())
        self.assertEqual(len(ui.transcript.rows), 1)
        self.assertEqual(ui.night.mode, "calm")

    def test_reply_memory_eyes_and_error_recovery(self):
        ui = self.ui
        self.api.side_effect = [Reply("好呀", "happy", 21), ChatError("模拟超时")]
        ui.fill("去玩吧")
        ui.send()
        self.wait_for(lambda: not ui.pending)
        self.assertEqual(ui.night.mode, "happy")
        self.assertEqual(ui.used, 21)
        ui.fill("再聊聊")
        ui.send()
        self.wait_for(lambda: not ui.pending)
        self.assertEqual(ui.text(), "再聊聊")
        payload = json.loads(self.api.call_args.args[0])
        self.assertEqual(payload["messages"][1]["content"], "去玩吧")
        self.assertEqual(len(ui.chat.pairs), 1)
        self.assertEqual(self.api.call_count, 2)
        self.assertIn("模拟超时", ui.transcript.rows[-1][1])

    def test_touch_never_sends_and_link_can_drop(self):
        ui = self.ui
        with patch.object(chat, "EyeLink") as link:
            ui.toggle_board()
            ui.hardware.put(("connected", "COM999"))
            ui.hardware.put(("gesture", "hold"))
            self.wait_for(lambda: ui.connected)
            link.return_value.show.assert_called_with("happy")
            ui.hardware.put(("disconnected", "断开"))
            self.wait_for(lambda: ui.link is None)
        self.assertEqual(ui.chat.counts["实体长摸"], 1)
        self.api.assert_not_called()

    def test_bad_input_not_added(self):
        ui = self.ui
        ui.send()
        ui.fill("sk-000000000000000000000000")
        ui.send()
        self.assertFalse(ui.pending)
        self.assertNotIn("sk-", str(ui.transcript.rows))
        self.assertFalse(ui.chat.pairs)
        self.api.assert_not_called()

    def test_notebook_and_clear_are_local_and_session_scoped(self):
        ui = self.ui
        self.api.return_value = Reply("好呀", "happy", 22, "以后叫我小星")
        ui.fill("以后叫我小星。")
        ui.send()
        self.wait_for(lambda: not ui.pending)
        ui.notebook.press()
        self.assertTrue(ui.notes_open)
        self.assertIn("以后叫我小星", ui.excerpts.get("1.0", "end"))
        self.assertEqual(ui.excerpts["state"], "disabled")
        ui.clear()
        self.assertFalse(ui.notes_open)
        self.assertFalse(ui.chat.notes)
        self.assertEqual(ui.used, 0)
        self.assertEqual(ui.excerpts.get("1.0", "end-1c"), "")
        ui.toggle_mode()
        self.assertFalse(ui.notebook.enabled)
        self.api.assert_called_once()
