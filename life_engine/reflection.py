"""Local, session-scoped hypotheses about interaction order.

Call observe(gesture, monotonic_seconds) exactly once per accepted human input,
alongside the normal Encounters update. Call review(state, monotonic_seconds)
when idle to propose an Insight or None. Only Encounters writes the histories.
The next matching cue arms a proposal. Only the subsequent real gesture can
test it. Silence is not a negative response. feedback holds the latest result.
"""

from collections import Counter
from dataclasses import dataclass

from .mind import CONTEXTS, GESTURES, LIMIT, WINDOW_SECONDS


@dataclass(frozen=True)
class Insight:
    key: str
    summary: str
    evidence: str
    question: str
    expression: str


_NOUN = {"touch": "轻摸", "hold": "长摸", "play": "转动", "call": "呼唤"}
_VERB = {"touch": "轻轻摸我一下", "hold": "按住触摸片", "play": "转动我", "call": "呼唤我"}
_POSE = {"touch": "happy", "hold": "calm", "play": "curious", "call": "listen"}


@dataclass(frozen=True)
class _Pattern:
    cues: tuple[str, ...]
    outcome: str
    hits: int
    samples: int

    @property
    def phrase(self):
        return "再".join(_NOUN[g] for g in self.cues)

    def insight(self):
        repeat = "再" if self.cues[-1] == self.outcome else ""
        action = repeat + _VERB[self.outcome]
        evidence = (
            f"最近 {self.samples} 次在 {WINDOW_SECONDS} 秒内有后续互动，"
            f"其中 {self.hits} 次接着是{_NOUN[self.outcome]}。"
        )
        if "call" in (*self.cues, self.outcome):
            evidence += "呼唤包括文字消息。"
        return Insight(
            key=">".join(self.cues) + "→" + self.outcome,
            summary=f"{self.phrase}后，你常常会{action}。",
            evidence=evidence,
            question=f"下次{self.phrase}后，你还会{action}吗？",
            expression=_POSE[self.outcome],
        )


def _patterns(rows):
    """Use mind.plan's support threshold. A recent contradiction also vetoes."""
    options = {}
    for context in CONTEXTS:
        row = rows.get(context, ())[-LIMIT:]
        if len(row) < 3 or any(event not in GESTURES for event in row):
            continue
        cues = tuple(context.split(">"))
        outcome, hits = Counter(row).most_common(1)[0]
        # None marks a known but ambiguous context, not a reason to back off.
        options[cues] = None
        if hits < 3 or len(row) - hits > int(len(row) >= 7) or row[-1] != outcome:
            continue
        if cues[-1] == outcome == "call":
            continue
        options[cues] = _Pattern(cues, outcome, hits, len(row))
    return options


class Reflection:
    def __init__(self):
        self.feedback = ""
        self._last = None
        self._recent = ()
        self._idea = self._pending = None
        self._veto = set()
        self._blocked = set()

    def break_sequence(self):
        self._pending = self._last = None
        self._recent = ()

    def _expire(self, now):
        if self._last is not None and not 0 <= now - self._last <= WINDOW_SECONDS:
            self.break_sequence()

    def observe(self, gesture, monotonic_seconds):
        """Check a prediction made before this input; never count model actions."""
        if gesture not in GESTURES:
            raise ValueError("Expected a real interaction")
        self._expire(monotonic_seconds)
        # A rejected proposal needs fresh matching evidence before reconsideration.
        for size in range(1, len(self._recent) + 1):
            self._blocked.discard((self._recent[-size:], gesture))
        trial, self._pending = self._pending, None
        if trial:
            if gesture == trial.outcome:
                self.feedback = f"猜对啦！{trial.phrase}后，接着是{_NOUN[gesture]}。"
            else:
                self.feedback = (
                    f"这次猜错了。我以为会是{_NOUN[trial.outcome]}，"
                    f"其实是{_NOUN[gesture]}。我再观察看看。"
                )
                for size in range(1, len(self._recent) + 1):
                    self._blocked.add((self._recent[-size:], trial.outcome))
                self._idea = None
        self._last = monotonic_seconds
        self._recent = (*self._recent, gesture)[-2:]
        if self._idea and self._recent not in self._veto:
            cues = self._idea.cues
            if self._recent[-len(cues) :] == cues:
                self._pending = self._idea

    def review(self, state, monotonic_seconds):
        """Return a stable proposal from bounded histories, without changing state."""
        self._expire(monotonic_seconds)
        if self._pending:
            return self._pending.insight()
        patterns = _patterns(state.get("habits", {}))
        candidates = []
        for cues, pattern in patterns.items():
            if pattern is None or (cues, pattern.outcome) in self._blocked:
                continue
            generic = patterns.get(cues[-1:])
            if len(cues) == 2 and generic and generic.outcome == pattern.outcome:
                continue  # Avoid adding an unnecessary condition to the same idea.
            candidates.append(pattern)
        self._idea = max(
            candidates,
            key=lambda p: (p.hits, -p.samples, len(p.cues)),
            default=None,
        )
        if not self._idea:
            return None
        # A reliable or ambiguous longer context overrides a one-cue proposal.
        self._veto = {
            cues
            for cues, p in patterns.items()
            if len(cues) == 2 and (not p or p.outcome != self._idea.outcome)
        }
        return self._idea.insight()
