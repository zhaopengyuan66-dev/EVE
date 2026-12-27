"""UI-free runner. Never creates an identity or starts an embedded web server."""

import argparse
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from .adviser import Adviser
from .body_link import BodyLink
from .body_mind import BodyMind
from .brain import Brain
from .companion import Companion
from .control import Control
from .storage import StorageError


class Runtime:
    """All learning, snapshots and display decisions run on the writer's thread."""

    def __init__(self, life, body, adviser, now):
        self.brain = Brain(life, now=now)
        self.mind = BodyMind(self.brain, adviser)
        self.body = body
        self.last_frame = None
        if not body:
            self.mind.scene = "仅本机运行"

    def advance(self, now, when):
        mind = self.mind
        if self.body:
            for kind, value in self.body.poll():
                if kind == "gesture":
                    mind.receive(value, now, when)
                else:
                    mind.link(kind, value, now)
        if now >= self.brain.next_tick:
            mind.review(now, when)
            self.brain.tick(now)
        pose = mind.animate(now, when)
        frame = (self.brain.state["ticks"], pose)
        if self.body and frame != self.last_frame:
            self.body.show(self.brain.state, pose)
            self.last_frame = frame

    def close(self):
        self.mind.adviser.close()
        if self.body:
            self.body.close()


def run(root, stop, *, offline=False, no_board=False, port=None):
    """Acquire the OS lock before the serial port. Stop without extra idle ticks."""
    control = runtime = None
    failed = True
    try:
        with Companion(root) as life:
            control = Control(root)
            runtime = Runtime(
                life, None if no_board else BodyLink(port), Adviser(not offline), time.monotonic()
            )
            try:
                if runtime.body:
                    runtime.body.start()
                next_report = next_check = 0
                while not stop.is_set():
                    now = time.monotonic()
                    if now >= next_check:
                        if control.stopping():
                            break
                        next_check = now + 0.25
                    runtime.advance(now, datetime.now().astimezone())
                    if now >= next_report:
                        control.publish(runtime.mind.report())
                        next_report = now + 2
                    stop.wait(0.05)
            finally:
                runtime.close()
        failed = False
    finally:
        # Store.__exit__ must have committed an outstanding gesture and logged
        # shutdown before the launcher can report a successful stop.
        if control:
            control.finish(runtime.mind.report() if runtime else {}, failed=failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live", action="store_true", required=True, help="resume an existing life only"
    )
    parser.add_argument("--port")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--no-board", action="store_true")
    args = parser.parse_args(argv)
    stop = threading.Event()

    def signal_stop(*_):
        stop.set()

    signal.signal(signal.SIGINT, signal_stop)
    signal.signal(signal.SIGTERM, signal_stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal_stop)
    try:
        run(
            Path(__file__).resolve().parent.parent,
            stop,
            offline=args.offline,
            no_board=args.no_board,
            port=args.port,
        )
    except (StorageError, OSError, ValueError) as exc:
        if sys.stderr:
            print(
                "后台已停止。请核对存档、备份和写锁。",
                str(exc) if isinstance(exc, StorageError) else type(exc).__name__,
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
