from __future__ import annotations

import argparse
import math
import signal
import threading
import time
from pathlib import Path

from .behavior import choose_action, evolve, initial_state

__all__ = [
    "advance",
    "choose_action",
    "evolve",
    "frame_bytes",
    "initial_state",
    "main",
    "send_to_device",
]


def frame_bytes(s):
    # Protocol: EVE|energy|curiosity|activity|mood|action|seed
    return "EVE|{:.0f}|{:.0f}|{:.0f}|{}|{}|{}\n".format(
        s["energy"], s["curiosity"], s["activity"], s["mood"], s["last_action"], s["form_seed"]
    ).encode("utf-8")


def send_to_device(serial_conn, s):
    if not serial_conn:
        return
    try:
        frame = frame_bytes(s)
        if serial_conn.write(frame) != len(frame):
            raise OSError("short write")
        return True
    except (OSError, ValueError) as exc:
        print(f"[E.V.E.] Serial write failed: {exc}")
        return False


def advance(store, state, stimulus=None, *, previous=None, decisions=None):
    """One input at most per tick. Commit before sending anything to the display."""
    old = state["memory"]["bias"]
    if decisions is None:
        decisions = []
    action = evolve(state) if stimulus is None else evolve(
        state, stimulus, previous=previous, decisions=decisions)
    m = state["memory"]
    store.save(state)
    store.log(
        "interaction" if stimulus else "autonomous_action",
        state,
        action,
        stimulus=stimulus,
        signal=m["last"]["signal"] if stimulus else None,
        bias_before=old,
        bias_after=m["bias"],
        forecast=decisions[-1]._asdict() if stimulus and decisions else None,
    )
    return action


def describe(state):
    print(
        f"[E.V.E.] id={state['id']} born={state['born']} "
        f"ticks={state['ticks']} form_seed={state['form_seed']}"
    )
    if "memory" in state:
        print(
            f"[E.V.E.] contacts={state['memory']['count']} "
            f"exploration_bias={state['memory']['bias']:+.4f}"
        )
    if "habits" in state:
        print(f"[E.V.E.] retained_transitions={sum(len(v) for k,v in state['habits'].items() if '>' not in k)}")


def run(store, args, stop):
    state = store.load()
    describe(state)
    serial_conn = None
    try:
        if args.port:
            try:
                import serial

                serial_conn = serial.Serial(args.port, 115200, timeout=0.2, write_timeout=1)
                stop.wait(2)
                print(f"[E.V.E.] Opened serial port {args.port}.")
            except (ImportError, OSError, ValueError) as exc:
                print(f"[E.V.E.] Could not open serial port: {exc}")
                print("[E.V.E.] Continuing in computer-only mode.")

        print("[E.V.E.] Life cycle started. Ctrl+C to stop.", flush=True)
        count = 0
        while not stop.is_set():
            action = advance(store, state)
            send_to_device(serial_conn, state)
            print(
                f"[{time.strftime('%H:%M:%S')}] {state['name']} ticks={state['ticks']} "
                f"action={action:<10} energy={state['energy']:5.1f} "
                f"curiosity={state['curiosity']:5.1f} activity={state['activity']:5.1f} "
                f"mood={state['mood']}",
                flush=True,
            )
            count += 1
            if count == args.steps:
                break
            stop.wait(args.interval)
        store.log("shutdown", state, "Stopped after last committed snapshot.")
        print("[E.V.E.] State saved. Until next time.")
    finally:
        if serial_conn is not None:
            serial_conn.close()


def main():
    from .storage import VERSION, StorageError, Store, now

    parser = argparse.ArgumentParser(description="E.V.E. digital life engine", allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="read-only identity check")
    mode.add_argument("--birth", action="store_true", help="create once at tick 0, then exit")
    mode.add_argument(
        "--recover", action="store_true", help="archive damaged data and restore previous snapshot"
    )
    parser.add_argument("--port", help="ESP32 serial port, e.g. COM3")
    parser.add_argument(
        "--interval", type=float, default=5.0, help="seconds per cycle (minimum 0.5)"
    )
    parser.add_argument("--steps", type=int, help="stop after N completed cycles")
    args = parser.parse_args()
    if not math.isfinite(args.interval) or args.interval < 0.5:
        parser.error("interval must be finite and at least 0.5 seconds")
    if args.steps is not None and args.steps < 1:
        parser.error("steps must be positive")
    if (args.birth or args.status or args.recover) and (args.port or args.steps is not None):
        parser.error("choose a single operation, without --port or --steps")

    store = Store(Path(__file__).resolve().parent.parent)
    try:
        if args.status:
            if not store.data.exists() and not store.archive.exists():
                print("[E.V.E.] Unborn. No data or backup found.")
            else:
                describe(store.inspect()[0])
            return
        # A stop request must not interrupt a snapshot or leave half a tick saved.
        stop = threading.Event()
        previous = signal.signal(signal.SIGINT, lambda *_: stop.set())
        try:
            with store.writer():
                if args.birth:
                    state = initial_state(now(), VERSION)
                    store.birth(state)
                    describe(state)
                    print(f"[E.V.E.] Birth saved. External copy: {store.origin.parent}")
                elif args.recover:
                    state, saved = store.recover()
                    describe(state)
                    print(f"[E.V.E.] Previous state restored. Original files: {saved}")
                else:
                    run(store, args, stop)
        finally:
            signal.signal(signal.SIGINT, previous)
    except (StorageError, OSError) as exc:
        parser.exit(1, f"[E.V.E.] STOP: {exc}\nCheck data and EVE_backups. See README.md.\n")


if __name__ == "__main__":
    main()
