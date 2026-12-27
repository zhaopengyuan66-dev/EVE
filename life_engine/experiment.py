"""Paired intervention, washout, snapshot round trip, then matched action probes."""

import json
from copy import deepcopy
from random import Random
from statistics import mean

from .behavior import EXPLORING, choose_action, evolve, sample_state
from .storage import VERSION, decode, encode


def trial(seed, probes=500):
    # Fixed synthetic marker, never read or write a live project directory.
    initial = dict(
        sample_state(),
        schema_version=VERSION,
        name="test",
        id="00000000-0000-4000-8000-000000000000",
        born="2000-01-01T00:00:00+00:00",
    )
    groups = {k: deepcopy(initial) for k in ("control", "play", "touch", "call", "short_play")}
    for tick in range(60):
        for key, state in groups.items():
            stimulus = key if key != "control" and tick < 36 and tick % 3 == 0 else None
            if stimulus == "short_play":
                stimulus = "play" if tick < 18 else None
            # Restart the common random stream each tick even if branches draw differently.
            evolve(state, stimulus, Random(seed * 10000 + tick))
    groups = {k: decode(encode(v)) for k, v in groups.items()}
    groups["reset_bias"] = deepcopy(groups["play"])
    groups["reset_bias"]["memory"]["bias"] = 0.0

    # Hold all acute state constant across groups. Probe without advancing or training.
    draws = Random(500000 + seed)
    counts = dict.fromkeys(groups, 0)
    for i in range(probes):
        common = dict(initial, ticks=60, energy=80, activity=30, curiosity=draws.uniform(50, 95))
        for key, state in groups.items():
            candidate = dict(common, memory=state["memory"])
            action = choose_action(candidate, Random(seed * 10000 + 100 + i))
            counts[key] += action in EXPLORING
    return {key: counts[key] / probes for key in groups}


def run(seeds=32, probes=500):
    results = [trial(n, probes) for n in range(seeds)]
    return {
        "seeds": seeds,
        "probes_per_seed": probes,
        "exploration_pct": {
            key: round(100 * mean(r[key] for r in results), 3) for key in results[0]
        },
        "play_above_control": sum(r["play"] > r["control"] for r in results),
        "short_play_above_control": sum(r["short_play"] > r["control"] for r in results),
        "touch_below_control": sum(r["touch"] < r["control"] for r in results),
        "reset_matches_control": sum(r["reset_bias"] == r["control"] for r in results),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
