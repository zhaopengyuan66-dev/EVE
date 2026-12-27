"""Live body transport. One serial worker, no engine, UI or persistence."""

import threading
from collections import deque
from contextlib import suppress
from time import monotonic

from . import physical, session
from .chat_eyes import EXPRESSIONS
from .main import frame_bytes
from .storage import ACTIONS, MOODS

CALIBRATION_TIMEOUT = 10.0
SENSOR_TIMEOUT = 2.5
QUERY_INTERVAL = 2.0
RETRY_MIN, RETRY_MAX = 1.0, 16.0
MAX_PENDING = 64


class _Lost(OSError):
    """Only these fixed messages may be displayed to the user."""


def _frame(state, expression):
    # Serialize on the calling thread. Never hand a mutable life or private data
    # to the serial worker, even when the port is unavailable for a long time.
    values = {key: state[key] for key in ("energy", "curiosity", "activity")}
    seed = state["form_seed"]
    if any(type(v) not in (int, float) or not 0 <= v <= 100 for v in values.values()):
        raise ValueError("状态数值必须在 0 到 100 之间。")
    if type(seed) is not int or not 0 <= seed <= 9999:
        raise ValueError("形态种子无效。")
    if expression is None:
        mood, action = state["mood"], state["last_action"]
        if mood not in MOODS or action not in ACTIONS:
            raise ValueError("状态表情无效。")
    elif expression in EXPRESSIONS:
        mood, action = EXPRESSIONS[expression]
    else:
        raise ValueError("未知表情。")
    return frame_bytes(dict(values, form_seed=seed, mood=mood, last_action=action))


def _write(port, payload):
    if port.write(payload) != len(payload):
        raise _Lost("串口发送不完整")


class BodyLink:
    """One-shot lifecycle. A reconnect always displays the newest requested state."""

    def __init__(self, port=None):
        self._requested = port
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._events = deque(maxlen=MAX_PENDING)
        self._thread = self._device = self._latest = self._status = None

    def start(self):
        with self._lock:
            if self._thread is None and not self._stop.is_set():
                self._thread = threading.Thread(target=self._run, name="EVE-body", daemon=True)
                self._thread.start()

    def show(self, state, expression=None):
        payload = _frame(state, expression)
        with self._lock:
            if not self._stop.is_set():
                self._latest = payload

    def poll(self):
        with self._lock:
            events = list(self._events)
            self._events.clear()
            return events

    def _emit(self, kind, value):
        event = (kind, value)
        with self._lock:
            if self._stop.is_set():
                return
            if kind in ("connected", "disconnected"):
                if event == self._status:
                    return
                self._status = event
            if kind == "sensor" and self._events and self._events[-1][0] == "sensor":
                self._events.pop()
            if len(self._events) == MAX_PENDING:
                # Prefer dropping old telemetry over a gesture or connection transition.
                for target in ("sensor", "gesture"):
                    i = next((i for i, (k, _) in enumerate(self._events) if k == target), None)
                    if i is not None:
                        del self._events[i]
                        break
            self._events.append(event)

    def close(self):
        self._stop.set()
        with self._lock:
            worker, port = self._thread, self._device
            self._latest = None
            self._events.clear()
        if port is not None:
            with suppress(OSError, ValueError, AttributeError):
                port.cancel_read()
        if worker is not None and worker is not threading.current_thread():
            # open_board uses a 200 ms read timeout and a 1 s write timeout.
            worker.join(1.3)
            if worker.is_alive():
                self._release()
                worker.join(0.3)

    def _release(self):
        with self._lock:
            port, self._device = self._device, None
        if port is not None:
            with suppress(OSError, ValueError):
                port.close()

    def _run(self):
        delay = RETRY_MIN
        while not self._stop.is_set():
            started = monotonic()
            port = None
            try:
                # open_board selects a single CH340, never probes unrelated ports.
                port = session.open_board(self._requested)
                with self._lock:
                    self._device = port
                self._listen(port)
                return
            except _Lost as exc:
                reason = str(exc)
            except ImportError:
                reason = "未安装串口支持"
            except (OSError, ValueError, StopIteration):
                reason = "USB 连接中断" if port is not None else "未找到可用的 CH340 端口"
            finally:
                self._release()
            self._emit("disconnected", reason)
            if monotonic() - started >= RETRY_MAX:
                delay = RETRY_MIN
            if self._stop.wait(delay):
                return
            delay = min(RETRY_MAX, delay * 2)

    def _listen(self, port):
        stream = physical.frames(port)
        query_at = monotonic()
        deadline = query_at + CALIBRATION_TIMEOUT
        reading = sent = None
        while not self._stop.is_set():
            now = monotonic()
            if now >= query_at:
                _write(port, physical.QUERY)
                query_at = now + QUERY_INTERVAL
            if reading is not None:
                with self._lock:
                    latest = self._latest
                if latest is not None and latest != sent:
                    _write(port, latest)
                    sent = latest
            line = next(stream)
            if self._stop.is_set():
                return
            now = monotonic()
            if now >= deadline:
                raise _Lost("触摸校准超时" if reading is None else "传感器响应超时")
            if line.startswith(b"OLED_INIT_FAILED"):
                raise _Lost("小屏初始化失败")
            if reading is not None and line == b"EVE_BODY_READY":
                raise _Lost("板卡已重启")
            data = physical.parse_reading(line)
            if data is not None:
                if not data.touch or not data.baseline:
                    if reading is not None:
                        raise _Lost("触摸校准中断")
                    continue
                if reading is None:
                    _write(port, b"EVE_FACE|LIVE\n")
                    self._emit("connected", port.port)
                reading = data
                deadline = now + SENSOR_TIMEOUT
                self._emit("sensor", reading)
            elif reading is not None:
                gesture = physical.EVENTS.get(line)
                if gesture in ("touch", "hold", "play") and reading.allows(gesture):
                    self._emit("gesture", gesture)
