"""Local decisions about when to make a bid for attention.

Only user inputs count as observations. A plan is never a claim that an event
occurred. No threads, timers or HTTP here; the window supplies both clocks.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .reflection import Insight, Reflection
from .storage import StorageError

# Only a reviewed subject can appear in an unsolicited question. Never interpolate
# a raw message (which might contain a place, name or other private details).
QUESTIONS = {
    "考试": "想起你提过的考试了。后来怎么样呀？",
    "面试": "想问问你，面试那件事还顺利吗？",
    "比赛": "有点好奇，你说的那场比赛怎么样了？",
    "演出": "你说的那场演出，有什么新鲜事吗？",
    "答辩": "答辩那边怎么样啦？想说的话我在听。",
    "搬家": "搬家这件事，进展得还顺利吗？",
    "旅行": "想起你说的旅行啦。现在有什么新鲜事吗？",
    "汇报": "你提过的汇报，后来怎么样了？",
    "开学": "你说的开学，有没有什么想跟我分享的？",
}
TOPIC = re.compile("|".join(QUESTIONS) + "|考普通话")
REJECT = re.compile(
    r"[?？吗么]|如果|假如|要是|可能|或许|估计|也许|大概|假设|比如|举例|例如|希望|要不要"
    r"|取消|不一定|不确定|不去|不用去|再说|改期|推迟|延期|听说|别问|别来问|不要问|别提|别记|不想|保密"
    r"|朋友|同学|同事|老师|姐|妹|弟|哥|妈妈|爸爸|说过|别人|同桌|小孩|孩子|我家|她|他"
)
# A bounded grammar rather than a search for an event somewhere in the string.
EVENT = re.compile(
    r"我?(?P<day>明天|后天)(?:早上|上午|下午|晚上|一早|中午)?"
    r"(?:[一二两三四五六七八九十\d]{1,3}点(?:半|钟)?)?"
    r"我?(?:就要|要|得|将|会)?(?:有|去|去参加|参加|进行|出发去|向客户|去剧场)?"
    r"(?:一场|一次|一个|个)?(?:数学|英语|语文|期末|期中|物理|专业课|钢琴|毕业|工作|公司|的)?"
    r"(?P<event>" + TOPIC.pattern + r")(?:报到)?(?:了|啦|啊|呀)?"
    r"(?:有点紧张|好紧张|有点担心|有点兴奋|好期待|有点害怕)?"
)
STOP_TOPIC = re.compile(
    r"(?:我(?:的)?|这次|这场|那场)?(?:今天|明天|后天)?(?:的)?"
    r"(?:(?:别再?问|不要再?问|别提|取消)(?:我|我的)?(?P<stop>"
    + TOPIC.pattern
    + r")(?:的事|的问候)?"
    r"|(?P<event>"
    + TOPIC.pattern
    + r")(?:已经|被|，|,)?(?:取消|改期|推迟|延期|没去成|不去|结束|别再?问|不要问)"
    r"|(?P<done>考完|面完|比完|不考))(?:了|啦)?[。！!]*"
)
QUIET = re.compile(
    r"让我静静|(?:别|不要)(?:再)?打扰|别说话|别主动|想静静|想安静|不想说话|安静一会|不要主动|别找我|^安静[。！!]*$|^别再问了"
)
GOODNIGHT = re.compile(r"^(?:我要睡了[，,。]?)?晚安[啦呀哦。！!~～]*$")
RESUME = re.compile(r"^(?:可以说话了|可以主动说话了|恢复主动|解除安静|我回来啦|我回来了)[！!。]*$")
INTEREST = {
    "画画": "你画画的时候，是先想到颜色，还是先有个轮廓呀？",
    "看书": "最近读到过哪一页，舍不得翻过去吗？",
    "读书": "要是今天能钻进一本书里，你想去哪一本？",
    "星星": "如果给窗外那颗最亮的星星取个名字，你会叫它什么呀？",
    "摄影": "如果今天只拍一张照片，你想留住哪一刻？",
    "旅行": "突然想知道，你更喜欢旅途中的风景，还是碰见的人呀？",
    "音乐": "你听音乐的时候，会先注意旋律还是歌词呀？",
    "跑步": "你更喜欢清晨跑步，还是吹着晚风跑呀？",
}
LIKES = re.compile(
    r"^我(?:最近|一直|平时)?(?:特别|很|挺|最|超)?喜欢(?:看)?("
    + "|".join(INTEREST)
    + r")[啦呀啊。！!]*$"
)


def event_topic(text):
    if not isinstance(text, str) or not 1 <= len(text) <= 160:
        return None
    compact = re.sub(r"\s+", "", text)
    if (
        REJECT.search(compact)
        or len(TOPIC.findall(compact)) != 1
        or len(re.findall("明天|后天", compact)) != 1
    ):
        return None
    main, *tails = re.split(r"[，,。！!；;]", compact)
    if any(
        not re.fullmatch(
            r"有点紧张|好紧张|有点担心|有点害怕|好期待|东西还没打包完|稿子还没改完|"
            r"地点在.{1,12}|记得帮我留意|别迟到|要带录取通知书|祝我好运|加油",
            tail,
        )
        for tail in tails
        if tail
    ):
        return None
    m = EVENT.fullmatch(main)
    if not m:
        return None
    return "考试" if m["event"] == "考普通话" else m["event"]


@dataclass(frozen=True)
class Followup:
    topic: str
    day: date
    quote: str
    index: int | None = None

    @property
    def label(self):
        return f"{self.day.month} 月 {self.day.day} 日 · {self.topic}"

    def status(self, now):
        age = (now.date() - self.day).days
        if age > 1:
            return "expired"
        if age < 0 or (age == 0 and now.hour < 18):
            return "waiting"
        return "due"


def suggestion(text, today):
    topic = event_topic(text)
    if not topic:
        return None
    days = 2 if "后天" in re.sub(r"\s+", "", text) else 1
    return Followup(topic, today + timedelta(days=days), text)


class Agenda:
    """Persist only explicitly confirmed follow-ups. Demo state lives in RAM."""

    def __init__(self, vault=None):
        self.vault = vault
        self._pending = []
        self._enabled = True
        self._last = None

    @property
    def enabled(self):
        return getattr(self.vault, "enabled", self._enabled)

    def enable(self, value):
        if self.vault is not None:
            self.vault.set_enabled(value)
        else:
            self._enabled = value

    @property
    def last(self):
        return getattr(self.vault, "last_spoken", self._last)

    def plans(self):
        if self.vault is None:
            return list(self._pending)
        rows = []
        for i, (text, due) in enumerate(zip(self.vault.items, getattr(self.vault, "due", ()))):
            if due and (topic := event_topic(text)):
                rows.append(Followup(topic, due, text, i))
        return sorted(rows, key=lambda p: p.day)

    def add(self, plan):
        if any(p.topic == plan.topic and p.day == plan.day for p in self.plans()):
            return False
        if self.vault is None:
            if len(self._pending) >= 24:
                raise StorageError("试玩最多留 24 个约定。")
            self._pending.append(plan)
            self._pending.sort(key=lambda p: p.day)
        elif plan.quote in self.vault.items:
            self.vault.schedule(self.vault.items.index(plan.quote), plan.quote, plan.day)
        else:
            self.vault.add(plan.quote, due=plan.day)
        return True

    def cancel(self, plan):
        if plan not in self.plans():
            raise StorageError("约定已变化，请重新查看。")
        if self.vault is not None:
            self.vault.schedule(plan.index, plan.quote, None)
        else:
            self._pending.remove(plan)

    def commit(self, when, plan=None):
        # Reserve the one opportunity before showing text. Interrupted displays
        # can miss a greeting, but closing/reopening cannot spam the same one.
        if plan and plan not in self.plans():
            raise StorageError("约定已取消。")
        if self.vault is not None:
            args = {"index": plan.index, "expected": plan.quote} if plan else {}
            self.vault.mark_spoken(when, **args)
        else:
            self._last = when
            if plan:
                self._pending.remove(plan)


@dataclass(frozen=True)
class Move:
    title: str
    reason: str
    expression: str = "calm"
    question: str = ""
    key: str = ""
    plan: Followup | None = None


class Initiative:
    """Local idle policy. Only emit() may consume a scheduled opportunity."""

    def __init__(self, agenda, start):
        self.agenda = agenda
        self.demo = agenda.vault is None
        self.delay = 15 if self.demo else 45
        self.cooldown = 90 if self.demo else 1800
        self.quiet = False
        self.reset_session(start)

    def reset_session(self, now):
        self.last_input = now
        self.topic = None
        self.fresh = False
        self.touches = 0
        self.last_touch = None
        self.offer = None
        self.last_move = None
        self.insight = None
        self.invitation = None
        self.used = set()
        self.reflection = Reflection()
        self.move = Move("我在这儿", "正在安静地陪你。")
        if self.demo:
            self.agenda._pending.clear()

    def observe(self, gesture, now):
        self.reflection.observe(gesture, now)
        self.move = Move("听你慢慢说", "刚收到互动，先不打断你。", "listen")
        self.last_input = now
        self.fresh = True
        if gesture in ("touch", "hold"):
            if self.last_touch is not None and now - self.last_touch > 600:
                self.touches = 0
            self.last_touch = now
            self.touches += 1

    def read(self, text, now, today):
        """Only the user's own input reaches this entry point."""
        self.observe("call", now)
        self.offer = None
        self.topic = None
        if GOODNIGHT.fullmatch(text):
            self.quiet = True
            return ""
        if QUIET.search(text):
            self.quiet = True
            return "我在旁边，不说话也行。"
        if RESUME.fullmatch(text):
            self.quiet = False
            return "嗯，我在呢。"
        if stopped := STOP_TOPIC.fullmatch(text):
            done = {"考完": "考试", "不考": "考试", "面完": "面试", "比完": "比赛"}
            topic = stopped["stop"] or stopped["event"] or done[stopped["done"]]
            if topic == "考普通话":
                topic = "考试"
            match = [p for p in self.agenda.plans() if p.topic == topic]
            if len(match) == 1:
                self.agenda.cancel(match[0])
                return f"好，{topic}的事我就不主动问了。"
        like = LIKES.fullmatch(text)
        if like:
            self.topic = like[1]
        if not self.quiet and self.agenda.enabled:
            self.offer = suggestion(text, today)
        return ""

    def consider(self, state, when: datetime, now: float, *, available: bool):
        insight = self.reflection.review(state, now)
        self.insight = insight
        energy = round(state.get("energy", 80))
        curiosity = round(state.get("curiosity", 50))
        plans = self.agenda.plans()
        due = next((p for p in plans if p.status(when) == "due"), None)
        waiting = next((p for p in plans if p.status(when) == "waiting"), None)
        self.move = self._decide(energy, curiosity, insight, due, waiting, when, now, available)
        return self.move

    def _decide(
        self, energy, curiosity, insight: Insight | None, due, waiting, when, now, available
    ):
        if not self.agenda.enabled or self.quiet:
            return Move("安静陪你", "主动搭话已暂停。你仍然可以找我聊天。")
        if not 8 <= when.hour < 22:
            return Move("夜里轻一点", "晚上十点到早上八点，我会留着想说的话。", "sleep")
        if energy < 25:
            return Move("眯一小会儿", f"现在的体力是 {energy}，先休息一下。", "sleep")
        if now - self.last_input < self.delay:
            return Move("听你慢慢说", "刚收到互动，先不打断你。", "listen")
        last = self.agenda.last
        if last is not None and when.timestamp() - last.timestamp() < self.cooldown:
            return Move("留一点空白", "刚主动说过话了，我不会紧接着再问。")
        if not available:
            if due:
                return Move(f"还惦记着{due.topic}", f"{due.label}，等你回到聊天时再问问。")
            if self.fresh and self.topic and self.topic not in self.used:
                return Move(
                    "有点好奇", f"你刚说喜欢{self.topic}。等你有空了，想多听一点。", "curious"
                )
            if waiting:
                return Move("记着一个小约定", f"{waiting.label}，到那天傍晚再找机会问问。")
            return Move("等你有空", "等你回到聊天，手头的事告一段落再说。")
        if due:
            return Move(
                f"想问问{due.topic}",
                "你同意我在这件事之后问候一次。",
                "listen",
                QUESTIONS[due.topic],
                "appointment",
                due,
            )
        if self.fresh and self.topic and self.topic not in self.used:
            return Move(
                "我有点好奇",
                f"你在这次聊天里提到喜欢{self.topic}。",
                "curious",
                INTEREST[self.topic],
                self.topic,
            )
        if self.fresh and insight and insight.key not in self.used:
            return Move(
                insight.summary, insight.evidence, insight.expression, insight.question, insight.key
            )
        if (
            self.fresh
            and self.touches >= 2
            and curiosity >= 40
            and "touch" not in self.used
            and self.last_touch is not None
            and 0 <= now - self.last_touch <= 600
        ):
            return Move(
                "又被摸到啦",
                f"这次你摸了我 {self.touches} 下，好奇心是 {curiosity}。",
                "happy",
                "刚刚摸了我好几下。要不要给这个动作起个小名？",
                "touch",
            )
        if self.invitation and "activity" not in self.used:
            path, text, reason = self.invitation
            return Move("想和你一起玩", reason, "curious", text, "activity." + path)
        if waiting:
            return Move("记着一个小约定", f"{waiting.label}，到那天傍晚再找机会问问。")
        if insight:
            return Move(insight.summary, insight.evidence, insight.expression)
        if not self.fresh and self.last_move:
            return Move("我等你就好", "没收到新的互动，先不追问。")
        if curiosity >= 70:
            return Move("好奇地看一看", "还没看出稳定的规律，再观察一会儿。", "curious")
        return Move("安静陪你", "还没有足够的线索，先不急着猜。")

    def emit(self, move, when):
        if move is not self.move or not move.question or self.quiet or not self.agenda.enabled:
            return False
        self.agenda.commit(when, move.plan)
        self.last_move = move
        self.used.add(move.key)
        if move.key.startswith("activity."):
            self.used.add("activity")
        self.move = Move("说完啦", "等你想回应时再聊。")
        self.fresh = False
        self.topic = None
        self.touches = 0
        return True
