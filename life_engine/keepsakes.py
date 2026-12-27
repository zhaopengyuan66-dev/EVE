"""Explicit chat keepsakes. When restoring life snapshots, leave both notes
and the project-specific external revision in place. Rolling back both files
together is indistinguishable from opening the original pair.
"""

import json
import os
import re
from copy import deepcopy
from datetime import date, datetime

from . import journey, storage
from .storage import StorageError

MAX_ITEMS = 24
MAX_LENGTH = 160


def _dpapi(data, *, decrypt):
    if os.name != "nt":
        from .portable import runtime_crypt

        return runtime_crypt(data, decrypt=decrypt)
    import ctypes as c
    from ctypes import wintypes as w

    class Blob(c.Structure):
        _fields_ = [("size", w.DWORD), ("data", c.c_void_p)]

    crypt = c.windll.crypt32
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    buf = c.create_string_buffer(data)
    src, out = Blob(len(data), c.addressof(buf)), Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN, without CRYPTPROTECT_LOCAL_MACHINE.
        if not transform(c.byref(src), None, None, None, None, 1, c.byref(out)):
            raise StorageError("无法使用当前 Windows 用户加解密记忆，已保留原文件。")
        return c.string_at(out.data, out.size)
    finally:
        c.memset(buf, 0, len(data))
        if out.data:
            c.memset(out.data, 0, out.size)
            c.windll.kernel32.LocalFree(c.c_void_p(out.data))


def _valid(text):
    return (
        isinstance(text, str)
        and 0 < len(text) <= MAX_LENGTH
        and text == text.strip()
        and all(ord(ch) >= 32 or ch in "\n\r\t" for ch in text)
        and all(not 0xD800 <= ord(ch) <= 0xDFFF for ch in text)
    )


def _normalize(text):
    if isinstance(text, str):
        text = text.strip()
    if not _valid(text):
        raise StorageError(f"每条记忆需要 1 到 {MAX_LENGTH} 个有效字符。")
    return text


def _check_date(value):
    # datetime is a subclass of date but is not a calendar-day reminder.
    if value is not None and type(value) is not date:
        raise StorageError("跟进日期必须是日历日期或留空。")


def _parse_iso(value, kind):
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError()
    parsed = kind.fromisoformat(value)
    if parsed.isoformat() != value or (kind is datetime and parsed.utcoffset() is None):
        raise ValueError()
    return parsed


class Keepsakes:
    def __init__(self, store, state):
        store._require_lock()
        self._store = store
        self._owner = state.get("id")
        if not isinstance(self._owner, str) or not self._owner.strip():
            raise StorageError("无法确认个体身份。")
        self._path = store.data / "chat-notes.dpapi"
        self._marker = store.archive / "chat-notes.revision"
        self._items = ()
        self._due = ()
        self._enabled = True
        self._last_spoken = None
        self._journey = None
        self._raw = self._read(self._path)
        self._revision = self._read(self._marker)
        if self._raw is None:
            if self._revision is not None:
                raise StorageError("记忆文件缺失，已暂停使用记忆。")
            return
        try:
            doc = json.loads(
                _dpapi(self._raw, decrypt=True).decode("utf-8"),
                object_pairs_hook=storage.unique_fields,
            )
            if (
                not isinstance(doc, dict)
                or type(doc.get("v")) is not int
                or doc.get("owner") != self._owner
            ):
                raise ValueError()
            # Opening a legacy file does not migrate it. The first write does.
            fields = {"v", "owner", "items"}
            if doc["v"] in (3, 4):
                fields |= {"due", "enabled", "last_spoken"}
            if doc["v"] == 4:
                fields.add("journey")
                journey.validate(doc.get("journey"))
                self._journey = doc["journey"]
            if doc["v"] == 1 and set(doc) == fields:
                revision = None
            elif doc["v"] in (2, 3, 4) and set(doc) == fields | {"revision"}:
                rev = doc["revision"]
                if not isinstance(rev, str) or not re.fullmatch("[0-9a-f]{32}", rev):
                    raise ValueError()
                revision = rev.encode("ascii")
            else:
                raise ValueError()
            if self._revision != revision:
                raise StorageError("记忆和外部版本标记不符，已暂停使用，未改动文件。")
            notes = doc["items"]
            if (
                not isinstance(notes, list)
                or len(notes) > MAX_ITEMS
                or not all(map(_valid, notes))
                or len(set(notes)) != len(notes)
            ):
                raise ValueError()
            due = doc.get("due", [None] * len(notes))
            enabled = doc.get("enabled", True)
            if not isinstance(due, list) or len(due) != len(notes) or type(enabled) is not bool:
                raise ValueError()
            self._due = tuple(_parse_iso(d, date) for d in due)
            self._last_spoken = _parse_iso(doc.get("last_spoken"), datetime)
            self._enabled = enabled
            self._items = tuple(notes)
        except (ValueError, TypeError, OSError, RecursionError) as exc:
            raise StorageError("记忆文件损坏或身份不符，已保留原文件。") from exc

    @staticmethod
    def _read(path):
        try:
            if path.is_symlink():
                raise StorageError("记忆文件路径异常。")
            with path.open("rb") as f:
                data = f.read(65537)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise StorageError("无法读取记忆文件。") from exc
        if not data or len(data) > 65536:
            raise StorageError("记忆文件长度异常，已保留原文件。")
        return data

    def _matches(self, revision):
        self._store._require_lock()
        return self._read(self._path) == self._raw and self._read(self._marker) == revision

    def _check_current(self):
        if not self._matches(self._revision):
            raise StorageError("记忆文件或版本标记已被其他程序改动，请重新打开。")

    @property
    def items(self) -> tuple[str, ...]:
        self._check_current()
        return self._items

    @property
    def due(self) -> tuple[date | None, ...]:
        self._check_current()
        return self._due

    @property
    def enabled(self) -> bool:
        self._check_current()
        return self._enabled

    @property
    def last_spoken(self) -> datetime | None:
        self._check_current()
        return self._last_spoken

    @property
    def journey(self):
        self._check_current()
        return deepcopy(self._journey) if self._journey is not None else journey.empty()

    def save_journey(self, data):
        journey.validate(data)
        self._save(progress=deepcopy(data))

    def _save(self, *, items=None, due=None, enabled=None, last_spoken=None, progress=None):
        self._store._require_lock()
        items = self._items if items is None else items
        due = self._due if due is None else due
        enabled = self._enabled if enabled is None else enabled
        last_spoken = self._last_spoken if last_spoken is None else last_spoken
        progress = self._journey if progress is None else progress
        try:
            rev = os.urandom(16).hex()
            revision = rev.encode("ascii")
            doc = {
                "v": 3,
                "owner": self._owner,
                "items": items,
                "revision": rev,
                "due": [d.isoformat() if d else None for d in due],
                "enabled": enabled,
                "last_spoken": last_spoken.isoformat() if last_spoken else None,
            }
            if progress is not None:
                doc.update(v=4, journey=progress)
            raw = _dpapi(json.dumps(doc, ensure_ascii=False).encode("utf-8"), decrypt=False)
            if len(raw) > 65536:
                raise StorageError("加密记录超出容量，未修改原文件。")
            self._store.archive.mkdir(parents=True, exist_ok=True)
            self._check_current()
            # Advance the marker first. A crash between writes blocks stale
            # files. Roll back only our own uncommitted marker.
            storage.atomic_write(self._marker, revision)
            if not self._matches(revision):
                raise StorageError("保存期间记忆被外部改动，已暂停使用。")
            try:
                storage.atomic_write(self._path, raw)
            except (OSError, ValueError, StorageError):
                if self._matches(revision):
                    if self._revision is None:
                        self._marker.unlink()
                    else:
                        storage.atomic_write(self._marker, self._revision)
                raise
        except (OSError, ValueError) as exc:
            raise StorageError("记忆未能保存，请检查文件和外部版本标记。") from exc
        self._raw, self._items, self._revision = raw, items, revision
        self._due, self._enabled, self._last_spoken = due, enabled, last_spoken
        self._journey = progress

    def add(self, text, *, due=None):
        text = _normalize(text)
        _check_date(due)
        if text in self.items:
            return False
        if len(self._items) >= MAX_ITEMS:
            raise StorageError(f"已存满 {MAX_ITEMS} 条记忆，没有覆盖旧内容。")
        self._save(items=self._items + (text,), due=self._due + (due,))
        return True

    def _check_target(self, index, expected):
        if (
            type(index) is not int
            or not 0 <= index < len(self.items)
            or not isinstance(expected, str)
            or self._items[index] != expected
        ):
            raise StorageError("选中的记忆已变化，请重新选择。")

    def replace(self, index, expected, new_text, *, due=None):
        self._check_target(index, expected)
        text = _normalize(new_text)
        _check_date(due)
        if text == expected and self._due[index] == due:
            return True
        if text != expected and text in self._items:
            raise StorageError("已有相同的记忆，请勿重复。")
        self._save(
            items=self._items[:index] + (text,) + self._items[index + 1 :],
            due=self._due[:index] + (due,) + self._due[index + 1 :],
        )
        return True

    def remove(self, index, expected):
        self._check_target(index, expected)
        self._save(
            items=self._items[:index] + self._items[index + 1 :],
            due=self._due[:index] + self._due[index + 1 :],
        )
        return True

    def schedule(self, index, expected, due):
        return self.replace(index, expected, expected, due=due)

    def set_enabled(self, enabled):
        if type(enabled) is not bool:
            raise StorageError("主动问候开关需要布尔值。")
        if enabled != self.enabled:
            self._save(enabled=enabled)
        return True

    def mark_spoken(self, when, *, index=None, expected=None):
        if not isinstance(when, datetime) or when.utcoffset() is None:
            raise StorageError("主动问候时间必须带时区。")
        due = self._due
        if index is not None or expected is not None:
            self._check_target(index, expected)
            due = due[:index] + (None,) + due[index + 1 :]
        self._save(due=due, last_spoken=when)
        return True

    def clear(self):
        self._save(items=(), due=())
