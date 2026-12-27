"""Synthetic behavior, corruption and intervention tests. No files or wall clock."""

import json
import unittest
from copy import deepcopy
from random import Random

from life_engine.growth import LABELS, act, new_profile, suggest, validate, view
from life_engine.growth_trial import run, trial


class GrowthTests(unittest.TestCase):
    def setUp(self):
        self.p = new_profile()

    def test_cold_start_and_observation_never_masquerade_as_experience(self):
        original = deepcopy(self.p)
        self.assertEqual(set(LABELS), {"story", "discover", "care", "play"})
        v = view(self.p)
        self.assertEqual(v["scores"], dict.fromkeys(LABELS, 50))
        self.assertFalse(v["journal"])
        self.assertIsNone(v["goal_path"])
        self.assertIsNone(v["last"])
        self.assertEqual(v["completed"], 0)
        self.assertIn("还没有", v["reason"])
        v["muted"].append("care")
        v["scores"]["story"] = 100
        for _ in range(40):
            self.assertFalse(act(self.p, "call"))
            self.assertEqual(suggest(self.p, {"energy": 95, "curiosity": 10}), "play")
            self.assertEqual(suggest(self.p, {"energy": 65, "curiosity": 100}), "discover")
            self.assertEqual(suggest(self.p, {"energy": 25, "curiosity": 80}), "care")
            self.assertIsNone(suggest(self.p, {"energy": 24.99}))
        self.assertEqual(self.p, original)
        self.assertEqual(new_profile(), original)

    def test_body_cues_are_bounded_weak_signals_not_completed_steps_or_ratings(self):
        for _ in range(20):
            act(self.p, "play")
        self.assertGreater(view(self.p)["scores"]["play"], 50)
        self.assertLess(view(self.p)["scores"]["play"], 60)
        self.assertFalse(act(self.p, "like", path="play"))
        for _ in range(4):
            act(self.p, "touch")
            act(self.p, "hold")
        v = view(self.p)
        self.assertEqual(v["scores"]["play"], 50)
        self.assertGreater(v["scores"]["care"], 50)
        self.assertEqual(v["completed"], 0)
        self.assertIsNone(v["last"])
        self.assertEqual(v["steps"], dict.fromkeys(LABELS, 0))
        self.assertIn("长摸 4 次", v["reason"])

    def test_switch_restart_resume_and_complete_independent_rounds(self):
        for path in ("story", "story", "care"):
            act(self.p, "choose", path=path)
        previous = view(self.p)
        self.assertEqual(previous["goal_path"], "care")
        self.assertEqual(previous["steps"]["story"], 2)
        restored = json.loads(json.dumps(self.p))
        validate(restored)
        self.assertEqual(view(restored), previous)
        act(restored, "choose", path="care")
        self.assertEqual(suggest(restored, {"energy": 60, "curiosity": 50}), "care")
        act(restored, "choose", path="care")
        v = view(restored)
        self.assertEqual((v["goal_path"], v["progress"]), ("story", 2))
        self.assertEqual(v["steps"]["care"], 0)
        self.assertEqual(v["rounds"]["care"], 1)
        self.assertEqual(v["completed"], 1)
        self.assertIn("静静陪伴", v["journal"][0])
        self.assertIn("完成第 1 轮", v["journal"][0])
        act(restored, "choose", path="story")
        self.assertEqual(view(restored)["completed"], 2)
        self.assertIsNone(view(restored)["goal_path"])

    def test_feedback_attaches_only_once_to_latest_activity(self):
        self.assertFalse(act(self.p, "like", path="care"))
        act(self.p, "choose", path="care")
        act(self.p, "choose", path="story")
        act(self.p, "hold")
        before = deepcopy(self.p)
        self.assertFalse(act(self.p, "dislike", path="care"))
        self.assertEqual(self.p, before)
        self.assertEqual(view(self.p)["last"], "story")
        self.assertTrue(act(self.p, "like", path="story"))
        self.assertGreater(view(self.p)["scores"]["story"], view(before)["scores"]["story"])
        self.assertIn("喜欢", view(self.p)["journal"][0])
        rated = deepcopy(self.p)
        self.assertFalse(act(self.p, "like", path="story"))
        self.assertFalse(act(self.p, "dislike", path="story"))
        self.assertEqual(self.p, rated)
        self.assertIsNone(view(self.p)["last"])

    def test_dislike_outweighs_prior_approval_and_unmute_is_not_consent(self):
        for _ in range(7):
            act(self.p, "choose", path="play")
            act(self.p, "like", path="play")
        act(self.p, "choose", path="play")
        act(self.p, "dislike", path="play")
        self.assertGreater(view(self.p)["scores"]["play"], 50)
        self.assertIsNone(view(self.p)["goal_path"])
        self.assertIn("不喜欢", view(self.p)["reason"])
        for path in LABELS:
            self.assertTrue(act(self.p, "mute", path=path))
            self.assertFalse(act(self.p, "mute", path=path))
        act(self.p, "unmute", path="play")
        self.assertFalse(act(self.p, "unmute", path="play"))
        self.assertIsNone(suggest(self.p, {"energy": 100}))
        act(self.p, "choose", path="play")
        self.assertIsNone(suggest(self.p, {"energy": 44.9}))
        self.assertEqual(suggest(self.p, {"energy": 45}), "play")
        act(self.p, "mute", path="play")
        act(self.p, "choose", path="play")
        self.assertIsNone(suggest(self.p, {"energy": 100}))
        self.assertEqual(view(self.p)["steps"]["play"], 1)

    def test_high_interest_is_not_an_endless_loop(self):
        for _ in range(9):
            act(self.p, "choose", path="discover")
            act(self.p, "like", path="discover")
        next_path = suggest(self.p, {"energy": 80, "curiosity": 100})
        self.assertIn(next_path, {"story", "care", "play"})
        act(self.p, "choose", path=next_path)
        self.assertEqual(suggest(self.p, {"energy": 80, "curiosity": 100}), "discover")

    def test_bad_events_are_atomic(self):
        for event, path in (
            ("choose", None),
            ("like", "invalid"),
            ("dislike", []),
            ("play", "play"),
            ("call", "care"),
            ("silence", None),
            ("model_suggestion", "story"),
            (None, "story"),
        ):
            with self.subTest(event=event, path=path), self.assertRaises(ValueError):
                act(self.p, event, path=path)
            self.assertEqual(self.p, new_profile())

    def test_rejects_non_json_types_extra_text_and_impossible_histories(self):
        act(self.p, "choose", path="story")
        bad = [
            None,
            [],
            {},
            dict(self.p, text="私人原话"),
            dict(self.p, paths=[]),
            dict(self.p, paths={"care": {}}),
            dict(self.p, muted=["play", "play"]),
            dict(self.p, muted=["unknown"]),
            dict(self.p, gestures=["call"]),
            dict(self.p, gestures=["touch"] * 9),
            dict(self.p, gestures=[{}]),
            dict(self.p, recent=[]),
            dict(self.p, recent=["unknown"]),
            dict(self.p, recent=["play"]),
            dict(self.p, recent=["story"] * 2),
        ]
        for changes in (
            {"count": True},
            {"count": 1.0},
            {"count": -1},
            {"count": 2**64},
            {"ratings": []},
            {"ratings": [True]},
            {"ratings": [1.0]},
            {"ratings": [float("nan")]},
            {"ratings": [2]},
            {"ratings": "1"},
            {"ratings": [[0]]},
            {"text": "自由文本"},
        ):
            candidate = deepcopy(self.p)
            candidate["paths"]["story"].update(changes)
            bad.append(candidate)
        for profile in bad:
            with self.subTest(profile=profile), self.assertRaises(ValueError):
                validate(profile)

    def test_long_random_history_stays_bounded_and_consistent(self):
        rng = Random(871)
        counts = dict.fromkeys(LABELS, 0)
        for _ in range(1000):
            path = rng.choice(list(LABELS))
            act(self.p, rng.choice(("touch", "hold", "play", "call")))
            act(self.p, "choose", path=path)
            counts[path] += 1
            if rng.random() < 0.8:
                act(self.p, rng.choice(("like", "dislike")), path=path)
            v = view(self.p)
            self.assertLessEqual(len(v["journal"]), 8)
            self.assertTrue(all(0 <= s <= 100 for s in v["scores"].values()))
            self.assertEqual(v["completed"], sum(n // 3 for n in counts.values()))
        self.assertLess(len(json.dumps(self.p)), 750)
        self.assertEqual(view(json.loads(json.dumps(self.p))), v)


class GrowthTrialTests(unittest.TestCase):
    def test_matched_intervention_after_washout_reset_and_reversal(self):
        result = run()
        self.assertEqual(result["common_steps_without_feedback"], 12)
        self.assertGreater(result["trained_pct"], result["control_pct"])
        self.assertGreater(result["control_pct"], result["opposite_pct"])
        self.assertGreater(result["different_pct"], 50)
        for key in ("both_improved", "reset_matches", "reversal_matches"):
            self.assertEqual(result[key], result["seeds"])

    def test_randomization_is_reproducible_and_covers_every_direction(self):
        results = [trial(seed, probes=4) for seed in range(32)]
        self.assertEqual(results, [trial(seed, probes=4) for seed in range(32)])
        self.assertEqual({r["first"] for r in results}, set(LABELS))
        self.assertEqual({r["second"] for r in results}, set(LABELS))
        self.assertTrue(all(r["first"] != r["second"] for r in results))
        for seeds, probes in ((0, 1), (1, 0), (True, 1), (1, 1.5)):
            with self.assertRaises(ValueError):
                run(seeds, probes)
