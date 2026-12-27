"""Read-only and editable memory UI, exercised on synthetic in-memory data."""

import gc
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from life_engine import chat
from life_engine.storage import StorageError


class Notes:
    def __init__(self):
        self.saved = ("基地叫半月岛", "喜欢桂花茶")
        self.changed = False

    @property
    def items(self):
        if self.changed:
            raise StorageError("测试外部改动")
        return self.saved

    def replace(self, index, expected, text):
        if self.items[index] != expected:
            raise StorageError("原话已变动")
        self.saved = self.saved[:index] + (text,) + self.saved[index + 1 :]

    def remove(self, index, expected):
        if self.items[index] != expected:
            raise StorageError("原话已变动")
        self.saved = self.saved[:index] + self.saved[index + 1 :]

    def clear(self):
        self.saved = ()


class MemoryUI(unittest.TestCase):
    def setUp(self):
        gc.collect()
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch("life_engine.session.open_board", side_effect=AssertionError))
        self.enterContext(patch.object(chat.service, "load_key", side_effect=AssertionError))
        self.api = self.enterContext(patch.object(chat.service, "request"))
        self.confirm = self.enterContext(
            patch.object(chat.messagebox, "askyesno", return_value=True)
        )
        self.error = self.enterContext(patch.object(chat.messagebox, "showerror"))
        self.info = self.enterContext(patch.object(chat.messagebox, "showinfo"))
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        root.withdraw()
        self.callbacks = []
        root.report_callback_exception = lambda *exc: self.callbacks.append(exc)
        self.notes = Notes()
        self.life = SimpleNamespace(
            keepsakes=self.notes,
            interact=Mock(),
            prediction=None,
            state={"ticks": 12, "mood": "calm"},
            failed=False,
        )
        self.ui = chat.ChatWindow(root, "synthetic_for_testing", life=self.life)
        self.addCleanup(self.ui.close)
        root.update()

    def tearDown(self):
        self.assertFalse(self.callbacks)

    def click_tag(self, tag):
        ui = self.ui
        index = ui.excerpts.tag_ranges(tag)[0]
        tags = ui.excerpts.tag_names(index)
        with patch.object(ui.excerpts, "tag_names", return_value=tags):
            ui.on_memory_action(SimpleNamespace(x=0, y=0))

    def test_correct_then_remove_newest_preserves_unsent_draft(self):
        ui = self.ui
        ui.chat.notes[1] = "暂存过的内容"
        ui.chat.references = ("本次第 1 轮 · 暂存过的内容",)
        ui.fill("还没发的\n这两句 ")
        ui.toggle_notes()
        self.assertEqual(ui.excerpts["state"], "disabled")
        self.assertIn("本次第 1 轮", ui.excerpts.get("1.0", "end"))
        previous = ui.answers
        with patch.object(chat, "EditQuote") as dialog:
            dialog.return_value.result = "喜欢茉莉茶"
            self.click_tag("correct")
            dialog.assert_called_once_with(ui.root, "喜欢桂花茶", ui.key)
        self.assertEqual(self.notes.items, ("基地叫半月岛", "喜欢茉莉茶"))
        self.assertIsNot(previous, ui.answers)
        self.assertTrue(ui.notes_open)
        self.assertFalse(ui.chat.references)
        self.assertFalse(ui.chat.notes)
        self.assertNotIn("喜欢桂花茶", ui.excerpts.get("1.0", "end"))
        self.click_tag("remove")
        self.assertEqual(self.notes.items, ("基地叫半月岛",))
        self.assertEqual(ui.text(), "还没发的\n这两句 ")
        self.assertIn("无法撤回", self.confirm.call_args.args[1])
        ui.forget.press()
        self.assertFalse(self.notes.items)
        self.assertEqual(ui.text(), "还没发的\n这两句 ")
        self.api.assert_not_called()
        self.life.interact.assert_not_called()

    def test_cancel_or_stale_target_keeps_old_context_and_draft(self):
        ui = self.ui
        previous = ui.chat
        ui.fill("未发送")
        ui.toggle_notes()
        self.confirm.return_value = False
        self.click_tag("remove")
        with patch.object(chat, "EditQuote") as dialog:
            dialog.return_value.result = None
            self.click_tag("correct")
        self.assertEqual(len(self.notes.items), 2)
        self.notes.saved = ("基地叫半月岛", "已经更正")
        self.confirm.return_value = True
        self.click_tag("remove")
        self.assertEqual(self.notes.items[1], "已经更正")
        self.error.assert_called_once()
        self.assertIs(ui.chat, previous)
        self.assertEqual(ui.text(), "未发送")

    def test_corrections_check_sensitive_content_and_length(self):
        editor = SimpleNamespace(editor=Mock(), key=self.ui.key, result=None)
        for text in ("", "字" * 161, self.ui.key, "sk-000000000000000000000000"):
            editor.editor.get.return_value = text
            self.assertFalse(chat.EditQuote.validate(editor))
            self.assertIsNone(editor.result)
        editor.editor.get.return_value = "  第一行\n第二行  "
        self.assertTrue(chat.EditQuote.validate(editor))
        self.assertEqual(editor.result, "第一行\n第二行")

    def test_local_clarification_in_online_mode_is_remembered_without_request(self):
        ui = self.ui
        reply = chat.service.Reply("你指哪一位？", "curious")
        with (
            patch.object(ui.chat, "resolve", return_value=reply) as resolve,
            patch.object(ui.chat, "prepare", side_effect=AssertionError),
            patch.object(ui.chat, "remember", wraps=ui.chat.remember) as remember,
        ):
            ui.fill("小星喜欢什么？")
            ui.send()
            ui.finish(ui.answers.get_nowait())
            resolve.assert_called_once_with("小星喜欢什么？")
            remember.assert_called_once_with("小星喜欢什么？", reply)
        self.api.assert_not_called()
        self.life.interact.assert_called_once_with("call")
        self.assertEqual(ui.night.mode, "curious")
        self.assertEqual(ui.transcript.rows[-1][1], reply.text)
        self.assertEqual(ui.used, 0)

    def test_local_answer_references_visible_and_reset(self):
        ui = self.ui
        ui.toggle_mode()
        ui.fill("基地叫什么？")
        ui.send()
        ui.finish(ui.answers.get_nowait())
        ui.toggle_notes()
        self.assertTrue(ui.chat.references)
        first = ui.chat.references[0]
        text = ui.excerpts.get("1.0", "end")
        self.assertIn(first, text)
        self.assertLess(text.index(first), text.index("本机加密保存"))
        ui.clear()
        self.assertFalse(ui.chat.references)
        self.assertNotIn(first, ui.excerpts.get("1.0", "end"))
        self.api.assert_not_called()

    def test_pending_disables_edits_and_failed_request_removes_references(self):
        ui = self.ui
        ui.pending = "基地叫什么？"
        ui.chat.references = ("只在请求中用过",)
        ui.toggle_notes()
        self.assertFalse(ui.forget.enabled)
        self.assertFalse(ui.excerpts.tag_ranges("remove"))
        ui.change_keepsake(0, self.notes.items[0], remove=True)
        ui.clear_keepsakes()
        self.confirm.assert_not_called()
        ui.finish("没有收到回答")
        self.assertFalse(ui.chat.references)
        self.assertEqual(ui.text(), "基地叫什么？")
        self.assertEqual(len(self.notes.items), 2)

    def test_changed_storage_ends_window_before_request(self):
        ui = self.ui
        ui.fill("这是一个新问题")
        self.notes.changed = True
        ui.root.after(0, ui.send)
        ui.root.update()
        self.assertTrue(self.life.failed)
        self.assertTrue(ui.closed)
        self.error.assert_called_once()
        self.api.assert_not_called()
