"""A bounded, in-memory planner. One Planner instance per chat session.

Use EXAMPLE as an editable draft. No implicit timekeeping: completion deducts
the estimate, and an explicit remaining budget overrides it. Never infer tasks
from prose or execute a command quoted inside another message.
"""

import re
from dataclasses import dataclass, replace
from itertools import combinations

EXAMPLE = "计划：60分钟；复习 25 必做；做题 20 优先 依赖复习；订正 10 依赖做题；散步 15"
_COMMAND = re.compile(r"^(计划|完成|还剩|跳过)[ \t]*[：:]")
_NAME = re.compile(r"\w[\w-]{0,15}")
_RANKS = ("", "优先", "必做")
_LIMIT = 12  # At most 4096 subsets, including the empty set.


@dataclass(frozen=True)
class _Task:
    name: str
    minutes: int
    rank: int
    needs: tuple[str, ...]


def _minutes(value, *, budget=False):
    minimum = 0 if budget else 1
    match = re.fullmatch(r"([0-9]{1,4})[ \t]*(?:分钟|分)?", value)
    if not match or not minimum <= int(match[1]) <= 1440:
        what = "剩余时间" if budget else "每项用时"
        raise ValueError(f"{what}请用 {minimum} 到 1440 的整数表示，单位是分钟。")
    return int(match[1])


def _task(line):
    parts = line.split()
    if len(parts) < 2:
        raise ValueError("任务名和分钟数之间留一个空格，例如「复习 25 必做」。")
    name, length, *tags = parts
    if not _NAME.fullmatch(name) or name in ("优先", "必做", "依赖"):
        raise ValueError("任务名限 1 到 16 个字，可用文字、数字、下划线或内嵌短横线。")
    rank, needs = 0, ()
    for tag in tags:
        if tag in _RANKS:
            if rank:
                raise ValueError("每项只能标一次「优先」或「必做」，也可以都不标。")
            rank = _RANKS.index(tag)
        elif tag.startswith("依赖"):
            if needs:
                raise ValueError("请把前置任务合写为「依赖甲+乙」。")
            needs = tuple(tag[2:].split("+"))
            if not all(_NAME.fullmatch(dep) for dep in needs):
                raise ValueError("依赖后请写任务名，多个名字用加号连接。")
            if len(set(needs)) != len(needs):
                raise ValueError("同一项的前置任务不能重复。")
        else:
            raise ValueError("用空格分开任务名、分钟数和标记，例如「做题 20 优先 依赖复习」。")
    return _Task(name, _minutes(length), rank, needs)


def _closure(tasks):
    """Each inclusive dependency set counts a shared prerequisite exactly once."""
    result, visiting = {}, set()

    def visit(name):
        if name in visiting:
            raise ValueError(f"「{name}」有循环依赖，请检查先后关系。")
        if name not in tasks:
            raise ValueError(f"找不到前置任务「{name}」，请补上任务和时长。")
        if name not in result:
            visiting.add(name)
            result[name] = frozenset([name]).union(*(visit(dep) for dep in tasks[name].needs))
            visiting.remove(name)
        return result[name]

    for name in tasks:
        visit(name)
    return result


@dataclass(frozen=True)
class _Plan:
    left: int
    tasks: dict[str, _Task]
    requires: dict[str, frozenset[str]]
    done: frozenset[str] = frozenset()
    skipped: frozenset[str] = frozenset()

    @classmethod
    def parse(cls, text):
        budget, *rows = [part.strip() for part in re.split(r"[；;\n]", text)]
        if not rows or not all(rows):
            raise ValueError("请先写总分钟数，再用分号或换行分隔各项。\n例子\n" + EXAMPLE)
        if len(rows) > _LIMIT:
            raise ValueError(f"一次最多排 {_LIMIT} 项，请分成几个小计划。")
        left = _minutes(budget, budget=True)
        tasks = {}
        for line in rows:
            task = _task(line)
            if task.name in tasks:
                raise ValueError(f"「{task.name}」出现了两次，请给每项不同的名字。")
            tasks[task.name] = task
        return cls(left, tasks, _closure(tasks))

    def change(self, command, value):
        if command == "还剩":
            return replace(self, left=_minutes(value, budget=True))
        if value not in self.tasks:
            raise ValueError("计划里没有这个任务。请用「我的计划」核对完整名称。")
        if value in self.done or value in self.skipped:
            raise ValueError("这项已经完成或跳过了，不能重复处理。")
        if command == "跳过":
            return replace(self, skipped=self.skipped | {value})
        missing = [dep for dep in self.tasks[value].needs if dep not in self.done]
        if missing:
            raise ValueError(f"请先完成前置任务「{'、'.join(missing)}」。")
        left = max(0, self.left - self.tasks[value].minutes)
        return replace(self, done=self.done | {value}, left=left)

    def _duration(self, names):
        return sum(self.tasks[name].minutes for name in names)

    def _best(self, candidates):
        # Exact lexicographic objective. combinations preserves original order
        # for ties. The empty set remains a safe answer for impossible budgets.
        best, score = (), (0, 0, 0, 0)
        for n in range(1, len(candidates) + 1):
            for group in combinations(candidates, n):
                cost = self._duration(group)
                if cost > self.left:
                    continue
                available = self.done.union(group)
                if any(not self.requires[name] <= available for name in group):
                    continue
                ranks = [self.tasks[name].rank for name in group]
                value = (ranks.count(2), ranks.count(1), n, -cost)
                if value > score:
                    best, score = group, value
        return best

    def _order(self, chosen):
        ordered = []

        def add(name):
            if name not in self.done and name not in ordered:
                for dep in self.tasks[name].needs:
                    add(dep)
                ordered.append(name)

        for name in sorted(chosen, key=lambda name: -self.tasks[name].rank):
            add(name)
        return ordered

    def describe(self):
        pending = [k for k in self.tasks if k not in self.done and k not in self.skipped]
        candidates = [k for k in pending if self.requires[k].isdisjoint(self.skipped)]
        chosen = self._best(candidates)
        cost = self._duration(chosen)
        lines = [f"还剩 {self.left} 分钟，排入 {cost} 分钟，空余 {self.left - cost} 分钟。"]
        for label, group in (("已完成", self.done), ("已跳过", self.skipped)):
            if group:
                lines.append(label + " · " + "、".join(k for k in self.tasks if k in group))
        if not pending:
            lines.append("这份计划已经全部完成啦。" if not self.skipped else "没有待排的任务了。")
            return "\n".join(lines)
        required = set()
        for k in candidates:
            if self.tasks[k].rank == 2:
                required.update(self.requires[k])
        minimum = self._duration(required - self.done)
        if minimum > self.left:
            lines.append(
                f"可做的必做项和前置任务共需 {minimum} 分钟，还差 {minimum - self.left} 分钟。"
            )
        if chosen:
            lines.append("从现在起，按这个顺序来。")
        start = 0
        for name in self._order(chosen):
            task = self.tasks[name]
            tag = f"（{_RANKS[task.rank]}）" if task.rank else ""
            lines.append(f"{start}–{start + task.minutes} 分钟  {name}{tag}")
            start += task.minutes
        for name in pending:
            if name in chosen:
                continue
            blocked = self.requires[name] & self.skipped
            if blocked:
                why = "前置任务已跳过 · " + "、".join(k for k in self.tasks if k in blocked)
            else:
                extra = self.requires[name].difference(self.done, chosen)
                needed = self._duration(extra)
                prefix = "连同未排的前置任务，" if len(extra) > 1 else ""
                why = f"{prefix}需 {needed} 分钟，空余时间还差 {needed - (self.left - cost)} 分钟"
            lines.append(f"未排入「{name}」 · {why}")
        if len(candidates) > len(chosen):
            lines.append("依次尽量多排必做项、优先项、总项数，再选更省时的组合。")
        if chosen:
            lines.append("用「完成：任务名」按估时扣减，用「还剩：20分钟」校正。")
        return "\n".join(lines)


class Planner:
    def __init__(self):
        self._plan = None

    @property
    def active(self):
        return self._plan is not None

    def respond(self, text):
        """Consume explicit commands only. Parse fully before replacing the old plan."""
        if not isinstance(text, str):
            return None
        text = text.strip()
        if text == "清空计划":
            self._plan = None
            return "这次聊天里的计划已清空。"
        if text == "我的计划":
            return self._plan.describe() if self.active else "还没有计划，可以这样写。\n" + EXAMPLE
        command = _COMMAND.match(text)
        if not command:
            return None
        if len(text) > 800:
            return "计划指令最多 800 字，本次没有修改。"
        value = text[command.end() :].strip()
        try:
            if command[1] == "计划":
                candidate = _Plan.parse(value)
            elif not self.active:
                return "还没有计划，可以这样写。\n" + EXAMPLE
            else:
                candidate = self._plan.change(command[1], value)
        except ValueError as exc:
            return f"本次没有修改。{exc}"
        message = candidate.describe()
        if command[1] == "完成" and self._plan.left < self._plan.tasks[value].minutes:
            message = "估时超过剩余预算，已按 0 分钟计算。可用「还剩：分钟数」校正。\n" + message
        self._plan = candidate
        return message
