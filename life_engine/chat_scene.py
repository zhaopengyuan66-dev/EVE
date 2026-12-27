"""A local-time pixel landscape and interactive eyes, drawn entirely by Tk."""

import tkinter as tk
from itertools import pairwise
from math import sin
from random import Random
from time import localtime, monotonic

HOLD_SECONDS, DRAG_PX = 0.8, 32
HINT = "轻点摸摸  ·  长按抱抱  ·  左右拖着玩"
GESTURE_HINTS = {
    "touch": "继续按住，抱一抱我",
    "hold": "抱住啦，松开就好",
    "play": "摇呀摇，松开就好",
}
GROUND = "#12172d"  # Shared with the device controls placed over the foreground.

# Eight sky/lake stops, three ridges and the distant trees.
PALETTES = {
    "dawn": (
        ("#222c55", "#485183", "#88678b", "#ec9f97", "#ffe7ab", "#b37c93", "#524767", GROUND),
        ("#b37787", "#6c5078", "#3a355e", "#282744"),
    ),
    "day": (
        ("#153863", "#215d85", "#347795", "#96d7d9", "#ffe5ad", "#458cab", "#1c526f", GROUND),
        ("#629fa4", "#3f738a", "#27516a", "#19354d"),
    ),
    "dusk": (
        ("#271f49", "#56376e", "#944c72", "#f68868", "#ffcc88", "#ab5a78", "#50365c", GROUND),
        ("#a05672", "#6b4068", "#422d51", "#2b213f"),
    ),
    "night": (
        ("#10152f", "#242952", "#59558c", "#c28caf", "#ffc4a1", "#6d6298", "#312e58", GROUND),
        ("#786397", "#48436e", "#292c53", "#202342"),
    ),
}

# Each direction leaves a different little object in the sky.
SPRITES = {
    "story": (
        ".wwww...wwww.",
        ".wyyyw.wyyyw.",
        "bwwwwwywwwwwb",
        "bwywwwywwwywb",
        "bwyywwywwyywb",
        "bwwwwwywwwwwb",
        "bwwwwwywwwwwb",
        "bbrrrwywrrrbb",
        ".bbbbrrrbbbb.",
        ".....bbb.....",
    ),
    "discover": (
        "........yy..",
        ".......ywwy.",
        ".....bbwyyw.",
        "...bbccbyyy.",
        ".yybcccbby..",
        "ywyybbby....",
        ".yybbwy.....",
        ".....yy.....",
        "....y..y....",
        "...y....y...",
        "..w......w..",
    ),
    "care": (
        "........ggg.",
        "......ggccg.",
        ".ggg..gcgg..",
        ".gcgg.gg....",
        "..ggggg.....",
        ".....g......",
        "..wwwwwww...",
        "..yyyyyyy...",
        "...yrrry....",
        "...yrrry....",
        "....yyy.....",
    ),
    "play": (
        ".......w....",
        ".....yywcc..",
        "...yyyywccc.",
        "..wwwwwwwwww",
        "...rrrrwbbb.",
        "....rrrwbb..",
        ".....rrwb...",
        "......rw....",
        "..y...w.....",
        ".w.wwy......",
        "w....y......",
    ),
}


def daypart(hour):
    if 5 <= hour < 8:
        return "dawn"
    if 8 <= hour < 17:
        return "day"
    if 17 <= hour < 20:
        return "dusk"
    return "night"


def blend(a, b, f):
    return "#" + "".join(
        f"{round(int(a[i : i + 2], 16) * (1 - f) + int(b[i : i + 2], 16) * f):02x}"
        for i in (1, 3, 5)
    )


def eyes(c, x, y, unit, mode, elapsed, color="#fbfcff", tag="eyes", *, gaze=None, gesture=None):
    def box(left, top, width, height):
        c.create_rectangle(
            round(x + unit * left),
            round(y + unit * top),
            round(x + unit * (left + width)),
            round(y + unit * (top + height)),
            outline="",
            fill=color,
            tags=tag,
        )

    phase = elapsed % 5.7
    glance = gaze is None and 3.0 < phase < 4.2
    blink = 1.95 < phase < 2.08 or 2.22 < phase < 2.30
    shift = 4 if glance else 0
    bob = round(sin(elapsed * 2))
    if mode == "listen":
        shift = 4 if int(elapsed * 1.4) % 2 == 0 else -3
    if gaze and mode != "sleep":
        shift, lift = gaze
        bob += lift
    if gesture == "hold":
        mode = "happy"
        shift += round(2 * sin(5 * elapsed))
    elif gesture == "play":
        bob -= round(3 * abs(sin(8 * elapsed)))
    for side in (-1, 1):
        mid = 20 * side + shift
        if gesture == "touch":
            # Close the nearer eye first while a finger is down.
            near = 1 if shift > 0 else -1
            box(mid - 7, bob - 1, 14, 3 if side == near else 5)
            if side != near:
                box(mid - 5, bob - 3, 10, 9)
        elif mode in ("happy", "sleep"):
            arc = (-5, -3, 0, 3) if mode == "happy" else (3, 2, 0, -2)
            for i, (offset, width) in enumerate(((0, 8), (4, 4), (8, 2), (10, 2))):
                h = (6, 6, 7, 5)[i] if mode == "happy" else 4
                top = arc[i] - h // 2 + bob
                if i == 0:
                    box(mid - 4, top, width, h)
                else:
                    box(mid + offset, top, width, h)
                    box(mid - offset - width, top, width, h)
        elif blink or (mode == "curious" and side == -1 and 0.35 < phase < 0.56):
            box(mid - 7, bob, 14, 3)
        else:
            tilt = side * 2 if mode == "curious" or glance else 0
            if gaze and abs(shift) >= 3:
                tilt = side * (1 if shift > 0 else -1)
            if mode == "listen":
                tilt += round(sin(5 * elapsed))
            height = 18 + tilt
            top = bob - height // 2 - tilt
            box(mid - 3, top, 6, height)
            box(mid - 5, top + 2, 10, height - 4)
            box(mid - 7, top + 4, 14, height - 8)


class Night(tk.Canvas):
    def __init__(self, parent, touch):
        super().__init__(
            parent,
            width=302,
            height=540,
            highlightthickness=0,
            borderwidth=0,
            bg="#10142c",
            takefocus=0,
        )
        self.touch = touch
        self.status = "v1.0.0  /  试玩"
        self.mode, self.since = "calm", monotonic()
        self.w, self.h, self.stars = 0, 0, []
        self.period = daypart(localtime().tm_hour)
        self.path, self.completed = None, 0
        self.gaze, self.pressed, self.dragging = None, None, False
        self.bind("<Configure>", self.paint)
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Motion>", self.hover)
        self.bind("<Leave>", self.leave)
        self.timer = self.after(100, self.animate)

    def destroy(self):
        self.after_cancel(self.timer)
        super().destroy()

    def hit(self, event):
        return abs(event.x - self.w / 2) < 116 and abs(event.y - self.h * 0.335) < 62

    def press(self, event):
        self.dragging = False
        self.pressed = (event.x, event.y, monotonic()) if self.hit(event) else None
        self.hover(event)
        self.redraw()

    def gesture(self, now):
        if self.pressed is None:
            return None
        if self.dragging:
            return "play"
        return "hold" if now - self.pressed[2] >= HOLD_SECONDS else "touch"

    def release(self, event):
        # Dispatch once, even if a drag crossed the hold threshold en route.
        self.hover(event)
        action = self.gesture(monotonic())
        self.pressed = None
        self.dragging = False
        self.redraw()
        if action == "touch":
            self.touch()
        elif action:
            self.touch(action)

    def hover(self, event):
        self.configure(cursor="hand2" if self.hit(event) else "")
        if self.pressed:
            x, y, _ = self.pressed
            if abs(event.y - y) > DRAG_PX:
                self.pressed = None
            elif abs(event.x - x) >= DRAG_PX:
                self.dragging = True
        if 0 <= event.x <= self.w and 0 <= event.y <= self.h:
            dx = round((event.x - self.w / 2) / 24)
            dy = round((event.y - self.h * 0.335) / 36)
            self.gaze = (max(-5, min(5, dx)), max(-2, min(2, dy)))
        else:
            self.gaze = None

    def leave(self, event):
        self.gaze = None

    def growth(self, path, completed):
        completed = max(0, completed)
        if (self.path, self.completed) != (path, completed):
            self.path, self.completed = path, completed
            self.paint_growth()

    def paint_growth(self):
        self.delete("growth")
        palette = {
            "w": "#fff8d9",
            "y": "#ffc06a",
            "r": "#f27f79",
            "c": "#92f2f0",
            "b": "#779be7",
            "g": "#66cfad",
        }

        def pixel(x, y, width, height, color):
            self.create_rectangle(x, y, x + width, y + height, width=0, fill=color, tags="growth")

        for row, line in enumerate(SPRITES.get(self.path, ())):
            for col, ink in enumerate(line):
                if ink in palette:
                    pixel(27 + col * 3, 74 + row * 3, 3, 3, palette[ink])
        # A tiny constellation fills in one star per completed goal.
        for i, y in enumerate((93, 82, 86, 98, 95, 79, 73, 83)[: self.completed]):
            x = 83 + 16 * i
            r = 4 if i in (0, 3, 7) else 2
            pixel(x - r, y, 2 * r + 2, 2, palette["y"])
            pixel(x, y - r, 2, 2 * r + 2, palette["w"])

    def celestial(self, rect):
        x = self.w - 75
        if self.period == "night":
            crescent = (
                (3, 3),
                (2, 3),
                (1, 3),
                (1, 3),
                (0, 4),
                (0, 4),
                (0, 5),
                (1, 5),
                (1, 7),
                (2, 10),
                (3, 8),
                (5, 4),
            )
            for i, (left, length) in enumerate(crescent):
                rect(x + left * 3, 72 + i * 3, length * 3, 3, "#ffe8b3")
            return

        sun, cloud = {
            "dawn": ("#ffdb97", "#ffc7b8"),
            "day": ("#fff1a6", "#ccebf7"),
            "dusk": ("#ffb173", "#ec9689"),
        }[self.period]
        for i, inset in enumerate((4, 2, 1, 1, 0, 0, 0, 0, 1, 1, 2, 4)):
            rect(x + inset * 3, 72 + i * 3, 36 - inset * 6, 3, sun)
        if self.period == "day":
            for dx, dy in ((-9, 16), (41, 16), (16, -9), (16, 41)):
                rect(x + dx, 72 + dy, 4, 4, sun)
        rect(x - 10, 98, 12, 4, cloud)
        rect(x - 16, 102, 24, 4, cloud)
        rect(x - 23, 106, 41, 3, cloud)
        rect(x + 22, 111, 24, 3, cloud)

    def pose(self, mode):
        self.mode, self.since = mode, monotonic()
        self.redraw()

    def redraw(self):
        self.delete("eyes")
        now = monotonic()
        action = self.gesture(now)
        self.itemconfigure("hint", text=GESTURE_HINTS.get(action, HINT))
        eyes(
            self,
            self.w / 2,
            self.h * 0.335,
            3,
            self.mode,
            now - self.since,
            gaze=self.gaze,
            gesture=action,
        )

    def animate(self):
        period = daypart(localtime().tm_hour)
        if period != self.period:
            self.period = period
            self.landscape()
        else:
            self.redraw()
        for i, star in enumerate(self.stars):
            self.itemconfigure(
                star, fill=blend("#626395", "#fff2d3", 0.5 + 0.5 * sin(monotonic() * 1.5 + i * 1.9))
            )
        self.timer = self.after(75, self.animate)

    def paint(self, event):
        self.w, self.h = event.width, event.height
        self.landscape()

    def landscape(self):
        w, h = self.w, self.h
        if w < 12 or h < 12:
            return
        self.delete("all")
        self.stars.clear()
        rng = Random(102)

        def rect(x, y, width, height, color):
            return self.create_rectangle(x, y, x + width, y + height, width=0, fill=color)

        def ramp(colors, t):
            for (a, ca), (b, cb) in pairwise(colors):
                if t <= b:
                    return blend(ca, cb, max(0, (t - a) / (b - a)))
            return colors[-1][1]

        sky, hills = PALETTES[self.period]
        colors = list(zip((0, 0.35, 0.51, 0.62, 0.68, 0.7, 0.8, 0.89), sky))
        stars = {"day": 0, "night": 115}.get(self.period, 42)
        for y in range(0, h, 2):
            rect(0, y, w, 2, ramp(colors, y / h))
        for _ in range(stars):
            x, y = rng.randrange(w), rng.randrange(max(1, int(0.59 * h)))
            if (
                (abs(x - w / 2) < 114 and abs(y - 0.335 * h) < 65)
                or y < 66
                or (y < 114 and x < w - 90)
                or abs(y - h * 0.464) < 12
            ):
                continue
            size = rng.choice((1, 1, 2, 2, 3))
            s = rect(x, y, size, size, rng.choice(("#dfdeff", "#7678ac", "#afa8d2")))
            if size == 3:
                self.stars.append(s)
        for x, y in ((0.09, 0.26), (0.93, 0.407), (0.27, 0.512)):
            x, y = int(x * w), int(y * h)
            rect(x - 4, y, 10, 2, "#ffe1bc")
            rect(x, y - 4, 2, 10, "#ffe1bc")
        self.celestial(rect)
        # Keep the hills in the same place as the light changes.
        rng.seed(71)
        for _ in range(26):
            y = int(h * rng.uniform(0.53, 0.65))
            rect(
                rng.randrange(w),
                y,
                rng.randrange(7, 65),
                2,
                blend(ramp(colors, y / h), "#ffd0b4", rng.uniform(0.1, 0.5)),
            )
        # Staggered ridgelines above a lake.
        horizon = int(h * 0.69)
        for col, levels in (
            (hills[0], [61, 75, 50, 72, 53, 34, 58, 70, 42, 49, 63, 75, 53]),
            (hills[1], [76, 51, 40, 49, 25, 16, 38, 30, 57, 40, 41, 68, 65]),
            (hills[2], [58, 38, 30, 18, 14, 5, 9, 16, 13, 37, 39, 48, 70]),
        ):
            for x in range(0, w, 3):
                t = x / w * (len(levels) - 1)
                n = int(t)
                ht = int(
                    (levels[n] * (1 - t + n) + levels[n + 1] * (t - n) + rng.uniform(-3, 3))
                    * h
                    / 600
                )
                rect(x, horizon - ht, 3, ht + 1, col)
        for _ in range(93):
            x, y = rng.randrange(w), rng.randrange(horizon, max(horizon + 1, int(0.839 * h)))
            col = "#f9be9f" if abs(x - w * 0.63) < 22 else "#ae9bca"
            rect(
                x,
                y,
                rng.randrange(2, 21),
                2,
                blend(ramp(colors, y / h), col, rng.uniform(0.12, 0.63)),
            )

        def pine(x, floor, scale, col):
            rect(x - scale, floor - 14 * scale, 2 * scale, 14 * scale, col)
            for dy, width in enumerate((1, 1, 2, 2, 3, 2, 3, 4, 3, 4, 5, 6)):
                rect(x - width * scale, floor - (15 - dy) * scale, 2 * width * scale, scale, col)

        for _ in range(36):
            x = rng.randrange(w)
            if abs(x - w * 0.55) > 60:
                pine(x, horizon + 4, rng.choice((1, 2)), hills[3])
        shade = GROUND
        for x in range(0, w, 3):
            top = int(h * 0.812 - abs(x - w * 0.58) * 0.19 + sin(x * 0.065) * 5)
            rect(x, top, 3, h - top, shade)
        for x, s in (
            (4, 7),
            (32, 5),
            (56, 3),
            (82, 2),
            (99, 3),
            (121, 2),
            (w - 58, 3),
            (w - 31, 4),
            (w - 8, 6),
        ):
            pine(x, int(h * 0.81), s, shade)
        # A small lit window, not tied to any device or network state.
        x, y = int(w * 0.66), int(h * 0.804)
        rect(x - 19, y - 19, 38, 30, shade)
        rect(x + 11, y - 33, 5, 18, shade)
        for i in range(8):
            rect(x - i * 3 - 3, y - 36 + i * 3, i * 6 + 6, 3, shade)
        for dx in (-10, -4, 5):
            rect(x + dx, y - 16, 4, 8, "#ffc786")
        for i in range(4):
            rect(x + 13 + i * 3, y - 44 - i * 6, 4 + i, 3, "#aaa1c1")
        self.create_text(
            24, 31, anchor="w", text="E.V.E.", fill="#f5f3ff", font=("Consolas", -24, "bold")
        )
        self.create_text(
            w - 24,
            32,
            anchor="e",
            text=self.status,
            tags="status",
            fill="#d9e2ff",
            font=("Microsoft YaHei UI", -12),
        )
        self.create_text(
            w / 2,
            h * 0.464,
            text=HINT,
            tags="hint",
            fill="#fffaff",
            font=("Microsoft YaHei UI", -13),
        )
        self.paint_growth()
        self.redraw()
