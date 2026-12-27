"""Shared offline activities. Persist a bounded play state, never a transcript."""

import random
import re
from copy import deepcopy
from dataclasses import dataclass

from . import growth
from .tales import BOOKS, STILL

NAMES = {"story": "星光故事", "discover": "猜规律", "care": "歇一会儿", "play": "记忆挑战"}
INVITE = {
    "story": "我有个故事开头，想跟你各写一半。要一起选接下来会发生什么吗？",
    "discover": "想和我猜一道小谜题吗？我连提示都准备好啦。",
    "care": "要不要跟我去想象中的窗边，留一点发呆的时间？",
    "play": "来一轮记忆挑战吗？我出动作，你试试能不能把它们排回来。",
}
POSE = {"story": "listen", "discover": "curious", "care": "calm", "play": "happy"}
GESTURES = {"touch": "轻摸", "hold": "长摸", "play": "转动"}

COMMANDS = {
    "story": r"(?:一起|陪我|我们一起|咱们一起|来)?(?:编|讲|续写)(?:个|一个)?故事|继续故事|星光故事",
    "discover": r"(?:一起|陪我|带我|来|咱们一起)?(?:来)?(?:猜|找|解)(?:一猜|个|一道)?规律(?:谜题)?|一起解谜|来道谜题",
    "care": r"静静陪我|陪我安静一会儿?|一起发呆|陪我歇一会儿?|歇一会儿|静静陪伴",
    "play": r"(?:一起|陪我|咱们)?(?:玩|来)(?:一局|个)?记忆(?:挑战|游戏)|记忆挑战",
    "choose": r"你来选|陪我玩|一起玩|今天一起做什么[，,]你替我定|你来决定咱们今天先做什么|今天玩什么|你想玩什么|你来决定",
    "status": r"你(?:最近|现在)?(?:有什么兴趣|喜欢做什么|想做什么|在想什么|有什么目标|最想做什么)|你的(?:兴趣|目标)(?:是什么)?|成长记录",
}


def intent(text):
    value = text.strip().rstrip("呀啊吧嘛啦呢！!？?。~～")
    if len(value) > 30 or not value:
        return None
    return next((key for key, pattern in COMMANDS.items() if re.fullmatch(pattern, value)), None)


def empty():
    return {
        "profile": growth.new_profile(),
        "route": [],
        "endings": [],
        "skills": {"discover": [], "play": []},
    }


def validate(data):
    if type(data) is not dict or set(data) != {"profile", "route", "endings", "skills"}:
        raise ValueError("Invalid journey")
    growth.validate(data["profile"])
    counts = data["profile"]["paths"]
    rounds, step = divmod(counts["story"]["count"], 3)
    route, endings, skills = data["route"], data["endings"], data["skills"]
    if (
        type(route) is not list
        or len(route) != step
        or any(type(x) is not int or x not in (0, 1) for x in route)
    ):
        raise ValueError("Invalid story route")
    if (
        type(endings) is not list
        or len(endings) != min(rounds, 8)
        or any(type(x) is not int or not 0 <= x < 8 for x in endings)
    ):
        raise ValueError("Invalid story ending")
    if type(skills) is not dict or set(skills) != {"discover", "play"}:
        raise ValueError("Invalid skills")
    for path, row in skills.items():
        if (
            type(row) is not list
            or len(row) != min(counts[path]["count"], 6)
            or any(type(x) is not bool for x in row)
        ):
            raise ValueError("Invalid outcomes")


@dataclass(frozen=True)
class Card:
    path: str
    number: int
    title: str
    prompt: str
    choices: tuple
    notes: tuple = ()
    answer: int | None = None
    sequence: tuple = ()
    clue: str = ""


def next_card(data, path):
    """Stable when reopened, independent of personal identity or system randomness."""
    n = data["profile"]["paths"][path]["count"]
    round_no, step = divmod(n, 3)
    if path == "story":
        title, book = BOOKS[round_no % len(BOOKS)]
        node = 0
        for bit in data["route"]:
            node = node * 2 + 1 + bit
        sentence, a, b = book[node]
        return Card(
            path, n, title, sentence, (a, b), (book[2 * node + 1][0], book[2 * node + 2][0])
        )
    if path == "care":
        text, a, x, b, y = STILL[n % len(STILL)]
        return Card(
            path, n, ("窗台上的空位", "偷一朵云", "给今天留白")[round_no % 3], text, (a, b), (x, y)
        )
    past = data["skills"][path]
    level = 1 + int(len(past) >= 2 and sum(past[-3:]) >= 2) + int(sum(past) >= 5)
    rng = random.Random(1303 + n * 37 + level)
    if path == "play":
        size = 2 + level + int(step == 2)
        keys = tuple(GESTURES)
        sequence = tuple(rng.choice(keys) for _ in range(size))
        return Card(
            path,
            n,
            "记住我的动作",
            f"先看 {size} 个动作，再按原顺序选回来。",
            keys,
            sequence=sequence,
        )
    start = rng.randint(1, 12)
    inc = rng.randint(2, 7)
    if level == 1:
        series = [start + inc * i for i in range(6)]
        clue = "看看相邻两项相差多少。"
        explain = f"每次都加 {inc}"
    elif level == 2:
        series = [start + inc * i + i * (i - 1) // 2 for i in range(6)]
        clue = "先算相邻的差，再看这些差怎么变。"
        explain = f"先加 {inc}，每一步的增量都比上一步多 1"
    else:
        series = [start]
        for i in range(5):
            series.append(series[-1] + (inc if i % 2 == 0 else 1 - inc))
        clue = "按奇数位和偶数位分两组看看。"
        explain = f"交替加 {inc} 和减 {inc - 1}，两组各自递增 1"
    answer = series[-1]
    alternatives = rng.sample(
        [answer + i for i in (-2, -1, 1, 2, 3) if answer + i > 0 and answer + i not in series], 2
    )
    choices = [answer, *alternatives]
    rng.shuffle(choices)
    text = "    ".join(map(str, series[:-1])) + "    ？"
    return Card(
        path,
        n,
        "第 " + str(level) + " 阶  ·  猜下一个数",
        text,
        tuple(map(str, choices)),
        (f"我用的规律是{explain}，所以填 {answer}。",),
        choices.index(answer),
        clue=clue,
    )


def resolve(data, card, pick):
    if card != next_card(data, card.path):
        raise ValueError("This step is no longer current")
    path = card.path
    complete = card.number % 3 == 2
    correct = None
    if path == "play":
        if (
            type(pick) is not tuple
            or len(pick) != len(card.sequence)
            or any(k not in GESTURES for k in pick)
        ):
            raise ValueError("Incomplete sequence")
        correct = pick == card.sequence
        note = ("都对啦！" if correct else "让我把原来的顺序再给你看一遍。") + "  ·  ".join(
            GESTURES[k] for k in card.sequence
        )
    else:
        if type(pick) is not int or not 0 <= pick < len(card.choices):
            raise ValueError("Invalid option")
        if path == "discover":
            correct = pick == card.answer
            note = ("我们想到一起去啦！" if correct else "这次咱俩想得不一样。") + card.notes[0]
        elif path == "story":
            data["route"].append(pick)
            if complete:
                a, b, c = data["route"]
                data["endings"] = (data["endings"] + [4 * a + 2 * b + c])[-8:]
                data["route"] = []
                note = card.notes[pick]
            else:
                note = f"你选了「{card.choices[pick]}」。翻到下一页，看看会发生什么吧。"
        else:
            note = card.notes[pick]
    if correct is not None:
        data["skills"][path] = (data["skills"][path] + [correct])[-6:]
    growth.act(data["profile"], "choose", path=path)
    return note, complete, correct


class Journey:
    """Stage changes in a detached copy. Only a successful save makes them visible."""

    def __init__(self, vault=None):
        self.vault = vault if hasattr(vault, "save_journey") else None
        self.data = self.vault.journey if self.vault else empty()
        self.card = None

    def view(self):
        return growth.view(self.data["profile"])

    def pick(self, state):
        return growth.suggest(self.data["profile"], state)

    def invitation(self, state):
        path = self.pick(state)
        if not path:
            return None
        v = self.view()
        step = v["steps"][path]
        text = INVITE[path]
        if step:
            text = f"上次的「{NAMES[path]}」还有 {3 - step} 步。想和我一起接着玩吗？"
        reason = f"{NAMES[path]}的兴趣值 {v['scores'][path]}，还会考虑体力、好奇心和最近玩过什么。"
        return path, text, reason

    def _commit(self, data):
        validate(data)
        if self.vault:
            self.vault.save_journey(data)
        self.data = data

    def begin(self, path):
        self.card = next_card(self.data, path)
        return self.card

    def finish(self, card, pick):
        if self.card is not card:
            raise ValueError("Inactive step")
        copy = deepcopy(self.data)
        result = resolve(copy, card, pick)
        self._commit(copy)
        self.card = None
        return result

    def event(self, event, path=None):
        copy = deepcopy(self.data)
        if not growth.act(copy["profile"], event, path=path):
            return False
        if event in GESTURES:
            # Transient until the next deliberate activity or preference change.
            self.data = copy
        else:
            self._commit(copy)
        return True

    def reset(self):
        self._commit(empty())
        self.card = None

    def album(self):
        lines = []
        rounds = self.view()["rounds"]["story"]
        for index, bit in enumerate(reversed(self.data["endings"])):
            title, book = BOOKS[(rounds - 1 - index) % len(BOOKS)]
            lines.append(f"《{title}》  结局 {bit + 1}\n{book[7 + bit][0]}")
        return lines
