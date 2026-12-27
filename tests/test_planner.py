"""Verify the public text interface with synthetic inputs only."""

import re
import unittest
from random import Random

from life_engine.planner import EXAMPLE, Planner


def timeline(reply):
    return [
        (int(start), int(end), name)
        for start, end, name in re.findall(r"^(\d+)–(\d+) 分钟  ([\w-]+)", reply, re.MULTILINE)
    ]


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.p = Planner()
        self.send = self.p.respond

    def test_draft_round_trip_and_session_isolation(self):
        self.assertFalse(self.p.active)
        self.assertIn(EXAMPLE, self.send("我的计划"))
        first = self.send(EXAMPLE)
        self.assertTrue(self.p.active)
        self.assertEqual(timeline(first), [(0, 25, "复习"), (25, 45, "做题"), (45, 55, "订正")])
        self.assertIn("空余 5 分钟", first)
        self.assertIn("未排入「散步」", first)
        self.assertEqual(first, self.send("我的计划"))
        self.assertFalse(Planner().active)
        self.send("清空计划")
        self.assertFalse(self.p.active)
        self.assertIn("还没有计划", self.send("完成：复习"))

    def test_ordinary_messages_quotes_and_questions_never_execute(self):
        initial = self.send(EXAMPLE)
        for text in (
            None,
            "",
            "明天我有计划",
            "请告诉我「我的计划」的用法",
            "我说过，清空计划",
            "清空计划？",
            "‘清空计划’",
            "「完成：复习」",
            "若要跳过：复习",
            "他说计划：12分钟；睡觉 10",
        ):
            with self.subTest(text=text):
                self.assertIsNone(self.send(text))
                self.assertEqual(self.send("我的计划"), initial)

    def test_complete_uses_estimate_and_remaining_resets_instead_of_deducting(self):
        self.send(EXAMPLE)
        reply = self.send("完成: 复习")
        self.assertIn("还剩 35 分钟", reply)
        self.assertIn("已完成 · 复习", reply)
        self.assertEqual(timeline(reply), [(0, 20, "做题"), (20, 30, "订正")])
        self.assertEqual(timeline(self.send("还剩：15分钟")), [(0, 15, "散步")])
        self.assertEqual(timeline(self.send("还剩: 0")), [])
        self.assertIn("已按 0 分钟计算", self.send("完成：做题"))
        self.assertEqual(timeline(self.send("还剩：10分")), [(0, 10, "订正")])
        self.send("完成：订正")
        self.assertIn("全部完成", self.send("完成：散步"))

    def test_skipping_blocks_dependents_transitively_without_spending_time(self):
        self.send(EXAMPLE)
        reply = self.send("跳过：复习")
        self.assertIn("还剩 60 分钟", reply)
        self.assertIn("已跳过 · 复习", reply)
        self.assertEqual(reply.count("前置任务已跳过 · 复习"), 2)
        self.assertEqual(timeline(reply), [(0, 15, "散步")])
        self.assertIn("请先完成", self.send("完成：做题"))
        self.assertEqual(self.send("我的计划"), reply)

    def test_unknown_duplicate_or_conflicting_updates_are_atomic(self):
        self.send(EXAMPLE)
        self.send("完成：复习")
        expected = self.send("跳过：散步")
        for text in (
            "完成：复习",
            "跳过：复习",
            "跳过：散步",
            "完成：散步",
            "完成：不存在",
            "完成：做题；跳过：订正",
            "完成：",
            "还剩：-5分钟",
            "还剩：十",
            "还剩：1441",
        ):
            with self.subTest(text=text):
                self.assertIn("没有修改", self.send(text))
                self.assertEqual(self.send("我的计划"), expected)

    def test_shared_prerequisites_count_once_even_with_forward_references(self):
        reply = self.send(
            "计划: 30 分钟\r\n提交 5分 必做 依赖撰写+核对\r\n"
            "撰写 10分钟 依赖整理\n核对 8 依赖整理\n整理 7"
        )
        self.assertEqual(
            timeline(reply), [(0, 7, "整理"), (7, 17, "撰写"), (17, 25, "核对"), (25, 30, "提交")]
        )
        self.assertIn("还差 1 分钟", self.send("还剩：29分钟"))
        self.send("完成：整理")
        self.assertIn("共需 23 分钟", self.send("还剩：20"))

    def test_mandatory_shortfall_and_more_required_steps_win(self):
        reply = self.send("计划：25；长项 23 必做；甲 10 必做；乙 10 必做；丙 5 优先")
        self.assertEqual(timeline(reply), [(0, 10, "甲"), (10, 20, "乙"), (20, 25, "丙")])
        self.assertIn("共需 43 分钟，还差 18 分钟", reply)
        self.assertIn("未排入「长项」", reply)
        impossible = self.send("计划：20；发货 15 必做 依赖打包；打包 10")
        self.assertEqual(timeline(impossible), [(0, 10, "打包")])
        self.assertIn("共需 25 分钟，还差 5 分钟", impossible)
        self.assertIn("未排入「发货」", impossible)

    def test_priorities_outrank_quantity_then_shorter_and_earlier_win(self):
        self.assertEqual(timeline(self.send("计划:10;a 5;b 5;c 10 优先")), [(0, 10, "c")])
        self.assertEqual(timeline(self.send("计划:10;a 10 必做;b 5 优先;c 5 优先")), [(0, 10, "a")])
        self.assertEqual(timeline(self.send("计划:10;a 10;b 7;c 7")), [(0, 7, "b")])
        self.assertEqual(timeline(self.send("计划:10;a 8;b 5;c 5")), [(0, 5, "b"), (5, 10, "c")])

    def test_bad_replacement_never_discards_the_previous_plan(self):
        before = self.send(EXAMPLE)
        for text in (
            "计划：",
            "计划：10；",
            "计划：20；写作 0",
            "计划：20；冥想 1.5",
            "计划：20；开会 1441",
            "计划：-1；开会 1",
            "计划：10；甲 3；甲 5",
            "计划：10；甲 3 必做 优先",
            "计划：10；甲 3 优先 优先",
            "计划：10；甲 3 依赖乙",
            "计划：10；甲 3 依赖甲",
            "计划：10；甲 3 依赖乙；乙 2 依赖丙；丙 5 依赖甲",
            "计划：10；甲 3 依赖乙+乙；乙 1",
            "计划：10；甲 3 依赖乙 依赖丙；乙 1；丙 1",
            "计划：10；甲 3 依赖；乙 1",
            "计划：10；甲 3 依赖+乙；乙 1",
            "计划：10；甲 3 大概",
            "计划：10；「甲」 2",
            "计划：10；甲 1；；乙 2",
            "计划：10；" + "甲" * 17 + " 3",
            "计划：10；" + "甲" * 800,
            "计划：120；" + "；".join(f"任务{n} 5" for n in range(13)),
        ):
            with self.subTest(text=text[:50]):
                self.assertIn("没有修改", self.send(text))
                self.assertEqual(self.send("我的计划"), before)
        self.assertEqual(timeline(self.send("计划:1440;全天 1440")), [(0, 1440, "全天")])

    def test_largest_supported_graph(self):
        rows = [f"环节{i} 10" + (f" 依赖环节{i - 1}" if i else "") for i in range(12)]
        self.assertEqual(len(timeline(self.send("计划：120；" + "；".join(rows)))), 12)

    def test_random_dags_against_independent_bitmask_oracle(self):
        # Check the rendered timeline. The baseline checks direct edges and
        # encodes priorities as a single integer for up to eight tasks.
        for seed in range(48):
            rng = Random(seed)
            n = rng.randint(3, 8)
            budget = rng.randint(0, 45)
            costs = [rng.randint(1, 15) for _ in range(n)]
            ranks = [rng.randrange(3) for _ in range(n)]
            deps = [{j for j in range(i) if rng.random() < 0.3} for i in range(n)]
            rows = []
            for i in range(n):
                row = f"t{i} {costs[i]}" + ("", " 优先", " 必做")[ranks[i]]
                if deps[i]:
                    row += " 依赖" + "+".join(f"t{j}" for j in sorted(deps[i]))
                rows.append(row)
            reply = self.send(f"计划：{budget}；" + "；".join(rows))
            taken, clock = set(), 0
            for start, end, name in timeline(reply):
                i = int(name[1:])
                self.assertNotIn(i, taken)
                self.assertTrue(deps[i] <= taken)
                self.assertEqual(start, clock)
                self.assertEqual(end - start, costs[i])
                taken.add(i)
                clock = end
            self.assertLessEqual(clock, budget)

            def utility(indices, ranks=ranks, costs=costs):
                return sum((1, 11, 101)[ranks[i]] * 100 - costs[i] for i in indices)

            best = 0
            for mask in range(1 << n):
                group = {i for i in range(n) if mask & (1 << i)}
                if sum(costs[i] for i in group) <= budget and all(deps[i] <= group for i in group):
                    best = max(best, utility(group))
            self.assertEqual(utility(taken), best, f"seed={seed}")
