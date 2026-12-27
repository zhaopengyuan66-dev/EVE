"""Offline Tk and encrypted storage tests with virtual idle periods only."""

import gc
import json
import time
import tkinter as tk
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from life_engine import behavior, chat, storage
from life_engine.companion import Companion
from life_engine.conversation import Conversation
from life_engine.initiative import QUESTIONS


class IdleWindowTests(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.api = self.enterContext(
            patch.object(chat.service, "request", side_effect=AssertionError)
        )
        self.confirm = self.enterContext(
            patch.object(chat.messagebox, "askyesno", return_value=True)
        )
        self.enterContext(patch.object(chat.messagebox, "showerror", side_effect=AssertionError))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch.object(chat.service, "load_key", side_effect=AssertionError))
        self.enterContext(patch("life_engine.session.open_board", side_effect=AssertionError))

    def window(self, life=None):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        root.withdraw()
        ui = chat.ChatWindow(root, "", offline=True, life=life)
        self.addCleanup(lambda: None if ui.closed else ui.close())
        root.update()
        return ui

    def send(self, ui, text):
        ui.fill(text)
        ui.send()
        ui.finish(ui.answers.get_nowait())

    def review(self, ui, day, ready=True):
        at = datetime.combine(day, datetime.min.time()).replace(hour=18, minute=1).astimezone()
        with patch.object(chat, "datetime") as clock:
            clock.now.return_value = at
            ui.mind.last_input = time.monotonic() - 60
            if ready:
                with patch.object(ui, "available", return_value=True):
                    ui.review_idle()
            else:
                ui.review_idle()

    def test_preview_rehearsal_does_not_consume_or_change_counts(self):
        ui = self.window()
        self.send(ui, "我明天有一场数学考试")
        self.assertTrue(ui.offer_bar.winfo_manager())
        self.assertFalse(ui.mind.agenda.plans())
        ui.accept_offer(False)
        self.assertFalse(ui.mind.agenda.plans())
        self.send(ui, "我明天有一场数学考试")
        ui.accept_offer(True)
        (plan,) = ui.mind.agenda.plans()
        ui.toggle_thoughts()
        self.assertIn("预演问候", ui.thoughts.listing.get("1.0", "end"))
        ui.plan_action(plan, rehearse=True)
        self.assertIn("考试", ui.transcript.rows[-1][1])
        self.assertFalse(ui.thoughts.opened)
        self.assertIsNone(ui.chat.opening)
        self.assertIsNone(ui.mind.agenda.last)
        self.assertEqual(ui.mind.agenda.plans(), [plan])
        self.assertEqual(ui.chat.counts["文字呼唤"], 2)
        ui.toggle_thoughts()
        ui.plan_action(plan)
        self.assertEqual(ui.mind.agenda.plans(), [])
        self.api.assert_not_called()

    def test_draft_background_and_panel_do_not_trigger_a_question(self):
        ui = self.window()
        ui.touch()
        ui.touch()
        ui.chat.state.update(energy=70, curiosity=80)
        before = ui.chat.state.copy()
        count = len(ui.transcript.rows)
        self.review(ui, date.today(), False)
        self.assertEqual(len(ui.transcript.rows), count)
        with (
            patch.object(ui.root, "focus_displayof", return_value=ui.entry),
            patch.object(ui.root, "state", return_value="normal"),
            patch.object(ui.transcript, "yview", return_value=(0, 1)),
        ):
            self.assertTrue(ui.available())
            ui.fill("草稿")
            self.assertFalse(ui.available())
            ui.entry.delete("1.0", "end")
            ui.toggle_thoughts()
            self.assertFalse(ui.available())
            ui.toggle_thoughts()
            self.assertTrue(ui.available())
        for _ in range(4):
            self.review(ui, date.today())
        self.assertEqual(len(ui.transcript.rows), count + 1)
        self.assertIn("摸", ui.chat.opening[0])
        self.assertEqual(ui.chat.state, before)
        self.assertEqual(sum(ui.chat.counts.values()), 2)
        self.assertFalse(ui.chat.pairs)
        self.send(ui, "晚安")
        self.assertTrue(ui.mind.quiet)
        self.assertIsNone(ui.chat.opening)
        self.api.assert_not_called()

    def test_confirmed_appointment_survives_restart_and_is_spoken_only_once(self):
        folder = Path(self.enterContext(TemporaryDirectory())) / "life"
        folder.mkdir()
        store = storage.Store(folder)
        initial = behavior.initial_state("2003-02-02T12:00:00+00:00", storage.VERSION)
        with store.writer():
            store.birth(initial)
        quote = "我明天有考试"
        with Companion(folder) as life:
            ui = self.window(life)
            self.send(ui, quote)
            self.assertFalse(life.keepsakes.items)
            self.confirm.return_value = False
            ui.accept_offer(True)
            self.assertFalse(life.keepsakes.items)
            self.confirm.return_value = True
            ui.accept_offer(True)
            (day,) = life.keepsakes.due
            self.assertEqual(day, date.today() + timedelta(days=1))
            self.assertEqual(life.keepsakes.items, (quote,))
            ui.close()
        with Companion(folder) as life:
            ui = self.window(life)
            self.assertEqual(life.keepsakes.due, (day,))
            before = life.state.copy()
            self.review(ui, day)
            self.assertIn("考试", ui.chat.opening[0])
            self.assertEqual(life.keepsakes.due, (None,))
            self.assertEqual(life.state, before)
            self.assertIsNone(life.pending)
            self.assertFalse(ui.chat.counts)
            ui.toggle_thoughts()
            ui.toggle_initiative()
            self.assertFalse(life.keepsakes.enabled)
            ui.close()
        with Companion(folder) as life:
            ui = self.window(life)
            self.assertFalse(life.keepsakes.enabled)
            self.assertTrue(life.keepsakes.last_spoken)
            self.assertEqual(life.keepsakes.items, (quote,))
            self.assertEqual(life.state["ticks"], 1)
            self.assertEqual(storage.identity(initial), storage.identity(life.state))
            ui.toggle_initiative()
            self.review(ui, day + timedelta(days=1))
            self.assertIsNone(ui.chat.opening)
            ui.close()
        self.api.assert_not_called()


class OpeningTests(unittest.TestCase):
    def test_private_question_and_answer_are_not_sent_again(self):
        c = Conversation()
        c.remember(
            "保密，我在青杉街，应该带伞吗？", chat.service.Reply("青杉街的雨停了吗？", "listen")
        )
        c.remember("只限这次，要叫我蓝莓吗？", chat.service.Reply("蓝莓呀。", "happy"))
        c.opening = (QUESTIONS["考试"], time.monotonic() + 180)
        payload = c.prepare("比想象中顺利", "synthetic_test_credential").decode()
        self.assertNotIn("青杉街", payload)
        self.assertNotIn("蓝莓", payload)
        self.assertIn("考试", payload)

    def test_local_opening_has_priority_only_for_its_own_question(self):
        c = Conversation()
        c.opening = (QUESTIONS["考试"], time.monotonic() + 180)
        self.assertIn("考试", c.local("刚才你问我什么？").text)
        self.assertNotIn("考试", c.local("刚才摸了几次？").text)
        self.assertIn("考试", c.resolve("刚才你问我什么？").text)
        c.opening = None
        self.assertNotIn("考试", c._retrieve("刚才你问我什么？").answer)

    def test_opening_is_brief_and_cannot_be_a_user_statement(self):
        c = Conversation()
        c.opening = (QUESTIONS["考试"], time.monotonic() + 180)
        key = "synthetic_test_credential"
        payload = json.loads(c.prepare("挺好的", key))
        recent = payload["messages"][-2]
        self.assertEqual(recent["role"], "assistant")
        self.assertIn("考试", recent["content"])
        self.assertFalse(c.pairs)
        self.assertFalse(c.references)
        self.assertEqual(c.turn, 0)
        self.assertIn("考试", c.resolve("你还记得刚才在问我哪件事吗？").text)
        c.opening = (QUESTIONS["考试"], time.monotonic() - 1)
        expired = json.loads(c.prepare("还不错", key))
        self.assertNotIn("考试", str(expired))
        self.assertIsNone(c.opening)
