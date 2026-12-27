"""In-window view of local decisions, evidence and confirmed follow-ups."""

import tkinter as tk
from datetime import datetime

BG = "#f6f6fc"
INK = "#252644"
MUTED = "#616887"
ACCENT = "#534ac0"


class ThoughtPanel(tk.Frame):
    def __init__(self, parent, owner, button, font):
        super().__init__(parent, bg=BG)
        self.owner = owner
        self.font = font
        self.button = button
        self.last_render = None
        self.plans = []
        self.opened = False
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", pady=(8, 10))
        tk.Label(row, text="我在想什么", font=font(18, "bold"), fg=INK, bg=BG).pack(side="left")
        self.switch = button(row, "", owner.toggle_initiative, width=139)
        self.switch.pack(side="right")
        card = tk.Frame(self, bg="#ebe9fc", padx=14, pady=10)
        card.pack(fill="x")
        self.goal = tk.Label(
            card, font=font(16, "bold"), fg=ACCENT, bg="#ebe9fc", anchor="w", justify="left"
        )
        self.goal.pack(fill="x")
        self.reason = tk.Label(
            card, font=font(13), fg=INK, bg="#ebe9fc", anchor="w", justify="left", wraplength=450
        )
        self.reason.pack(fill="x", pady=(4, 0))
        foot = tk.Label(
            self,
            font=font(12),
            fg=MUTED,
            bg=BG,
            anchor="w",
            justify="left",
            text=(
                "仅在前台空闲时搭话，22 点至次日 8 点安静。主动问候不联网。\n"
                + (
                    "试玩约定关窗清空。可以在这里预演问候。"
                    if not owner.life
                    else "当天 18 点后到次日，合适时问一次。取消问候会保留原话。"
                )
            ),
        )
        foot.pack(side="bottom", fill="x", pady=(9, 0))
        tk.Label(self, text="小约定", font=font(15, "bold"), fg=INK, bg=BG, anchor="w").pack(
            fill="x", pady=(13, 7)
        )
        # Long lists use a native scrollable widget. Keep a reference to the
        # exact item shown, never address a new item by a stale row number.
        body = tk.Frame(self, bg="white")
        body.pack(fill="both", expand=True)
        self.listing = tk.Text(
            body,
            fg=INK,
            bg="white",
            font=font(14),
            wrap="char",
            width=1,
            height=1,
            padx=12,
            pady=10,
            bd=0,
            highlightthickness=0,
            spacing3=5,
            state="disabled",
        )
        bar = tk.Scrollbar(body, command=self.listing.yview, width=10)
        bar.pack(side="right", fill="y")
        self.listing.configure(yscrollcommand=bar.set)
        self.listing.pack(side="left", expand=True, fill="both")
        self.listing.tag_configure("hint", font=font(13), foreground=MUTED)
        self.listing.tag_configure("title", font=font(13, "bold"), foreground=ACCENT)
        for name, color in (("cancel", "#a43445"), ("rehearse", ACCENT)):
            self.listing.tag_configure(name, foreground=color, underline=True)
            self.listing.tag_bind(name, "<Enter>", lambda _: self.listing.configure(cursor="hand2"))
            self.listing.tag_bind(name, "<Leave>", lambda _: self.listing.configure(cursor="xterm"))
            self.listing.tag_bind(name, "<Button-1>", self.click)

    def click(self, event):
        tags = self.listing.tag_names(f"@{event.x},{event.y}")
        for tag in tags:
            if tag.startswith("plan-"):
                self.owner.plan_action(self.plans[int(tag[5:])], rehearse="rehearse" in tags)
                break
        return "break"

    def toggle(self):
        self.opened = not self.opened
        if self.opened:
            self.owner.root.update_idletasks()
            y = self.owner.area.winfo_y()
            self.place(x=0, y=y, relwidth=1, relheight=1, height=-y)
            self.lift()
            self.refresh()
        else:
            self.place_forget()
        self.owner.thought_button.set("返回聊天" if self.opened else "小心思")

    def refresh(self):
        if not self.opened:
            return
        ui = self.owner
        mind = ui.mind
        on = mind.agenda.enabled and not mind.quiet
        self.switch.set("主动搭话  ·  开" if on else "主动搭话  ·  关")
        move = mind.move
        self.goal.configure(text=move.title)
        self.reason.configure(text=move.reason)
        upcoming = mind.agenda.plans()
        when = datetime.now().astimezone()
        previous = mind.last_move
        feedback = mind.reflection.feedback
        insight = mind.insight
        signature = (
            tuple(upcoming),
            when.date(),
            when.hour,
            previous,
            feedback,
            insight,
            ui.pending is not None,
        )
        if self.last_render == signature:
            return
        self.last_render = signature
        self.plans = upcoming
        w = self.listing
        w.configure(state="normal")
        w.delete("1.0", "end")
        if not self.plans:
            w.insert("end", "暂时没有约定。\n")
            w.insert("end", "聊到「我明天有考试」时，可以选「好呀」让我到时问一句。\n\n", "hint")
        for i, plan in enumerate(self.plans):
            status = {"waiting": "到时再问", "due": "等你有空", "expired": "已过期"}[
                plan.status(when)
            ]
            w.insert("end", f"{plan.label}    {status}      ")
            if not ui.pending:
                if not ui.life and status != "已过期":
                    w.insert("end", "预演问候", ("rehearse", f"plan-{i}"))
                    w.insert("end", "    ", ())
                w.insert("end", "取消问候", ("cancel", f"plan-{i}"))
            w.insert("end", "\n\n", ())
        if insight:
            w.insert("end", "我猜到的小习惯\n", "title")
            w.insert("end", insight.summary + "\n")
            w.insert("end", insight.evidence + "\n\n", "hint")
        if previous:
            w.insert("end", "上一次主动搭话\n", "title")
            w.insert("end", previous.question + "\n")
            w.insert("end", previous.reason + "\n\n", "hint")
        if feedback:
            w.insert("end", "上一次验证\n", "title")
            w.insert("end", feedback + "\n")
        w.configure(state="disabled")
