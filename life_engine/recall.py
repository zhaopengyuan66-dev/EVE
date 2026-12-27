"""Bounded, local, source-aware retrieval. No file, network or model access."""

import re
from dataclasses import dataclass
from datetime import date

# Overlapping Chinese bigrams and whole English words. Never cache a user's text
# outside this conversation. Common question words are not evidence of a match.
FILLER = re.compile(
    r"还记得|记得|我们|我的|你的|他的|她的|它的|请问|什么|名字|今天|今晚|平时|一般|以后|现在"
    r"|最喜欢|喜欢|叫做|还是|一个|怎么|如何|哪里|哪儿|多少|那个|这个|之前|可以|告诉|有没有"
    r"|[的我你他她它呢吗呀啊吧了在叫是有请]"
)
RELATION = re.compile(
    r"姐姐|妹妹|弟弟|哥哥|同事|同学|朋友|室友|同桌|爸爸|妈妈|表姐|老师|邻居|学姐|学长|队友"
)
QUESTION = re.compile(r"[?？]|哪|什么|几[个只次]|多少|谁|怎么|如何|记得吗|[吗呢嘛][。！!]*$")
UNCERTAIN = re.compile(
    r"如果|假如|假设|要是|也许|说不定|可能会|打个比方|比如说|或许|我没说|从没说|没说过|"
    r"并没有说|我没讲|你猜|听说|要不要|我在想要不要|想象一下|据说|我没让|别当真"
)
TRANSIENT = re.compile(r"这一次就好|仅此一次|只限这次|只这次|就这一次|就这回|今天例外")
TIME = re.compile(r"今天|今晚|今早|今夜|明天|后天|昨天|昨晚|这次|这一次|这回|刚才|临时|本次")
RENAME = re.compile(r"改口|纠正|更正|改名|改叫|改成|叫错|说错|现在叫|以后叫我|改为|不再叫|其实叫")
RETRACT = re.compile(
    r"(?:请|帮我)?(?:撤回|忘掉|忘记|删除)(?:我说的|我)?(?:上[一1]?句|刚才那[一1]?句|上一条|刚才那条)[。！! ]*"
)
CONTINUE = re.compile(
    r"^(?:继续|还有呢|接着|然后呢|再说说|刚才说的|上面说的|接下来呢|展开说|所以呢|再聊聊)"
)
PERSONAL = re.compile(
    r"还记得|你记得|我(?:的|[最更不]?喜欢|[平常时]*爱|叫|家|养|怕|住|有|对|在|今天|明天|昨天|平时|讨厌)|"
    r"基地|暗号|代号|我们的|小名|昵称|怎么称呼我|叫我什么|车停|我说过|我提过"
)
ROLE_VERB = re.compile(
    r"最喜欢|不喜欢|喜欢|最爱|爱吃|讨厌|不爱|不吃|害怕|爱好|爱喝|住在|今年|去了|在|常吃|怕|是|会|叫|今天|现在|呢"
)
FOOD = re.compile(r"喜欢|偏好|最爱|爱吃|爱喝|不爱|不吃|吃点|吃辣|喝水|喝[冷热]|讨厌|爱好")
NAMED = re.compile(
    r"(?:^|[把给，,。！!])([^把给，,。！!]{1,20}?)(?:以前|曾经|现在|原来|以后|也)?(?:改名为|改名叫|改叫|取名为|取名叫|名字是|叫做|叫|名叫|命名为)"
)
NICK = re.compile(
    r"(?:以后|今后|改|请|就|直接|可以|想让你|应该|要)?(?:改)?叫我|称呼我|我的昵称|我的小名|我叫什么"
)
POSITION = re.compile(r"车.{0,4}(?:停|放)|停车|车位|车在")
FACT = re.compile(
    r"约定|暗号|代号|口令|喜欢|偏好|最爱|不爱|不吃|讨厌|害怕|我怕|我的|住在|希望|请先|习惯|请记住|我家|叫|取名|我想让|我有|我养|我想请|怕黑|我对|过敏|生日|愿望|梦想|纪念日|名字是"
)


def clean(text):
    return (
        text.replace("代号", "暗号").replace("口令", "暗号").replace("秘密基地", "基地").casefold()
    )


def terms(text):
    words = set()
    normalized = clean(text).replace("吃点辣", "吃辣")
    for word in re.findall(r"[a-z0-9]{2,}|[\u3400-\u9fff]{2,}", FILLER.sub(" ", normalized)):
        if word.isascii():
            words.add(word)
        else:
            words.update(word[i : i + 2] for i in range(len(word) - 1))
    return words


def rank(query, text):
    tokens = terms(query)
    return round(100 * len(tokens & terms(text)) / max(1, len(tokens)))


def _target(text):
    text = clean(text)
    text = re.sub(
        r"^(?:[我你它他她们的那这个只条棵间一座辆家和]|以前|我们约定|记住|以后|请|还记得|原来|养|约定)+",
        "",
        text,
    )
    return text.rstrip("的也")


def _role(text):
    match = RELATION.search(text)
    if not match:
        return "", ""
    tail = text[match.end() :].lstrip("也").removeprefix("叫").removeprefix("做")
    alias = ROLE_VERB.split(tail, maxsplit=1)[0].strip("的 ")
    if not re.fullmatch(r"[\w·]{2,8}", alias):
        alias = ""
    return match[0], alias


def _name(text):
    if NICK.search(text) or re.match(r"^(我叫|我的名字是)", text):
        return "@self"
    match = NAMED.search(text)
    if match:
        return _target(match[1])
    return ""


def replacement_key(text):
    """Only comparable single-valued claims can retire an older user statement."""
    role, alias = _role(text)
    name = _name(text)
    if name:
        return (role, name, "name")
    if POSITION.search(text):
        return (role, alias, "parking")
    if "暗号" in clean(text):
        return (role, clean(text).split("暗号")[0].split("，")[-1].strip("我的 "), "code")
    if FOOD.search(text):
        for slot, choices in (
            ("season", r"春天|夏天|秋天|冬天"),
            ("color", r"红色|绿色|蓝色|橙色|黄色|紫色|黑色|白色"),
            ("spice", r"吃辣|不辣|微辣"),
        ):
            if re.search(choices, text):
                return (role, alias, slot)
    return None


def is_correction(text):
    return RENAME.search(text) or re.search(r"现在更喜欢|现在最喜欢|现在改|之前错了|不是.+是", text)


def _scope(text):
    if re.match(r"^今天想告诉你[，,]", text):
        text = text[7:]
    match = TIME.search(re.sub(r"\s+", "", text))
    if match:
        return match[0].replace("今夜", "今晚").replace("这一次", "这次")
    return ""


@dataclass(frozen=True)
class Evidence:
    number: int  # negative numbers designate user-confirmed, encrypted items
    text: str
    role: str
    alias: str
    name: str
    scope: str
    day: date

    @property
    def source(self):
        title = f"长期记忆 {abs(self.number)}" if self.number < 0 else f"本次第 {self.number} 轮"
        return f"{title} · {self.text}"


def parse(number, text, prior=None):
    if UNCERTAIN.search(text) or TRANSIENT.search(text) or QUESTION.search(text):
        return None
    role, alias = _role(text)
    name = _name(text)
    if re.match(r"^(?:现在|以后)?(?:改叫|改名为|改成)", text) and prior:
        name = prior.name
    scope = _scope(text)
    # A persistent quote that only says "tonight" has no reliable time anchor.
    if number < 0 and scope:
        return None
    return Evidence(number, text, role, alias, name, scope, date.today())


@dataclass(frozen=True)
class Selection:
    rows: tuple[Evidence, ...] = ()
    answer: str = ""
    focused: bool = False
    # Disambiguation is a single follow-up, never a new assertion.
    clarify: tuple[str, ...] = ()


MISSING = "这件事我还没有可靠的记忆，不敢乱猜。"
CONFLICT = "我记得有两种说法，还没弄清哪一个算数。你能帮我确认一下吗？"


class Recall:
    """Retain a bounded set of user statements, never generated assistant claims."""

    def __init__(self):
        self.rows = {}
        self.retired = set()
        self.followup = None

    def drop(self, number):
        self.rows.pop(number, None)
        self.retired.add(number)

    def add(self, turn, text, *, selected=False):
        self.retired = {i for i in self.retired if i + 20 >= turn}
        row = parse(turn, text, self.rows.get(turn - 1))
        if not row or not (
            selected
            or row.name
            or row.role
            or POSITION.search(text)
            or FACT.search(text)
            or FOOD.search(text)
        ):
            return
        key = replacement_key(text)
        if is_correction(text) and (row.name or key):
            for n, other in list(self.rows.items()):
                same_name = row.name and other.name == row.name and row.role == other.role
                same_slot = key and key == replacement_key(other.text)
                if (same_name or same_slot) and other.scope == row.scope:
                    self.drop(n)
        # A repeated fact is one memory, no matter how often it was said.
        for n, other in list(self.rows.items()):
            if other.text == text:
                del self.rows[n]
        self.rows[turn] = row
        if len(self.rows) > 128:
            del self.rows[next(iter(self.rows))]

    def choose(self, question, saved=()):
        follow = self.followup
        self.followup = None
        clarified = False
        if follow:
            original, choices = follow
            picked = [role for role in choices if role in question]
            if len(picked) == 1 and len(question) <= 12:
                question = picked[0] + original
                clarified = True
        records = [parse(-i, text) for i, text in enumerate(saved, 1)]
        records = [r for r in records if r] + list(self.rows.values())
        # A current in-session correction shadows a saved name, never modifies it.
        corrected = {
            replacement_key(r.text)
            for r in self.rows.values()
            if is_correction(r.text) and not r.scope
        }
        corrected.discard(None)
        records = [r for r in records if r.number > 0 or replacement_key(r.text) not in corrected]
        result = select(question, records)
        if result.clarify:
            self.followup = question, result.clarify
        if clarified and not result.answer and len(result.rows) == 1:
            return Selection(
                result.rows, f"哦，是{picked[0]}呀。你说过「{result.rows[0].text}」", True
            )
        return result


def select(question, records):
    text = clean(question)
    role, asked_alias = _role(text)
    scope = _scope(text)
    asking = bool(QUESTION.search(text) or re.search(r"还记得|回忆一下|记不记得|告诉我", text))
    general = bool(re.fullmatch(r"(你)?(还)?记得(什么|哪些|吗)[吗呀呢？?。 ]*", text))
    active = [r for r in records if not r.scope or (r.scope == scope and r.day == date.today())]
    if general:
        # Avoid dumping personal keepsakes in response to an unspecific question.
        recent = tuple(r for r in active if r.number > 0)[-4:]
        return Selection(recent, "" if recent else "你指的是哪件事呀？")
    if not asking and CONTINUE.search(text):
        return Selection()
    owners = {}
    for row in active:
        if row.role and row.alias and row.alias.casefold() in text:
            owners[row.role] = row.alias
    if not role and len(owners) > 1 and asking:
        options = "，还是".join(owners)
        return Selection((), f"你说的是{options}呀？我怕把他们记混了。", True, tuple(owners))
    if not role and len(owners) == 1:
        role = next(iter(owners))
    name = _name(text)
    parking = bool(POSITION.search(text))
    preference = bool(FOOD.search(text))
    code = "暗号" in text
    intent = bool(asking and (role or name or parking or code or PERSONAL.search(text)))
    if asking and role and not asked_alias and not owners:
        people = {r.alias for r in active if r.alias and r.role == role}
        if len(people) > 1:
            return Selection((), f"你说的是哪位{role}呀？", True)
    if (
        asking
        and re.search(r"^(它|她|他)(呢|最近|今天|喜欢|现在|是)", text)
        and not role
        and len({(r.role, r.alias, r.name) for r in active if r.role or r.name}) > 1
    ):
        return Selection((), "你说的是哪一位呀？我想先确认一下。", True)
    scores = []
    topic = terms(text)
    for index, r in enumerate(active):
        if role and r.role != role:
            continue
        if role and r.alias and (owners or asked_alias) and r.alias.casefold() not in text:
            continue
        if (
            not role
            and r.role
            and (preference or "我" in text)
            and not (r.alias and r.alias in text)
        ):
            continue
        if (
            "我" in text
            and preference
            and not role
            and not re.search(r"我|平时|今晚|今早|今天|一般|^喜欢", r.text)
        ):
            continue
        tokens = terms(r.text)
        hit = topic & tokens
        score = 100 * len(hit) // max(len(topic), 1)
        if name:
            if r.name != name:
                continue
            score += 100
        elif parking:
            if not POSITION.search(r.text):
                continue
            score += 80
        elif code:
            if "暗号" not in clean(r.text):
                continue
            score += 60
        elif preference:
            if not FOOD.search(r.text):
                continue
            if not hit and not asking:
                continue
            if "喝什么" in text and not re.search(r"喝|茶|饮料|果汁|咖啡|可乐", r.text):
                continue
            if "吃什么" in text and re.search(r"喜欢喝|爱喝|喜欢画|喜欢看|喜欢听|喜欢读", r.text):
                continue
            if not hit and not re.search(r"什么|爱好|偏好|最爱|还记得", text):
                continue
            if asking and (role or "我" in text):
                score += 15
            if "颜色" in text and not re.search(r"颜色|[红橙黄绿青蓝紫灰粉黑白金银]色?", r.text):
                continue
        elif role and not score:
            continue
        if role and r.alias and r.alias.casefold() in text:
            score += 60
        if (
            role
            and asking
            and not preference
            and not name
            and not (hit - {role, r.alias})
            and re.search(r"去哪|来吗|去吗|多大|几岁|哪天|工作|生日|擅长|在做|会不会", text)
        ):
            continue
        if not score:
            continue
        if r.scope:
            score += 150
        scores.append((score, index, r))
    if not scores:
        if intent and not re.search(
            r"想不想|我想听|我想要|你觉得|你建议|你能|我应该|我要不要|给我|陪我", text
        ):
            return Selection((), MISSING, True)
        return Selection()
    scores.sort(key=lambda entry: entry[:2], reverse=True)
    rows = [r for _, _, r in scores]
    if rows[0].scope:
        rows = [r for r in rows if r.scope]
    if asking and (parking or code or name):
        # Distinct values on a single-valued property require confirmation.
        if code:
            rows = [r for score, _, r in scores if score == scores[0][0]]

        def value(r):
            phrase = re.split(r"停在|停到了|暗号是|代号是|叫做|名字是|叫|取名为|改名为", r.text)[-1]
            return re.split(r"[，。！!、,;；]", phrase)[0].strip(" 啦呀吧哦")

        if len({value(r) for r in rows}) > 1:
            return Selection(tuple(rows[:3]), CONFLICT, True)
        rows = rows[:1]
    elif (
        asking
        and not role
        and not preference
        and len(rows) > 1
        and scores[0][0] == scores[1][0]
        and len({r.role for r in rows[:2] if r.role}) > 1
    ):
        return Selection((), "我怕把两个人的事混在一起了。你问的是谁呀？", True)
    # Limit disclosure to a few relevant excerpts; don't treat topic overlap as proof.
    cutoff = max(1, scores[0][0] // 2)
    chosen = [r for score, _, r in scores if score >= cutoff and r in rows][:4]
    return Selection(tuple(chosen), focused=intent)
