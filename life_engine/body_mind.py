"""Evidence-driven eye contact for a body without a text display.

No IO. The caller provides monotonic time for short interactions, a local
calendar clock for quiet hours, and the companion's single authoritative state.
"""

from .behavior import recovering
from .embodiment import NAMES, PHYSICAL, blank
from .mind import WINDOW_SECONDS, plan

BID_INTERVAL = 1800
BID_WAIT = 45
ADVICE_INTERVAL = 300
MOTION_THRESHOLD = 30
PAIRS = {"touch": ("happy", "listen"), "hold": ("calm", "sleep"), "play": ("curious", "happy")}
GOALS = {"touch": "等你摸摸", "hold": "安静陪一会儿", "play": "一起动一动"}


class BodyMind:
    def __init__(self, brain, adviser):
        self.brain = brain
        self.adviser = adviser
        self.connected = False
        self.port = ""
        self.imu = False
        self.motion_until = 0
        self.scene = "等待小屏"
        self.reason = "本地生命循环运行中"
        self.goal = "等你回来"
        self.gesture = "还没有"
        self.expression = brain.idle_expression()
        self.last = None
        self.fresh = False
        self.invited_until = None
        self.animation = None
        self.pair_source = ""
        self.recent_pose = None
        self.quiet_until = 0
        self.forecast = None

    def link(self, kind, value, now):
        if kind == "sensor" and self.connected:
            self.imu = bool(value.imu)
            if self.imu and value.speed >= MOTION_THRESHOLD:
                self.motion_until = now + 2
            return
        if kind not in ("connected", "disconnected"):
            return
        self.adviser.invalidate()
        self.connected = kind == "connected"
        self.imu = False
        self.port = value if self.connected else ""
        self.scene = "小屏已连接" if self.connected else "等待重连"
        self.reason = (
            "已收到校准数据"
            if self.connected
            else ("已断开小屏，保留本地状态" if not value else value)
        )
        self.goal = "先看一看" if self.connected else "等你回来"
        self.animation = self.invited_until = self.last = None
        self.motion_until = 0
        self.fresh = False
        # No inferred sequence can bridge a physical disconnection.
        self.brain.life.encounters.last = self.brain.life.encounters.previous = None
        self.brain.life.prediction = self.forecast = None
        self.brain.mind.reflection.break_sequence()

    def _awake(self, when):
        state = self.brain.state
        return 8 <= when.hour < 22 and state["energy"] >= 25 and not recovering(state)

    def _preference(self):
        state = self.brain.state
        data = state.get("embodiment") or blank()
        seen = data["recent"][-12:]
        answers = data["responded"][-8:]
        bias = state["memory"]["bias"]
        play = seen.count("play") + answers.count("play") * 2 + 3 * bias
        hold = seen.count("hold") + answers.count("hold") * 2 - 3 * bias
        touch = seen.count("touch") + answers.count("touch") * 2
        # A screen-only mini-game is never counted as a physical gesture.
        traits = self.brain.journey.view()
        avoid = self.brain.journey.data["profile"]["paths"]

        def ok(path):
            return path not in traits["muted"] and avoid[path]["ratings"][-1:] != [-1]

        if self.imu and state["energy"] >= 45 and ok("play") and play > max(touch, hold):
            return "play"
        if ok("care") and hold > touch:
            return "hold"
        return "touch"

    def _start(self, pair, now, reason, *, delay=0):
        self.animation = (now + delay, pair)
        self.pair_source = reason

    def receive(self, key, now, when):
        if not self.connected or key not in PHYSICAL or (key == "play" and not self.imu):
            return
        previous = self.last
        close = previous is not None and 0 <= now - previous[1] <= WINDOW_SECONDS
        response = self.invited_until is not None and now <= self.invited_until
        self.invited_until = None
        self.adviser.invalidate()
        self.last = (key, now)
        self.gesture = NAMES[key]
        self.fresh = not response
        self.brain.gesture(key, now, reply=response)
        self.forecast = plan(self.brain.state, key, self.brain.life.encounters.previous)
        self.goal = GOALS[key]
        self.reason = "收到" + self.gesture + ("，回应了刚才的邀请" if response else "")
        self.recent_pose = PAIRS[key][0]
        self._start(("happy", "calm") if response else PAIRS[key], now, self.reason, delay=1.6)
        # Only an intentional combination can ask the optional language model.
        # No key, no network or a late reply leaves a full local reaction intact.
        data = self.brain.state["embodiment"]
        stamp = int(when.timestamp())
        if close and key == previous[0] == "hold":
            self.quiet_until = now + 600
            self.fresh = False
            self.goal = "安静陪一会儿"
            self._start(("sleep", "sleep"), now, "连续两次长摸，安静十分钟", delay=1.6)
            return
        if (
            close
            and previous[0] == "touch"
            and self._awake(when)
            and now >= self.quiet_until
            and stamp - data["last_advice"] >= ADVICE_INTERVAL
            and self.brain.mind.agenda.enabled
        ):
            state = self.brain.state
            scene = "pattern" if key == "touch" else key
            if self.adviser.offer(scene, state["energy"], state["curiosity"], now):
                data["last_advice"] = stamp

    def review(self, now, when):
        """At the tick boundary only. Commit any invitation before displaying it."""
        self.brain.reflect(when, now, available=False)
        if not self.connected:
            return
        if self.invited_until is not None and now > self.invited_until:
            self.invited_until = None
        if now < self.quiet_until:
            self.goal = "安静陪一会儿"
            self.reason = "连续两次长摸，安静十分钟"
            self.fresh = False
            return
        if not self._awake(when):
            self.goal = "安静休息"
            self.reason = "夜间免打扰" if not 8 <= when.hour < 22 else "体力偏低"
            self.fresh = False
            return
        if self.animation:
            return
        state = self.brain.state
        data = state.get("embodiment")
        mindful = self.brain.mind
        pref = self._preference()
        self.goal = GOALS[pref]
        if data and data["recent"]:
            recent = data["recent"][-12:]
            self.reason = (
                f"最近 {len(recent)} 次实体互动中，{NAMES[pref]}有 {recent.count(pref)} 次"
            )
        else:
            self.reason = "还没有足够的实体互动"
        if (
            self.last
            and 0 <= now - self.last[1] <= WINDOW_SECONDS
            and self.forecast
            and self.forecast.prediction in PHYSICAL
            and mindful.agenda.enabled
        ):
            # A forecast is never fed back as if the user performed the action.
            predicted = self.forecast.prediction
            support = f"{self.forecast.hits}/{self.forecast.samples}"
            self.forecast = None
            if predicted != "play" or self.imu:
                self.goal = GOALS[predicted]
                self._start(
                    ("listen", PAIRS[predicted][0]),
                    now,
                    f"猜下一步是{NAMES[predicted]}，之前有 {support} 次",
                )
                return
        stamp = int(when.timestamp())
        if not (
            data
            and self.fresh
            and self.last
            and BID_WAIT <= now - self.last[1] < 300
            and stamp - data["last_bid"] >= BID_INTERVAL
            and now >= self.motion_until
            and mindful.agenda.enabled
            and not mindful.quiet
        ):
            return
        last_text = mindful.agenda.last
        if last_text and stamp - last_text.timestamp() < BID_INTERVAL:
            return
        self.fresh = False
        data["last_bid"] = stamp
        self.invited_until = now + WINDOW_SECONDS
        self._start(("listen", PAIRS[pref][0]), now, "主动看你一眼，等你回应")

    def animate(self, now, when):
        pair = self.adviser.poll(now)
        if pair and self.connected and self.last and self._awake(when):
            self._start(pair, max(now, self.last[1] + 1.6), "用联网建议回应你的组合动作")
        if self.connected:
            self.scene = (
                "正在转动"
                if self.imu and now < self.motion_until
                else "暂未检测到转动"
                if self.imu
                else "触摸可用，未发现运动模块"
            )
        if self.animation:
            start, pair = self.animation
            if now < start + 3.2:
                self.expression = (
                    (self.recent_pose or pair[0])
                    if now < start
                    else pair[int((now - start) >= 1.6)]
                )
                self.reason = self.pair_source
                return self.expression
            self.animation = None
        if not self._awake(when) or now < self.quiet_until:
            self.expression = "sleep"
        elif self.connected and self.imu and now < self.motion_until:
            self.expression = "curious"
        else:
            self.expression = self.brain.idle_expression()
        return self.expression

    def report(self):
        state = self.brain.state
        counts = state.get("embodiment", {}).get("counts", {})
        return {
            "ticks": state["ticks"],
            "contacts": state["memory"]["count"],
            "physical": sum(counts.values()),
            "connected": self.connected,
            "port": self.port,
            "imu": self.imu,
            "scene": self.scene,
            "goal": self.goal,
            "reason": self.reason,
            "gesture": self.gesture,
            "expression": self.expression,
            "adviser": self.adviser.status,
        }
