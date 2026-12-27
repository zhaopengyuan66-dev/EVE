"""Real Tk event bindings, a synthetic clock and no engine or devices."""

import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from life_engine import chat_scene as scene


class HabitatTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.addCleanup(root.destroy)
        # Tk only dispatches mouse events to a mapped window.
        root.overrideredirect(True)
        root.attributes("-alpha", 0)
        root.geometry("300x600+0+0")
        errors = []
        root.report_callback_exception = lambda *info: errors.append(info)
        self.addCleanup(self.assertFalse, errors)
        self.clock = self.enterContext(patch.object(scene, "monotonic", return_value=0))
        self.local = SimpleNamespace(tm_hour=23)
        self.enterContext(patch.object(scene, "localtime", return_value=self.local))
        self.touch = Mock()
        self.night = scene.Night(root, self.touch)
        self.night.pack(fill="both", expand=True)
        root.update()

    def emit(self, event, x=150, y=201):
        self.night.event_generate(f"<{event}>", x=x, y=y)

    def frame(self, tag):
        n = self.night
        return tuple((tuple(n.coords(i)), n.itemcget(i, "fill")) for i in n.find_withtag(tag))

    def test_click_hold_and_drag_are_exclusive(self):
        self.emit("ButtonPress-1")
        self.clock.return_value = scene.HOLD_SECONDS - 0.01
        self.emit("ButtonRelease-1", 153)
        self.touch.assert_called_once_with()
        self.emit("ButtonPress-1")
        self.clock.return_value += scene.HOLD_SECONDS + 0.01
        self.night.redraw()
        self.assertIn("抱住", self.night.itemcget("hint", "text"))
        self.touch.assert_called_once_with()
        self.emit("ButtonRelease-1")
        self.emit("ButtonPress-1")
        self.clock.return_value += 2
        self.emit("B1-Motion", 150 - scene.DRAG_PX)
        self.emit("B1-Motion", 205)
        self.emit("ButtonRelease-1")
        self.emit("ButtonRelease-1")
        self.assertEqual(self.touch.call_args_list, [call(), call("hold"), call("play")])
        self.assertEqual(self.night.itemcget("hint", "text"), scene.HINT)

    def test_ignore_misses_and_vertical_drags_but_catch_fast_horizontal_drag(self):
        self.emit("ButtonPress-1", 14, 20)
        self.emit("ButtonRelease-1")
        self.emit("ButtonPress-1")
        self.emit("B1-Motion", 152, 292)
        self.emit("ButtonRelease-1")
        self.touch.assert_not_called()
        self.emit("ButtonPress-1")
        self.emit("ButtonRelease-1", 220)
        self.touch.assert_called_once_with("play")

    def test_gaze_and_expressions_never_send_gestures(self):
        n = self.night
        self.emit("Leave")
        poses = {}
        for mode in ("sleep", "happy", "listen", "curious", "calm"):
            n.pose(mode)
            poses[mode] = self.frame("eyes")
        self.assertEqual(len(set(poses.values())), 5)
        self.emit("Motion", 32)
        n.redraw()
        left = n.bbox("eyes")[0]
        self.emit("Motion", 268)
        n.redraw()
        self.assertGreater(n.bbox("eyes")[0], left)
        self.emit("Leave")
        n.redraw()
        self.assertEqual(self.frame("eyes"), poses["calm"])
        self.assertEqual(n.mode, "calm")
        self.touch.assert_not_called()

    def test_local_clock_preserves_pose_growth_status_and_layout(self):
        n = self.night
        self.assertIn("v1.0.0", n.itemcget("status", "text"))
        n.status = "v1.0.0  /  正式  ·  第 123 周期"
        n.pose("curious")
        n.growth("care", 3)
        growth = self.frame("growth")
        colors = set()
        for hour, period in ((5, "dawn"), (8, "day"), (17, "dusk"), (20, "night")):
            self.local.tm_hour = hour
            n.after_cancel(n.timer)
            n.animate()
            self.assertEqual(n.period, period)
            self.assertEqual(n.itemcget("status", "text"), n.status)
            self.assertEqual(n.mode, "curious")
            self.assertEqual(self.frame("growth"), growth)
            colors.add(n.itemcget(n.find_all()[0], "fill"))
        self.assertEqual(len(colors), 4)
        self.root.geometry("300x520+0+0")
        self.root.update()
        self.assertEqual(n.h, 520)
        self.assertLess(n.bbox("growth")[3], n.bbox("eyes")[1])
        self.assertLess(n.bbox("eyes")[3], n.bbox("hint")[1])
        self.assertLess(n.bbox("hint")[2], n.w)
        self.touch.assert_not_called()

    def test_growth_art_changes_once_per_update(self):
        n = self.night
        self.assertFalse(n.find_withtag("growth"))
        icons = set()
        for path in ("story", "care", "discover", "play"):
            n.growth(path, 0)
            icons.add(self.frame("growth"))
        self.assertEqual(len(icons), 4)
        count = len(n.find_withtag("growth"))
        n.growth("play", 3)
        pieces = n.find_withtag("growth")
        self.assertGreater(len(pieces), count)
        n.growth("play", 3)
        self.assertEqual(n.find_withtag("growth"), pieces)
        n.growth(None, 0)
        self.assertFalse(n.find_withtag("growth"))
        self.touch.assert_not_called()
