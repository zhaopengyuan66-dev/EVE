"""Offline consistency checks and verified, non-overwriting recovery bundles."""

import argparse
import hashlib
import json
import re
import shutil
import stat
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .keepsakes import Keepsakes
from .storage import VERSION, StorageError, Store, decode, unique_fields, unsupported

ENGINE = "0.9"
MARKER = "chat-notes.revision"
MANIFEST = "manifest.json"
NAME = re.compile(r"(backup|restore)-[0-9]{8}-[0-9]{6}-t[0-9]+-[a-z0-9_]{8}")


def _plain(path):
    """Do not traverse links, junctions or special files when collecting a bundle."""
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or not (
        stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)
    ):
        raise StorageError("存在链接、重解析点或非常规文件，已停止。")
    return stat.S_ISDIR(info.st_mode)


def _sha(path):
    if _plain(path):
        raise StorageError("预期的文件被替换成了目录。")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inventory(data, archive, origin):
    files = {}

    def visit(path):
        key = path.relative_to(data.parent).as_posix()
        if _plain(path):
            files[key] = None  # Keep empty directories too.
            for child in path.iterdir():
                visit(child)
        else:
            files[key] = _sha(path)

    visit(data)
    marker = archive / MARKER
    if marker.exists() or marker.is_symlink():
        files[MARKER] = _sha(marker)
    return {"origin_sha256": _sha(origin), "sha256": files}


def _journal(path, ticks, *, legacy):
    """Legacy v0.1 lacks ticks. Shutdown need not be present. Recovery can rewind."""
    last = None
    count = 0
    with path.open("rb") as records:
        for count, raw in enumerate(records, 1):
            try:
                row = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
                event = row["event"]
                if event not in (
                    "birth",
                    "interaction",
                    "autonomous_action",
                    "shutdown",
                    "recovery",
                ) or not raw.endswith(b"\n"):
                    raise ValueError()
                datetime.fromisoformat(row["time"])
                if (count == 1) != (event == "birth"):
                    raise StorageError("日志须以唯一的一次出生开始。")
                if legacy and "ticks" not in row and last is None:
                    continue
                n = row["ticks"]
                if type(n) is not int or n < 0 or (event == "birth" and n != 0):
                    raise ValueError()
                if last is not None and event != "recovery":
                    expected = last + int(event in ("interaction", "autonomous_action"))
                    if n != expected:
                        raise ValueError()
                last = n
            except (KeyError, ValueError, TypeError, RecursionError) as exc:
                raise StorageError(f"事件日志第 {count} 行格式或周期异常。") from exc
    if not count or (last is not None and ticks != last):
        raise StorageError("日志为空或末条周期与快照不符。请保留原件。")


def _same_owner(live, state):
    """A corrupt live file need not prevent staging. A known conflict must."""
    if live.data.exists() or live.data.is_symlink():
        _plain(live.data)
    for path in (live.state, live.previous):
        if not path.exists():
            continue
        _plain(path)
        raw = path.read_bytes()
        try:
            info = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
        except (ValueError, RecursionError):
            continue
        if isinstance(info, dict) and (
            unsupported(info)
            or (path == live.state and info.get("schema_version", VERSION) != VERSION)
            or any(k in info and info[k] != state[k] for k in ("id", "born", "form_seed"))
        ):
            raise StorageError("当前快照与备份的身份或版本存在冲突，请人工核对。")


def _bytes(report):
    return (json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


@contextmanager
def _checked(root, name=None):
    live = Store(root)
    if not live.origin.exists():
        raise StorageError("缺少原始身份备份，请核对项目目录和 EVE_backups，勿再次出生。")
    for path in (live.archive.parent, live.archive, live.origin.parent):
        _plain(path)
    source = live
    if name is not None:
        if not NAME.fullmatch(name):
            raise StorageError("请选择本项目生成的备份名称。")
        folder = live.archive / name
        _plain(folder)
        # Use the live lock and trusted original, but read data and marker from the copy.
        source = Store(folder)
        source.root, source.archive, source.origin = live.root, folder, live.origin
    with source.writer():
        before = _inventory(source.data, source.archive, source.origin)
        state, _ = source.inspect()
        if state.get("schema_version") != VERSION or not source.previous.is_file():
            raise StorageError("需要当前格式的主快照和上一份快照。")
        legacy = "schema_version" not in decode(source.origin.read_bytes())
        _journal(source.journal, state["ticks"], legacy=legacy)
        _ = Keepsakes(source, state).items
        report = {
            "inventory": before,
            "engine": ENGINE,
            "format": 1,
            "schema": VERSION,
            "ticks": state["ticks"],
        }
        if name is not None:
            _same_owner(live, state)
            entries = {"data", MANIFEST}
            if MARKER in before["sha256"]:
                entries.add(MARKER)
            manifest = folder / MANIFEST
            if entries != {p.name for p in folder.iterdir()} or _plain(manifest):
                raise StorageError("备份清单、程序版本或文件校验不匹配。")
            # v0.8 used the same inventory and snapshot schema. Match the
            # entire canonical manifest, including its original engine label.
            raw = manifest.read_bytes()
            if raw == _bytes(dict(report, engine="0.8")):
                report["engine"] = "0.8"
            elif raw != _bytes(report):
                raise StorageError("备份清单、程序版本或文件校验不匹配。")
        if _inventory(source.data, source.archive, source.origin) != before:
            raise StorageError("核对期间文件发生变化，请保留原件。")
        yield source, report


def check(root, name=None):
    with _checked(root, name) as (_, report):
        return report


def create(root, name=None):
    """Create a verified backup or stage a verified backup in a new directory."""
    if name is not None and not name.startswith("backup-"):
        raise StorageError("请先选择备份，再生成恢复包。")
    with _checked(root, name) as (source, report):
        archive = Store(root).archive
        kind = "restore" if name else "backup"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        prefix = f"{kind}-{stamp}-t{report['ticks']}-"
        folder = Path(tempfile.mkdtemp(prefix=".partial-", dir=archive))
        target = archive / (prefix + folder.name.split("-")[-1])
        shutil.copytree(source.data, folder / "data", symlinks=True)
        if MARKER in report["inventory"]["sha256"]:
            shutil.copy2(source.archive / MARKER, folder / MARKER, follow_symlinks=False)
        for data, parent in ((folder / "data", folder), (source.data, source.archive)):
            if _inventory(data, parent, source.origin) != report["inventory"]:
                raise StorageError("备份期间文件发生变化，未发布副本。")
        manifest = folder / MANIFEST
        manifest.write_bytes(_bytes(report))
        if manifest.read_bytes() != _bytes(report):
            raise StorageError("备份清单写入异常。")
        folder.rename(target)
        return target


def hold(root, name):
    """Let a human place files under the writer lock. Never replace live files here."""
    if not name.startswith("restore-"):
        raise StorageError("请先生成隔离恢复包。")
    live = Store(root)
    with _checked(root, name) as (package, report):
        try:
            current = decode(live.state.read_bytes())["ticks"]
        except (StorageError, OSError):
            current = "快照当前不可读"
        print("当前周期", current)
        print(f"已持有独占锁。恢复包为第 {report['ticks']} 周期，较新的经历可能丢失。")
        print("请保持窗口打开。先把当前 data 和外部标记一起移到项目外新的保留目录。")
        print("当前 data 路径", live.data)
        print("外部标记路径", live.archive / MARKER)
        print("从此恢复包复制完整 data 到上面的路径，不要合并目录。", package.archive)
        if MARKER in report["inventory"]["sha256"]:
            print("把包中的 chat-notes.revision 复制到上面的外部标记路径。")
        else:
            print("本包没有版本标记，请确认旧标记已与原 data 一同另存。")
        input("手动放好后按回车复核。没有移动任何文件时，可按 Ctrl+C 退出。")
        if _inventory(live.data, live.archive, live.origin) != report["inventory"]:
            raise StorageError("当前文件与已核验的恢复包不符。请勿运行引擎。")
        print("原项目已与恢复包逐文件核对一致。未启动引擎。")


def _menu(root):
    print("请先正常关闭 E.V.E.。这里不会启动引擎，也不会覆盖存档。")
    print("1 检查当前存档    2 新建备份    3 核验备份    4 生成隔离恢复包    5 持锁手动复原")
    choice = input("输入编号，直接回车退出  ").strip()
    if not choice:
        return None
    if choice not in ("1", "2", "3", "4", "5"):
        raise StorageError("未选择有效操作。")
    action = ("check", "backup", "verify", "stage", "hold")[int(choice) - 1]
    args = ["--" + action]
    if choice in ("3", "4", "5"):
        archive = Store(root).archive
        prefix = "restore-" if choice == "5" else "backup-"
        names = sorted(
            (p.name for p in archive.glob(prefix + "*") if NAME.fullmatch(p.name)),
            reverse=True,
        )
        if not names:
            raise StorageError("还没有可选的备份或恢复包。")
        for i, name in enumerate(names, 1):
            print(i, name)
        answer = input("选择编号，直接回车退出  ").strip()
        if not answer:
            return None
        if not answer.isdecimal() or not 1 <= int(answer) <= len(names):
            raise StorageError("编号无效，已取消。")
        args.append(names[int(answer) - 1])
    return args


def main(argv=None, root=None):
    root = root or Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    for flag in ("menu", "check", "backup"):
        group.add_argument("--" + flag, action="store_true")
    for flag in ("verify", "stage", "hold"):
        group.add_argument("--" + flag, metavar="NAME")
    args = parser.parse_args(argv)
    try:
        if args.menu:
            options = _menu(root)
            return main(options, root) if options else 0
        if args.hold is not None:
            hold(root, args.hold)
        elif args.backup or args.stage is not None:
            print(
                "已核对并生成隔离恢复包。" if args.stage else "已核对并备份。",
                create(root, args.stage),
            )
        else:
            report = check(root, args.verify)
            note = (
                "可读" if "data/chat-notes.dpapi" in report["inventory"]["sha256"] else "尚未建立"
            )
            print(
                f"核验通过 · 第 {report['ticks']} 周期 · 身份一致 · 双快照可读 · 出生 1 次 · 加密记忆{note}"
            )
        return 0
    except (StorageError, OSError, EOFError, KeyboardInterrupt, RecursionError, ValueError) as exc:
        if "lock unavailable" in str(exc):
            print("已有程序持锁。请正常关闭后重试，不要删除锁文件。")
        else:
            print("已停止。请保留原件，核对操作和文件。", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
