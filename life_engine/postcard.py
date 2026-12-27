"""A small, hand-drawn pixel illustration for each story chapter."""

import tkinter as tk


class Postcard(tk.Canvas):
    def __init__(self, parent, number):
        super().__init__(parent, bg=parent["bg"], width=1, height=102, highlightthickness=0)
        self.step = number % 3
        self.sea = (number // 3) % 2
        self.bind("<Configure>", self.draw)

    def draw(self, event):
        self.delete("all")
        u = max(2, min(4, event.width // 122))
        w = event.width // u

        def rect(x, y, a, b, c):
            self.create_rectangle(x * u, y * u, (x + a) * u, (y + b) * u, fill=c, width=0)

        def star(x, y, c):
            rect(x - 1, y, 3, 1, c)
            rect(x, y - 1, 1, 3, c)

        gold = "#ffda88"
        milk = "#fffaec"
        ink = "#433f70"
        coral = "#e7766b"
        if self.sea:
            for j, c in enumerate(
                ("#81c4eb", "#a9deec", "#c4f3f5", "#6d9ccc", "#5784be", "#f0c193", "#ffdfa7")
            ):
                rect(0, j * 5, w + 1, 5, c)
            for x in range(2, w, 13):
                rect(x, 15 + x % 9, 5, 1, milk)
                rect(x, 26 + x % 6, 2, 1, "#e6a186")
            for x, y in [(10, 6), (w - 28, 3), (w // 2, 8)]:
                rect(x, y, 14, 2, milk)
                rect(x + 4, y - 2, 6, 2, milk)
            x = w // 2
            for j in range(15):
                a = min(11, 5 + j * 2, 4 + (14 - j) // 1)
                rect(x - a, 13 + j, 2 * a + 1, 1, coral)
                rect(x - a + 1, 13 + j, 2 * a - 1, 1, "#ffb299")
                for side in (-1, 0, 1):
                    rect(x + side * (a // 2), 13 + j, 1, 1, milk)
            rect(x - 5, 24, 11, 3, "#be7277")
            for dx in (-6, 0, 6):
                rect(x + dx, 9 + abs(dx) // 3, 1, 6, "#3a9b83")
                star(x + dx, 8 + abs(dx) // 3, gold if dx else milk)
            rect(x + 12, 26, 3, 2, milk)
            rect(x + 11, 27, 5, 1, milk)
        else:
            for j, c in enumerate(
                ("#252749", "#313766", "#42467a", "#615691", "#9372a3", "#f2ad99")
            ):
                rect(0, j * 5, w + 1, 5, c)
            for x in range(3, w, 7):
                rect(x, (x * 31 + 4) % 16 + 1, 1, 1, milk)
            for x in range(6, w, 26):
                star(x, x % 12 + 3, gold)
            for j in range(8):
                d = min(3, j, 7 - j)
                rect(w - 24 - d, 4 + j, 3 + 2 * d, 1, gold)
                rect(w - 22 - d, 3 + j, 4 + 2 * d, 1, "#313766")
            for x in range(0, w + 12, 8):
                h = (x * 13) % 11 + 3
                for j in range(h):
                    rect(x - j // 2, 25 - h + j, j + 1, 1, ink)
            rect(0, 24, w + 1, 9, "#292747")
            rect(0, 26, w + 1, 1, "#b992b9")
            for x in range(0, w, 7):
                rect(x, 27, 3, 3, "#655585")
            x = w // 2 - 25 + self.step * 5
            for dx in (0, 14, 28):
                rect(x + dx, 16, 13, 8, coral)
                rect(x + dx, 15, 13, 2, ink)
                rect(x + dx, 21, 13, 1, milk)
                for i in (1, 5, 9):
                    rect(x + dx + i, 18, 3, 2, gold)
                for i in (1, 9):
                    rect(x + dx + i, 23, 3, 3, ink)
            rect(x + 41, 19, 9, 5, coral)
            rect(x + 45, 15, 3, 4, ink)
            rect(x + 44, 14, 5, 2, ink)
            rect(x + 48, 20, 2, 2, gold)
            for i in range(4):
                rect(x + 43 - i * 5, 11 - i * 2, 3 + i, 2, milk)
            rect(12, 20, 2, 8, "#82586a")
            rect(9, 17, 8, 6, coral)
            rect(10, 16, 6, 1, coral)
            rect(11, 19, 4, 1, milk)
