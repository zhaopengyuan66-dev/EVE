"""Offline, authenticated transfer between two stopped E.V.E. installations.

Only named engine files are eligible. Notes exist in the clear only in memory.
The live project is never started. There is intentionally no overwrite option.
"""

import argparse
import base64
import getpass
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import warnings
from contextlib import nullcontext
from pathlib import Path

from . import keepsakes, safeguard
from .storage import VERSION, StorageError, Store, decode, identity, unique_fields

try:
    from cryptography.fernet import Fernet, InvalidToken
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
except ImportError:
    Fernet = None

MAGIC = b"EVE-PORTABLE-1\n"
SALT = 16
CHUNK = 256 * 1024
NOTES = "notes"
MODE = "0.9"
REQUIRED = {"current", "previous", "journal", "origin"}
MEMBERS = REQUIRED | {"origin_previous", "origin_journal", NOTES, "revision"}
SECRET = re.compile(
    rb"(?i)sk-[a-z0-9_-]{12}|DEEPSEEK_API_KEY|bearer\s+\S{10}|api[_ -]?key[\"']?\s*[:=]"
)
INVALID = "口令不正确或迁移包损坏，请保留两端原件。"


def _require_crypto():
    if Fernet is None:
        raise StorageError("请在当前 Python 环境安装 requirements-portable.txt 中的依赖。")


def _owner(fd, mode):
    info = os.fstat(fd)
    if (
        info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != mode
        or (mode == 0o600 and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))
    ):
        raise StorageError("Linux 本机密钥权限异常。请核对账户、目录 700 和文件 600。")


def _runtime_key(*, create):
    """One external Linux account key. Never replace a missing decryption key."""
    directory = Path.home() / ".eve-private"
    if directory.absolute().is_relative_to(Path(__file__).resolve().parent.parent):
        raise StorageError("请在主目录下新建独立的项目目录，密钥不得存入项目内。")
    if create:
        directory.mkdir(exist_ok=True, mode=0o700)
    folder = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        _owner(folder, 0o700)
        name = "keepsakes.key"
        if create:
            try:
                fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=folder)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as file:
                    _owner(file.fileno(), 0o600)
                    file.write(Fernet.generate_key())
                    file.flush()
                    os.fsync(file.fileno())
                os.fsync(folder)
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        with os.fdopen(fd, "rb") as file:
            _owner(file.fileno(), 0o600)
            key = file.read(45)
            if len(key) != 44:
                raise StorageError("本机密钥损坏，未覆盖。")
            return key
    finally:
        os.close(folder)


def runtime_crypt(data, *, decrypt):
    """Linux notes at rest. The transfer passphrase is never used at runtime."""
    _require_crypto()
    if sys.platform != "linux":
        raise StorageError("此本机密钥后端仅支持 Linux。")
    try:
        cipher = Fernet(_runtime_key(create=not decrypt))
        return cipher.decrypt(data) if decrypt else cipher.encrypt(data)
    except (OSError, ValueError, InvalidToken) as exc:
        raise StorageError("本机密钥缺失、记忆不匹配或加解密失败。请保留原文件。") from exc


def _cipher(password, salt):
    _require_crypto()
    if len(password.strip()) < 12:
        raise StorageError("请使用至少 12 个字符的独立迁移口令。")
    kdf = Scrypt(salt=salt, length=32, n=2**16, r=8, p=2)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8"))))


def _paths(store):
    # Never accept a filesystem path from an archive, including after authentication.
    return {
        "current": store.state,
        "previous": store.previous,
        "journal": store.journal,
        "origin": store.origin,
        "origin_previous": store.origin.parent / store.previous.name,
        "origin_journal": store.origin.parent / store.journal.name,
        NOTES: store.data / "chat-notes.dpapi",
        "revision": store.archive / safeguard.MARKER,
    }


def _pieces(name, path):
    if name == NOTES:
        raw = keepsakes.Keepsakes._read(path)
        if not raw:
            raise StorageError("记忆文件缺失。")
        yield keepsakes._dpapi(raw, decrypt=True)
    else:
        with path.open("rb") as file:
            yield from iter(lambda: file.read(CHUNK), b"")


def _index(store):
    """Check semantics and hash the *portable* content, independent of key backend."""
    store._require_lock()
    for directory in (store.data, store.archive.parent, store.archive, store.origin.parent):
        safeguard._plain(directory)
    files = {}
    for name, path in _paths(store).items():
        if name not in REQUIRED and not (path.exists() or path.is_symlink()):
            continue
        if safeguard._plain(path):
            raise StorageError("迁移源文件被替换成了目录。")
        size, digest, tail = 0, hashlib.sha256(), b""
        for piece in _pieces(name, path):
            if SECRET.search(tail + piece):
                raise StorageError("存档包含疑似接口密钥，已停止迁移。请先在原端核对。")
            tail = piece[-96:]
            digest.update(piece)
            size += len(piece)
        files[name] = [size, digest.hexdigest()]
    state, _ = store.inspect()
    if state.get("schema_version") != VERSION:
        raise StorageError("请先使用相同版本并核对存档格式。")
    origin = decode(store.origin.read_bytes())
    legacy = "schema_version" not in origin
    if "origin_previous" in files:
        previous = decode(_paths(store)["origin_previous"].read_bytes())
        if identity(previous) != identity(origin) or previous["ticks"] > origin["ticks"]:
            raise StorageError("原始备份内的两份快照相互冲突。")
    if "origin_journal" in files:
        safeguard._journal(_paths(store)["origin_journal"], origin["ticks"], legacy=legacy)
    safeguard._journal(store.journal, state["ticks"], legacy=legacy)
    _ = keepsakes.Keepsakes(store, state).items
    return {"engine": MODE, "schema": VERSION, "ticks": state["ticks"], "files": files}


def _read_frame(stream, cipher):
    line = stream.readline(2 * CHUNK)
    if not line.endswith(b"\n") or not re.fullmatch(rb"[A-Za-z0-9_-]+={0,2}\n", line):
        raise StorageError(INVALID)
    try:
        return cipher.decrypt(line[:-1])
    except InvalidToken:
        raise StorageError(INVALID) from None


def _unpack(path, password, candidate=None):
    """Authenticate each bounded chunk and compare to the authenticated index."""
    with path.open("rb") as stream:
        if stream.read(len(MAGIC)) != MAGIC:
            raise StorageError(INVALID)
        cipher = _cipher(password, stream.read(SALT))
        try:
            info = json.loads(
                _read_frame(stream, cipher).decode("utf-8"), object_pairs_hook=unique_fields
            )
            files = info["files"]
            if (
                info["engine"] != MODE
                or info["schema"] != VERSION
                or not isinstance(files, dict)
                or not REQUIRED <= set(files) <= MEMBERS
            ):
                raise StorageError("迁移包版本或成员不匹配。")
            for spec in files.values():
                if (
                    not isinstance(spec, list)
                    or len(spec) != 2
                    or type(spec[0]) is not int
                    or spec[0] <= 0
                    or not re.fullmatch("[a-f0-9]{64}", spec[1])
                ):
                    raise StorageError(INVALID)
        except (KeyError, TypeError, ValueError, RecursionError):
            raise StorageError(INVALID) from None
        for name in sorted(files):
            expected, checksum = files[name]
            if name == NOTES and not 0 < expected <= 65536:
                raise StorageError(INVALID)
            digest = hashlib.sha256()
            output = nullcontext()
            if candidate:
                target = _paths(candidate)[name]
                target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                output = os.fdopen(fd, "wb")
            with output as out:
                remaining = expected
                while remaining:
                    piece = _read_frame(stream, cipher)
                    if len(piece) != min(CHUNK, remaining):
                        raise StorageError(INVALID)
                    digest.update(piece)
                    remaining -= len(piece)
                    if out:
                        out.write(
                            keepsakes._dpapi(piece, decrypt=False) if name == NOTES else piece
                        )
                if out:
                    out.flush()
                    os.fsync(out.fileno())
            if digest.hexdigest() != checksum:
                raise StorageError(INVALID)
        if stream.read(1):
            raise StorageError(INVALID)
        return info


def _outside(root, path):
    path = Path(path).absolute()
    if path.suffix.lower() != ".evepack" or any(
        path.resolve().is_relative_to(p.resolve()) for p in (root, Store(root).archive)
    ):
        raise StorageError("请使用项目目录外的 .evepack 文件。")
    return path


def export_pack(root, path, password):
    path = _outside(root, path)
    with Store(root).writer() as store:
        info = _index(store)
        salt = os.urandom(SALT)
        cipher = _cipher(password, salt)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(MAGIC + salt)
            out.write(cipher.encrypt(json.dumps(info).encode()) + b"\n")
            for name in sorted(info["files"]):
                for piece in _pieces(name, _paths(store)[name]):
                    out.write(cipher.encrypt(piece) + b"\n")
            out.flush()
            os.fsync(out.fileno())
        if _unpack(path, password) != info or _index(store) != info:
            raise StorageError("导出期间文件发生变化。请勿使用本次导出。")
        return info["ticks"]


def verify_pack(root, path, password):
    """Compare all transferred files to the stopped installation at this instant."""
    with Store(root).writer() as store:
        if _unpack(_outside(root, path), password) != _index(store):
            raise StorageError("当前位置与迁移包内容不同。请核对是否已推进周期。")
        return store.inspect()[0]["ticks"]


def _empty(store):
    if store.archive.parent.exists():
        safeguard._plain(store.archive.parent)
    if any(p.exists() or p.is_symlink() for p in (store.data, store.archive)):
        raise StorageError("当前位置已有 data 或对应备份目录。禁止覆盖，勿删除原档。")


def import_pack(root, path, password):
    """Validate privately, publish origin first and data last. No birth, no resume."""
    with Store(root).writer() as live:
        _empty(live)
        with tempfile.TemporaryDirectory(prefix=".eve-transfer-", dir=root.parent) as temp:
            project = Path(temp) / "candidate"
            project.mkdir(mode=0o700)
            with Store(project).writer() as candidate:
                candidate.archive.mkdir(parents=True, mode=0o700)
                info = _unpack(_outside(root, path), password, candidate)
                if _index(candidate) != info:
                    raise StorageError("隔离复核未通过，未导入。")
                _empty(live)
                live.archive.parent.mkdir(mode=0o700, exist_ok=True)
                candidate.archive.rename(live.archive)
                candidate.data.rename(live.data)
        if _index(live) != info:
            raise StorageError("导入后核对失败。请勿启动，保留迁移包及两端原件。")
        return info["ticks"]


def main(argv=None, root=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("export", "verify", "import"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    root = root or Path(__file__).resolve().parent.parent
    try:
        _require_crypto()
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("迁移口令（不回显） ")
            if args.action == "export" and password != getpass.getpass("请再次输入迁移口令 "):
                raise StorageError("两次输入不一致，未导出。")
        call = {"export": export_pack, "verify": verify_pack, "import": import_pack}[args.action]
        ticks = call(root, args.path, password)
        print(f"核对成功。第 {ticks} 周期，未启动引擎。")
        print("旧端须保持停机。请先在新端核验，再只启动新端。")
        return 0
    except StorageError as exc:
        print("已停止。", exc)
    except (
        OSError,
        ValueError,
        EOFError,
        KeyboardInterrupt,
        getpass.GetPassWarning,
        RecursionError,
    ):
        print("迁移未完成。请检查离线终端、目录权限、可用空间和文件是否已存在。保留两端原件。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
