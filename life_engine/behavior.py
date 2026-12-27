"""Purely local state transitions. No files, serial ports or API calls."""

import random
import uuid

from .mind import GESTURES, empty_habits, plan

INPUTS = ("touch", "call", "play")
EXPLORING = ("scanning", "wondering", "shifting")


def empty_memory():
    return {"bias": 0.0, "count": 0, "last": None}


def sample_state():
    """A disposable starting point without an identity."""
    return {
        "ticks": 0,
        "energy": 82.0,
        "curiosity": 61.0,
        "activity": 24.0,
        "mood": "curious",
        "last_action": "awakening",
        "form_seed": 1234,
        "memory": empty_memory(),
        "habits": empty_habits(),
    }


def initial_state(timestamp, version):
    state = {
        **sample_state(),
        "schema_version": version,
        "id": str(uuid.uuid4()),
        "name": "E.V.E.",
        "born": timestamp,
        "form_seed": random.randint(0, 9999),
    }
    if version == 1:
        del state["memory"]
    if version < 3:
        del state["habits"]
    return state


def clamp(v):
    return max(0.0, min(100.0, v))


def threshold(s):
    return 72 - 14 * s.get("memory", {}).get("bias", 0.0)


def choose_action(s, rng=random):
    if s["energy"] < 25:
        return "resting"
    if s["curiosity"] > threshold(s):
        return rng.choice(list(EXPLORING))
    if s["activity"] > 78:
        return "settling"
    return rng.choice(["observing", "drifting", "pulsing", "listening"])


def perceive(s, stimulus):
    """Apply short-lived effects and return a signed exploration signal."""
    tired = s["energy"] < 30 or s["activity"] > 78
    if stimulus in ("touch", "hold"):
        s["activity"] = clamp(s["activity"] - (15 if stimulus == "hold" else 9))
        s["curiosity"] = clamp(s["curiosity"] - 2)
        return -0.7
    if stimulus == "call":
        s["curiosity"] = clamp(s["curiosity"] + 6)
        return -0.2 if tired else 0.4
    if stimulus == "play":
        s["energy"] = clamp(s["energy"] - 1.5)
        s["activity"] = clamp(s["activity"] + 7)
        s["curiosity"] = clamp(s["curiosity"] + 9)
        return -0.5 if tired else 1.0
    raise ValueError("Unknown stimulus")


def remember(s, stimulus, signal):
    m = s["memory"]
    last = m["last"]
    repeated = last and last["stimulus"] == stimulus and s["ticks"] - last["tick"] <= 2
    rate = 0.05 if repeated else 0.10
    m["bias"] = round(m["bias"] + rate * (signal - m["bias"]), 8)
    m["count"] += 1
    m["last"] = {"tick": s["ticks"], "stimulus": stimulus, "signal": signal}


def recovering(s):
    """Idle rest continues across restarts, but an actual input can interrupt it."""
    return s["last_action"] == "resting" and s["energy"] < 70


def evolve(s, stimulus=None, rng=random, *, previous=None, decisions=None):
    if stimulus is not None and stimulus not in GESTURES:
        raise ValueError("Unknown stimulus")
    keep_resting = stimulus is None and recovering(s)
    s["ticks"] += 1
    s["energy"] = clamp(s["energy"] - rng.uniform(0.4, 1.3))
    s["curiosity"] = clamp(s["curiosity"] + rng.uniform(-3.0, 3.8))
    s["activity"] = clamp(s["activity"] + rng.uniform(-5.0, 5.0))
    if stimulus:
        signal = perceive(s, stimulus)
    decision = plan(s, stimulus, previous) if stimulus and "habits" in s else None
    if decisions is not None and decision is not None:
        decisions.append(decision)
    if keep_resting:
        action = "resting"
    else:
        action = decision.action if decision and decision.action else choose_action(s, rng)
    s["last_action"] = action

    if action == "resting":
        s["energy"] = clamp(s["energy"] + rng.uniform(3, 7))
        s["activity"] = clamp(s["activity"] - 8)
        s["mood"] = "quiet"
    elif action in ("scanning", "wondering"):
        s["curiosity"] = clamp(s["curiosity"] - rng.uniform(2, 5))
        s["energy"] = clamp(s["energy"] - rng.uniform(0.3, 1.0))
        s["mood"] = "curious"
    elif action in ("pulsing", "shifting"):
        s["activity"] = clamp(s["activity"] + 5)
        s["mood"] = "active"
    elif action == "settling" and decision and decision.action:
        s["activity"] = clamp(s["activity"] - 5)
        s["mood"] = "calm"
    else:
        s["mood"] = "calm" if s["energy"] > 45 else "tired"

    # Only future choices see the learned change. Idle ticks do not train it.
    if stimulus:
        # Same family for habituation and v2 saves. The event log keeps the gesture.
        remember(s, "touch" if stimulus == "hold" else stimulus, signal)
    return action
