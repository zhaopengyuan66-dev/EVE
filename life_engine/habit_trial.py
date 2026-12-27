"""Matched, synthetic order-learning experiment. No disk, devices or model calls."""

import json
from collections import Counter
from copy import deepcopy
from random import Random

from .behavior import evolve, sample_state
from .mind import Encounters, empty_habits, plan
from .storage import VERSION, decode, encode


def practice(state, orders, seed):
    stream = Encounters()
    for index, next_event in enumerate(orders):
        third = "hold" if next_event == "play" else "play"
        for step, gesture in enumerate(("touch", next_event, third)):
            # Five seconds between inputs, twenty seconds between triples.
            previous = stream.observe(state, gesture, index * 30 + step * 5)
            evolve(state, gesture, Random(1000 * seed + index * 3 + step), previous=previous)
    for i in range(24):
        evolve(state, rng=Random(1000 * seed + 300 + i))
    return decode(encode(state))


def probe(subject, seed, energy=80):
    # Keep only learned sequences. Match the old preference and current needs too.
    state = sample_state()
    state.update(habits=deepcopy(subject["habits"]), energy=energy, activity=35, curiosity=60)
    decisions = []
    action = evolve(state, "touch", Random(1000 * seed + 600), decisions=decisions)
    return decisions[0].prediction, action


def future_test(noise, seeds=32, rounds=64):
    """Predict before revealing each response. Compare with the single-cue model."""
    totals = {name: Counter(correct=0, wrong=0, abstain=0) for name in ("one", "two")}
    for seed in range(seeds):
        # Each stream uses a different hidden mapping. Inputs and label noise
        # have independent random generators. Only real responses reach observe.
        cues, outcomes = Random(91000+seed), Random(192000+seed)
        state = sample_state()
        stream = Encounters()
        for index in range(32 + rounds):
            first = cues.choice(("play", "hold"))
            t = index * 30
            stream.observe(state, first, t)
            previous = stream.observe(state, "touch", t+3)
            forecasts = {"one": plan(state, "touch").prediction,
                         "two": plan(state, "touch", previous).prediction}
            invert = (seed % 2 == 1) != (outcomes.random() < noise)
            actual = "play" if (first == "play") != invert else "hold"
            if index >= 32:
                for key, guess in forecasts.items():
                    totals[key]["abstain" if guess is None else
                                "correct" if guess == actual else "wrong"] += 1
            stream.observe(state, actual, t+6)
    for row in totals.values():
        made = row["correct"] + row["wrong"]
        row["coverage_pct"] = round(100*made/(seeds*rounds), 2)
        row["accuracy_when_predicted_pct"] = round(100*row["correct"]/made, 2) if made else None
    return totals


def reversal():
    # Probe at the moment of the short touch, before the following gesture.
    state, stream = sample_state(), Encounters()
    guesses = []
    for i in range(16):
        stream.observe(state, "touch", 30*i)
        if i >= 8:
            guesses.append(plan(state, "touch").prediction)
        stream.observe(state, "play" if i < 8 else "hold", 30*i+3)
    return guesses


def run(seeds=32):
    stats = {k: Counter() for k in ("play_first", "hold_first", "balanced", "cleared")}
    reversed_ok = rest = matched = opposed = 0
    for seed in range(seeds):
        initial = dict(sample_state(), schema_version=VERSION, name="simulation",
                       id="00000000-0000-4000-8000-000000000000",
                       born="2000-01-01T00:00:00+00:00")
        rng = Random(700000 + seed)
        swap = ["play" if rng.random() >= 0.2 else "hold" for _ in range(8)]
        opposite = ["play" if event == "hold" else "hold" for event in swap]
        subjects = {k: practice(deepcopy(initial), orders, seed) for k, orders in (
            ("play_first", swap), ("hold_first", opposite), ("balanced", ["play", "hold"]*4))}
        cleared = deepcopy(subjects["play_first"])
        cleared["habits"] = empty_habits()
        subjects["cleared"] = cleared
        results = {k: probe(s, seed) for k, s in subjects.items()}
        for group, (guess, action) in results.items():
            stats[group]["predict_" + (guess or "none")] += 1
            stats[group]["action_" + action] += 1
        matched += results["cleared"] == probe(initial, seed)
        opposed += (results["play_first"] == ("play", "pulsing")
                    and results["hold_first"] == ("hold", "observing"))
        rest += probe(subjects["play_first"], seed, energy=15)[1] == "resting"
        changed = practice(subjects["play_first"], ["hold"]*8, seed+seeds)
        reversed_ok += probe(changed, seed) == ("hold", "observing")
    return dict(seeds=seeds, groups=stats, expected_pair=opposed, low_energy_rest=rest,
                after_eight_hold_first=reversed_ok, cleared_matches_new=matched)


if __name__ == "__main__":
    print(json.dumps(dict(paired=run(), reversal=reversal(), predictable=future_test(0),
                          ten_percent_noise=future_test(0.1), random=future_test(0.5)), indent=2))
