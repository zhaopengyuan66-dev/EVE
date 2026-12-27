"""Single-writer storage. No disk access at import time."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .behavior import INPUTS, empty_memory
from .embodiment import validate as valid_embodiment
from .mind import empty_habits, valid_habits

VERSION = 3
READABLE = (1, 2, VERSION)
MOODS = {"quiet", "curious", "active", "calm", "tired"}
ACTIONS = {
    "awakening",
    "resting",
    "scanning",
    "wondering",
    "shifting",
    "settling",
    "observing",
    "drifting",
    "pulsing",
    "listening",
}


class StorageError(Exception):
    """A condition requiring operator attention, never a request for a new life."""


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def identity(s):
    return s["id"], s["born"], s["form_seed"]


def unsupported(s):
    return "schema_version" in s and (
        type(s["schema_version"]) is not int or s["schema_version"] not in READABLE
    )


def validate_memory(m, ticks):
    if not isinstance(m, dict) or set(m) != {"count", "bias", "last"}:
        raise StorageError("Invalid or missing memory.")
    if type(m["count"]) is not int or not 0 <= m["count"] <= ticks:
        raise StorageError("Invalid interaction count.")
    if type(m["bias"]) not in (int, float) or not -1 <= m["bias"] <= 1:
        raise StorageError("Invalid exploration bias.")
    last = m["last"]
    if m["count"] == 0:
        if last is not None or m["bias"] != 0:
            raise StorageError("Inconsistent empty memory.")
    elif (
        not isinstance(last, dict)
        or last.get("stimulus") not in INPUTS
        or type(last.get("tick")) is not int
        or not m["count"] <= last["tick"] <= ticks
        or type(last.get("signal")) not in (int, float)
        or not -1 <= last["signal"] <= 1
    ):
        raise StorageError("Invalid interaction memory.")


def upgrade(state):
    # Validate before adding defaults. Never repair an invalid current snapshot.
    validate(state)
    if state.get("schema_version") != VERSION:
        if state.get("schema_version", 1) == 1:
            state["memory"] = empty_memory()
        state.update(schema_version=VERSION, habits=empty_habits())
    return state


def validate(s):
    if not isinstance(s, dict):
        raise StorageError("Snapshot must be an object.")
    if unsupported(s):
        raise StorageError("Unsupported schema_version. Check the engine version.")
    try:
        if str(uuid.UUID(s["id"])) != s["id"]:
            raise ValueError()
        if datetime.fromisoformat(s["born"]).tzinfo is None:
            raise ValueError()
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise StorageError("Invalid or missing id or born.") from exc
    if type(s.get("ticks")) is not int or s["ticks"] < 0:
        raise StorageError("Invalid ticks.")
    if s.get("schema_version", 1) >= 2:
        validate_memory(s.get("memory"), s["ticks"])
    elif "memory" in s:
        raise StorageError("Legacy snapshot contains unexpected memory. Check version.")
    if s.get("schema_version") == VERSION:
        if "embodiment" in s and not valid_embodiment(s["embodiment"]):
            raise StorageError("Invalid physical history. Preserve the original snapshot.")
        if not valid_habits(s.get("habits")):
            raise StorageError("Invalid or missing interaction history.")
    elif "habits" in s:
        raise StorageError("Unexpected interaction history. Check version.")
    if type(s.get("form_seed")) is not int or not 0 <= s["form_seed"] <= 9999:
        raise StorageError("Invalid form_seed.")
    for key in ("energy", "curiosity", "activity"):
        if type(s.get(key)) not in (int, float) or not 0 <= s[key] <= 100:
            raise StorageError(f"Invalid {key}.")
    if not isinstance(s.get("name"), str) or not s["name"].strip():
        raise StorageError("Invalid name.")
    for key, choices in (("mood", MOODS), ("last_action", ACTIONS)):
        if not isinstance(s.get(key), str) or s[key] not in choices:
            raise StorageError(f"Invalid {key}.")


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field.")
    return fields


def decode(raw):
    try:
        state = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
        validate(state)
        return state
    except (ValueError, RecursionError) as exc:
        raise StorageError("Malformed snapshot. Keep the original file.") from exc


def encode(state):
    validate(state)
    return json.dumps(state, indent=2, ensure_ascii=False, allow_nan=False).encode()


def atomic_write(path, content):
    # Temporary file and destination must be on the same filesystem.
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


class Store:
    def __init__(self, root: Path):
        self.root = root
        self.data = root / "data"
        self.state = self.data / "eve_state.json"
        self.previous = self.data / "eve_state.prev.json"
        self.journal = self.data / "memories.jsonl"
        self.archive = root.parent / "EVE_backups" / root.name
        self.origin = self.archive / "origin" / self.state.name
        self._locked = False
        self._last = None

    @contextmanager
    def writer(self):
        # OS releases the byte lock on exit, including after a process crash.
        with (self.root / ".eve-engine.lock").open("a+b") as lock:
            lock.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise StorageError("Engine lock unavailable. Check for another writer.") from exc
            self._locked = True
            try:
                yield self
            finally:
                self._locked = False
                self._last = None

    def _require_lock(self):
        if not self._locked:
            raise StorageError("Write requires the engine lock.")

    def log(self, event, state, details="", **fields):
        self._require_lock()
        record = {"time": now(), "event": event, "ticks": state["ticks"], "details": details}
        record.update(fields)
        with self.journal.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def birth(self, state):
        self._require_lock()
        if self.data.exists() or self.archive.exists():
            raise StorageError("Existing data or external backup. Refusing a second birth.")
        if state.get("ticks") != 0 or state.get("schema_version") != VERSION:
            raise StorageError("Birth requires a versioned tick-zero snapshot.")
        raw = encode(state)
        self.data.mkdir()
        atomic_write(self.state, raw)
        atomic_write(self.previous, raw)
        self.log("birth", state, "Initial snapshot created.")
        shutil.copytree(self.data, self.origin.parent)
        self._last = raw

    def _check_origin(self, state):
        if not self.origin.is_file():
            raise StorageError("Original backup missing. Check EVE_backups before continuing.")
        origin = decode(self.origin.read_bytes())
        if identity(origin) != identity(state) or state["ticks"] < origin["ticks"]:
            raise StorageError("Identity or tick count conflicts with original backup.")

    def inspect(self):
        """Read only. A missing version is accepted solely for the original v0.1 layout."""
        if not self.state.is_file():
            raise StorageError("No snapshot. No identity created. Inspect data and backups.")
        raw = self.state.read_bytes()
        state = decode(raw)
        if "schema_version" in state or self.archive.exists():
            self._check_origin(state)
        if self.previous.exists():
            previous = decode(self.previous.read_bytes())
            if identity(previous) != identity(state) or previous["ticks"] > state["ticks"]:
                raise StorageError("Previous snapshot conflicts with current snapshot.")
        return state, raw

    def load(self):
        self._require_lock()
        state, raw = self.inspect()
        if state.get("schema_version") != VERSION:
            if not self.archive.exists():
                shutil.copytree(self.data, self.origin.parent)
            else:
                # The immutable origin may precede the current save by many ticks.
                shutil.copytree(
                    self.data, self.archive / (f"before-v{VERSION}-" + uuid.uuid4().hex)
                )
            self._check_origin(state)
            upgraded = encode(upgrade(state))
            if not self.previous.exists():
                atomic_write(self.previous, raw)
            atomic_write(self.state, upgraded)
            raw = upgraded
        self._last = raw
        return state

    def save(self, state):
        self._require_lock()
        if self._last is None or self.state.read_bytes() != self._last:
            raise StorageError("Snapshot changed outside the engine. Stopping without overwrite.")
        previous = decode(self._last)
        raw = encode(state)
        if (
            state.get("schema_version") != VERSION
            or identity(previous) != identity(state)
            or state["ticks"] != previous["ticks"] + 1
        ):
            raise StorageError("Identity change or unexpected tick sequence.")
        atomic_write(self.previous, self._last)
        atomic_write(self.state, raw)
        self._last = raw

    def recover(self):
        """Explicit recovery only. Keep all pre-recovery files, even an invalid primary."""
        self._require_lock()
        if self.state.exists():
            damaged = self.state.read_bytes()
            try:
                current = json.loads(damaged.decode("utf-8"))
            except (ValueError, RecursionError):
                current = None
            if isinstance(current, dict) and unsupported(current):
                raise StorageError("Refusing to replace a different schema version.")
            try:
                decode(damaged)
            except StorageError:
                pass
            else:
                raise StorageError("Current snapshot is valid. Refusing to roll it back.")
        if not self.previous.is_file():
            raise StorageError("No previous snapshot. Check the external backup.")
        state = decode(self.previous.read_bytes())
        self._check_origin(state)
        saved = self.archive / ("before-recovery-" + uuid.uuid4().hex)
        shutil.copytree(self.data, saved)
        atomic_write(self.state, encode(upgrade(state)))
        self.log("recovery", state, "Restored previous snapshot.")
        return state, saved
