"""Synthetic events only. No identity, storage, device or live clock."""

import unittest
from copy import deepcopy
from dataclasses import FrozenInstanceError

from life_engine.mind import Encounters, empty_habits
from life_engine.reflection import Insight, Reflection


class ReflectionTests(unittest.TestCase):
    def setUp(self):
        self.rows = empty_habits()
        self.state = {"habits": self.rows}
        self.mind = Reflection()

    def test_saved_habits_can_seed_a_stable_read_only_idea(self):
        self.rows["touch"] = ["hold"] + ["play"] * 7
        before = deepcopy(self.state)
        first = self.mind.review(self.state, 0)
        self.assertIsInstance(first, Insight)
        self.assertEqual(first.key, "touch→play")
        self.assertIn("轻摸", first.summary)
        self.assertIn("转动", first.summary)
        self.assertIn("8 次", first.evidence)
        self.assertIn("7 次", first.evidence)
        self.assertTrue(first.question.endswith("？"))
        self.assertEqual(first.expression, "curious")
        with self.assertRaises(FrozenInstanceError):
            first.key = "changed"
        for n in range(1, 51):
            self.assertEqual(self.mind.review(self.state, n * 5), first)
        self.assertEqual(self.state, before)
        self.assertEqual(self.mind.feedback, "")

    def test_abstains_on_sparse_conflicting_and_call_only_evidence(self):
        for row in (
            [],
            ["play"] * 2,
            ["hold", "play"] * 4,
            ["play"] * 5 + ["hold"] * 3,
            ["play"] * 7 + ["hold"],
        ):
            self.rows["touch"] = row
            self.assertIsNone(self.mind.review(self.state, 0))
        self.rows["call"] = ["call"] * 8
        self.rows["call>call"] = ["call"] * 7
        self.assertIsNone(self.mind.review(self.state, 1))
        self.rows["call"] = ["hold"] * 4
        insight = self.mind.review(self.state, 2)
        self.assertEqual(insight.key, "call→hold")
        self.assertIn("文字消息", insight.evidence)

    def test_no_hindsight_and_no_validation_from_idle_or_internal_actions(self):
        self.rows["touch"] = ["play"] * 4
        self.mind.observe("touch", 0)
        self.mind.review(self.state, 1)
        self.mind.observe("play", 2)
        self.assertFalse(self.mind.feedback)
        self.mind.observe("touch", 3)
        for event in ("pulsing", "listening", None, "我的回答"):
            with self.assertRaises(ValueError):
                self.mind.observe(event, 4)
        self.mind.review(self.state, 8)
        self.assertFalse(self.mind.feedback)
        self.mind.observe("play", 13)
        self.assertIn("猜对", self.mind.feedback)

    def test_silence_and_unrelated_gestures_are_not_failures(self):
        self.rows["touch"] = ["play"] * 5
        idea = self.mind.review(self.state, 0)
        self.mind.observe("hold", 1)
        self.mind.observe("play", 2)
        self.mind.observe("touch", 3)
        self.assertEqual(idea, self.mind.review(self.state, 8))
        self.mind.observe("hold", 13.01)
        self.assertEqual(self.mind.feedback, "")
        self.assertEqual(idea, self.mind.review(self.state, 15))

    def test_second_order_requires_both_cues_in_order_and_each_gap_in_window(self):
        self.rows["touch"] = ["hold", "play"] * 4
        self.rows["hold>touch"] = ["play"] * 4
        idea = self.mind.review(self.state, 0)
        self.assertEqual(idea.key, "hold>touch→play")
        self.mind.observe("touch", 1)
        self.mind.observe("play", 2)
        self.mind.observe("hold", 3)
        self.mind.observe("touch", 14)
        self.mind.observe("play", 15)
        self.assertEqual(self.mind.feedback, "")
        self.mind.observe("hold", 20)
        self.mind.observe("touch", 30)
        self.mind.observe("play", 40)
        self.assertIn("猜对", self.mind.feedback)

    def test_conflicting_context_prevents_unqualified_guess(self):
        self.rows["touch"] = ["play"] * 8
        self.rows["hold>touch"] = ["play", "hold"] * 3
        self.assertEqual(self.mind.review(self.state, 0).key, "touch→play")
        self.mind.observe("hold", 1)
        self.mind.observe("touch", 2)
        self.mind.observe("hold", 3)
        self.assertEqual(self.mind.feedback, "")

    def test_immediate_withdrawal_even_with_unchanged_snapshot(self):
        self.rows["touch"] = ["play"] * 8
        idea = self.mind.review(self.state, 0)
        self.mind.observe("touch", 1)
        self.mind.observe("hold", 2)
        self.assertIn("猜错", self.mind.feedback)
        self.assertIn("长摸", self.mind.feedback)
        for now in (5, 10, 15, 20):
            self.assertIsNone(self.mind.review(self.state, now))
        self.mind.observe("touch", 21)
        self.mind.observe("play", 22)
        self.assertEqual(self.mind.review(self.state, 25).key, idea.key)
        # The pair restored eligibility but did not test a pre-existing prediction.
        self.assertIn("猜错", self.mind.feedback)

    def test_real_encounters_can_reverse_a_proposal_without_extra_samples(self):
        stream = Encounters()
        for i in range(16):
            now = 20 * i
            outcome = "play" if i < 8 else "hold"
            for event, when in (("touch", now), (outcome, now + 1)):
                stream.observe(self.state, event, when)
                self.mind.observe(event, when)
            idea = self.mind.review(self.state, now + 5)
            if i == 7:
                self.assertEqual(idea.key, "touch→play")
            if i == 8:
                self.assertIsNone(idea)
                self.assertIn("猜错", self.mind.feedback)
        self.assertEqual(idea.key, "touch→hold")
        self.assertIn("猜对", self.mind.feedback)
        self.assertEqual(self.rows["touch"], ["hold"] * 8)
        self.assertEqual(sum(map(len, self.rows.values())), 8)
