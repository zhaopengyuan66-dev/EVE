"""Exercise the real encoder without initializing storage or a personal identity."""

import argparse
import random
import time

from .main import evolve, frame_bytes


def samples():
    state = {
        "ticks": 0,
        "energy": 10,
        "curiosity": 20,
        "activity": 30,
        "mood": "quiet",
        "last_action": "resting",
        "form_seed": 1234,
    }
    yield frame_bytes(state)
    state.update(energy=90, curiosity=85, activity=60, mood="active", last_action="pulsing")
    yield frame_bytes(state)
    for _ in range(3):
        evolve(state)
        yield frame_bytes(state)


def wait_ready(port, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = port.readline().strip()
        if line == b"EVE_BODY_READY":
            return
        if line.startswith(b"OLED_INIT_FAILED"):
            raise RuntimeError("OLED_INIT_FAILED. Check wiring and controller.")
    raise RuntimeError("No EVE_BODY_READY. Check firmware or press EN during the wait.")


def main():
    import serial

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", help="Physical serial port. Without it use loopback only.")
    args = parser.parse_args()
    random.seed(42)
    try:
        if args.port:
            port = serial.Serial(args.port, 115200, timeout=0.25, write_timeout=1)
        else:
            port = serial.serial_for_url("loop://", baudrate=115200, timeout=1)
        with port:
            if args.port:
                print("Waiting for EVE_BODY_READY. Press EN once if needed.", flush=True)
                wait_ready(port)
                # Request the numeric diagnostic view only for this explicit test.
                if port.write(b"EVE_DIAG\n") != len(b"EVE_DIAG\n"):
                    raise RuntimeError("Short serial write.")
            for number, data in enumerate(samples(), 1):
                if port.write(data) != len(data):
                    raise RuntimeError("Short serial write.")
                print(number, data.decode().rstrip(), flush=True)
                if args.port:
                    time.sleep(4)
                elif port.readline() != data:
                    raise RuntimeError("Loopback bytes did not match.")
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"STOP: {exc}\n")
    if args.port:
        print("5 frames sent. Check the OLED visually. This firmware does not acknowledge frames.")
    else:
        print("PASS: 5 loopback frames. No hardware accessed.")


if __name__ == "__main__":
    main()
