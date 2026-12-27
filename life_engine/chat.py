"""E.V.E. text chat. The default is a demo. --live resumes an existing life."""

import re
import threading
import time
import tkinter as tk
from collections import deque
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
from tkinter import messagebox, simpledialog

from . import conversation as service
from .brain import Brain
from .chat_link import EyeLink
from .chat_scene import Night
from .companion import Companion
from .initiative import QUESTIONS, suggestion
from .journey import NAMES, intent
from .storage import StorageError
from .thought_panel import ThoughtPanel
from .together import Together

BG, PAPER, INK, MUTED = "#f6f6fc", "#ffffff", "#252644", "#666b87"
ACCENT, LAVENDER, LINE = "#534ac0", "#ebe9fc", "#dedfec"
NIGHT, LILAC = "#12172d", "#ced1ff"
WELCOME = "我在呀。今天想聊点什么？"
LOCAL = "我在呀。摸摸我的眼睛，或者点「一起玩」。想试试我能怎么安排时间，就发「我的计划」。"
PROMPTS = ("今天有点累", "陪我想个有趣的问题", "刚才我摸了你几次？")
LOCAL_PROMPTS = ("你好呀", "陪我安静一会儿", "刚才我摸了你几次？")
MEMORY_NOTICE = "更改后会取消这条记忆的问候，清空本次对话和临时摘记，保留草稿、身份和习惯。已发送的消息无法撤回。"


def font(n=14, weight="normal"):
    return ("Microsoft YaHei UI", -n, weight)


def rounded(c, x, y, x2, y2, radius, color, outline=""):
    r = min(radius, (x2 - x) / 2, (y2 - y) / 2)
    return c.create_polygon(
        x + r,
        y,
        x + r,
        y,
        x2 - r,
        y,
        x2 - r,
        y,
        x2,
        y,
        x2,
        y + r,
        x2,
        y + r,
        x2,
        y2 - r,
        x2,
        y2 - r,
        x2,
        y2,
        x2 - r,
        y2,
        x2 - r,
        y2,
        x + r,
        y2,
        x + r,
        y2,
        x,
        y2,
        x,
        y2 - r,
        x,
        y2 - r,
        x,
        y + r,
        x,
        y + r,
        x,
        y,
        smooth=True,
        splinesteps=15,
        fill=color,
        outline=outline,
    )


class Button(tk.Canvas):
    def __init__(
        self,
        parent,
        title,
        command,
        *,
        fg=ACCENT,
        bg=LAVENDER,
        hover="#e2defc",
        height=34,
        size=13,
        width=None,
        bold=False,
    ):
        self.title, self.command = title, command
        self.fg, self.fill, self.hover = fg, bg, hover
        self.face = font(size, "bold" if bold else "normal")
        self.enabled = True
        super().__init__(
            parent,
            bg=parent.cget("bg"),
            bd=0,
            highlightthickness=0,
            width=width or 92,
            height=height,
            cursor="hand2",
            takefocus=1,
        )
        self.bind("<Configure>", self.draw)
        self.bind("<Enter>", lambda _: self.draw(over=True))
        self.bind("<Leave>", self.draw)
        self.bind("<FocusIn>", self.draw)
        self.bind("<FocusOut>", self.draw)
        self.bind("<Button-1>", self.press)
        self.bind("<space>", self.press)
        self.bind("<Return>", self.press)

    def press(self, *_):
        if self.enabled:
            self.command()
        return "break"

    def set(self, title, enabled=True):
        self.title, self.enabled = title, enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self.draw()

    def draw(self, *_, over=False):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        color = self.hover if over and self.enabled else self.fill
        rounded(self, 1, 1, w - 1, h - 1, 12, color, "#9392df" if self.focus_get() == self else "")
        self.create_text(
            w / 2,
            h / 2,
            text=self.title,
            font=self.face,
            fill=self.fg if self.enabled else "#b9b8d8",
        )


class EditQuote(simpledialog.Dialog):
    """Edit a multiline keepsake separately from the chat draft."""

    def __init__(self, parent, original, key):
        self.original, self.key = original, key
        super().__init__(parent, "更正长期记忆")

    def body(self, frame):
        tk.Label(
            frame, text=f"更正原话（最多 {service.NOTE_LENGTH} 字）", font=font(14, "bold")
        ).pack(anchor="w", pady=6)
        self.editor = tk.Text(frame, height=6, width=46, font=font(), wrap="char", undo=True)
        self.editor.pack(fill="x")
        self.editor.insert("1.0", self.original)
        self.editor.edit_reset()
        tk.Label(
            frame,
            text="只在相关时附带给 DeepSeek。\n" + MEMORY_NOTICE,
            font=font(12),
            fg=MUTED,
            justify="left",
            wraplength=360,
        ).pack(anchor="w", pady=8)
        return self.editor

    def buttonbox(self):
        buttons = tk.Frame(self)
        buttons.pack(fill="x", padx=8, pady=(0, 10))
        tk.Button(buttons, text="确认更正", width=12, command=self.ok).pack(side="right")
        tk.Button(buttons, text="取消", width=9, command=self.cancel).pack(side="right", padx=6)
        self.bind("<Escape>", self.cancel)

    def validate(self):
        try:
            text = service.check_text(self.editor.get("1.0", "end-1c"), self.key)
            if len(text) > service.NOTE_LENGTH:
                raise service.ChatError(f"每条记忆最多 {service.NOTE_LENGTH} 字。")
        except service.ChatError as exc:
            messagebox.showinfo("请检查原话", str(exc), parent=self)
            return False
        self.result = text
        return True


class Transcript(tk.Canvas):
    """Last 60 visible messages. The smaller model context is separate."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG, bd=0, highlightthickness=0, height=100, width=120)
        self.rows = deque(maxlen=60)
        self.contents = {}
        self.bind("<Configure>", self.draw)
        self.bind("<MouseWheel>", lambda e: self.yview_scroll(-int(e.delta / 120) * 3, "units"))
        self.bind("<Button-3>", self.copy_menu)
        self.configure(yscrollincrement=12)

    def append(self, who, text):
        self.rows.append((who, text, time.strftime("%H:%M")))
        self.draw()

    def draw(self, *_):
        self.delete("all")
        self.contents.clear()
        width = self.winfo_width()
        if width < 100:
            return
        y = 10
        for who, text, stamp in self.rows:
            right = who == "我"
            left = 12 if not right else width - 12
            self.create_text(
                left,
                y,
                anchor="ne" if right else "nw",
                text=(stamp + "   " + who if right else who + "   " + stamp),
                fill=MUTED,
                font=font(12, "bold" if not right else "normal"),
            )
            y += 26
            item = self.create_text(
                0,
                y + 12,
                anchor="nw",
                width=int(width * 0.79) - 28,
                text=text,
                font=font(15),
                fill=PAPER if right else "#9d393b" if who == "提示" else INK,
            )
            a, b, c, d = self.bbox(item)
            w, h = c - a + 30, d - b + 24
            x = width - 12 - w if right else 12
            self.move(item, x + 15, 0)
            box = rounded(
                self, x, y, x + w, y + h, 15, ACCENT if right else PAPER, "" if right else "#e8e8f2"
            )
            self.tag_lower(box, item)
            self.contents[item] = self.contents[box] = text
            y += h + 20
        self.configure(scrollregion=(0, 0, width, max(y, self.winfo_height())))
        self.yview_moveto(1)

    def copy_menu(self, event):
        target = self.find_withtag("current")
        if not target or target[0] not in self.contents:
            return
        text = self.contents[target[0]]

        def copy():
            self.clipboard_clear()
            self.clipboard_append(text)

        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="复制这条消息", command=copy)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.destroy()


def ask(outbox, body, key):
    # All mutations of conversation and widget state happen back on the UI thread.
    try:
        outbox.put(service.request(body, key))
    except service.ChatError as exc:
        outbox.put(str(exc))
    except Exception:  # noqa: BLE001 - worker boundary, never forward raw request details
        outbox.put("这次没有收到有效回复，未自动重试。")


class ChatWindow:
    def __init__(self, root, key, *, offline=False, port=None, life=None):
        self.root, self.key, self.port = root, key, port
        self.life = life
        self.brain = Brain(life)
        self.online = bool(key) and not offline
        self.pending, self.link = None, None
        self.hardware, self.answers = Queue(), Queue()
        self.connected = False
        self.revert = None
        self.closed = False
        self.stopped = False
        root.title("E.V.E.  ·  v1.0.0  /  试玩")
        self.journey = self.brain.journey
        self.mind = self.brain.mind
        self.review_at = time.monotonic() + 5
        root.configure(bg=BG)
        root.geometry("940x600")
        root.minsize(844, 520)
        root.protocol("WM_DELETE_WINDOW", self.close)

        side = tk.Frame(root, bg=NIGHT, width=300)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self.night = Night(side, self.touch)
        self.night.place(x=0, y=0, relwidth=1, relheight=1)
        if self.life:
            self.show_tick()
        self.device = Button(
            side,
            "连接实体小屏",
            self.toggle_board,
            width=172,
            height=37,
            fg="#eeeefd",
            bg="#303655",
            hover="#40496f",
        )
        self.device.place(relx=0.5, rely=1, y=-39, anchor="center")
        self.condition = tk.Label(side, text="不用接线也能聊", bg=NIGHT, fg=LILAC, font=font(12))
        self.condition.place(relx=0.5, rely=1, y=-74, anchor="center")

        right = tk.Frame(root, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=24, pady=(20, 14))
        top = tk.Frame(right, bg=BG)
        top.pack(fill="x", padx=4)
        self.together_button = Button(
            top,
            "一起玩",
            self.toggle_together,
            width=94,
            bold=True,
            bg=ACCENT,
            fg=PAPER,
            hover="#463db0",
        )
        self.together_button.pack(side="left")
        self.clear_button = Button(top, "清空对话", self.clear, fg=MUTED, bg=BG, width=69)
        self.clear_button.pack(side="right")
        self.toggle = Button(top, "", self.toggle_mode, width=131)
        self.toggle.pack(side="right", padx=4)
        self.notebook = Button(top, "", self.toggle_notes, width=84, bg=BG)
        self.notebook.pack(side="right")
        self.thought_button = Button(top, "小心思", self.toggle_thoughts, width=77, bg=BG)
        self.thought_button.pack(side="right")
        tk.Frame(right, height=1, bg=LINE).pack(fill="x", pady=(15, 8))

        foot = tk.Frame(right, bg=BG)
        foot.pack(side="bottom", fill="x")
        self.privacy = tk.Label(foot, fg=MUTED, bg=BG, font=font(12), anchor="w")
        self.privacy.pack(side="bottom", fill="x", pady=(9, 0), padx=5)
        editor = tk.Canvas(foot, highlightthickness=0, bg=BG, height=112, width=160)
        editor.pack(side="bottom", fill="x")
        self.editor = editor
        self.entry = tk.Text(
            editor,
            font=font(15),
            bg=PAPER,
            fg=INK,
            insertbackground=ACCENT,
            highlightthickness=0,
            bd=0,
            wrap="char",
            height=2,
            width=20,
            undo=True,
            maxundo=40,
            spacing1=1,
            spacing3=2,
        )
        self.entry.place(x=17, y=14, relwidth=1, width=-36, height=48)
        self.entry.bind("<Return>", self.on_return)
        self.entry.bind("<KP_Enter>", self.on_return)
        self.entry.bind("<<Modified>>", self.edit)
        self.placeholder = tk.Label(
            editor, text="想说什么都可以…", fg="#81859d", bg=PAPER, font=font(15), cursor="xterm"
        )
        self.placeholder.bind("<Button-1>", lambda _: self.entry.focus_set())
        self.hint = tk.Label(editor, bg=PAPER, fg=MUTED, font=font(12))
        self.hint.place(x=16, y=84, anchor="w")
        self.send_button = Button(
            editor,
            "发送  ↑",
            self.send,
            fg=PAPER,
            bg=ACCENT,
            hover="#463db0",
            width=90,
            height=35,
            bold=True,
        )
        self.send_button.configure(bg=PAPER)
        self.send_button.place(relx=1, x=-13, y=84, anchor="e")
        self.think = Button(editor, "认真想", self.toggle_thinking, width=82, height=32)
        self.think.configure(bg=PAPER)
        editor.bind("<Configure>", self.resize_editor)
        self.chips = tk.Frame(foot, bg=BG)
        self.suggestions = []
        for i, text in enumerate(PROMPTS):
            chip = Button(
                self.chips,
                text,
                lambda j=i: self.fill(self.suggestions[j].title),
                width=(109, 158, 159)[i],
                height=32,
                fg="#534a89",
                bg="#eaeaf5",
                size=13,
            )
            chip.pack(side="left", padx=(1, 7))
            self.suggestions.append(chip)
        self.chips.pack(pady=(3, 12), anchor="w")
        self.offer_bar = tk.Frame(foot, bg=BG)
        self.offer_label = tk.Label(self.offer_bar, fg=ACCENT, bg=BG, font=font(13))
        self.offer_label.pack(side="left", padx=(3, 6))
        Button(self.offer_bar, "好呀", lambda: self.accept_offer(True), width=64, height=31).pack(
            side="left"
        )
        Button(
            self.offer_bar,
            "不用啦",
            lambda: self.accept_offer(False),
            width=74,
            height=31,
            bg=BG,
            fg=MUTED,
        ).pack(side="left")
        area = tk.Frame(right, bg=BG)
        self.area = area
        area.pack(fill="both", expand=True)
        self.transcript = Transcript(area)
        scroll = tk.Scrollbar(area, orient="vertical", command=self.transcript.yview, width=9)

        def scrolling(a, b):
            scroll.set(a, b)
            if float(b) - float(a) < 0.999:
                scroll.place(relx=1, y=0, relheight=1, anchor="ne")
            else:
                scroll.place_forget()

        self.transcript.configure(yscrollcommand=scrolling)
        self.transcript.pack(fill="both", expand=True)
        self.notes_panel = tk.Frame(area, bg=BG)
        self.notes_open = False
        self.notes_panel.columnconfigure(0, weight=1)
        self.notes_panel.rowconfigure(1, weight=1)
        tk.Label(
            self.notes_panel,
            text="记住的话" if self.life else "这次记住的话",
            bg=BG,
            fg=INK,
            font=font(16, "bold"),
        ).grid(row=0, column=0, sticky="w", padx=5, pady=8)
        if self.life:
            self.forget = Button(self.notes_panel, "清除长期记忆", self.clear_keepsakes, width=116)
            self.forget.grid(row=0, column=0, sticky="e", padx=5)
        self.excerpts = tk.Text(
            self.notes_panel,
            wrap="char",
            height=1,
            width=1,
            relief="flat",
            padx=14,
            pady=10,
            font=font(),
            fg=INK,
            bg=PAPER,
            spacing3=6,
            highlightthickness=0,
            state="disabled",
        )
        self.excerpts.grid(row=1, column=0, sticky="nsew")
        self.excerpts.tag_configure("turn", foreground=ACCENT, font=font(12, "bold"))
        self.excerpts.tag_configure("hint", foreground=MUTED, font=font(12))
        for tag, color in (("correct", ACCENT), ("remove", "#a43445")):
            self.excerpts.tag_configure(tag, foreground=color, underline=True, font=font(13))
            self.excerpts.tag_bind(tag, "<Enter>", lambda _: self.excerpts.config(cursor="hand2"))
            self.excerpts.tag_bind(tag, "<Leave>", lambda _: self.excerpts.config(cursor="xterm"))
            self.excerpts.tag_bind(tag, "<Button-1>", self.on_memory_action)
        bar = tk.Scrollbar(self.notes_panel, command=self.excerpts.yview, width=10)
        bar.grid(row=1, column=1, sticky="ns")
        self.excerpts.configure(yscrollcommand=bar.set)
        tk.Label(
            self.notes_panel,
            text=(
                "输入「记住：内容」可长期保存。临时摘记随关窗清空。"
                if self.life
                else "展示最近 24 条摘记。清空对话或关窗后消失。"
            ),
            fg=MUTED,
            bg=BG,
            font=font(12),
        ).grid(row=2, column=0, sticky="w", padx=5, pady=8)
        self.thoughts = ThoughtPanel(right, self, Button, font)
        self.together = Together(right, self, Button, font)
        self.reset()
        self.entry.focus_set()
        self.original_reporter = root.report_callback_exception
        root.report_callback_exception = self.on_callback_error
        self.poll_id = root.after(60, self.poll)

    def on_callback_error(self, kind, error, traceback):
        if not isinstance(error, StorageError):
            self.original_reporter(kind, error, traceback)
            return
        if self.stopped or self.closed:
            return
        self.stopped = True
        if self.life:
            self.life.failed = True
        # Pause polling before showing a modal error. No late answer should be consumed.
        self.answers = Queue()
        messagebox.showerror(
            "已暂停使用记忆",
            f"{error}\n请核对存档和备份后重新打开。已发出的消息无法撤回。",
            parent=self.root,
        )
        self.close()

    def memory_error(self, title, error):
        # Duplicate notes and invalid edits are recoverable. Failure to re-read
        # the current version must instead reach the fatal callback handler.
        _ = self.life.keepsakes.items
        messagebox.showerror(title, str(error), parent=self.root)

    def resize_editor(self, e):
        self.editor.delete("all")
        rounded(self.editor, 1, 1, e.width - 2, e.height - 2, 18, PAPER, "#d3d3e7")

    def toggle_notes(self):
        if self.together.opened:
            self.toggle_together()
        if self.thoughts.opened:
            self.thoughts.toggle()
        available = self.online or self.life is not None or bool(self.chat.references)
        self.notes_open = available and not self.notes_open
        self.update_notes()

    def update_notes(self):
        notes = self.chat.notes
        saved = self.life.keepsakes.items if self.life else ()
        self.displayed_memories = saved if self.notes_open else ()
        self.excerpts.configure(state="normal")
        self.excerpts.delete("1.0", "end")
        if self.notes_open:
            self.notebook.set("返回聊天")
            self.notes_panel.place(x=0, y=0, relwidth=1, relheight=1)
            self.notes_panel.lift()
            self.excerpts.insert("end", "本次参考", "turn")
            self.excerpts.insert("end", "  ·  便于核对原话，回答仍可能有误\n", "hint")
            if self.pending:
                self.excerpts.insert("end", "正在等回复，完成后可查看参考和修改记忆。\n\n", "hint")
            elif self.chat.references:
                for reference in self.chat.references:
                    self.excerpts.insert("end", reference + "\n")
                self.excerpts.insert("end", "\n")
            else:
                self.excerpts.insert("end", "暂无参考原话。\n\n", "hint")
            if self.life:
                self.forget.set("清除长期记忆", bool(saved) and not self.pending)
                self.excerpts.insert("end", "长期记忆  ·  本机加密保存\n", "turn")
                for index in reversed(range(len(saved))):
                    self.excerpts.insert("end", saved[index] + "\n")
                    if not self.pending:
                        marker = f"saved-{index}"
                        self.excerpts.insert("end", "更正", ("correct", marker))
                        self.excerpts.insert("end", "     ", ())
                        self.excerpts.insert("end", "删除", ("remove", marker))
                    self.excerpts.insert("end", "\n\n", ())
                if not saved:
                    self.excerpts.insert("end", "还没有。可以输入「记住：我喜欢看星星」。\n\n")
            self.excerpts.insert("end", "临时摘记  ·  关窗清空\n", "turn")
            if not notes and not self.life:
                self.excerpts.insert("end", "还没有摘记。可以说「以后叫我小星吧」。")
            for turn, quote in reversed(notes.items()):
                self.excerpts.insert("end", f"第 {turn} 轮\n", "turn")
                self.excerpts.insert("end", quote + "\n\n")
        else:
            enabled = self.online or self.life is not None or bool(self.chat.references)
            title = f"摘记 · {len(notes) + len(saved)}"
            if self.chat.references and not (notes or saved):
                title = "本次参考"
            self.notebook.set(title if enabled else "", enabled)
            self.notes_panel.place_forget()
        self.excerpts.configure(state="disabled")

    def reset(self, *, keep_draft=False):
        if self.together.opened:
            self.together.hide()
        self.brain.reset(time.monotonic())
        self.journey, self.planner = self.brain.journey, self.brain.planner
        self.deep = False
        self.invited = None
        self.think.set("认真想")
        if self.online:
            self.think.place(relx=1, x=-109, y=84, anchor="e")
        else:
            self.think.place_forget()
        if self.thoughts.opened:
            self.thoughts.toggle()
        self.offer_bar.pack_forget()
        self.answers = Queue()
        self.pending = None
        self.used = 0
        self.toggle.set("●  DeepSeek    ⇄" if self.online else "仅本地陪伴    ⇄")
        self.privacy["text"] = (
            f"DeepSeek 按量计费 · 最多附带 {service.RECENT} 轮、摘记和试玩状态 · 关窗清空"
            if self.online
            else "本地简短回应 · 不联网 · 关闭即清空    |    点上方按钮切换至 DeepSeek"
        )
        if self.life:
            self.privacy["text"] = (
                f"DeepSeek 按量计费 · 最多 {service.RECENT} 轮、相关记忆与本次互动"
                if self.online
                else "本地简短回应 · 不联网 · 长期记忆由你确认保存"
            )
        self.chat = self.brain.chat
        self.paint_growth()
        self.notes_open = False
        self.update_notes()
        if self.connected:
            self.condition["text"] = "小屏已连接"
        elif not self.link:
            self.condition["text"] = "不用接线也能聊"
        self.transcript.rows.clear()
        welcome = "我在呀。今天想和我分享什么？" if self.life else WELCOME
        self.transcript.append("E.V.E.", welcome if self.online else LOCAL)
        self.chips.pack(pady=(3, 12), anchor="w")
        for chip, title in zip(self.suggestions, PROMPTS if self.online else LOCAL_PROMPTS):
            chip.set(title)
        if not keep_draft:
            self.entry.delete("1.0", "end")
        self.entry.edit_reset()
        self.edit()
        self.pose(self.idle_expression())

    def clear(self):
        if (
            len(self.transcript.rows) > 1
            or self.chat.events
            or self.text()
            or self.together.opened
            or (not self.life and self.journey.data["profile"]["recent"])
        ) and not messagebox.askyesno(
            "清空对话",
            "清除本次对话、草稿、临时摘记、计划和试玩进度？正式存档保留。已发送的请求无法撤回。",
            parent=self.root,
        ):
            return
        self.reset()

    def toggle_mode(self):
        if not self.online:
            self.key = self.key or service.load_key()
            if not self.key:
                messagebox.showinfo(
                    "连接 DeepSeek",
                    "请设置环境变量 DEEPSEEK_API_KEY 后重新打开聊天。\n"
                    "请勿在聊天框输入密钥。",
                    parent=self.root,
                )
                return
        if (
            len(self.transcript.rows) > 1
            or self.chat.events
            or self.text()
            or self.together.opened
            or (not self.life and self.journey.data["profile"]["recent"])
        ) and not messagebox.askyesno(
            "切换模式",
            "切换会清空当前对话、计划、草稿、试玩进度和临时摘记。已发出的请求无法撤回。继续吗？",
            parent=self.root,
        ):
            return
        self.online = not self.online
        self.reset()

    def text(self):
        return self.entry.get("1.0", "end-1c")

    def edit(self, *_):
        if self.entry.edit_modified():
            self.mind.last_input = time.monotonic()
        self.entry.edit_modified(False)
        text = self.text()
        if text:
            self.placeholder.place_forget()
        else:
            self.placeholder.place(x=15, y=13)
        n = len(text.strip())
        if self.pending:
            hint = "正在想怎么回答你…"
        elif n > service.MAX_CHARS:
            hint = f"超过 {service.MAX_CHARS} 字了，请分开发送"
        else:
            hint = (
                f"Shift + Enter 换行     {n} / {service.MAX_CHARS}"
                if not self.deep
                else "本次深度思考 · 可能耗时和费用更高"
            )
        self.together_button.set("返回聊天" if self.together.opened else "一起玩", not self.pending)
        self.think.set("认真想  ✓" if self.deep else "认真想", not self.pending)
        self.hint.configure(text=hint, fg="#aa3945" if n > service.MAX_CHARS else MUTED)
        self.send_button.set(
            "等待中" if self.pending else "发送  ↑", not self.pending and 0 < n <= service.MAX_CHARS
        )

    def fill(self, text):
        if not self.text().strip():
            self.entry.delete("1.0", "end")
        self.entry.insert("insert", text)
        self.entry.focus_set()

    def on_return(self, event):
        if event.state & 1:
            self.entry.insert("insert", "\n")
        else:
            self.send()
        return "break"

    def show_offer(self):
        self.offer_bar.pack_forget()
        plan = self.mind.offer
        if not plan or not self.mind.agenda.enabled or self.mind.quiet:
            return
        if any(p.day == plan.day and p.topic == plan.topic for p in self.mind.agenda.plans()):
            self.mind.offer = None
            return
        self.chips.pack_forget()
        self.offer_label.configure(text=f"{plan.label}，到时想让我问一句吗？")
        self.offer_bar.pack(pady=(3, 12), anchor="w")

    def accept_offer(self, accept):
        plan = self.mind.offer
        if self.pending or plan is None:
            return
        if (
            accept
            and self.life
            and not messagebox.askyesno(
                "要留下这个小约定吗？",
                f"在本机加密保存这句话？\n\n{plan.quote}\n\n"
                f"{plan.label}，当天 18 点后到次日晚间，你回来时我会找机会问一次。"
                "不是定时闹钟。只在窗口前台开口，不会为此联网。"
                "之后你主动聊天时，相关记忆可能随消息附给 DeepSeek。可在「小心思」取消问候。",
                parent=self.root,
            )
        ):
            return
        if accept:
            try:
                self.mind.agenda.add(plan)
            except StorageError as exc:
                if self.life:
                    self.memory_error("约定未保存", exc)
                else:
                    messagebox.showinfo("未添加", str(exc), parent=self.root)
                return
            message = (
                f"好，{plan.label}。到时候我再来问问你。"
                if self.life
                else "约好啦。点「小心思」里的「预演问候」，就能看看那天的我。"
            )
            self.transcript.append("E.V.E.", message)
            self.pose("happy", 2)
            self.update_notes()
        self.mind.offer = None
        self.mind.last_input = time.monotonic()
        self.offer_bar.pack_forget()

    def plan_action(self, plan, *, rehearse=False):
        if self.pending:
            return
        if rehearse:
            if self.life or plan not in self.mind.agenda.plans():
                return
            self.thoughts.toggle()
            self.transcript.append("问候预演 · 不影响约定", QUESTIONS[plan.topic])
            self.pose("listen", 5)
            return
        if not messagebox.askyesno(
            "取消问候",
            f"不再主动询问「{plan.label}」吗？" + ("已保存的原话仍会保留。" if self.life else ""),
            parent=self.root,
        ):
            return
        self.mind.agenda.cancel(plan)
        self.review_idle()

    def toggle_thoughts(self):
        if self.together.opened:
            self.toggle_together()
        if self.notes_open:
            self.toggle_notes()
        self.thoughts.toggle()
        if self.thoughts.opened:
            self.review_idle()
        else:
            self.entry.focus_set()

    def toggle_initiative(self):
        enabled = not (self.mind.agenda.enabled and not self.mind.quiet)
        self.mind.agenda.enable(enabled)
        self.mind.quiet = False
        self.mind.last_input = time.monotonic()
        if not enabled:
            self.mind.offer = None
            self.offer_bar.pack_forget()
        self.review_idle()

    def available(self):
        if (
            self.closed
            or self.stopped
            or self.pending
            or self.text()
            or self.notes_open
            or self.thoughts.opened
            or self.together.opened
            or self.mind.offer
            or self.transcript.yview()[1] < 0.999
        ):
            return False
        try:
            target = self.root.focus_displayof()
            return (self.root.state() == "normal" or self.root.state() == "zoomed") and (
                self.root.grab_current() is None
                and target is not None
                and target.winfo_toplevel() == self.root
            )
        except (tk.TclError, KeyError):
            return False

    def review_idle(self):
        now = time.monotonic()
        when = datetime.now().astimezone()
        if self.mind.offer and now - self.mind.last_input > 600:
            self.mind.offer = None
            self.offer_bar.pack_forget()
        move = self.brain.reflect(when, now, available=self.available())
        if move.question and self.available() and self.mind.emit(move, when):
            self.chips.pack_forget()
            self.transcript.append("E.V.E.  ·  想问你", move.question)
            self.chat.opening = (move.question, now + 180)
            self.invited = move.key.split(".")[1] if move.key.startswith("activity.") else None
            self.pose(move.expression, 7)
        elif (
            not self.pending
            and not self.revert
            and not self.together.opened
            and move.expression in ("sleep", "curious")
        ):
            self.pose(move.expression, 4)
        self.thoughts.refresh()

    def save_keepsake(self, text):
        if not text or len(text) > service.NOTE_LENGTH:
            messagebox.showinfo("长期记忆", "请在「记住：」后写下 1 到 160 字。", parent=self.root)
            return
        if not messagebox.askyesno(
            "留给下次的记忆",
            f"保存这句话吗？\n\n{text}\n\n只在本机加密存储。此操作不联网。"
            "之后仅在相关时附带给 DeepSeek。可在「摘记」中更正或删除。",
            parent=self.root,
        ):
            return
        try:
            added = self.life.keepsakes.add(text)
        except StorageError as exc:
            self.memory_error("未保存", exc)
            return
        self.entry.delete("1.0", "end")
        self.entry.edit_reset()
        self.notes_open = False
        self.update_notes()
        self.transcript.append(
            "提示", "这句话已经记好了，下次还能想起。" if added else "这句话已经记过啦。"
        )
        if self.mind.agenda.enabled and not self.mind.quiet:
            self.mind.offer = suggestion(text, datetime.now().date())
            self.show_offer()
        self.pose("happy", 2)
        self.edit()

    def on_memory_action(self, event):
        tags = self.excerpts.tag_names(f"@{event.x},{event.y}")
        for tag in tags:
            if tag.startswith("saved-"):
                index = int(tag[6:])
                self.change_keepsake(index, self.displayed_memories[index], remove="remove" in tags)
                break
        return "break"

    def change_keepsake(self, index, expected, *, remove):
        if not self.life or self.pending:
            return
        try:
            if remove:
                if not messagebox.askyesno(
                    "删除一条记忆",
                    f"删除这句原话吗？\n\n{expected}\n\n{MEMORY_NOTICE}",
                    parent=self.root,
                ):
                    return
                self.life.keepsakes.remove(index, expected)
            else:
                replacement = EditQuote(self.root, expected, self.key).result
                if replacement is None or replacement == expected:
                    return
                self.life.keepsakes.replace(index, expected, replacement)
        except StorageError as exc:
            self.memory_error("记忆未修改", exc)
            return
        self.reset(keep_draft=True)
        self.toggle_notes()

    def clear_keepsakes(self):
        if not self.life or self.pending:
            return
        if not messagebox.askyesno(
            "清除长期记忆",
            "删除全部长期记忆？\n\n" + MEMORY_NOTICE,
            parent=self.root,
        ):
            return
        try:
            self.life.keepsakes.clear()
        except StorageError as exc:
            self.memory_error("未清除", exc)
            return
        self.reset(keep_draft=True)

    def current_state(self):
        return self.brain.state

    @property
    def next_tick(self):
        return self.brain.next_tick

    @next_tick.setter
    def next_tick(self, value):
        self.brain.next_tick = value

    def paint_growth(self):
        v = self.journey.view()
        recent = self.journey.data["profile"]["recent"]
        self.night.growth(v["goal_path"] or (recent[-1] if recent else None), v["completed"])

    def growth_changed(self):
        self.paint_growth()
        self.invited = None
        self.chat.opening = None
        self.mind.last_input = time.monotonic()
        self.mind.invitation = None
        self.mind.fresh = False
        self.mind.topic = None

    def toggle_together(self, path=None):
        if self.pending:
            return
        if self.together.opened:
            self.together.hide()
            self.paint_growth()
            self.mind.last_input = time.monotonic()
        else:
            if self.notes_open:
                self.toggle_notes()
            if self.thoughts.opened:
                self.thoughts.toggle()
            self.invited = None
            self.chat.opening = None
            self.together.show(path)

    def toggle_thinking(self):
        if self.online and not self.pending:
            self.deep = not self.deep
            self.edit()
            self.entry.focus_set()

    def local_command(self, text):
        """Keep plans and activity controls out of recall and all HTTP history."""
        plan = self.planner.respond(text)
        command = intent(text) if plan is None else None
        if self.invited and self.chat.recent_opening():
            if re.fullmatch(r"(?:好|好呀|好啊|好哇|行|继续|来吧|试试|可以)[。!！~～]*", text):
                command = self.invited
            elif re.fullmatch(r"(?:不了|算了|下次吧|不玩|不要|不用啦)[。!！~～]*", text):
                plan = "好呀，留到你想玩的时候。"
        if plan is None and not command:
            return False
        path = None
        if command == "status":
            v = self.journey.view()
            plan = (
                v["goal"] + "\n" + v["reason"] + "\n点「一起玩」里的「成长足迹」能看到最近的经历。"
            )
        elif command:
            path = self.journey.pick(self.current_state()) if command == "choose" else command
            plan = (
                f"那就「{NAMES[path]}」吧。我们一步一步来。"
                if path
                else "我现在想歇歇，或者你来选。点「一起玩」就能挑自己感兴趣的事。"
            )
        if self.notes_open:
            self.toggle_notes()
        if self.thoughts.opened:
            self.thoughts.toggle()
        self.invited = self.mind.topic = self.mind.offer = self.chat.opening = None
        self.chat.references = ()
        self.mind.observe("call", time.monotonic())
        self.chat.interact("call", virtual=True)
        self.mind.fresh = False
        self.chips.pack_forget()
        self.offer_bar.pack_forget()
        self.entry.delete("1.0", "end")
        self.entry.edit_reset()
        self.transcript.append("我", text)
        self.transcript.append("E.V.E.  ·  本地", plan)
        self.pose("curious" if path else "listen", 4)
        self.deep = False
        self.edit()
        if path:
            self.toggle_together(path)
        return True

    def send(self):
        if self.stopped or self.pending or not self.text().strip():
            return
        if self.together.opened:
            return
        try:
            question = service.check_text(self.text(), self.key)
            if self.life:
                # Even a repeat request or a local clarification must not use a
                # cached selection after the encrypted store changed externally.
                _ = self.life.keepsakes.items
            if self.life and (command := re.match(r"^记住\s*[：:]", question)):
                self.save_keepsake(question[command.end() :].strip())
                return
            if self.local_command(question):
                return
            local_text = self.brain.read(question, time.monotonic(), datetime.now().date())
            self.offer_bar.pack_forget()
            resolved = None
            if local_text:
                self.chat.references = ()
                resolved = service.Reply(local_text, "calm")
            elif self.online:
                resolved = self.chat.resolve(question)
                if resolved is None:
                    body = self.chat.prepare(question, self.key, deep=self.deep)
        except service.ChatError as exc:
            self.mind.offer = self.mind.topic = None
            self.offer_bar.pack_forget()
            self.chat.references = ()
            if self.notes_open:
                self.toggle_notes()
            self.transcript.append("提示", str(exc))
            return
        if self.notes_open:
            self.toggle_notes()
        if self.thoughts.opened:
            self.thoughts.toggle()
        self.chips.pack_forget()
        self.entry.delete("1.0", "end")
        self.entry.edit_reset()
        self.entry.focus_set()
        self.transcript.append("我", question)
        self.invited = None
        self.deep = False
        # One human text stimulus, independent of API latency or success.
        self.chat.interact("call", virtual=True)
        self.pending = question
        self.pose("listen")
        self.edit()
        if resolved is not None:
            self.answers.put(resolved)
        elif not self.online and self.mind.offer:
            self.answers.put(
                service.Reply(f"{self.mind.offer.topic}呀。先送你一点小小的勇气。", "happy")
            )
        elif not self.online and self.mind.topic:
            self.answers.put(
                service.Reply(f"原来你喜欢{self.mind.topic}呀。想听你多说一点。", "curious")
            )
        elif not self.online:
            self.answers.put(self.chat.local(question))
        else:
            threading.Thread(
                target=ask, args=(self.answers, body, self.key), name="EVE-text", daemon=True
            ).start()

    def finish(self, answer):
        question, self.pending = self.pending, None
        self.mind.last_input = time.monotonic()
        self.chat.opening = None
        if isinstance(answer, service.Reply):
            if self.online:
                self.used += answer.tokens
                self.chat.remember(question, answer)
            self.update_notes()
            self.transcript.append("E.V.E.", answer.text)
            self.pose(answer.expression, 7)
            self.show_offer()
        else:
            self.mind.offer = self.mind.topic = None
            self.chat.references = ()
            if self.notes_open:
                self.toggle_notes()
            self.transcript.append("提示", answer + " 本轮未加入记忆，可切换本地陪伴。")
            if not self.text():
                self.fill(question)
            self.pose("calm")
        self.edit()

    def pose(self, expression, seconds=None):
        if self.revert:
            self.root.after_cancel(self.revert)
            self.revert = None
        self.night.pose(expression)
        if self.connected:
            self.link.show(expression)
        if seconds:
            self.revert = self.root.after(int(seconds * 1000), self.relax)

    def relax(self):
        self.revert = None
        self.pose("listen" if self.pending else self.idle_expression())

    def idle_expression(self):
        return self.brain.idle_expression()

    def show_tick(self):
        ticks = self.life.state["ticks"]
        self.night.status = f"v1.0.0  /  正式  ·  第 {ticks} 周期"
        self.night.itemconfigure("status", text=self.night.status)
        self.root.title("E.V.E.  ·  " + self.night.status)

    def touch(self, gesture="touch", virtual=True):
        self.brain.gesture(gesture, time.monotonic(), virtual=virtual)
        self.pose("happy" if gesture != "call" else "listen", 2)
        names = {"touch": "摸到啦", "hold": "好舒服呀", "play": "转了一圈", "call": "我在听"}
        self.condition["text"] = names[gesture] + ("  ·  窗口互动" if virtual else "  ·  来自小屏")
        if self.together.opened:
            self.together.gesture(gesture)

    def toggle_board(self):
        if self.link:
            self.link.close()
            self.device.set("断开中…", False)
        else:
            self.hardware = Queue()
            self.link = EyeLink(self.hardware, self.port)
            self.condition["text"] = "校准中，请先别摸触摸片"
            self.device.set("取消连接")
            self.link.start()

    def poll(self):
        if self.closed or self.stopped:
            return
        try:
            while True:
                event, value = self.hardware.get_nowait()
                if event == "connected":
                    self.connected = True
                    self.condition["text"] = "小屏已连接  ·  " + value
                    self.device.set("断开小屏")
                    self.link.show(self.night.mode)
                elif event == "gesture":
                    self.touch(value, False)
                else:
                    self.connected = False
                    self.link = None
                    self.device.set("连接实体小屏")
                    self.condition["text"] = value
        except Empty:
            pass
        if self.life and time.monotonic() >= self.next_tick:
            try:
                self.brain.tick(time.monotonic())
            except (StorageError, OSError):
                self.life.failed = True
                messagebox.showerror(
                    "已停止推进",
                    "存档或日志写入异常。请检查 data 与备份，避免覆盖。",
                    parent=self.root,
                )
                self.close()
                return
            self.show_tick()
            if not self.pending and not self.revert:
                self.pose(self.idle_expression())
        if self.pending:
            try:
                self.finish(self.answers.get_nowait())
            except Empty:
                pass
        if time.monotonic() >= self.review_at:
            self.review_at = time.monotonic() + 5
            self.review_idle()
        self.poll_id = self.root.after(60, self.poll)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.together.opened:
            self.together.hide()
        self.root.report_callback_exception = self.original_reporter
        self.root.after_cancel(self.poll_id)
        if self.revert:
            self.root.after_cancel(self.revert)
        if self.link:
            self.link.close()
        self.root.destroy()


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="start in local mode")
    parser.add_argument(
        "--live", action="store_true", help="resume an existing life under an exclusive lock"
    )
    parser.add_argument("--port", help="optional CH340 port for the Connect button")
    args = parser.parse_args()
    context = Companion(Path(__file__).resolve().parent.parent) if args.live else nullcontext()
    try:
        with context as life:
            root = tk.Tk()
            ChatWindow(
                root,
                "" if args.local else service.load_key(),
                offline=args.local,
                port=args.port,
                life=life,
            )
            root.mainloop()
    except (StorageError, OSError) as exc:
        messagebox.showerror("E.V.E. 已停止", f"请检查是否已有窗口运行，或核对存档和备份。\n{exc}")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
