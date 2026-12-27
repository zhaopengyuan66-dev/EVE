"""Local desktop controls. All key bindings are scoped to this window."""

import argparse
import time
import tkinter as tk
from math import cos, sin, tau
from pathlib import Path
from random import Random
from tkinter import messagebox

from .behavior import INPUTS, threshold
from .session import Session
from .storage import StorageError

BG, PANEL, LINE = "#0a1116", "#111e26", "#263943"
TEXT, MUTED = "#f0f6f5", "#9aafb8"
MINT, BLUE, GOLD = "#6fefcb", "#8fc6ff", "#ffcb86"
NAMES = {"touch": "轻抚", "call": "呼唤", "play": "玩耍"}
LABELS = {
    "awakening": "苏醒",
    "resting": "休息",
    "scanning": "探索",
    "wondering": "寻思",
    "shifting": "变换",
    "settling": "平复",
    "observing": "观察",
    "drifting": "漂移",
    "listening": "聆听",
    "pulsing": "脉动",
}
NOTES = {
    "awakening": "等待第一个周期。",
    "resting": "优先休息，补充能量并降低活跃度。",
    "scanning": "探索会消耗能量和好奇心。",
    "wondering": "探索会消耗能量和好奇心。",
    "shifting": "探索中，活跃度上升。",
    "settling": "活跃度较高时进入平复状态。",
    "observing": "观察中，不额外改变数值。",
    "drifting": "漂移中，不额外改变数值。",
    "listening": "模拟聆听，未调用麦克风。",
    "pulsing": "脉动让活跃度上升。",
}


def mix(a, b, t):
    return "#" + "".join(
        f"{round(int(a[i : i + 2], 16) * (1 - t) + int(b[i : i + 2], 16) * t):02x}"
        for i in (1, 3, 5)
    )


class Window:
    def __init__(self, root, session):
        self.root, self.session = root, session
        self.period = 5 if session.store else 2
        self.deadline = self.phase = 0
        self.last = time.monotonic()
        self.hover = None
        root.title("E.V.E.   /   生命观察室" + ("" if session.store else "   ·   试玩"))
        root.resizable(False, False)
        self.c = tk.Canvas(root, width=912, height=592, bg=BG, highlightthickness=0)
        self.c.pack()
        self.zones = [
            (752, 20, 886, 62),
            (26, 460, 304, 536),
            (317, 460, 595, 536),
            (608, 460, 886, 536),
        ]
        self.c.bind("<Motion>", self.motion)
        self.c.bind("<Button-1>", self.click)
        root.bind("<KeyPress>", self.key)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = self.error
        self.stars = []
        rng = Random(session.state["form_seed"])
        for _ in range(74):
            self.stars.append(
                (
                    rng.uniform(38, 431),
                    rng.uniform(131, 350),
                    rng.uniform(0, tau),
                    rng.choice((1, 1, 2)),
                )
            )
        if not session.store:
            session.start()
            self.deadline = time.monotonic() + self.period
        self.paint()
        self.animate()

    def box(self, x, y, x2, y2, color, radius=14):
        r = radius
        self.c.create_polygon(
            x + r,
            y,
            x2 - r,
            y,
            x2,
            y,
            x2,
            y + r,
            x2,
            y2 - r,
            x2,
            y2,
            x2 - r,
            y2,
            x + r,
            y2,
            x,
            y2,
            x,
            y2 - r,
            x,
            y + r,
            x,
            y,
            smooth=True,
            fill=color,
            outline="",
        )

    def text(self, x, y, value, size=14, color=TEXT, bold=False, anchor="w", mono=False, **kw):
        font = ("Consolas" if mono else "Microsoft YaHei UI", -size, "bold" if bold else "normal")
        return self.c.create_text(x, y, text=value, font=font, fill=color, anchor=anchor, **kw)

    def paint(self):
        c, v = self.c, self.session
        c.delete("all")
        s, m = v.state, v.state["memory"]
        self.text(26, 39, "E.V.E.", 30, MINT, True, mono=True)
        self.text(144, 39, "生命观察室", 17, TEXT, True)
        self.text(250, 41, "/   v0.4", 14, MUTED, mono=True)
        self.text(
            731,
            41,
            ("正式个体   ·   " + v.link if v.store else "试玩模式   ·   不读写存档"),
            14,
            MINT if v.store else GOLD,
            anchor="e",
        )
        self.box(*self.zones[0], "#b9f9e8" if self.hover == 0 else MINT, 10)
        self.text(819, 41, "暂停  [空格]" if v.playing else "开始  [空格]", 14, BG, True, "center")
        self.box(26, 82, 445, 440, "#0d1c23")
        self.box(461, 82, 886, 440, PANEL)
        for x, y, _, r in self.stars:
            c.create_oval(x - r / 2, y - r / 2, x + r / 2, y + r / 2, fill="#3c5b63", outline="")
        self.text(46, 110, f"TICK  {s['ticks']:06}", 14, MUTED, mono=True)
        self.text(
            424,
            110,
            "运行中" if v.playing else "已暂停",
            13,
            MINT if v.playing else MUTED,
            anchor="e",
        )
        action = s["last_action"]
        self.text(235, 371, LABELS[action] + "   /   " + action, 20, TEXT, True, "center")
        self.text(235, 405, v.prediction or NOTES[action], 14, MUTED, anchor="center")
        self.text(486, 115, "当前状态", 17, TEXT, True)
        self.text(860, 115, s["mood"].upper(), 15, MINT, True, "e", True)
        for i, (name, k, col) in enumerate(
            [("能量", "energy", MINT), ("好奇心", "curiosity", BLUE), ("活跃度", "activity", GOLD)]
        ):
            y = 161 + 39 * i
            self.text(486, y, name, 15)
            self.box(562, y - 4, 793, y + 4, LINE, 4)
            width = round(s[k] * 2.31)
            if width:
                self.box(562, y - 4, 562 + width, y + 4, col, min(4, width / 2))
            self.text(860, y, f"{s[k]:.1f}", 17, TEXT, True, "e", True)
        c.create_line(486, 272, 860, 272, fill=LINE)
        self.text(486, 300, "探索倾向", 16, TEXT, True)
        self.text(860, 300, f"{m['bias']:+.3f}", 19, MINT, True, "e", True)
        self.text(486, 335, "安静", 13, MUTED)
        self.text(860, 335, "探索", 13, MUTED, anchor="e")
        self.box(531, 332, 815, 338, LINE, 3)
        c.create_line(673, 328, 673, 342, fill=MUTED)
        x = 673 + 142 * m["bias"]
        c.create_oval(x - 6, 329, x + 6, 341, fill=MINT, outline="")
        self.text(
            486, 371, f"互动 {m['count']} 次     ·     当前探索门槛 {threshold(s):.1f}", 14, MUTED
        )
        last = m["last"]
        detail = (
            "还没有收到互动"
            if not last
            else (
                f"上次{NAMES[last['stimulus']]}  ·  第 {last['tick']} 轮    "
                + (v.reaction or f"信号 {last['signal']:+.1f}")
            )
        )
        self.text(486, 405, detail, 13, BLUE)
        for i, (kind, col, hint) in enumerate(
            zip(INPUTS, (MINT, BLUE, GOLD), ("降低活跃度", "提高好奇心", "消耗能量，增加活动")), 1
        ):
            x, y, x2, y2 = self.zones[i]
            pending = v.pending == kind
            self.box(
                x, y, x2, y2, mix(PANEL, col, 0.22 if pending else 0.1 if self.hover == i else 0)
            )
            self.box(x + 16, y + 17, x + 56, y + 58, mix(PANEL, col, 0.15), 10)
            self.text(x + 36, y + 38, str(i), 19, col, True, "center", True)
            self.text(
                x + 72, y + 25, NAMES[kind] + ("   ·   已选择" if pending else ""), 16, col, True
            )
            self.text(x + 72, y + 52, hint, 13, MUTED)
        self.message = self.text(28, 563, "", 14, MUTED)
        self.timer = self.text(884, 563, "", 14, MINT, anchor="e")
        self.draw_orb()
        self.footer()

    def footer(self):
        v = self.session
        if not v.playing:
            message = "按空格开始，数字键 1 / 2 / 3 或点击按钮互动。"
        elif v.pending:
            message = f"下一轮将收到「{NAMES[v.pending]}」。可改选，按 Esc 取消。"
        else:
            message = "每轮可选一次互动，也可以静静观察。暂停或关闭会取消未生效的选择。"
        self.c.itemconfigure(self.message, text=message)
        self.c.itemconfigure(
            self.timer,
            text=(
                f"下一轮   {max(0, self.deadline - time.monotonic()):.1f} s"
                if v.playing
                else "周期已停止"
            ),
        )

    def draw_orb(self):
        c, s, t = self.c, self.session.state, self.phase
        c.delete("orb")
        tint = {
            "quiet": BLUE,
            "tired": GOLD,
            "curious": "#8cdfff",
            "active": MINT,
            "calm": "#94e6d7",
        }[s["mood"]]
        x, y = 235, 236

        def dot(a, b, r, color):
            c.create_oval(a - r, b - r, a + r, b + r, fill=color, outline="", tags="orb")

        pulse = sin(t * 2.3)
        radius = 54 + s["curiosity"] * 0.18 + 4 * pulse
        for i in range(27, 0, -1):
            dot(x, y, i * 4.2, mix("#0d1c23", tint, 0.32 * (1 - i / 28) ** 1.6))
        for j in range(7):
            points = []
            for n in range(72):
                a = n * tau / 72
                r = (
                    radius
                    + j * 2.7
                    + 8 * sin(3 * a + t + j * 0.25)
                    + 4 * sin(5 * a - t * 0.7 + j * 0.34)
                )
                points.extend((x + r * cos(a), y + r * sin(a)))
            c.create_polygon(
                *points,
                outline=mix("#13343d", tint, 0.95 - j * 0.114),
                fill="",
                smooth=True,
                tags="orb",
            )
        for i, (_, _, angle, r) in enumerate(self.stars[:22]):
            a = angle + t * (0.25 + i * 0.014)
            orbit = (i * 23) % 83 + 18
            dot(
                x + orbit * cos(a),
                y + orbit * sin(a),
                r * 0.9,
                mix("#15383b", tint, 0.42 + i * 0.02),
            )
        for j in range(15, 0, -1):
            dot(
                x + sin(t) * 6,
                y + cos(t) * 5,
                j * (1.7 + 0.2 * pulse),
                mix(tint, "#194951", (j / 16) ** 2),
            )
        dot(x + sin(t) * 6, y + cos(t) * 5, 8 + pulse, "#eafff8")

    def zone(self, event):
        return next(
            (
                i
                for i, (x, y, u, v) in enumerate(self.zones)
                if x <= event.x <= u and y <= event.y <= v
            ),
            None,
        )

    def motion(self, event):
        zone = self.zone(event)
        if zone != self.hover:
            self.hover = zone
            self.c.configure(cursor="hand2" if zone is not None else "")
            self.paint()

    def click(self, event):
        zone = self.zone(event)
        if zone == 0:
            self.toggle()
        elif zone and self.session.playing:
            self.session.queue(INPUTS[zone - 1])
            self.paint()

    def key(self, event):
        if event.keysym == "space":
            self.toggle()
        elif event.keysym in ("1", "2", "3", "Escape"):
            self.session.queue(None if event.keysym == "Escape" else INPUTS[int(event.keysym) - 1])
            self.paint()

    def toggle(self):
        if self.session.playing:
            self.session.pause()
        else:
            self.session.start()
            self.deadline = time.monotonic() + self.period
        self.paint()

    def animate(self):
        now = time.monotonic()
        if self.session.playing:
            self.phase += min(0.1, now - self.last) * (0.45 + self.session.state["activity"] / 70)
            if now >= self.deadline:
                self.session.step()
                self.deadline = time.monotonic() + self.period
                self.paint()
            elif self.root.winfo_viewable():
                self.draw_orb()
                self.footer()
        self.last = now
        self.root.after(50 if self.session.playing else 150, self.animate)

    def close(self):
        self.session.pause()
        self.root.destroy()

    def error(self, kind, exc, trace):
        self.session.pause(failed=True)
        messagebox.showerror("已停止运行", str(exc), parent=self.root)
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="No persistent state and no serial port")
    mode.add_argument("--port", help="Optional board port, opened only after Start")
    args = parser.parse_args()
    root = tk.Tk()
    try:
        Window(
            root, Session(None if args.demo else Path(__file__).resolve().parent.parent, args.port)
        )
    except (StorageError, OSError) as exc:
        messagebox.showerror("无法打开存档", str(exc), parent=root)
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
