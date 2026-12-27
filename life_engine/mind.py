"""Small, local model of which interaction tends to follow another."""

from collections import Counter
from typing import NamedTuple

GESTURES = ("touch", "hold", "play", "call")
LABELS = {"touch": "短摸", "hold": "长摸", "play": "玩耍", "call": "呼唤"}
WINDOW_SECONDS = 10
LIMIT = 8
CONTEXTS = GESTURES + tuple(f"{a}>{b}" for a in GESTURES for b in GESTURES)


def empty_habits():
    return {key: [] for key in CONTEXTS}


def valid_habits(rows):
    return (isinstance(rows, dict) and set(rows) == set(CONTEXTS)
            and all(isinstance(row, list) and len(row) <= LIMIT
                    and all(item in GESTURES for item in row) for row in rows.values()))


class Encounters:
    """Keep the previous real event in this session only. Never learn from outputs."""

    def __init__(self):
        self.last = None
        self.previous = None

    def observe(self, state, event, now):
        if event not in GESTURES:
            raise ValueError("Unknown interaction")
        prior = None
        if self.last is not None:
            cue, when = self.last
            if 0 <= now - when <= WINDOW_SECONDS:
                prior = cue
                keys = [cue]
                if self.previous:
                    keys.append(f"{self.previous}>{cue}")
                for key in keys:
                    row = state["habits"][key]
                    row.append(event)
                    del row[:-LIMIT]
        self.previous = prior
        self.last = event, now
        return prior


class Decision(NamedTuple):
    prediction: str | None
    hits: int
    samples: int
    action: str | None
    reason: str
    context: str

    def describe(self):
        if not self.prediction:
            return f"还在观察，已见 {self.samples} 次后续互动"
        prefix = "结合上一步，" if ">" in self.context else ""
        return f"{prefix}预计{LABELS[self.prediction]}（{self.hits}/{self.samples}） · {self.reason}"


def plan(state, cue, previous=None):
    """Predict one input ahead. Abstain on sparse or conflicting evidence."""
    rows = state["habits"]
    key = f"{previous}>{cue}" if previous else cue
    # Back off to a single cue only if the longer context is sparse. A known
    # ambiguous context must not be overruled by an unrelated aggregate.
    if len(rows[key]) < 3:
        key = cue
    row = rows[key]
    counts = Counter(row).most_common(1)
    prediction, hits = counts[0] if counts else (None, 0)
    # Require unanimous early evidence. Allow one exception after 7 observations.
    if hits < 3 or len(row)-hits > int(len(row) >= 7):
        return Decision(None, hits, len(row), None, "证据不足", key)

    # State already includes the current gesture. Budget for the likely next
    # interaction before deciding whether to spend energy or add activity now.
    energy = state["energy"] - 0.85 - (1.5 if prediction == "play" else 0)
    activity = state["activity"] + (7 if prediction == "play" else 0)
    if energy < 25:
        action, reason = "resting", "先歇一会儿"
    elif activity + (5 if prediction == "play" else 0) > 78:
        action, reason = "settling", "慢下来"
    elif prediction == "play":
        action, reason = "pulsing", "准备一起玩"
    elif prediction == "call":
        action, reason = "listening", "等你叫我"
    else:
        action, reason = "observing", "安静陪你"
    return Decision(prediction, hits, len(row), action, reason, key)
