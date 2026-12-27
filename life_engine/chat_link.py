"""One optional serial worker per chat connection. No widget access here."""

import threading
import time

from .chat_eyes import ChatEyes

HEARTBEAT_SECONDS = 1.0


class EyeLink:
    """UI calls never wait for the device. Only the most recent pose is useful."""

    def __init__(self, outbox, port=None):
        self._outbox = outbox
        self._port = port
        self._wake = threading.Condition()
        self._closed = False
        self._pose = None
        self._thread = None

    def start(self):
        with self._wake:
            if self._thread is None and not self._closed:
                self._thread = threading.Thread(target=self._run, name="EVE-eyes", daemon=True)
                self._thread.start()

    def show(self, expression):
        with self._wake:
            if not self._closed:
                self._pose = expression
                self._wake.notify()

    def close(self):
        with self._wake:
            self._closed = True
            self._pose = None
            self._wake.notify()

    def _run(self):
        eyes = None
        connected = False
        status = "眼睛已断开"
        try:
            if self._closed:
                return
            eyes = ChatEyes(self._port)
            port = eyes.connect()
            if self._closed:
                return
            connected = True
            self._outbox.put(("connected", port))
            deadline = time.monotonic() + HEARTBEAT_SECONDS
            while True:
                with self._wake:
                    self._wake.wait_for(
                        lambda: self._closed or self._pose is not None,
                        timeout=max(0, deadline - time.monotonic()),
                    )
                    if self._closed:
                        return
                    pose, self._pose = self._pose, None
                # Never hold the UI's condition while doing blocking serial I/O.
                if pose is not None:
                    eyes.show(pose)
                if not self._closed and time.monotonic() >= deadline:
                    for event in eyes.heartbeat():
                        if self._closed:
                            return
                        self._outbox.put(("gesture", event))
                    deadline = time.monotonic() + HEARTBEAT_SECONDS
        except OSError:
            if not self._closed:
                status = (
                    "眼睛连接中断，请重新连接" if connected else "眼睛未连接，请检查 USB 和串口"
                )
        finally:
            self.close()
            if eyes is not None:
                eyes.close()
            self._outbox.put(("disconnected", status))
