"""Synchronous, optional chat display. Call from one worker, never the UI thread."""

import time
from contextlib import contextmanager, suppress

from . import physical, session
from .behavior import sample_state
from .main import frame_bytes

# Only these fixed frames can reach the board. No conversation or identity data.
EXPRESSIONS = {
    "calm": ("calm", "observing"),
    "listen": ("calm", "listening"),
    "happy": ("active", "pulsing"),
    "sleep": ("quiet", "resting"),
    "curious": ("curious", "wondering"),
}


class ChatEyes:
    """A TEST-mode connection, with no life ticks, storage, or network access."""

    def __init__(self, port=None):
        self._requested = port
        self._port = self._stream = self._reading = None

    def close(self):
        port = self._port
        self._port = self._stream = self._reading = None
        if port is not None:
            with suppress(OSError, ValueError):
                port.close()

    @contextmanager
    def _guard(self):
        try:
            yield
        except OSError:
            self.close()
            raise
        except (ImportError, ValueError) as exc:
            self.close()
            raise OSError("无法使用串口，请检查 pyserial、USB 和端口。") from exc

    def _write(self, payload):
        if self._port is None:
            raise OSError("眼睛尚未连接。")
        if self._port.write(payload) != len(payload):
            raise OSError("串口发送不完整，请重新连接。")

    def connect(self):
        """Wait for calibrated E.V.E. telemetry before sending the first expression."""
        self.close()
        with self._guard():
            self._port = session.open_board(self._requested)
            self._stream = physical.frames(self._port)
            self._poll(starting=True)
            self._write(b"EVE_FACE|TEST\n")
            self.show("calm")
            return self._port.port

    def show(self, expression):
        with self._guard():
            if expression not in EXPRESSIONS:
                raise OSError("不支持这种眼睛表情。")
            mood, action = EXPRESSIONS[expression]
            self._write(frame_bytes(dict(sample_state(), mood=mood, last_action=action)))

    def heartbeat(self):
        """Call about every two seconds. Return accepted events in arrival order."""
        with self._guard():
            return self._poll(starting=False)

    def _poll(self, *, starting):
        deadline = time.monotonic() + (10 if starting else 2)
        query_at = 0
        events = []
        fresh = False
        while time.monotonic() < deadline:
            if time.monotonic() >= query_at:
                self._write(physical.QUERY)
                query_at = time.monotonic() + 2
            line = next(self._stream)
            if line.startswith(b"OLED_INIT_FAILED"):
                raise OSError("OLED 初始化失败，请断电检查接线。")
            if line == b"EVE_BODY_READY" and not starting:
                raise OSError("板卡已重启，请重新连接。")
            data = physical.parse_reading(line)
            if data is not None:
                if not data.touch or not data.baseline:
                    if starting:
                        continue
                    raise OSError("触摸校准中断，请重新连接。")
                self._reading = data
                if starting:
                    return []
                fresh = True
            elif not starting and line in physical.EVENTS:
                event = physical.EVENTS[line]
                if self._reading.allows(event):
                    events.append(event)
            if fresh and not self._port.in_waiting:
                return events
        raise OSError("未收到有效的 E.V.E. 数据，请检查 USB 和固件。")
