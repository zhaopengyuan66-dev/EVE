"""A single existing life under a process-wide writer lock, independent of any UI."""

import time
from contextlib import ExitStack

from .keepsakes import Keepsakes
from .main import advance
from .mind import Encounters
from .storage import StorageError, Store


class Companion:
    def __init__(self, root):
        self.store = Store(root)
        self._resources = None

    def __enter__(self):
        if self._resources is not None:
            raise StorageError("这个窗口已经在运行。")
        with ExitStack() as stack:
            stack.enter_context(self.store.writer())
            self.state = self.store.load()
            self.keepsakes = Keepsakes(self.store, self.state)
            self.encounters = Encounters()
            self.pending = self.prediction = None
            self.failed = False
            self._resources = stack.pop_all()
        return self

    def _check(self):
        if self.failed or self._resources is None:
            raise StorageError("生命循环已停止。")

    def interact(self, gesture):
        self._check()
        self.encounters.observe(self.state, gesture, time.monotonic())
        self.pending = gesture

    def step(self):
        self._check()
        decisions = []
        # Fail closed even if the journal write fails after the snapshot commit.
        self.failed = True
        advance(
            self.store,
            self.state,
            self.pending,
            previous=self.encounters.previous,
            decisions=decisions,
        )
        self.prediction = decisions[0].prediction if decisions else None
        self.pending = None
        self.failed = False

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None and not self.failed:
                if self.pending:
                    self.step()
                self.store.log("shutdown", self.state, "Companion stopped.")
        finally:
            self._resources.close()
            self._resources = None
