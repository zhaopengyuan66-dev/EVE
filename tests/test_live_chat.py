"""The real chat controller on a disposable identity, with a fake HTTP boundary."""

import gc
import json
import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from life_engine import behavior, chat, storage
from life_engine.companion import Companion
from life_engine.conversation import Reply


class LiveChat(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test"
        self.folder.mkdir()
        self.store = storage.Store(self.folder)
        self.initial = behavior.initial_state("2001-01-01T02:03:04+00:00", storage.VERSION)
        with self.store.writer():
            self.store.birth(self.initial)
        self.request = self.enterContext(patch.object(chat.service, "request"))
        self.request.return_value = Reply("好呀", "happy", 10)
        self.confirm = self.enterContext(
            patch.object(chat.messagebox, "askyesno", return_value=True)
        )
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch("life_engine.session.open_board", side_effect=AssertionError))
        self.enterContext(patch.object(chat.service, "load_key", side_effect=AssertionError))
        self.enterContext(patch.object(chat.messagebox, "showerror", side_effect=AssertionError))
        self.errors = []

    def window(self, life):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        root.withdraw()
        root.report_callback_exception = lambda *e: self.errors.append(e)
        ui = chat.ChatWindow(root, "synthetic_test_credential", life=life)
        self.addCleanup(lambda: None if ui.closed else ui.close())
        return ui

    def wait(self, ui, predicate):
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            ui.root.update()
            time.sleep(0.01)
        self.assertTrue(predicate())
        self.assertFalse(self.errors)

    def test_text_and_physical_events_share_one_clock_and_no_transcript(self):
        with Companion(self.folder) as life:
            ui = self.window(life)
            self.assertIn("正式", ui.root.title())
            ui.fill("月亮上的房子")
            ui.send()
            ui.send()
            self.wait(ui, lambda: not ui.pending)
            self.assertEqual(life.pending, "call")
            body = self.request.call_args.args[0].decode()
            for private in (
                self.initial["id"],
                self.initial["born"],
                "form_seed",
                "试玩",
                "schema_version",
            ):
                self.assertNotIn(private, body)
            ui.touch()
            ui.hardware.put(("gesture", "hold"))
            ui.next_tick = 0
            self.wait(ui, lambda: life.state["ticks"] == 1)
            self.assertIn("第 1 周期", ui.night.status)
            self.assertEqual(life.state["habits"]["call>touch"], ["hold"])
            ui.clear()
            self.assertFalse(ui.chat.pairs)
            ui.toggle_mode()
            ui.fill("你好")
            ui.send()
            self.wait(ui, lambda: not ui.pending)
            self.assertEqual(life.pending, "call")
            ui.close()
        self.request.assert_called_once()
        self.assertEqual(self.store.inspect()[0]["ticks"], 2)
        self.assertNotIn("月亮上的房子", self.store.journal.read_text(encoding="utf-8"))
        self.assertFalse((self.store.data / "chat-notes.dpapi").exists())

    @unittest.skipUnless(os.name == "nt", "Windows encrypted storage")
    def test_only_confirmed_keepsake_survives_window_restart(self):
        with Companion(self.folder) as life:
            ui = self.window(life)
            ui.fill("记住：基地叫半月岛")
            self.confirm.return_value = False
            ui.send()
            self.assertFalse(life.keepsakes.items)
            self.confirm.return_value = True
            ui.send()
            self.assertEqual(life.keepsakes.items, ("基地叫半月岛",))
            self.request.assert_not_called()
            ui.close()
        with Companion(self.folder) as life:
            ui = self.window(life)
            self.assertEqual(life.state["ticks"], 0)
            self.assertFalse(ui.chat.pairs)
            ui.toggle_notes()
            self.assertIn("基地叫半月岛", ui.excerpts.get("1.0", "end"))
            ui.fill("基地叫什么？")
            ui.send()
            self.wait(ui, lambda: not ui.pending)
            messages = json.loads(self.request.call_args.args[0])["messages"]
            self.assertNotIn("半月岛", messages[0]["content"])
            self.assertEqual(messages[1]["role"], "user")
            self.assertIn("半月岛", messages[1]["content"])
            ui.toggle_notes()
            ui.forget.press()
            self.assertNotIn("半月岛", ui.chat.prepare("基地叫什么？", ui.key).decode())
            ui.close()
        with Companion(self.folder) as life:
            self.assertFalse(life.keepsakes.items)
            self.assertEqual(life.state["memory"]["count"], 1)
        self.request.assert_called_once()
