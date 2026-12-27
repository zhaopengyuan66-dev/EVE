"""Optional two-beat eye suggestions. Public methods run on the engine thread.

An accepted offer starts at most one daemon worker. Only poll publishes a pair
and only once. Invalidating a dispatched request cannot undo its cost.
"""

import json
import threading

from . import conversation

_SCENES = ("hold", "touch", "play", "pattern")
_COOLDOWN = 300
_FRESH = 12
_PROMPT = (
    "为像素小伙伴设计有趣、亲近的两拍眼神。hold 长摸，touch 轻摸，play 转动，"
    "pattern 发现互动规律。根据情景、体力和好奇心的档位选两个不同表情，"
    "只用 calm、curious、listen、happy、sleep。"
    '仅返回 JSON 对象，reply 为用英文逗号连接的两个词且不含空格，expression 固定为 "calm"。'
)


def _number(value, limit):
    # Reject bools, non-finite values and custom objects before serialization.
    return type(value) in (int, float) and 0 <= value <= limit


def _band(value):
    return "low" if value < 35 else "mid" if value < 70 else "high"


def _body(scene, energy, curiosity):
    # No conversation history, raw readings, time, identity or free-form text.
    tags = {"scene": scene, "energy": _band(energy), "curiosity": _band(curiosity)}
    payload = {
        "model": "deepseek-flash",
        "messages": [
            {"role": "system", "content": _PROMPT},
            {"role": "user", "content": json.dumps(tags, separators=(",", ":"))},
        ],
        "response_format": {"type": "json_object"},
        "thinking": {"type": "disabled"},
        "stream": False,
        "max_tokens": 48,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()


class _Job(threading.Thread):
    """Keep credentials and arbitrary response content local to run()."""

    def __init__(self, body, now):
        super().__init__(name="EVE-eyes", daemon=True)
        self.body = body
        self.start_time = now
        self.cancel = threading.Event()
        self.outcome = "error"
        self.pair = None

    def run(self):
        try:
            if self.cancel.is_set():
                return
            key = conversation.load_key()
            if not key:
                self.outcome = "unavailable"
                return
            if self.cancel.is_set():
                return
            text = conversation.request(self.body, key).text
            self.outcome = "invalid"
            if type(text) is str:
                words = text.split(",")
                if len(words) == 2 and all(w in conversation.EYES for w in words):
                    self.pair = (words[0], words[1])
                    self.outcome = "ok"
        except Exception:  # noqa: BLE001 - never expose worker credentials or response text
            self.outcome = "error"


class Adviser:
    def __init__(self, enabled=True):
        self._status = "idle" if enabled is True else "disabled"
        self._job = None
        self._next = 0

    @property
    def status(self):
        return self._status

    def offer(self, scene, energy, curiosity, now) -> bool:
        """True means a worker was started, not that the service accepted a request."""
        if (
            self._status in ("disabled", "closed", "unavailable")
            or type(scene) is not str
            or scene not in _SCENES
            or not _number(energy, 100)
            or not _number(curiosity, 100)
            or not _number(now, 2**53)
            or now < self._next
        ):
            return False
        if self._job is not None:
            # At least five minutes old. Reap a finished worker, but never
            # overlap a slow one even after invalidation or cooldown expiry.
            self.poll(now)
            if self._job is not None or self._status == "unavailable":
                return False
        self._next = now + _COOLDOWN
        try:
            job = _Job(_body(scene, energy, curiosity), now)
            job.start()
        except (RuntimeError, OSError):
            self._status = "error"
            return False
        self._job = job
        self._status = "pending"
        return True

    def poll(self, now) -> tuple[str, str] | None:
        """Observe completion without waiting. Age starts at the original interaction."""
        job = self._job
        if job is None:
            return None
        fresh = _number(now, 2**53) and 0 <= now - job.start_time < _FRESH
        if not fresh and not job.cancel.is_set():
            job.cancel.set()
            self._status = "expired"
        if job.is_alive():
            return None
        self._job = None
        if job.outcome == "unavailable":
            self._status = "unavailable"
        elif not job.cancel.is_set():
            self._status = job.outcome
            return job.pair
        return None

    def invalidate(self):
        """Drop interest in the old scene while preserving its request cooldown."""
        if self._job is not None:
            self._job.cancel.set()
            self._status = "cancelled"

    def close(self):
        """Disallow further requests. A dispatched call may finish in the daemon."""
        self.invalidate()
        self._job = None
        self._status = "closed"
