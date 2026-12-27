"""Local background lifecycle. The background service alone owns Store.writer().

Each controller is bound to one root and one launch nonce. A request for an old
nonce cannot reach a replacement engine, including a foreground chat window.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .storage import atomic_write

_ROOT = Path(__file__).resolve().parent.parent
_SESSION = "EVE_BACKGROUND_SESSION"
_TOKEN = re.compile(r"[0-9a-f]{32}")
_FRESH = 8
_WAIT = 15
_PORT = re.compile(r"COM[0-9]{1,4}|/dev/tty(?:USB|ACM|S)[0-9]{1,4}", re.IGNORECASE)
_EYES = {"happy", "listen", "sleep", "curious", "calm"}
_ADVISER = {
    "disabled",
    "idle",
    "pending",
    "ok",
    "expired",
    "cancelled",
    "invalid",
    "error",
    "unavailable",
    "closed",
}


def _safe(info):
    """Only fixed service telemetry. Never copy an arbitrary snapshot or exception."""
    result = {}
    for key in ("ticks", "contacts", "physical"):
        n = info.get(key)
        if type(n) is int and 0 <= n < 2**63:
            result[key] = n
    for key in ("connected", "imu"):
        result[key] = info.get(key) is True
    for key, options in (("expression", _EYES), ("adviser", _ADVISER)):
        value = info.get(key)
        if type(value) is str and value in options:
            result[key] = value
    port = info.get("port")
    if type(port) is str and _PORT.fullmatch(port):
        result["port"] = port
    for key in ("scene", "reason", "gesture", "goal"):
        value = info.get(key)
        if key == "reason" and value in ("USB 连接中断", "未找到可用的 CH340 端口"):
            result[key] = value
            continue
        if type(value) is str and re.fullmatch(
            r"[\u3400-\u9fff0-9 ，。、！？（）·…～「」→/²]{1,100}", value
        ):
            result[key] = value
    return result


def _write(path, obj):
    raw = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
    # A very brief Windows file reader can prevent replacement while open.
    for attempt in range(4):
        try:
            atomic_write(path, raw)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.02)


def _read(path):
    # Windows can return a brief sharing violation during an atomic rename.
    for attempt in range(4):
        try:
            with path.open("rb") as stream:
                raw = stream.read(8193)
            obj = json.loads(raw) if len(raw) <= 8192 else None
            return obj if type(obj) is dict else {}
        except (OSError, ValueError, RecursionError):
            if path.name.startswith("stop-") or attempt == 3:
                return {}
            time.sleep(0.015)
    return {}


def _report(folder, session):
    report = _read(folder / f"report-{session}.json")
    if report.get("session") != session or type(report.get("info")) is not dict:
        return {}
    return report


def _current(folder):
    session = _read(folder / "current.json").get("session")
    if type(session) is str and _TOKEN.fullmatch(session):
        return _report(folder, session)
    return {}


def _alive(report):
    if report.get("state") != "running":
        return False
    # Require fresh wall time and monotonic time to reject old files across boots
    # as well as wall clock jumps. A negative age is never accepted.
    for key, clock in (("wall", time.time), ("mono", time.monotonic)):
        stamp = report.get(key)
        now = clock()
        if type(stamp) not in (int, float) or not now - _FRESH <= stamp <= now:
            return False
    return True


class Control:
    """Instantiate only after entering the live Companion's exclusive context."""

    def __init__(self, root: Path):
        self.folder = root / ".eve-run"
        self.folder.mkdir(mode=0o700, exist_ok=True)
        token = os.environ.pop(_SESSION, "")
        self.session = token if _TOKEN.fullmatch(token) else secrets.token_hex(16)
        self._request = self.folder / f"stop-{self.session}.json"
        self._started = self._finished = False

    def _send(self, state, info):
        _write(
            self.folder / f"report-{self.session}.json",
            {
                "session": self.session,
                "wall": time.time(),
                "mono": time.monotonic(),
                "state": state,
                "info": _safe(info),
            },
        )
        if not self._started:
            _write(self.folder / "current.json", {"session": self.session})
            self._started = True

    def publish(self, info: dict):
        if not self._finished:
            self._send("running", info)

    def stopping(self) -> bool:
        return self._started and _read(self._request) == {"stop": self.session}

    def finish(self, info: dict, failed=False):
        if not self._finished:
            self._send("failed" if failed else "stopped", info)
            self._finished = True
            self._request.unlink(missing_ok=True)


@contextmanager
def _command_lock(folder):
    """Serialize CLI start/stop races without ever taking the engine's lock."""
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder / "command.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _summary(report):
    info = _safe(report["info"])
    board = "小屏已连接 " + info.get("port", "") if info["connected"] else "未连接小屏"
    parts = [f"后台运行中 · 第 {info.get('ticks', '?')} 周期", board.strip()]
    if info["connected"]:
        parts.append("已检测到姿态模块" if info["imu"] else "未检测到姿态模块")
    if "contacts" in info:
        parts.append(f"有互动的周期 {info['contacts']}")
    if "physical" in info:
        parts.append(f"新版实体动作 {info['physical']} 次")
    for key, label in (
        ("gesture", "上次互动"),
        ("scene", "此刻"),
        ("reason", "原因"),
        ("goal", "目标"),
        ("expression", "表情"),
        ("adviser", "建议"),
    ):
        if key in info:
            parts.append(f"{label} {info[key]}")
    return " · ".join(parts)


def _status(folder):
    report = _current(folder)
    if _alive(report):
        return 0, _summary(report)
    if report.get("state") == "stopped":
        return 0, "后台已正常停止。"
    if report.get("state") == "failed":
        return 1, "后台上次异常退出。请检查存档与备份。"
    if (folder / "current.json").exists():
        return 1, "后台心跳已过期或回执无效，无法确认是否仍在运行。"
    return 0, "尚未收到本项目的后台运行记录。"


def _spawn(root, args, session):
    python = Path(sys.executable)
    options = {}
    if os.name == "nt":
        hidden = python.with_name("pythonw.exe")
        if hidden.is_file():
            python = hidden
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        options["start_new_session"] = True
    command = [
        str(python),
        "-B",
        "-E",
        "-s",
        "-X",
        "utf8",
        "-m",
        "life_engine.background",
        "--live",
    ]
    if args.offline:
        command.append("--offline")
    if args.no_board:
        command.append("--no-board")
    if args.port:
        command.extend(("--port", args.port))
    return subprocess.Popen(
        command,
        shell=False,
        cwd=root,
        env={**os.environ, _SESSION: session},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        **options,
    )


def _start(folder, args):
    existing = _current(folder)
    if _alive(existing):
        return 0, "后台已在运行，沿用原来的设置。\n" + _summary(existing)
    session = secrets.token_hex(16)
    child = _spawn(folder.parent, args, session)
    deadline = time.monotonic() + _WAIT
    while time.monotonic() < deadline:
        report = _current(folder)
        code = child.poll()
        if code is not None:
            return 1, f"后台未启动（退出码 {code}）。请检查是否已有正式窗口或存档异常。"
        if report.get("session") == session and _alive(report):
            return 0, "后台已启动。\n" + _summary(report)
        time.sleep(0.1)
    return 1, "尚未收到新进程的心跳。它可能仍在启动，请先查看状态。"


def _stop(folder):
    report = _current(folder)
    if not _alive(report):
        code, message = _status(folder)
        return code, message + " 未发送停止请求。"
    session = report["session"]
    _write(folder / f"stop-{session}.json", {"stop": session})
    deadline = time.monotonic() + _WAIT
    while time.monotonic() < deadline:
        state = _report(folder, session).get("state")
        if state == "stopped":
            return 0, "已收到后台正常停止回执。"
        if state == "failed":
            return 1, "后台停止时发生错误，请检查存档与备份。"
        time.sleep(0.1)
    return 1, "已请求停止，尚未收到正常退出回执。未强制关闭任何进程，请稍后查看状态。"


def main(argv=None):
    parser = argparse.ArgumentParser(description="管理本项目的 E.V.E. 后台。")
    parser.add_argument("command", choices=("start", "status", "stop"))
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--no-board", action="store_true")
    parser.add_argument("--port")
    args = parser.parse_args(argv)
    folder = _ROOT / ".eve-run"
    try:
        if args.command == "status":
            code, message = _status(folder)
        else:
            with _command_lock(folder):
                code, message = _start(folder, args) if args.command == "start" else _stop(folder)
    except (OSError, ValueError):
        code, message = 1, "控制操作未完成。请检查是否已有启动或停止操作，以及项目目录权限。"
    print(message)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
