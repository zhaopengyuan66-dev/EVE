"""Paired feedback intervention. All profiles and JSON round trips stay in memory.

Each subject chooses exactly the same activities in the same order. Only the
direction receiving explicit approval differs. No rejection, mute, body cue or
unfinished goal can force a probe result. There is no training during probing.
"""

import json
from copy import deepcopy
from random import Random
from statistics import mean

from .growth import LABELS, act, new_profile, suggest, validate


def _schedule(seed):
    # Six training blocks, followed by three full blocks without feedback.
    # The final 12 common activities also replace the entire recency window.
    rng = Random(11000 + seed)
    return [rng.sample(list(LABELS), len(LABELS)) for _ in range(9)]


def _practice(profile, schedule, target):
    for i, block in enumerate(schedule):
        for path in block:
            act(profile, "choose", path=path)
            if i < 6 and path == target:
                act(profile, "like", path=path)
    restored = json.loads(json.dumps(profile))
    validate(restored)
    if restored != profile:
        raise AssertionError("Round trip changed the profile")
    return restored


def trial(seed, probes=128):
    """Measure two mirrored interventions, a neutral control, ablation and reversal."""
    if type(probes) is not int or probes < 1:
        raise ValueError("At least one probe is required")
    first, second = Random(23000 + seed).sample(list(LABELS), 2)
    schedule = _schedule(seed)
    a, b, control = (_practice(new_profile(), schedule, target) for target in (first, second, None))
    ablated = deepcopy(a)
    for row in ablated["paths"].values():
        row["ratings"] = [0] * len(row["ratings"])
    validate(ablated)
    if ablated != control:
        raise AssertionError("Groups differ beyond feedback")
    reversed_a = _practice(deepcopy(a), schedule, second)
    rng = Random(37000 + seed)
    contexts = [
        {"energy": rng.uniform(45, 100), "curiosity": rng.uniform(0, 100)} for _ in range(probes)
    ]

    def probe(profile):
        before = deepcopy(profile)
        choices = [suggest(profile, state) for state in contexts]
        if profile != before:
            raise AssertionError("A read-only probe trained the profile")
        return choices

    aa, bb, cc, reset, switched = map(probe, (a, b, control, ablated, reversed_a))
    return {
        "first": first,
        "second": second,
        "trained": (aa.count(first) + bb.count(second)) / (2 * probes),
        "control": (cc.count(first) + cc.count(second)) / (2 * probes),
        "opposite": (aa.count(second) + bb.count(first)) / (2 * probes),
        "both_improved": aa.count(first) > cc.count(first) and bb.count(second) > cc.count(second),
        "different": sum(x != y for x, y in zip(aa, bb)) / probes,
        "reset_matches": reset == cc,
        "reversal_matches": switched == bb,
    }


def run(seeds=32, probes=128):
    """JSON-ready deterministic summaries. Percentages measure suggestions only."""
    if type(seeds) is not int or seeds < 1:
        raise ValueError("At least one seed is required")
    results = [trial(seed, probes) for seed in range(seeds)]
    return {
        "seeds": seeds,
        "probes_per_seed": probes,
        "common_steps_without_feedback": 12,
        **{
            f"{key}_pct": round(100 * mean(row[key] for row in results), 3)
            for key in ("trained", "control", "opposite", "different")
        },
        **{
            key: sum(row[key] for row in results)
            for key in ("both_improved", "reset_matches", "reversal_matches")
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
