"""Shared zero-dependency cross-process file locking and atomic file persistence."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any, Callable
import uuid


_WINDOWS_LOCK_RETRY_ERRNOS = frozenset({errno.EACCES, errno.EAGAIN, errno.EDEADLK})


def derive_temp_lock_path(path: Path, *, prefix: str) -> Path:
    """Derive a stable per-file lock path in the OS temp directory."""
    canonical = os.path.normcase(str(path.resolve()))
    digest = hashlib.sha256(os.fsencode(canonical)).hexdigest()[:16]
    return Path(tempfile.gettempdir()) / f"{prefix}-{digest}.lock"


@contextmanager
def interprocess_lock(
    path: Path,
    *,
    prefix: str | None = None,
    lock_path: Path | None = None,
    thread_lock: threading.Lock | threading.RLock | None = None,
    ensure_nonempty: bool = False,
    retry_attempts: int = 3,
    retry_delay: float = 0.05,
) -> Iterator[None]:
    """Coordinate cross-thread and cross-process access using a stable lock file.

    Either `lock_path` (explicit sibling/custom lock file) or `prefix` (temp-dir
    hashed lock file `<prefix>-<sha256[:16]>.lock`) may be supplied. When neither is
    specified, defaults to `<path>.lock`.
    """
    resolved_lock = (
        lock_path
        if lock_path is not None
        else derive_temp_lock_path(path, prefix=prefix)
        if prefix is not None
        else path.with_name(path.name + ".lock")
    )
    resolved_lock.parent.mkdir(parents=True, exist_ok=True)

    with ExitStack() as stack:
        if thread_lock is not None:
            stack.enter_context(thread_lock)
        lock = stack.enter_context(open(resolved_lock, "a+b"))
        if os.name == "nt":
            import msvcrt

            if ensure_nonempty:
                lock.seek(0, os.SEEK_END)
                if lock.tell() == 0:
                    lock.write(b"0")
                    lock.flush()
            attempts = max(1, int(retry_attempts))
            for attempt in range(attempts):
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in _WINDOWS_LOCK_RETRY_ERRNOS or attempt + 1 >= attempts:
                        raise
                    time.sleep(retry_delay * (attempt + 1))
            try:
                yield
            finally:
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        else:
            import fcntl

            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def atomic_replace(
    src: Path,
    dst: Path,
    *,
    retries: int = 8,
    base_delay: float = 0.01,
    before_attempt: Callable[[], None] | None = None,
) -> None:
    """Atomically replace `dst` with `src`, retrying transient Windows PermissionError."""
    attempts = max(1, int(retries)) if os.name == "nt" else 1
    for attempt in range(attempts):
        if before_attempt is not None:
            before_attempt()
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            time.sleep(base_delay * (2 ** min(attempt, 4)))


def atomic_write_text(
    path: Path,
    content: str,
    *,
    encoding: str = "utf-8",
    newline: str | None = None,
    fsync: bool = False,
    prefix: str | None = None,
    suffix: str = ".tmp",
    mode: int | None = None,
    respect_umask: bool = False,
) -> None:
    """Write text to a sibling temp file and atomically replace `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    try:
        if respect_umask and mode is None:
            name_prefix = prefix if prefix is not None else f"{path.name}."
            candidate = path.parent / f"{name_prefix}{uuid.uuid4().hex[:8]}{suffix}"
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
            temp_path = candidate
            with os.fdopen(fd, "w", encoding=encoding, newline=newline) as stream:
                stream.write(content)
                stream.flush()
                if fsync:
                    os.fsync(stream.fileno())
        else:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding=encoding,
                newline=newline,
                dir=path.parent,
                prefix=prefix if prefix is not None else f"{path.name}.",
                suffix=suffix,
                delete=False,
            ) as stream:
                temp_path = Path(stream.name)
                stream.write(content)
                stream.flush()
                if fsync:
                    os.fsync(stream.fileno())
        if mode is not None and os.name != "nt":
            try:
                os.chmod(temp_path, mode)
            except OSError:
                pass
        atomic_replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def atomic_write_json(
    path: Path,
    data: Any,
    *,
    indent: int | None = 2,
    ensure_ascii: bool = False,
    allow_nan: bool = True,
    trailing_newline: bool = True,
    fsync: bool = False,
    prefix: str | None = None,
    suffix: str = ".tmp",
    mode: int | None = None,
    respect_umask: bool = False,
) -> None:
    """Serialize `data` as JSON and persist it atomically."""
    serialized = json.dumps(data, ensure_ascii=ensure_ascii, allow_nan=allow_nan, indent=indent)
    if trailing_newline:
        serialized += "\n"
    atomic_write_text(
        path,
        serialized,
        encoding="utf-8",
        newline="\n",
        fsync=fsync,
        prefix=prefix,
        suffix=suffix,
        mode=mode,
        respect_umask=respect_umask,
    )
