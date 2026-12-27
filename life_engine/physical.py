"""Connect a sensor-enabled body. The default session has no identity or disk state."""

import argparse
import re
import signal
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import NamedTuple

from .behavior import evolve, sample_state
from .main import advance, send_to_device
from .mind import Encounters
from .session import open_board
from .storage import StorageError, Store

QUERY = b"EVE_SENSORS?\n"
EVENTS = {b"EVE_IN|touch": "touch", b"EVE_IN|hold": "hold",
          b"EVE_IN|play": "play", b"EVE_IN|call": "call"}
LABELS = {"touch": "短摸", "hold": "长摸", "call": "呼唤", "play": "转动"}
TICK_SECONDS = 5


class Reading(NamedTuple):
    touch: int
    baseline: int
    light: int
    imu: int
    speed: int
    voice: int

    def allows(self, event):
        return (event in ("touch", "hold") or (event == "play" and self.imu != 0)
                or (event == "call" and self.voice == 1))


def parse_reading(line):
    if not re.fullmatch(rb"EVE_SENSE(?:\|[0-9]{1,5}){6}", line):
        return None
    data = Reading(*map(int, line.split(b"|")[1:]))
    if (data.touch > 65535 or data.baseline > 65535 or data.light > 4095
            or data.imu not in (0, 0x68, 0x69) or data.speed > 250
            or (data.speed and not data.imu) or data.voice > 1):
        return None
    return data


def frames(port):
    """Preserve partial frames across timeouts. Drop oversized lines in full."""
    buf = b""
    while True:
        part = port.read_until(b"\n", 96)
        if len(buf) < 96:
            buf += part
        if part.endswith(b"\n"):
            line = buf[:-1].removesuffix(b"\r") if len(buf) < 96 else b""
            buf = b""
            yield line
        else:
            yield b""


def display(port, state):
    if not send_to_device(port, state):
        raise OSError("OLED 状态发送失败，请检查串口后重启。")


def run(port, stop, *, store=None, seconds=None, clock=time.monotonic, report=print):
    live = store is not None
    start = query_at = clock()
    expiry = start + 10
    state = reading = pending = None
    encounters = Encounters()
    stream = frames(port)
    with ExitStack() as stack:
        while not stop.is_set():
            now = clock()
            if now >= query_at:
                if port.write(QUERY) != len(QUERY):
                    raise OSError("传感器查询未发完整。")
                query_at = now + 3
            line = next(stream)
            now = clock()
            if stop.is_set():
                break
            if now >= expiry:
                raise OSError("未收到有效传感器数据，请检查固件、D4 和串口。")
            if state is not None and seconds is not None and now >= end:
                break
            if line.startswith(b"OLED_INIT_FAILED"):
                raise OSError("OLED 初始化失败，请断电检查接线。")
            if state is not None and line == b"EVE_BODY_READY":
                raise OSError("板卡重新启动，已停止本次连接。")
            if line in EVENTS:
                event = EVENTS[line]
                if state is not None and reading.allows(event):
                    # Learn order even within one tick, but commit only at the tick boundary.
                    encounters.observe(state, event, now)
                    pending = event
                    report(f"收到 {event}（{LABELS[event]}），本轮按最后一次互动更新体力。")
                continue
            data = parse_reading(line)
            if data is None:
                continue
            if not live:
                report(f"D4 {data.touch}/{data.baseline}  D34 {data.light}  "
                       f"MPU {hex(data.imu) if data.imu else '-'}  {data.speed}°/s  "
                       f"0x64 {data.voice}")
            if not data.baseline or not data.touch:
                if state is not None:
                    raise OSError("触摸校准中断，已停止本次连接。")
                continue
            reading = data
            expiry = now + 2
            if state is None:
                if live:
                    stack.enter_context(store.writer())
                    state = store.load()
                else:
                    state = sample_state()
                view = b"EVE_FACE|LIVE\n" if live else b"EVE_FACE|TEST\n"
                if port.write(view) != len(view):
                    raise OSError("表情模式设置失败。")
                display(port, state)
                report("校准完成。每 5 秒更新一次，Ctrl+C 停止。")
                tick_at = now + TICK_SECONDS
                end = now + seconds if seconds is not None else None
                continue
            # Only a fresh, valid sensor frame can trigger a tick. No catch-up on stalls.
            if now >= tick_at:
                decisions = []
                if live:
                    action = advance(store, state, pending, previous=encounters.previous,
                                     decisions=decisions)
                else:
                    action = evolve(state, pending, previous=encounters.previous,
                                    decisions=decisions)
                display(port, state)
                report(f"周期 {state['ticks']}  输入 {pending or '-'}  动作 {action}  "
                       f"探索倾向 {state['memory']['bias']:+.3f}")
                if decisions:
                    report(decisions[0].describe())
                pending = None
                tick_at = now + TICK_SECONDS
        if live and state is not None:
            store.log("shutdown", state, "Physical session stopped.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", help="CH340 serial port, auto-detect if unique")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="continue the existing identity")
    mode.add_argument("--seconds", type=int, help="limit TEST time after calibration")
    args = parser.parse_args()
    if args.seconds is not None and args.seconds < 1:
        parser.error("--seconds must be positive")
    store = Store(Path(__file__).resolve().parent.parent) if args.live else None
    print("正式模式，将续跑并保存已有个体。" if args.live else "TEST 试玩，不读取或写入个人存档。")
    print("正在连接，校准时请勿触摸。", flush=True)
    stop = threading.Event()
    previous = signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        with open_board(args.port) as port:
            print(f"已打开 {port.port}，等待 E.V.E. 传感器回应。", flush=True)
            run(port, stop, store=store, seconds=args.seconds)
    except (ImportError, OSError, ValueError, StorageError) as exc:
        parser.exit(1, f"[E.V.E.] 已停止。{exc}\n")
    finally:
        signal.signal(signal.SIGINT, previous)


if __name__ == "__main__":
    main()
