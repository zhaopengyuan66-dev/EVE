"""Reviewed synthetic Chinese event examples plus consent and cancellation cases."""

import unittest
from datetime import date, timedelta

from life_engine.initiative import Agenda, Initiative, event_topic, suggestion
from life_engine.recall import parse

CASES = [
    ("明天下午我要去考普通话", "考试"),
    ("后天上午八点面试，记得帮我留意", "面试"),
    ("明天晚上七点有比赛，你能提醒我热身吗", ""),
    ("后天下午去剧场演出，别迟到", "演出"),
    ("明天上午九点答辩，地点在三号楼", "答辩"),
    ("后天搬家，东西还没打包完", "搬家"),
    ("明天一早出发去旅行", "旅行"),
    ("后天下午向客户汇报，稿子还没改完", "汇报"),
    ("明天开学报到，要带录取通知书", "开学"),
    ("明天我不去考试了", ""),
    ("后天的面试取消了", ""),
    ("我听说姐姐明天要比赛", ""),
    ("如果明天有空我就去演出", ""),
    ("明天参加答辩的是我同事", ""),
    ("明天上午面试，下午还有汇报", ""),
    ("明天要考试吗", ""),
    ("后天搬家的事家里还在定，不确定", ""),
    ("明天面试别来问我", ""),
    ("举个例子，明天可以考试", ""),
    ("妈妈说后天带我去旅行", ""),
    ("明天的比赛可能改期", ""),
    ("后天我打算汇报，但不一定能准备好", ""),
    ("明天开学，老师说不用去", ""),
    ("明天演出和后天比赛我都参加", ""),
]


class EventTests(unittest.TestCase):
    def test_relative_dates_are_not_permanent_facts(self):
        for text in ("明天有考试", "后天有考试", "我 后 天 有比赛"):
            self.assertIsNone(parse(-1, text))

    def test_only_cancel_if_the_target_is_clear(self):
        brain = Initiative(Agenda(), 0)
        day = date(2028, 2, 28)
        plan = suggestion("我明天有考试", day)
        brain.agenda.add(plan)
        for text in (
            "考试没取消",
            "如果考试取消了",
            "考试没结束了吧",
            "我没说考试取消了",
            "考试结束了吗",
            "考试那天的会议取消了",
            "取消比赛，考试照旧",
        ):
            brain.read(text, 1, day)
            self.assertEqual(brain.agenda.plans(), [plan])
        brain.read("我的考试已经取消了", 2, day)
        self.assertEqual(brain.agenda.plans(), [])

    def test_reviewed_examples(self):
        for text, expected in CASES:
            with self.subTest(text=text):
                self.assertEqual(event_topic(text), expected or None)

    def test_only_one_unambiguous_event(self):
        for text in (
            "明天有考试，后天去旅行",
            "我明天有考试，后天",
            "明天去面试，别问我",
            "明天上午我带妹妹去面试",
            "我明天要去看比赛",
            "我明天有考试，但不去了",
            "明天考完试了吗",
            "你明天比赛",
            "考试",
            None,
            "后天有考试" + " " * 180,
        ):
            self.assertIsNone(event_topic(text), text)
        day = date(2028, 2, 28)
        plan = suggestion("我 明 天有一场数学考试", day)
        self.assertEqual((plan.topic, plan.day), ("考试", day + timedelta(days=1)))
        self.assertEqual(suggestion("后 天 要 比 赛", day).day, day + timedelta(days=2))

    def test_do_not_follow_unconfirmed_interests_or_retractions(self):
        brain = Initiative(Agenda(), 0)
        today = date(2026, 1, 4)
        brain.read("我喜欢画画", 0, today)
        self.assertEqual(brain.topic, "画画")
        brain.read("撤回上一句", 1, today)
        self.assertIsNone(brain.topic)
        self.assertEqual(brain.read("晚安", 2, today), "")
        self.assertTrue(brain.quiet)
        brain.read("我明天有考试", 3, today)
        self.assertIsNone(brain.offer)
        brain.read("我回来了", 4, today)
        self.assertFalse(brain.quiet)
        brain.read("明天有考试", 5, today)
        self.assertIsNotNone(brain.offer)
        brain.read("先不要打扰我", 6, today)
        self.assertIsNone(brain.offer)
        self.assertTrue(brain.quiet)
        self.assertFalse(brain.agenda.plans())
