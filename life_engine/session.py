"""Interaction controller. A click queues one input, never an extra tick."""

import time
from contextlib import ExitStack
from pathlib import Path

from .behavior import INPUTS, evolve, sample_state
from .main import advance, send_to_device
from .mind import Encounters
from .storage import Store, upgrade


def board_port(ports, requested=None):
    candidates = sorted({p.device for p in ports if (p.vid, p.pid) == (0x1A86, 0x7523)})
    if not candidates:
        raise OSError("没有发现 CH340，请检查 USB 数据线和电源。")
    if requested is not None:
        for device in candidates:
            if device.casefold() == requested.casefold():
                return device
        raise OSError(f"{requested} 上没有 CH340。可用端口 {', '.join(candidates)}。")
    if len(candidates) != 1:
        raise OSError(f"发现多个 CH340（{', '.join(candidates)}），请用 --port 指定 E.V.E. 的端口。")
    return candidates[0]


def open_board(port=None):
    import serial
    from serial.tools.list_ports import comports

    return serial.Serial(board_port(comports(), port), 115200, timeout=0.2, write_timeout=1)


class Session:
    def __init__(self, root: Path | None = None, port=None):
        self.store = Store(root) if root is not None else None
        self.port = port if self.store else None
        self.device = None
        self.link = "离线试玩" if not self.store else "尚未连接"
        self.state = upgrade(self.store.inspect()[0]) if self.store else sample_state()
        self.pending = None
        self.resources = None
        self.reaction = ""
        self.prediction = ""

    @property
    def playing(self):
        return self.resources is not None

    def start(self):
        if self.playing:
            return
        with ExitStack() as stack:
            self.encounters = Encounters()
            self.prediction = ""
            if self.store:
                stack.enter_context(self.store.writer())
                self.state = self.store.load()
                self.reaction = ""
                self.link = "仅电脑"
                if self.port:
                    try:
                        self.device = stack.enter_context(open_board(self.port))
                        self.link = self.port + " 已打开"
                    except (OSError, ImportError, ValueError):
                        self.link = self.port + " 不可用 · 仅电脑"
            self.resources = stack.pop_all()

    def queue(self, key):
        if key is not None and key not in INPUTS:
            raise ValueError("Unknown stimulus")
        if self.playing:
            self.pending = key

    def step(self):
        if not self.playing:
            raise RuntimeError("Session paused")
        stimulus, self.pending = self.pending, None
        s = self.state
        bias = s["memory"]["bias"]
        decisions = []
        if stimulus:
            self.encounters.observe(s, stimulus, time.monotonic())
        if self.store:
            advance(self.store, s, stimulus, previous=self.encounters.previous, decisions=decisions)
        else:
            evolve(s, stimulus, previous=self.encounters.previous, decisions=decisions)
        self.prediction = decisions[0].describe() if decisions else ""
        if self.device and not send_to_device(self.device, s):
            self.link = "连接中断 · 仅电脑"
            self.device = None
        if stimulus:
            self.reaction = f"{bias:+.3f}  →  {s['memory']['bias']:+.3f}"

    def pause(self, *, failed=False):
        resources, self.resources = self.resources, None
        self.pending = self.device = None
        if not resources:
            return
        with resources:
            if self.store:
                self.link = "已断开"
                if not failed:
                    self.store.log("shutdown", self.state, "Interaction window paused.")
