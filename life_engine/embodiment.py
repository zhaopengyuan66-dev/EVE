"""A bounded physical history, never inferred from model output or missed bids."""

PHYSICAL = ("touch", "hold", "play")
NAMES = {"touch": "轻摸", "hold": "长摸", "play": "转动"}
LIMIT = 32


def blank():
    return {
        "counts": dict.fromkeys(PHYSICAL, 0),
        "recent": [],
        "responded": [],
        "last_bid": 0,
        "last_advice": 0,
    }


def validate(data):
    if type(data) is not dict or data.keys() != blank().keys():
        return False
    for key in ("last_bid", "last_advice"):
        if type(data[key]) is not int or not 0 <= data[key] <= 253402300799:
            return False
    counts = data["counts"]
    if type(counts) is not dict or counts.keys() != set(PHYSICAL):
        return False
    if any(type(n) is not int or not 0 <= n <= 2**53 for n in counts.values()):
        return False
    for name in ("recent", "responded"):
        values = data[name]
        if (
            type(values) is not list
            or len(values) > LIMIT
            or any(type(x) is not str or x not in PHYSICAL for x in values)
        ):
            return False
        if any(values.count(x) > counts[x] for x in PHYSICAL):
            return False
    return len(data["recent"]) == min(LIMIT, sum(counts.values()))


def observe(state, gesture, *, reply=False):
    if gesture not in PHYSICAL:
        raise ValueError("Unknown physical input")
    data = state.setdefault("embodiment", blank())
    data["counts"][gesture] += 1
    data["recent"] = (data["recent"] + [gesture])[-LIMIT:]
    if reply:
        data["responded"] = (data["responded"] + [gesture])[-LIMIT:]
