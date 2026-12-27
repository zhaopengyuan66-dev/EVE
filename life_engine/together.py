"""Local, keyboard-accessible shared activities inside the chat window."""

import tkinter as tk
from tkinter import messagebox

from .journey import GESTURES, NAMES, POSE
from .planner import EXAMPLE
from .postcard import Postcard

INK = "#282641"
MUTED = "#656586"
PURPLE = "#534ac0"
BG = "#f6f6fc"
WHITE = "#ffffff"
BERRY = "#9d395e"
# Tiny tile motifs echo the book, telescope, sprout and kite in the landscape.
ICONS = {
    "story": (
        "#e9e5ff",
        "#6954c7",
        (
            "...........",
            ".###...###.",
            "#####.#####",
            "#...###...#",
            "#.#..#..#.#",
            "#....#....#",
            "#....#....#",
            "####.#.####",
            "....###....",
        ),
    ),
    "discover": (
        "#dceffc",
        "#296098",
        (
            ".......##..",
            ".....#####.",
            "...#######.",
            "..######.#.",
            ".#####.....",
            "..#.##.....",
            "...#.#.....",
            "..#..#.....",
            ".#...#.....",
        ),
    ),
    "care": (
        "#dbf2ea",
        "#257264",
        (
            "......####.",
            ".....#####.",
            ".###.####..",
            ".####.#....",
            "..####.....",
            ".....#.....",
            "..#######..",
            "...#####...",
            "...#####...",
        ),
    ),
    "play": (
        "#ffe5df",
        "#b25345",
        (
            ".....#.....",
            "...#####...",
            ".#########.",
            "..#######..",
            "...#####...",
            "....###....",
            ".....#.....",
            "....#......",
            ".....##....",
        ),
    ),
}


class Together(tk.Frame):
    def __init__(self, parent, ui, button, font):
        super().__init__(parent, bg=BG)
        self.ui, self.button, self.font = ui, button, font
        self.opened = False
        self.timer = None
        self.page = 0
        self.sequence = None

    @property
    def journey(self):
        return self.ui.journey

    def _clear(self):
        self.page += 1
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        self.sequence = None
        self.journey.card = None
        for child in self.winfo_children():
            child.destroy()

    def show(self, path=None):
        if self.ui.pending:
            return
        self.ui.root.update_idletasks()
        y = self.ui.area.winfo_y()
        self.place(x=0, y=y, relwidth=1, relheight=1, height=-y)
        self.lift()
        self.opened = True
        self.ui.together_button.set("返回聊天")
        if path:
            self.begin(path)
        else:
            self.home()

    def hide(self):
        self._clear()
        self.place_forget()
        self.opened = False
        self.ui.together_button.set("一起玩")
        self.ui.entry.focus_set()

    def _label(self, parent, text, size=14, color=INK, *, bold=False, wrap=0, **opts):
        label = tk.Label(
            parent,
            text=text,
            bg=parent["bg"],
            fg=color,
            font=self.font(size, "bold" if bold else "normal"),
            anchor="w",
            justify="left",
            wraplength=wrap,
        )
        label.pack(**(opts or {"fill": "x"}))
        return label

    def _btn(self, parent, name, command, *, primary=False, width=100, height=34, **opts):
        page = self.page

        def press():
            # Don't let a second mouse event on a destroyed page answer a new card.
            if self.page == page and self.opened:
                command()

        style = {"bg": PURPLE, "fg": WHITE, "hover": "#4038ab", "bold": True} if primary else {}
        btn = self.button(parent, name, press, width=width, height=height, **style)
        btn.pack(**(opts or {"side": "left", "padx": 3}))
        return btn

    def _heading(self, title, back=True):
        header = tk.Frame(self, bg=BG)
        header.pack(fill="x", pady=(5, 10))
        self._label(header, title, 19, bold=True, side="left")
        if back:
            self._btn(header, "所有活动", self.home, width=86, side="right")
        else:
            self._btn(header, "成长足迹", self.history, width=85, side="right")
            self._btn(header, "排个计划", self.planning, width=84, side="right", padx=6)

    def _icon(self, parent, path, scale=3):
        bg, color, dots = ICONS[path]
        block = tk.Canvas(
            parent, width=scale * 15, height=scale * 14, bg=bg, bd=0, highlightthickness=0
        )
        block.pack(side="left", padx=(0, 10))
        for y, row in enumerate(dots):
            for x, v in enumerate(row):
                if v == "#":
                    i, j = (x + 2) * scale, (y + 2) * scale
                    block.create_rectangle(i, j, i + scale, j + scale, width=0, fill=color)
        return block

    def home(self):
        self._clear()
        v = self.journey.view()
        self._heading("今天一起做点什么？", False)
        choice = self.journey.pick(self.ui.current_state())
        box = tk.Frame(self, bg="#eae8fb", padx=14, pady=10)
        box.pack(fill="x")
        if choice:
            self._btn(
                box, "听你的  →", lambda: self.begin(choice), primary=True, width=104, side="right"
            )
        label = tk.Frame(box, bg=box["bg"])
        label.pack(side="left", fill="x", expand=True)
        self._label(
            label,
            "我想选「" + NAMES[choice] + "」" if choice else "这次由你来挑吧",
            16,
            PURPLE,
            bold=True,
        )
        self._label(label, v["goal"], 13, wrap=325)
        self._label(
            self,
            "只在本机玩。正式版会加密保存进度和评价。"
            if self.ui.life
            else "试玩进度只留在这里，切换聊天模式或关窗会清空。",
            12,
            MUTED,
            side="bottom",
            anchor="w",
            pady=(7, 0),
        )
        if v["last"]:
            self._feedback(v["last"], self.home)
        grid = tk.Frame(self, bg=BG)
        grid.pack(fill="both", expand=True, pady=(8, 2))
        for j in (0, 1):
            grid.columnconfigure(j, weight=1, uniform="card")
            grid.rowconfigure(j, weight=1, uniform="row")
        for i, (path, name) in enumerate(NAMES.items()):
            tile = tk.Frame(
                grid,
                bg=WHITE,
                padx=13,
                pady=7,
                takefocus=1,
                cursor="hand2",
                highlightthickness=1,
                highlightbackground="#e1e0f2",
                highlightcolor=PURPLE,
            )
            tile.grid(
                row=i // 2,
                column=i % 2,
                padx=(0, 5) if i % 2 == 0 else (5, 0),
                pady=4,
                sticky="nsew",
            )
            icon = self._icon(tile, path)
            details = tk.Frame(tile, bg=WHITE)
            details.pack(side="left", fill="x", expand=True)
            title = self._label(details, name, 16, bold=True)
            info = self._label(
                details, f"第 {v['rounds'][path] + 1} 轮     {v['steps'][path]} / 3 步", 12, MUTED
            )
            for widget in (tile, icon, details, title, info):
                widget.bind("<Button-1>", lambda e, p=path: self.begin(p))
            tile.bind("<Return>", lambda e, p=path: self.begin(p))
            tile.bind("<space>", lambda e, p=path: self.begin(p))

    def planning(self):
        ui = self.ui
        self.hide()
        if ui.text().strip():
            ui.transcript.append("提示", "保留了你的草稿。发「我的计划」查看计划或示例。")
        else:
            ui.fill("我的计划" if ui.planner.active else EXAMPLE)
            ui.transcript.append(
                "本地计划", "可以改任务和分钟数，再按发送。新计划会替换旧计划，仅保留在本次对话中。"
            )

    def _feedback(self, path, back):
        area = tk.Frame(self, bg=BG)
        area.pack(side="bottom", fill="x", pady=(5, 2))
        self._label(area, "刚才的" + NAMES[path] + "呢？", 13, MUTED, side="left")

        def rate(event):
            if self.journey.event(event, path):
                self.ui.growth_changed()
                self.ui.pose("happy" if event == "like" else "listen", 2)
                back()

        self._btn(area, "不喜欢", lambda: rate("dislike"), width=78, side="right")
        self._btn(area, "喜欢", lambda: rate("like"), width=70, side="right", padx=6)

    def history(self):
        self._clear()
        self._heading("成长足迹")
        v = self.journey.view()
        self._label(self, v["reason"], 13, MUTED, wrap=470)
        footer = tk.Frame(self, bg=BG)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        self._label(
            footer, f"完成 {v['completed']} 轮  ·  分数表示兴趣，非概率", 12, MUTED, side="left"
        )
        self._btn(footer, "重置活动记录", self.reset, width=106, side="right")
        for path, name in NAMES.items():
            row = tk.Frame(self, bg=WHITE, padx=9)
            row.pack(fill="x", pady=2)
            self._label(row, name + "  ", 13, bold=True, side="left")
            score = v["scores"][path]
            meter = tk.Canvas(row, width=104, height=8, highlightthickness=0, bg="#ebeaf4")
            meter.pack(side="left", padx=(3, 8))
            meter.create_rectangle(0, 0, round(score * 1.04), 8, fill=ICONS[path][1], width=0)
            self._label(row, f"{score}   ·   完成 {v['rounds'][path]} 轮", 12, MUTED, side="left")
            mute = path in v["muted"]
            self._btn(
                row,
                "恢复邀请" if mute else "暂停邀请",
                lambda p=path, m=mute: self.mute(p, m),
                side="right",
                width=84,
                height=30,
            )
        self._label(self, "最近的脚印  ·  故事收藏", 14, bold=True, anchor="w", pady=(7, 4))
        box = tk.Frame(self, bg=WHITE)
        box.pack(fill="both", expand=True)
        body = tk.Text(
            box,
            width=1,
            height=1,
            wrap="char",
            padx=12,
            pady=7,
            font=self.font(13),
            bg=WHITE,
            fg=INK,
            spacing3=5,
            bd=0,
            highlightthickness=0,
        )
        bar = tk.Scrollbar(box, command=body.yview, width=10)
        bar.pack(side="right", fill="y")
        body.configure(yscrollcommand=bar.set)
        body.pack(side="left", fill="both", expand=True)
        lines = list(v["journal"])
        for p in ("play", "discover"):
            scores = self.journey.data["skills"][p]
            if scores:
                lines.append(f"{NAMES[p]} · 最近 {len(scores)} 题答对 {sum(scores)} 题")
        lines += self.journey.album()
        body.insert("end", "\n".join(lines) or "我们才刚开始。做完第一步，这里就会留下记录。")
        body.configure(state="disabled")

    def mute(self, path, muted):
        self.journey.event("unmute" if muted else "mute", path)
        self.ui.growth_changed()
        self.history()

    def reset(self):
        if messagebox.askyesno(
            "重置活动记录",
            "清空四项兴趣、目标、难度、收藏和邀请设置？个人身份、互动习惯、聊天和长期原话不变。",
            parent=self.ui.root,
        ):
            self.journey.reset()
            self.ui.growth_changed()
            self.home()

    def begin(self, path):
        self._clear()
        card = self.journey.begin(path)
        pos = card.number % 3
        self.ui.pose(POSE[path], 4)
        self._heading(f"{NAMES[path]}    ·    第 {pos + 1} 步 / 3")
        self._label(
            self,
            "完成这一步会在本机保存进度，可在成长足迹中重置。"
            if self.ui.life
            else "这是一次试玩。返回活动列表可以换一个方向。",
            12,
            MUTED,
            side="bottom",
            anchor="w",
            pady=(8, 0),
        )
        bg, fg, _ = ICONS[path]
        stage = tk.Frame(self, bg=bg, padx=21, pady=18)
        stage.pack(fill="both", expand=True)
        self._label(stage, card.title, 15, fg, bold=True)
        if path == "story":
            Postcard(stage, card.number).pack(fill="x", pady=(10, 0))
        self.line = self._label(
            stage,
            card.prompt,
            22 if path == "discover" else 17,
            bold=True,
            wrap=419,
            fill="x",
            expand=True,
        )
        row = tk.Frame(stage, bg=bg)
        row.pack(side="bottom", fill="x", pady=4)
        if path == "play":
            self._btn(row, "准备好了", lambda: self.demonstrate(card, row), primary=True, width=115)
        else:
            for i, choice in enumerate(card.choices):
                self._btn(row, choice, lambda j=i: self.answer(card, j), primary=True, width=113)
            if card.clue:
                self._btn(
                    row,
                    "提示",
                    lambda: self.line.configure(text=card.prompt + "\n" + card.clue),
                    width=62,
                )
        self.ui.night.growth(path, self.journey.view()["completed"])

    def demonstrate(self, card, row):
        for w in row.winfo_children():
            w.destroy()

        def flash(i):
            self.timer = None
            if self.journey.card is not card:
                return
            if i < len(card.sequence):
                key = card.sequence[i]
                self.line.configure(text=f"{i + 1}  /  {len(card.sequence)}      {GESTURES[key]}")
                self.ui.pose({"hold": "calm", "touch": "happy", "play": "curious"}[key], 1)
                self.timer = self.after(950, lambda: flash(i + 1))
                return
            self.line.configure(text="轮到你啦。点选下面的动作，或直接和左边的眼睛互动。")
            self.sequence = []
            for key, name in GESTURES.items():
                self._btn(row, name, lambda k=key: self.gesture(k), primary=True, width=95)
            self._btn(row, "再看一次", lambda: self.demonstrate(card, row), width=92)

        self.sequence = None
        flash(0)

    def gesture(self, key):
        if self.sequence is None or key not in GESTURES:
            return
        card = self.journey.card
        self.sequence.append(key)
        if len(self.sequence) == len(card.sequence):
            self.answer(card, tuple(self.sequence))
        else:
            self.line.configure(text="  ·  ".join(GESTURES[k] for k in self.sequence))

    def answer(self, card, choice):
        if self.journey.card is not card:
            return
        note, complete, correct = self.journey.finish(card, choice)
        self.ui.growth_changed()
        self.ui.pose("listen" if correct is False else "happy", 4)
        self.result(card.path, note, complete)

    def result(self, path, note, complete):
        self._clear()
        self._heading(
            "又点亮一颗星！"
            if complete and self.journey.view()["completed"] <= 8
            else "完成了一轮"
            if complete
            else "走完一步啦"
        )
        if self.journey.view()["last"] == path:
            self._feedback(path, lambda: self.result(path, note, complete))
        else:
            self._label(
                self, "收到啦。我会用这次反馈调整下次邀请。", 13, MUTED, side="bottom", pady=6
            )
        card = tk.Frame(self, bg=WHITE, padx=20, pady=16)
        card.pack(fill="both", expand=True)
        self._label(card, note, 17, bold=True, wrap=420, fill="x", expand=True)
        row = tk.Frame(card, bg=WHITE)
        row.pack(fill="x")
        self._btn(
            row,
            "再来一轮" if complete else "下一步  →",
            lambda: self.begin(path),
            primary=True,
            width=128,
        )
        self._btn(row, "看成长足迹", self.history, width=108)
