"""Retrieval tests start with real utterances, not pre-tagged facts."""

import json
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from life_engine import recall
from life_engine.conversation import Conversation, Reply

KEY = "fake_for_offline_testing_only"
ACK = Reply("嗯。", "calm")


def online_with(*saved):
    return Conversation(SimpleNamespace(keepsakes=SimpleNamespace(items=saved), prediction=None))


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))

    def test_unrelated_preferences_are_not_a_reason_to_send_a_private_note(self):
        c = online_with("我喜欢在落叶街散步")
        for question in ("我喜欢画画", "我最喜欢喝什么？", "我喜欢什么颜色？"):
            self.assertNotIn("落叶街", c.prepare(question, KEY).decode())

    def test_direct_correction_after_conflicting_evidence(self):
        c = Conversation()
        for message in ("我的车停在西门", "我的车停在东门"):
            c.remember(message, ACK)
        self.assertEqual(c.resolve("车在哪？").text, recall.CONFLICT)
        c.remember("车在哪？", Reply("请确认", "curious"))
        c.remember("更正，我的车停在南门", ACK)
        self.assertEqual([r.number for r in c._retrieve("我的车停在哪？").rows], [4])

    def test_reviewed_fixtures(self):
        # Two proposed 'clarify' labels only provided a name, no relevant fact.
        cases = (
            (["我姐姐叫小满"], "我姐姐小满喜欢什么", "unknown"),
            (["我同学也叫小满"], "小满今天来吗", "unknown"),
            (["我姐姐叫小满", "我同学也叫小满"], "我同学小满的爱好是什么", "unknown"),
            (["我的秘密基地叫树屋"], "我的秘密基地叫什么", 1),
            (["我的猫以前叫咪咪", "现在改叫团子"], "我的猫叫什么", 2),
            (["假如我明天去海边"], "我明天去哪", "unknown"),
            (["我不喜欢香菜"], "我喜欢吃香菜吗", 1),
            (["我妈妈喜欢喝茶"], "我喜欢喝什么", "unknown"),
            (["我的车停在地下车库", "我的车停在公司门口"], "我的车停在哪", "conflict"),
            (["我平时不吃辣", "只限今晚吃点辣"], "我今晚吃辣吗", 2),
            (["今天天气不错"], "我最好的朋友是谁", "unknown"),
            (["暗号是星星", "我出门了"], "我的暗号是什么", 1),
        )
        for statements, question, expected in cases:
            with self.subTest(question=question):
                chat = Conversation()
                for fact in statements:
                    chat.remember(fact, ACK)
                for _ in range(121):
                    chat.remember("继续接龙", ACK)
                result = chat._retrieve(question)
                if expected == "unknown":
                    self.assertEqual(result.answer, recall.MISSING)
                    self.assertFalse(result.rows)
                elif expected == "conflict":
                    self.assertEqual(result.answer, recall.CONFLICT)
                else:
                    self.assertEqual([r.number for r in result.rows], [expected])
                    self.assertIn(statements[expected - 1], chat.references[0])

    def test_role_disambiguation_survives_bad_model_suggestion_and_short_followup(self):
        c = Conversation()
        c.remember("我姐姐小满喜欢饺子", Reply("好", "happy", quote="小满喜欢饺子"))
        c.remember("我同学小满喜欢汤圆", Reply("哦", "calm", quote="小满喜欢汤圆", replace=1))
        self.assertEqual(len(c.notes), 2)
        prompt = "小满喜欢吃什么？"
        clarification = c.resolve(prompt)
        self.assertIn("姐姐", clarification.text)
        self.assertIn("同学", clarification.text)
        self.assertNotIn("汤圆", clarification.text)
        c.remember(prompt, clarification)
        follow = c.resolve("姐姐呀")
        self.assertIn("饺子", follow.text)
        self.assertNotIn("汤圆", follow.text)
        c.remember("姐姐呀", follow)
        body = c.prepare("我同学小满喜欢吃什么？", KEY).decode()
        self.assertNotIn("饺子", body)
        self.assertIn("汤圆", body)

    def test_negation_and_hypothesis_are_not_positive_claims(self):
        c = Conversation()
        c.remember("如果我有猫我就叫它豆包", Reply("好", "calm", quote="叫它豆包"))
        c.remember("我没说过我怕黑", Reply("好", "calm", quote="我怕黑"))
        c.remember("嗯", Reply("你最喜欢冬天", "happy", quote="冬天"))
        self.assertFalse(c.recall.rows)
        c.remember("我不喜欢香菜", Reply("好呀", "happy", quote="喜欢香菜"))
        self.assertIn("我不喜欢香菜", c.prepare("我喜欢香菜吗？", KEY).decode())
        self.assertEqual(c.notes[4], "我不喜欢香菜")

    def test_local_selection_minimizes_keepsakes_and_history(self):
        c = online_with("秘密基地叫风车", "我的暗号叫小叶子", "小猫叫米粒", "姐姐喜欢饺子")
        body = c.prepare("秘密基地叫什么？", KEY).decode()
        self.assertIn("风车", body)
        self.assertIn("长期记忆", c.references[0])
        c.remember("秘密基地叫什么？", Reply("风车", "happy"))
        body += c.prepare("给我说个笑话", KEY).decode()
        for secret in ("米粒", "小叶子", "饺子"):
            self.assertNotIn(secret, body)
        self.assertEqual(body.count("风车"), 1)
        self.assertFalse(c.references)
        self.assertIn("米粒", c.local("我的小猫叫什么？").text)

    def test_single_use_exception_and_midnight(self):
        c = Conversation()
        c.remember("我平时不吃辣", ACK)
        c.remember("只限今晚吃点辣", ACK)
        self.assertEqual(c._retrieve("平时我吃辣吗？").rows[0].number, 1)
        self.assertEqual(c._retrieve("今晚我吃辣吗？").rows[0].number, 2)
        with patch.object(recall, "date") as clock:
            clock.today.return_value = date.today() + timedelta(days=1)
            self.assertEqual(c._retrieve("我今晚吃辣吗？").rows[0].number, 1)

    def test_withdrawing_correction_does_not_restore_old_version(self):
        c = Conversation()
        c.remember("我们把山谷叫做月牙湾", Reply("好", "calm", quote="山谷叫做月牙湾"))
        c.remember(
            "改口了，山谷现在叫落星坡", Reply("月牙湾改成落星坡", "happy", quote="山谷现在叫落星坡")
        )
        question = "撤回上一句"
        reply = c.resolve(question)
        c.remember(question, reply)
        for prompt in ("山谷叫什么？", "继续", "还记得吗？"):
            request = c.prepare(prompt, KEY).decode()
            self.assertNotIn("月牙湾", request)
            self.assertNotIn("落星坡", request)
        self.assertEqual(c.resolve("山谷叫什么？").text, recall.MISSING)

    def test_dynamic_context_budget_and_user_only_evidence(self):
        c = Conversation()
        for n in range(30):
            c.remember("玩游戏" + str(n), ACK)
        ordinary = json.loads(c.prepare("一起散散步吧", KEY))["messages"]
        self.assertEqual(len(ordinary), 10)
        self.assertEqual(len(json.loads(c.prepare("继续", KEY))["messages"]), 42)
        self.assertEqual(recall.rank("我喜欢什么颜色", "我喜欢春天"), 0)
        self.assertGreater(recall.rank("基地叫什么", "秘密基地叫蓝湖"), 0)
        self.assertGreater(recall.rank("山谷的暗号", "山谷的代号是风"), 0)

    def test_withdrawal_does_not_mutate_cross_session_storage(self):
        c = online_with("基地叫小石桥")
        c.remember("我们把基地改名为涟漪", Reply("好", "happy", quote="把基地改名为涟漪"))
        self.assertIn("涟漪", c.prepare("基地叫什么？", KEY).decode())
        self.assertNotIn("小石桥", c.prepare("基地叫什么？", KEY).decode())
        self.assertEqual(c.life.keepsakes.items, ("基地叫小石桥",))
