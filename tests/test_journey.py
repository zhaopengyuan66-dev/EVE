"""Deterministic integration, including all story branches and reviewed utterances."""

import gc
import json
import tempfile
import tkinter as tk
import unittest
from datetime import datetime
from itertools import product
from pathlib import Path
from unittest.mock import patch

from life_engine import behavior, chat, journey, planner, storage
from life_engine.companion import Companion
from life_engine.conversation import Conversation
from life_engine.journey import Journey

# Treat requests for a custom story, a different game or another person's
# interests as ordinary conversation. Never hijack them to play local activities.
MESSAGES = [
    ["陪我编个会说话的狐狸故事吧", ""],
    ["咱们一起想个雨夜车站的故事", ""],
    ["帮我设想一个会走路的灯塔故事", ""],
    ["带我来解规律谜题吧", "discover"],
    ["咱们猜一猜这串数字的规律", ""],
    ["和我一起破解这个图形规律", ""],
    ["陪我玩一局记忆翻牌", ""],
    ["咱们玩个记住位置的小游戏", ""],
    ["来一局配对记忆游戏怎么样", ""],
    ["别说话，安静陪我一会", ""],
    ["我不需要建议，你来陪着就行", ""],
    ["今天一起做什么，你替我定", "choose"],
    ["你来决定咱们今天先做什么", "choose"],
    ["我最近有什么兴趣，你来说说", ""],
    ["帮我看看我现在最想达成什么目标", ""],
    ["帮我写一份会议纪要", ""],
    ["写一封请同事吃饭的邮件", ""],
    ["给朋友写段生日祝福", ""],
    ["帮我润色这段自我介绍", ""],
    ["如果他在场，他会问我最近有什么兴趣", ""],
    ["请转告她，让她来决定今天做什么", ""],
    ["我想知道同事最近对什么感兴趣", ""],
    ["要是他想玩记忆游戏，我需要准备什么", ""],
    ["别陪我编故事，我自己写", ""],
    ["别猜规律了，直接告诉我答案", ""],
    ["他说“陪我玩一局记忆游戏”，我该怎么回复", ""],
    ["就像叫你一起编故事那样，这里我只想聊天气", ""],
    ["我刚才说编故事，改口了，只是随便聊聊", ""],
    ["游戏里的记忆匹配算法怎么实现", ""],
    ["我想问，一起猜规律和单独猜规律有什么区别", ""],
    ["安静陪伴这个功能在接口上怎么设计", ""],
    ["陪我编个故事吧", "story"],
    ["一起编故事", "story"],
    ["一起发呆", "care"],
    ["陪我歇一会儿", "care"],
    ["来一局记忆游戏", "play"],
    ["记忆挑战", "play"],
    ["你最想做什么", "status"],
    ["你最近有什么兴趣", "status"],
    ["我最想做什么", ""],
    ["一起猜规律", "discover"],
]


class JourneyTests(unittest.TestCase):
    def test_shortcuts(self):
        for question, expected in MESSAGES:
            self.assertEqual(journey.intent(question) or "", expected, question)

    def test_every_branch_after_each_json_reload(self):
        endings = set()
        for bit in product(range(2), repeat=3):
            j = Journey()
            for book in range(2):
                for n, value in enumerate(bit):
                    card = j.begin("story")
                    note, done, correct = j.finish(card, value)
                    self.assertEqual(n == 2, done)
                    self.assertIsNone(correct)
                    j.data = json.loads(json.dumps(j.data))
                    journey.validate(j.data)
                    self.assertRaises(ValueError, j.finish, card, value)
                    if n < 2:
                        self.assertEqual(j.begin("story").prompt, card.notes[value])
                self.assertIn(note, j.album()[0])
                endings.add(note)
        self.assertEqual(len(endings), 16)

    def test_mixed_activities_adapt_without_self_training(self):
        j = Journey()
        for n in range(60):
            c = j.begin("discover")
            self.assertEqual(len(set(c.choices)), 3)
            self.assertTrue(j.finish(c, c.answer)[2])
            c = j.begin("play")
            self.assertTrue(j.finish(c, c.sequence)[2])
            c = j.begin("care")
            self.assertIsNone(j.finish(c, n % 2)[2])
            j.event("touch")
            j.event("hold")
            j.event("play")
        self.assertEqual(j.view()["completed"], 60)
        self.assertEqual(len(j.data["skills"]["play"]), 6)
        before = json.dumps(j.data)
        for _ in range(50):
            self.assertTrue(j.invitation({"energy": 70}))
        self.assertEqual(before, json.dumps(j.data))

    def test_reject_invalid_journey(self):
        for key, value in (
            ("profile", {}),
            ("endings", [5]),
            ("route", [True]),
            ("skills", {"play": []}),
        ):
            data = journey.empty()
            data[key] = value
            self.assertRaises(ValueError, journey.validate, data)

    def test_deep_switch_is_explicit_and_does_not_add_activity_state(self):
        c = Conversation()
        for flag in (False, True, False):
            p = json.loads(c.prepare("给出一个例子", "synthetic_test_key_123", deep=flag))
            self.assertEqual(p["thinking"]["type"], "enabled" if flag else "disabled")
            self.assertEqual(p["max_tokens"], 3072 if flag else 512)
            self.assertNotIn("profile", str(p))


class WindowTests(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.api = self.enterContext(
            patch.object(chat.service, "request", side_effect=AssertionError)
        )
        self.enterContext(patch.object(chat.messagebox, "askyesno", return_value=True))
        self.enterContext(patch.object(chat.messagebox, "showerror", side_effect=AssertionError))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch.object(chat.service, "load_key", side_effect=AssertionError))

    def window(self, life=None):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        root.withdraw()
        ui = chat.ChatWindow(root, "synthetic_test_key_123", life=life)
        self.addCleanup(lambda: None if ui.closed else ui.close())
        root.update()
        return ui

    def test_plan_is_local_and_does_not_leak(self):
        ui = self.window()
        ui.toggle_together()
        ui.together.planning()
        self.assertEqual(ui.text(), planner.EXAMPLE)
        ui.send()
        self.assertTrue(ui.planner.active)
        ui.fill("完成：复习")
        ui.send()
        self.assertFalse(ui.pending)
        self.assertFalse(ui.chat.pairs)
        self.assertNotIn("复习", ui.chat.prepare("你好", ui.key).decode())
        self.api.assert_not_called()
        ui.clear()
        self.assertFalse(ui.planner.active)

    def test_controls_and_hardware_sequence(self):
        ui = self.window()
        ui.fill("来一局记忆游戏")
        ui.send()
        card = ui.journey.card
        ui.together.sequence = []
        for event in card.sequence:
            ui.touch(event, False)
        self.assertEqual(ui.journey.data["skills"]["play"], [True])
        ui.together.answer(card, card.sequence)
        self.assertEqual(ui.journey.view()["steps"]["play"], 1)
        ui.together.history()
        ui.together.mute("play", False)
        self.assertIn("play", ui.journey.view()["muted"])
        ui.toggle_thoughts()
        self.assertFalse(ui.together.opened)
        ui.toggle_together()
        self.assertFalse(ui.thoughts.opened)
        ui.together.reset()
        self.assertEqual(ui.journey.data, journey.empty())
        self.api.assert_not_called()

    def test_encrypted_resume_feedback_invitation_and_failure(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "life"
        folder.mkdir()
        state = behavior.initial_state("2003-02-02T12:00:00+00:00", storage.VERSION)
        store = storage.Store(folder)
        with store.writer():
            store.birth(state)
        with Companion(folder) as life:
            life.keepsakes.add("蓝莓基地")
            ui = self.window(life)
            ui.toggle_together("story")
            card = ui.journey.card
            expected = card.notes[1]
            with patch.object(life.keepsakes, "save_journey", side_effect=storage.StorageError):
                self.assertRaises(storage.StorageError, ui.together.answer, card, 1)
                self.assertEqual(ui.journey.data, journey.empty())
            ui.together.answer(card, 1)
            self.assertTrue(ui.journey.event("like", "story"))
            self.assertFalse(ui.journey.event("like", "story"))
            for path in ("discover", "care", "play"):
                ui.journey.event("mute", path)
            ui.close()
        with Companion(folder) as life:
            ui = self.window(life)
            self.assertEqual(life.state["ticks"], 0)
            self.assertEqual(life.keepsakes.items, ("蓝莓基地",))
            self.assertGreater(ui.journey.view()["scores"]["story"], 50)
            ui.mind.last_input -= 65
            with (
                patch.object(chat, "datetime") as clock,
                patch.object(ui, "available", return_value=True),
            ):
                clock.now.return_value = datetime.now().astimezone().replace(hour=12)
                ui.review_idle()
            self.assertIn("星光故事", ui.chat.opening[0])
            ui.fill("好呀")
            ui.send()
            self.assertEqual(ui.journey.card.prompt, expected)
            ui.together.answer(ui.journey.card, 0)
            ui.journey.event("dislike", "story")
            self.assertIsNone(ui.journey.pick(life.state))
            life.keepsakes.clear()
            ui.close()
        with Companion(folder) as life:
            self.assertEqual(life.state["ticks"], 1)
            self.assertEqual(storage.identity(life.state), storage.identity(state))
            self.assertEqual(life.keepsakes.items, ())
            j = Journey(life.keepsakes)
            self.assertEqual(j.view()["steps"]["story"], 2)
            self.assertIsNone(j.pick(life.state))
        self.api.assert_not_called()
