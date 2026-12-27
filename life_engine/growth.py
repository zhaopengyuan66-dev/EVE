"""Local, bounded interests. Only completed human choices and explicit input train them.

The UI calls act(..., "choose", path=...) once on completing a shared activity,
then optionally rates that activity once. Polling suggest/view has no side effects.
All persistent fields are counters or closed vocabularies. No text or identity.
"""

LABELS = {"story": "编故事", "discover": "找规律", "care": "静静陪伴", "play": "一起玩"}
_PATHS = tuple(LABELS)
_GESTURES = ("hold", "touch", "play")
_WINDOW = 8
_ROUND = 3
_MAX = 2**53 - 1


def new_profile():
    return {
        "paths": {p: {"count": 0, "ratings": []} for p in LABELS},
        "recent": [],
        "gestures": [],
        "muted": [],
    }


def _check(ok):
    if not ok:
        raise ValueError("Invalid growth profile")


def _codes(values, vocabulary, limit):
    _check(type(values) is list and len(values) <= limit)
    _check(all(type(item) is str and item in vocabulary for item in values))


def validate(profile):
    """Reject partial, oversized or inconsistent snapshots instead of repairing them."""
    _check(type(profile) is dict and set(profile) == {"paths", "recent", "gestures", "muted"})
    paths, recent = profile["paths"], profile["recent"]
    _check(type(paths) is dict and paths.keys() == LABELS.keys())
    _codes(recent, LABELS, _WINDOW)
    _codes(profile["gestures"], _GESTURES, _WINDOW)
    _codes(profile["muted"], LABELS, len(LABELS))
    _check(len(set(profile["muted"])) == len(profile["muted"]))
    total = 0
    for path, row in paths.items():
        _check(type(row) is dict and set(row) == {"count", "ratings"})
        n, ratings = row["count"], row["ratings"]
        _check(type(n) is int and recent.count(path) <= n <= _MAX)
        _check(type(ratings) is list and len(ratings) == min(n, _WINDOW))
        _check(all(type(r) is int and r in (-1, 0, 1) for r in ratings))
        total += n
    _check(len(recent) == min(total, _WINDOW))


def _push(values, item):
    values.append(item)
    del values[:-_WINDOW]


def _last(profile):
    if profile["recent"]:
        path = profile["recent"][-1]
        if profile["paths"][path]["ratings"][-1] == 0:
            return path
    return None


def act(profile, event, *, path=None):
    """Apply a real event in place. Return False for ignored or already handled input.

    Passing "play" alone means a physical movement. Only "choose", path="play"
    advances the shared activity. A call carries no evidence of topic preference.
    """
    validate(profile)
    if event in (*_GESTURES, "call"):
        if path is not None:
            raise ValueError("Unexpected direction on a gesture")
        if event == "call":
            return False
        _push(profile["gestures"], event)
        return True
    if path not in _PATHS:
        raise ValueError("Missing or unknown direction")
    row = profile["paths"][path]
    if event == "choose":
        if row["count"] >= _MAX:
            raise ValueError("Activity counter exhausted")
        row["count"] += 1
        _push(row["ratings"], 0)
        _push(profile["recent"], path)
    elif event in ("like", "dislike"):
        if path != _last(profile):
            return False
        row["ratings"][-1] = 1 if event == "like" else -1
    elif event in ("mute", "unmute"):
        muted = profile["muted"]
        if (path in muted) == (event == "mute"):
            return False
        if event == "mute":
            muted.append(path)
        else:
            muted.remove(path)
    else:
        raise ValueError("Unknown growth event")
    return True


def _scores(profile):
    # Three neutral prior observations soften the first few choices. Completing
    # a step is a weak signal (+1); approval (+5) or rejection (-6) replaces it.
    weight = {-1: -6, 0: 1, 1: 5}
    scores = {}
    for path, row in profile["paths"].items():
        ratings = row["ratings"]
        scores[path] = 50 + round(10 * sum(weight[r] for r in ratings) / (3 + len(ratings)))
    # Physical habits have a deliberately small influence. They are never ratings.
    gestures = profile["gestures"]
    scores["care"] += min(6, gestures.count("hold") + gestures.count("touch") // 2)
    scores["play"] += min(6, gestures.count("play"))
    return scores


def _allowed(profile):
    # Only an explicit new choice of this direction can supersede a rejection.
    return [
        p
        for p in LABELS
        if p not in profile["muted"] and profile["paths"][p]["ratings"][-1:] != [-1]
    ]


def _goal(profile, scores, allowed):
    # Resume the most recently active unfinished project. If it fell outside
    # recent history, use its learned score. Switching never discards progress.
    pending = [p for p in allowed if profile["paths"][p]["count"] % _ROUND]
    for path in reversed(profile["recent"]):
        if path in pending:
            return path
    return max(pending, key=scores.get, default=None)


def suggest(profile, state):
    """Pick a direction in the current situation. The caller still controls timing."""
    validate(profile)
    energy, curiosity = state.get("energy", 70), state.get("curiosity", 50)
    if energy < 25:
        return None
    allowed = [p for p in _allowed(profile) if energy >= 45 or p in ("care", "story")]
    if not allowed:
        return None
    scores = _scores(profile)
    goal = _goal(profile, scores, allowed)
    # These momentary needs must never be persisted as learned interests.
    fit = {
        "story": (65 - energy) / 8 + (curiosity - 50) / 12,
        "discover": (curiosity - 50) / 3,
        "care": (60 - energy) / 2 + (50 - curiosity) / 9,
        "play": (energy - 65) / 3,
    }
    recent = profile["recent"][-4:]
    # After three in a row, make space for a different experience.
    if (
        len(allowed) > 1
        and len(recent) >= _ROUND
        and len(set(recent[-_ROUND:])) == 1
        and recent[-1] in allowed
    ):
        allowed.remove(recent[-1])

    def utility(path):
        step = profile["paths"][path]["count"] % _ROUND
        momentum = 6 * step if path == goal else 0
        return scores[path] + fit[path] + momentum - 3 * recent.count(path)

    return max(allowed, key=utility)


def _journal(profile):
    # Reconstruct only documented milestones. The counter and rating window
    # already contain everything needed; do not store copies of generated prose.
    entries = []
    seen = dict.fromkeys(LABELS, 0)
    for path in reversed(profile["recent"]):
        row = profile["paths"][path]
        n = row["count"] - seen[path]
        rating = row["ratings"][-1 - seen[path]]
        seen[path] += 1
        note = {1: "，收到喜欢", -1: "，收到不喜欢", 0: ""}[rating]
        step = n % _ROUND
        milestone = f"走到第 {step} 步" if step else f"完成第 {n // _ROUND} 轮"
        entries.append(f"{LABELS[path]} · {milestone}{note}")
    return entries


def view(profile):
    """Detached presentation data. Scores are interest indices, not probabilities."""
    validate(profile)
    scores, allowed = _scores(profile), _allowed(profile)
    goal_path = _goal(profile, scores, allowed)
    counts = {p: row["count"] for p, row in profile["paths"].items()}
    steps = {p: n % _ROUND for p, n in counts.items()}
    rounds = {p: n // _ROUND for p, n in counts.items()}
    progress = steps.get(goal_path, 0)
    if goal_path:
        goal = f"想和你继续{LABELS[goal_path]}，还差 {_ROUND - progress} 步就完成一轮啦。"
    elif not allowed:
        goal = "我先安静等你选。"
    else:
        goal = "想和你一起试试，三步走完一轮。"
    if not allowed:
        reason = "四个方向都暂停了主动邀请。"
    elif profile["recent"]:
        path = profile["recent"][-1]
        if profile["paths"][path]["ratings"][-1] == -1:
            reason = f"你说不喜欢{LABELS[path]}，在你重新选择前，我不会主动提。"
        else:
            path = goal_path or path
            ratings = profile["paths"][path]["ratings"]
            reason = (
                f"{LABELS[path]}最近 {len(ratings)} 次，收到 {ratings.count(1)} 次喜欢、"
                f"{ratings.count(-1)} 次不喜欢。"
            )
    elif profile["gestures"]:
        g = profile["gestures"]
        reason = f"最近轻摸 {g.count('touch')} 次、长摸 {g.count('hold')} 次、转动 {g.count('play')} 次。"
    else:
        reason = "还没有一起做过活动，四个方向从同一起点开始。"
    return {
        "scores": scores,
        "goal": goal,
        "goal_path": goal_path,
        "progress": progress,
        "reason": reason,
        "steps": steps,
        "rounds": rounds,
        "completed": sum(rounds.values()),
        "muted": list(profile["muted"]),
        "last": _last(profile),
        "journal": _journal(profile),
    }
