"""Offline tests. Only invented credentials, in-memory companions and mock HTTP."""

import http.client
import json
import unittest
from unittest.mock import patch

from life_engine import conversation as chat

KEY = "offline_test_key_0123456789"


def envelope(content, *, finish="stop", tokens=19):
    if isinstance(content, dict):
        content = json.dumps(content, ensure_ascii=False)
    choice = {"finish_reason": finish, "message": {"content": content}}
    return json.dumps({"choices": [choice], "usage": {"total_tokens": tokens}}).encode()


class IsolatedChat(unittest.TestCase):
    def setUp(self):
        # Never consult the real environment, DPAPI, files or network, even on failure.
        self.enterContext(patch.object(chat.os, "environ", {}))
        self.dpapi = self.enterContext(patch.object(chat, "_windows_key", return_value=""))
        self.https = self.enterContext(patch.object(http.client, "HTTPSConnection"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch("life_engine.storage.Store", side_effect=AssertionError))
        self.enterContext(patch("pathlib.Path.read_bytes", side_effect=AssertionError))
        self.enterContext(patch("pathlib.Path.read_text", side_effect=AssertionError))
        self.enterContext(patch("pathlib.Path.open", side_effect=AssertionError))
        self.chat = chat.Conversation()


class ContextTests(IsolatedChat):
    def test_twenty_complete_pairs_in_order(self):
        for i in range(23):
            self.chat.remember(f"问题{i}", chat.Reply(f"回答{i}", "listen", 17))
        body = self.chat.prepare("  还有呢？  ", KEY)
        payload = json.loads(body)
        self.assertEqual(payload["model"], chat.MODEL)
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertLessEqual(payload["max_tokens"], 512)
        self.assertNotIn("tools", payload)
        messages = payload["messages"]
        self.assertEqual(
            [m["role"] for m in messages], ["system"] + ["user", "assistant"] * 20 + ["user"]
        )
        for i in range(20):
            self.assertEqual(messages[1 + 2 * i]["content"], f"问题{i + 3}")
            self.assertEqual(
                json.loads(messages[2 + 2 * i]["content"]),
                {"reply": f"回答{i + 3}", "expression": "listen", "quote": "", "replace": 0},
            )
        self.assertEqual(messages[-1]["content"], "还有呢？")
        self.assertEqual(len(self.chat.pairs), 20)
        self.assertNotIn(KEY.encode(), body)
        self.https.assert_not_called()

    def test_utf8_byte_budget_evicts_whole_oldest_pairs_only(self):
        for i in range(4):
            self.chat.remember(str(i) + "云" * 499, chat.Reply("🌱" * 500, "calm"))
        current = "🍎" * chat.MAX_CHARS
        with patch.object(chat, "MAX_BODY", 12000):
            body = self.chat.prepare(current, KEY)
            self.assertLessEqual(len(body), chat.MAX_BODY)
        messages = json.loads(body)["messages"]
        self.assertEqual(messages[-1], {"role": "user", "content": current})
        middle = messages[1:-1]
        self.assertGreater(len(middle), 0)
        self.assertLess(len(middle), 8)
        self.assertEqual([m["role"] for m in middle], ["user", "assistant"] * (len(middle) // 2))
        self.assertEqual([m["content"][0] for m in middle[::2]], list("0123")[-len(middle) // 2 :])
        self.assertEqual(len(self.chat.pairs), 4)
        with patch.object(chat, "MAX_BODY", 16), self.assertRaises(chat.ChatError):
            self.chat.prepare(current, KEY)
        self.https.assert_not_called()

    def test_summary_is_allowlisted_and_session_scoped(self):
        self.chat.state.update(
            id="private-id", born="private-time", form_seed=938117, internal_notes="never-send-this"
        )
        self.chat.interact("touch", virtual=True)
        for _ in range(6):
            self.chat.interact("play")
        summary = self.chat.summary()
        self.assertEqual(
            set(summary), {"体力", "好奇心", "心情", "本次互动次数", "近期互动", "预计下一次"}
        )
        self.assertEqual(sum(summary["本次互动次数"].values()), 7)
        self.assertEqual(len(summary["近期互动"]), 6)
        self.assertTrue(any("模拟" in k for k in summary["本次互动次数"]))
        self.assertTrue(all("实体" in kind for kind in summary["近期互动"]))
        body = self.chat.prepare("我说我摸了你", KEY).decode()
        for forbidden in ("private-id", "private-time", "938117", "never-send-this", "form_seed"):
            self.assertNotIn(forbidden, body)
        self.assertEqual(self.chat.summary(), summary)
        self.assertEqual(chat.Conversation().summary()["近期互动"], [])
        self.https.assert_not_called()

    def test_rejects_sensitive_or_invalid_inputs_before_sending(self):
        for text in (
            "   ",
            "甲" * (chat.MAX_CHARS + 1),
            "前\x00后",
            chr(0xD800),
            "这是 " + KEY,
            "sk-abcdefghijklmnop",
            "Bearer offline_test",
            "API_KEY=test",
            "密码：测试",
            "password: private",
            "-----BEGIN PRIVATE KEY-----",
            "eve_state.json",
            "memories.jsonl",
            "00000000-0000-4000-8000-000000000000",
            "00:11:22:33:44:55",
            r"C:\fake\example",
            "invented@example.invalid",
        ):
            with self.subTest(text=ascii(text)), self.assertRaises(chat.ChatError):
                self.chat.prepare(text, KEY)
        self.assertFalse(self.chat.pairs)
        self.chat.remember("测试", chat.Reply(KEY, "calm"))
        with self.assertRaises(chat.ChatError):
            self.chat.prepare("下一题", KEY)
        self.https.assert_not_called()

    def test_local_never_calls_key_loader_or_adds_online_context(self):
        with patch.object(chat, "load_key", side_effect=AssertionError):
            for text, eyes in (
                ("晚安", "sleep"),
                ("安静一会儿", "calm"),
                ("不开心", "listen"),
                ("你好", "happy"),
                ("刚才摸了几次", "curious"),
            ):
                self.assertEqual(self.chat.local(text).expression, eyes)
            self.chat.interact("hold")
            self.assertIn(self.chat.events[-1], self.chat.local("刚才做了什么").text)
            self.assertEqual(self.chat.local("这个问题是本地秘密").tokens, 0)
        self.assertFalse(self.chat.pairs)
        self.assertNotIn("本地秘密", self.chat.prepare("联网新话题", KEY).decode())
        self.dpapi.assert_not_called()
        self.https.assert_not_called()


class NoteTests(IsolatedChat):
    def remember(self, text, quote="", replace=0):
        self.chat.remember(text, chat.Reply("收到", "calm", quote=quote, replace=replace))

    def test_missed_extractions_and_one_off_exception_past_context_window(self):
        self.remember("以后叫我小雾。")
        self.remember("我们约定把山谷叫做秋天。")
        self.remember("改口啦，山谷现在叫春天。")
        self.remember("请以后改叫我小雨。")
        self.remember("以后读书的时候，我希望你先听完。")
        self.remember("这一次就好，你先说。", "你先说", 5)
        self.remember("我喜欢跑步，但不要记。", "我喜欢跑步")
        self.remember("以后叫我小红吗？")
        for _ in range(21):
            self.remember("接着说。")
        self.assertEqual(set(self.chat.notes), {3, 4, 5})
        body = self.chat.prepare("还记得吗？", KEY).decode()
        for saved in ("小雨", "春天", "先听完"):
            self.assertIn(saved, body)
        for discarded in ("小雾", "秋天", "小红", "跑步", "你先说"):
            self.assertNotIn(discarded, body)

    def test_numbering_follows_successful_online_turns_and_valid_replacement(self):
        self.chat.prepare("只是预览", KEY)
        self.chat.local("嗨")
        self.remember("你好，我喜欢秋天。", "我喜欢秋天")
        self.assertEqual(self.chat.notes, {1: "我喜欢秋天"})
        self.remember("天气如何？")
        self.remember("平时喜欢绘画。", "喜欢绘画")
        self.remember("现在更喜欢春天了。", "更喜欢春天", 1)
        self.assertEqual(self.chat.notes, {3: "喜欢绘画", 4: "更喜欢春天"})
        messages = json.loads(self.chat.prepare("还记得吗？", KEY))["messages"]
        self.assertEqual(messages[-2]["role"], "assistant")
        self.assertEqual(
            json.loads(messages[-2]["content"]),
            {"reply": "收到", "expression": "calm", "quote": "更喜欢春天", "replace": 1},
        )
        self.assertEqual(chat.Conversation().notes, {})
        self.https.assert_not_called()

    def test_invalid_replacement_keeps_the_original_note(self):
        self.remember("喜欢画画", "喜欢画画")
        for text, quote, number in (
            ("没有新内容", "", 1),
            ("留个 空格", " ", 1),
            ("我喜欢喝茶", "我喜欢咖啡", 1),
            ("我喜欢喝茶", "喜欢茶", 1),
            ("我喜欢喝茶", "喜欢画画", 1),
            ("星" * 161, "星" * 161, 1),
            ("我喜欢喝茶", "喝茶", True),
            ("我喜欢喝茶", "喝茶", -1),
            ("我喜欢喝茶", "喝茶", "1"),
            ("我喜欢喝茶", None, 1),
        ):
            with self.subTest(quote=quote, number=number):
                self.remember(text, quote, number)
                self.assertEqual(self.chat.notes, {1: "喜欢画画"})
                prior = json.loads(self.chat.pairs[-1][1])
                self.assertEqual((prior["quote"], prior["replace"]), ("", 0))
        self.remember("星" * 160, "星" * 160, 1)
        # v0.6 does not accept a model's proposal to delete an unrelated fact.
        self.assertEqual(list(self.chat.notes.values()), ["喜欢画画", "星" * 160])

    def test_only_latest_twenty_four_notes_are_retained(self):
        for i in range(1, 28):
            text = f"我的第{i}种爱好"
            self.remember(text, text)
        self.assertEqual(self.chat.notes, {i: f"我的第{i}种爱好" for i in range(4, 28)})
        self.assertEqual(len(self.chat.pairs), 20)

    def test_note_after_history_eviction_survives_as_user_content_only(self):
        marker = "我喜欢星河色的雨伞"
        self.remember("今天想告诉你，" + marker, marker)
        for i in range(22):
            self.remember(f"第{i}句" + "云" * 350)
        with patch.object(chat, "MAX_BODY", 12000):
            body = self.chat.prepare("你还记得吗？", KEY)
        self.assertLessEqual(len(body), 12000)
        messages = json.loads(body)["messages"]
        self.assertEqual([m["role"] for m in messages if marker in m["content"]], ["user"])
        self.assertNotIn("今天想告诉你", body.decode())
        self.assertEqual(messages[-1], {"role": "user", "content": "你还记得吗？"})
        self.assertEqual(
            [m["role"] for m in messages[2:-1]], ["user", "assistant"] * ((len(messages) - 3) // 2)
        )
        self.https.assert_not_called()


class TransportTests(IsolatedChat):
    def setUp(self):
        super().setUp()
        self.body = self.chat.prepare("测试", KEY)
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200

    def test_key_sources_and_missing_or_invalid_credentials(self):
        self.assertEqual(chat.load_key(), "")
        self.dpapi.side_effect = OSError("synthetic")
        self.assertEqual(chat.load_key(), "")
        self.dpapi.reset_mock()
        chat.os.environ["DEEPSEEK_API_KEY"] = " " + KEY + " "
        self.assertEqual(chat.load_key(), KEY)
        self.dpapi.assert_not_called()
        with self.assertRaises(chat.ChatError):
            self.chat.prepare("你好", "")
        for body, key in (
            (self.body, ""),
            (self.body, "short"),
            (self.body, KEY + "\n"),
            (KEY.encode(), KEY),
            (b"x" * (chat.MAX_BODY + 1), KEY),
        ):
            with self.assertRaises(chat.ChatError):
                chat.request(body, key)
        self.https.assert_not_called()

    def test_one_https_post_and_bounded_reply(self):
        self.response.read.return_value = envelope({"reply": "  在呢。 ", "expression": "happy"})
        self.assertEqual(chat.request(self.body, KEY), chat.Reply("在呢。", "happy", 19))
        self.https.assert_called_once_with("api.deepseek.com", timeout=25)
        self.conn.request.assert_called_once_with(
            "POST",
            "/chat/completions",
            self.body,
            {"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
        )
        self.response.read.assert_called_once_with(65537)
        self.conn.close.assert_called_once()

    def test_optional_quote_and_replacement_survive_parsing(self):
        valid = {"reply": "好呀", "expression": "happy"}
        for extra, expected in (
            ({}, chat.Reply("好呀", "happy", 19)),
            ({"quote": "测试"}, chat.Reply("好呀", "happy", 19, "测试", 0)),
            ({"quote": "测试", "replace": 1}, chat.Reply("好呀", "happy", 19, "测试", 1)),
        ):
            with self.subTest(extra=extra):
                self.response.read.return_value = envelope({**valid, **extra})
                self.assertEqual(chat.request(self.body, KEY), expected)

    def test_bad_notes_leave_the_reply_and_old_memory_intact(self):
        self.chat.remember("喜欢爬山", chat.Reply("好", "calm", quote="喜欢爬山"))
        for quote, number in (
            ("", 1),
            ("不存在的原话", 1),
            ("花" * 161, 1),
            (None, 1),
            ([], 1),
            (KEY, 1),
            ("测试", True),
            ("测试", -1),
            ("测试", 1.0),
            ("测试", "1"),
        ):
            with self.subTest(quote=quote, number=number):
                self.response.read.return_value = envelope(
                    {"reply": "在呢", "expression": "listen", "quote": quote, "replace": number}
                )
                result = chat.request(self.body, KEY)
                self.assertEqual(
                    (result.text, result.expression, result.tokens), ("在呢", "listen", 19)
                )
                self.chat.remember("测试", result)
                self.assertEqual(self.chat.notes, {1: "喜欢爬山"})

    def assert_rejected_once(self):
        self.https.reset_mock()
        with self.assertRaises(chat.ChatError) as raised:
            chat.request(self.body, KEY)
        self.assertNotIn(KEY, str(raised.exception))
        self.https.assert_called_once()
        self.conn.request.assert_called_once()
        self.conn.close.assert_called_once()
        self.assertFalse(self.chat.pairs)

    def test_no_retry_no_redirect_no_raw_http_error(self):
        self.response.read.return_value = KEY.encode()
        for status in (302, 401, 402, 403, 429, 500, 503):
            with self.subTest(status=status):
                self.response.status = status
                self.assert_rejected_once()
                self.response.read.assert_not_called()

    def test_network_failure_is_safe_and_not_retried(self):
        for method, exc in (
            (self.conn.request, OSError(KEY)),
            (self.conn.getresponse, http.client.HTTPException(KEY)),
            (self.response.read, TimeoutError(KEY)),
        ):
            with self.subTest(exc=type(exc).__name__):
                method.side_effect = exc
                self.assert_rejected_once()
                method.side_effect = None

    def test_rejects_invalid_json_incomplete_content_and_unknown_actions(self):
        valid = {"reply": "你好", "expression": "listen"}
        failures = [
            b"not JSON",
            b"\xff",
            b'{"choices":[]}',
            b"x" * 65537,
            envelope(valid, finish="length"),
            envelope("plain text"),
            envelope("[]"),
            envelope('{"reply":"a","reply":"b","expression":"listen"}'),
            envelope('{"reply":"a","expression":"sleep","expression":"happy"}'),
            envelope(dict(valid, tool="exec")),
            envelope({"reply": "缺少字段"}),
            envelope(dict(valid, expression="calm\nEVE_DIAG")),
            envelope(dict(valid, expression=None)),
            envelope(dict(valid, expression=[])),
        ]
        failures += [
            envelope(dict(valid, reply=text))
            for text in (
                "",
                " ",
                42,
                None,
                "a\x00b",
                chr(0xDFFF),
                "x" * 1601,
                KEY,
                "sk-fakeeeeeeee",
            )
        ]
        for index, content in enumerate(failures):
            with self.subTest(case=index):
                self.response.read.return_value = content
                self.assert_rejected_once()
