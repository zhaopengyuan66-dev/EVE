"""Exercise the idle policy with virtual clocks and synthetic observations."""

import unittest
from datetime import datetime, timedelta, timezone

from life_engine.initiative import Agenda, Initiative, Move, suggestion
from life_engine.storage import StorageError

EVENING = datetime(2027, 1, 1, 18, tzinfo=timezone(timedelta(hours=8)))
YESTERDAY = EVENING.date() - timedelta(days=1)
QUOTE = "明天我要去面试，地点在小熊大厦"


class MemoryVault:
    """A preapproved appointment, shared across simulated window restarts."""

    items = (QUOTE,)
    due = (EVENING.date(),)
    enabled = True
    last_spoken = None

    def __init__(self):
        self.writes = []

    def mark_spoken(self, when, **target):
        self.writes.append((when, target))
        self.last_spoken = when
        if target:
            self.due = (None,)


class InitiativePolicyTests(unittest.TestCase):
    def setUp(self):
        self.agenda = Agenda()
        self.brain = Initiative(self.agenda, start=0)
        self.state = {"energy": 80, "curiosity": 80, "habits": {}}

    def consider(self, seconds=60, when=EVENING, available=True):
        move = self.brain.consider(self.state, when, seconds, available=available)
        self.assertIsInstance(move, Move)
        return move

    def approve(self, quote=QUOTE):
        self.brain.read(quote, 0, YESTERDAY)
        offer = self.brain.offer
        self.assertIsNotNone(offer)
        self.assertTrue(self.agenda.add(offer))
        return offer

    def test_idle_invitation_needs_input_and_cannot_feed_itself(self):
        self.assertFalse(self.consider().question)
        self.brain.read("我最近很喜欢画画", 61, EVENING.date())
        self.assertFalse(self.consider(75).question)
        move = self.consider(76)
        self.assertIn("画画", move.question)
        self.assertTrue(self.brain.emit(move, EVENING))
        later = EVENING + timedelta(minutes=5)
        self.assertFalse(self.consider(376, later).question)
        self.brain.read("我喜欢画画", 377, later.date())
        self.assertFalse(self.consider(400, later).question)
        self.brain.read("我喜欢跑步", 401, later.date())
        self.assertIn("跑步", self.consider(420, later).question)

    def test_offer_is_not_consent_and_dates_cross_years(self):
        self.brain.read(QUOTE, 0, YESTERDAY)
        self.assertEqual(self.brain.offer.day, EVENING.date())
        self.assertEqual(self.agenda.plans(), [])
        self.assertFalse(self.consider().question)
        plan = suggestion("后天上午我要去参加比赛", YESTERDAY)
        self.assertEqual(plan.day, EVENING.date() + timedelta(days=1))

    def test_only_due_day_evening_or_following_day_while_awake(self):
        plan = self.approve()
        self.assertFalse(self.agenda.add(suggestion("明天我有面试", YESTERDAY)))
        for i, (offset, hour, minute, ask) in enumerate(
            [
                (-1, 20, 0, False),
                (0, 17, 59, False),
                (0, 18, 0, True),
                (0, 21, 59, True),
                (0, 22, 0, False),
                (1, 7, 59, False),
                (1, 8, 0, True),
                (1, 21, 59, True),
                (2, 8, 0, False),
            ]
        ):
            when = EVENING.replace(hour=hour, minute=minute) + timedelta(days=offset)
            with self.subTest(when=when):
                move = self.consider(60 + i, when)
                self.assertEqual(bool(move.question), ask)
                self.assertEqual(move.plan, plan if ask else None)
        self.assertIsNone(self.agenda.last)

    def test_disabled_quiet_low_energy_and_background_keep_appointment(self):
        plan = self.approve()
        self.agenda.enable(False)
        self.assertFalse(self.consider().question)
        self.brain.read("明天有考试", 61, EVENING.date())
        self.assertIsNone(self.brain.offer)
        self.agenda.enable(True)
        self.brain.read("让我静静", 62, EVENING.date())
        self.brain.observe("touch", 63)
        self.assertFalse(self.consider(90).question)
        self.brain.read("我回来啦", 91, EVENING.date())
        self.state["energy"] = 24
        self.assertFalse(self.consider(120).question)
        self.state["energy"] = 25
        self.assertFalse(self.consider(121, available=False).question)
        self.assertEqual(self.consider(122).plan, plan)
        self.assertIsNone(self.agenda.last)

    def test_due_has_priority_and_commit_is_once_across_restarts(self):
        vault = MemoryVault()
        self.brain = Initiative(Agenda(vault), start=0)
        self.brain.read("我喜欢摄影", 0, EVENING.date())
        self.assertFalse(self.consider(44).question)
        stale = self.consider(45)
        move = self.consider(46)
        self.assertIn("面试", move.question)
        self.assertNotIn("小熊大厦", move.title + move.reason + move.question)
        self.assertFalse(self.brain.emit(stale, EVENING))
        self.assertEqual(vault.writes, [])
        self.assertTrue(self.brain.emit(move, EVENING))
        self.assertFalse(self.brain.emit(move, EVENING))
        self.assertEqual(vault.writes, [(EVENING, {"index": 0, "expected": QUOTE})])
        self.assertEqual(vault.items, (QUOTE,))
        self.brain = Initiative(Agenda(vault), start=0)
        self.assertFalse(self.consider(60, EVENING + timedelta(minutes=1)).question)
        self.brain.read("我喜欢摄影", 61, EVENING.date())
        self.assertFalse(self.consider(1799, EVENING + timedelta(seconds=1799)).question)
        after = self.consider(1800, EVENING + timedelta(minutes=30))
        self.assertEqual(after.key, "摄影")
        self.assertTrue(after.question)
        self.assertIsNone(after.plan)

    def test_cancel_between_proposal_and_commit_cannot_write(self):
        plan = self.approve()
        move = self.consider()
        self.agenda.cancel(plan)
        with self.assertRaises(StorageError):
            self.brain.emit(move, EVENING)
        self.assertIsNone(self.agenda.last)

    def test_real_gestures_overrule_an_unspoken_prediction(self):
        self.state["habits"] = {"touch": ["play"] * 6}
        self.brain.observe("play", 0)
        move = self.consider()
        self.assertIn("转动", move.question)
        self.brain.observe("touch", 61)
        self.brain.observe("hold", 62)
        self.assertIn("猜错", self.brain.reflection.feedback)
        self.assertFalse(self.brain.emit(move, EVENING))
        self.assertIsNone(self.agenda.last)
        self.assertNotIn("转动", self.consider(90).question)
        self.assertEqual(self.state["habits"], {"touch": ["play"] * 6})

    def test_no_question_from_repeated_text_or_ambiguous_plans(self):
        self.state["habits"] = {"call": ["call"] * 8}
        for i, text in enumerate(
            (
                "你明天要面试吗？",
                "如果我明天考试",
                "朋友明天有考试",
                "明天考试取消了",
                "明天考试，后天比赛",
                "明天面试，别提",
                "我不喜欢画画",
                "我朋友喜欢摄影",
                "她说我明天去旅行",
            )
        ):
            with self.subTest(text=text):
                self.brain.read(text, i * 60, EVENING.date())
                self.assertIsNone(self.brain.offer)
                self.assertFalse(self.consider(i * 60 + 45).question)

    def test_other_people_and_hypotheticals_cannot_cancel_my_plan(self):
        plan = self.approve("明天我有考试")
        for i, text in enumerate(("如果考试取消了", "考试没取消", "朋友的考试取消了"), 1):
            self.brain.read(text, i, EVENING.date())
            self.assertEqual(self.agenda.plans(), [plan], text)
        self.brain.read("我的考试取消了", 4, EVENING.date())
        self.assertEqual(self.agenda.plans(), [])
