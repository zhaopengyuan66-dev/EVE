"""Common runtime for the desk body and the optional text client. No UI or serial IO."""

import time

from . import conversation, embodiment
from .initiative import Agenda, Initiative
from .journey import Journey
from .planner import Planner

PERIOD = 5.0


class Brain:
    """One clock, one input stream, one existing companion. A preview has no writer."""

    def __init__(self, life=None, *, now=None):
        self.life = life
        start = time.monotonic() if now is None else now
        self.next_tick = start + PERIOD
        vault = life.keepsakes if life else None
        self.mind = Initiative(Agenda(vault), start)
        self.journey = Journey(vault)
        self.reset(start)

    def reset(self, now):
        self.mind.reset_session(now)
        self.chat = conversation.Conversation(self.life)
        self.planner = Planner()
        if self.life is None:
            self.journey = Journey()

    @property
    def state(self):
        return self.life.state if self.life else self.chat.state

    def gesture(self, key, now, *, virtual=False, reply=False):
        # Interactions enter the original encounter learner once, before the next tick.
        self.mind.observe(key, now)
        self.chat.interact(key, virtual=virtual)
        self.journey.event(key)
        if not virtual and key in embodiment.PHYSICAL:
            embodiment.observe(self.state, key, reply=reply)

    def tick(self, now):
        if self.life is None or now < self.next_tick:
            return False
        self.life.step()
        self.next_tick = now + PERIOD
        return True

    def reflect(self, when, now, *, available):
        view = self.journey.view()
        self.mind.invitation = (
            self.journey.invitation(self.state)
            if (view["goal_path"] or (self.mind.fresh and self.journey.data["profile"]["recent"]))
            and not self.planner.active
            else None
        )
        # In body-only mode there is no text recipient. Review evidence but never
        # consume consent to a future text question or change the cooldown.
        return self.mind.consider(self.state, when, now, available=available)

    def read(self, question, now, today):
        return self.mind.read(question, now, today)

    def idle_expression(self):
        return (
            {"curious": "curious", "active": "happy", "tired": "sleep", "quiet": "sleep"}.get(
                self.state["mood"], "calm"
            )
            if self.life
            else "calm"
        )
