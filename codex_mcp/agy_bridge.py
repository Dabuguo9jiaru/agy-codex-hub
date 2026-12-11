"""Supervise the optional AGY sidecar and its private restart protocol."""

from __future__ import annotations

from concurrent.futures import Future
from contextlib import ExitStack
from dataclasses import dataclass
import errno
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
from typing import Any, Callable
from uuid import uuid4

from .proc import run_noninteractive


def switcher_disabled() -> bool:
    return os.environ.get("CODEX_AGY_SWITCHER", "").strip().lower() == "off"


class BridgeUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class RestartRelease:
    generation: str
    release_id: str


def _resolve_node() -> str:
    node = shutil.which(os.environ.get("CODEX_AGY_NODE") or "node")
    if node is None:
        raise BridgeUnavailable("node_not_found")
    try:
        result = run_noninteractive([node, "--version"], timeout=3)
    except (OSError, subprocess.SubprocessError) as exc:
        raise BridgeUnavailable("bridge_unavailable") from exc
    if result.returncode:
        raise BridgeUnavailable("bridge_unavailable")
    match = re.fullmatch(r"v([0-9]+)\.([0-9]+)\.([0-9]+)(?:\+[\w.-]+)?", result.stdout.strip())
    if not match or tuple(map(int, match.groups())) < (22, 4, 0):
        raise BridgeUnavailable("node_version_unsupported")
    return node


def _claim_owner(data_dir: Path) -> ExitStack:
    data_dir.mkdir(parents=True, exist_ok=True)
    with ExitStack() as locks:
        # Older bridges only lock the legacy filename.
        for name in ("codex-mcp-owner.lock", "codex-dev-owner.lock"):
            lock = locks.enter_context((data_dir / name).open("a+b"))
            try:
                if os.name == "nt":
                    import msvcrt

                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise BridgeUnavailable("duplicate_owner") from exc
                raise
        # The OS releases each lock when its handle closes, including after a crash.
        return locks.pop_all()


class _Connection:
    def __init__(
        self, node: str, data_dir: Path, busy: Callable[[], bool],
        reserve_restart: Callable[[str], bool] | None, release_restart: Callable[[str], None] | None,
    ) -> None:
        self.busy = busy
        self._reserve_restart = reserve_restart
        self._release_restart = release_restart
        self._restart_check_id: str | None = None
        self.generation = uuid4().hex
        self._ids = itertools.count(1)
        self._pending: dict[int, Future] = {}
        self._state = threading.Lock()
        self._writer = threading.Lock()
        self._dead = False
        self.proc = subprocess.Popen(
            [node, str(Path(__file__).with_name("agy") / "bridge.cjs"), self.generation],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            encoding="utf-8", errors="strict", env={**os.environ, "AGY_REMOTE_SWITCHER_DATA": str(data_dir)},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._reader = threading.Thread(target=self._read, name="agy-bridge-reader", daemon=True)
        self._reader.start()

    @property
    def alive(self) -> bool:
        with self._state:
            return not self._dead and self.proc.poll() is None

    def _send(self, payload: dict[str, Any]) -> None:
        with self._writer:
            self.proc.stdin.write(json.dumps({**payload, "generation": self.generation}) + "\n")
            self.proc.stdin.flush()

    def _release_any_restart_window(self) -> None:
        with self._state:
            restart_check_id, self._restart_check_id = self._restart_check_id, None
        if restart_check_id is not None and self._release_restart is not None:
            self._release_restart(restart_check_id)

    def _disconnect(self, *, release_restart: bool = True) -> None:
        with self._state:
            self._dead = True
            pending = tuple(self._pending.values())
            self._pending.clear()
        for future in pending:
            future.set_exception(BridgeUnavailable("bridge_unavailable"))
        poll = getattr(self.proc, "poll", None)
        if release_restart and (poll is None or poll() is not None):
            self._release_any_restart_window()

    def _reserve_restart_window(self, check_id: Any) -> bool:
        if (
            not isinstance(check_id, str) or not check_id
            or self._reserve_restart is None or self._release_restart is None
        ):
            return False
        if self._reserve_restart(check_id) is not True:
            return False
        with self._state:
            if not self._dead:
                self._restart_check_id = check_id
                return True
        self._release_restart(check_id)
        return False

    def _release_restart_window(self, check_id: Any) -> None:
        with self._state:
            if self._restart_check_id is None or check_id != self._restart_check_id:
                return
            self._restart_check_id = None
        if self._release_restart is not None:
            self._release_restart(check_id)

    def _read(self) -> None:
        try:
            for line in self.proc.stdout:
                reply = json.loads(line)
                if not isinstance(reply, dict) or reply.get("generation") != self.generation:
                    continue
                if reply.get("method") == "codex_busy_query":
                    check_id = reply.get("checkId")
                    try:
                        busy = (
                            not self._reserve_restart_window(check_id)
                            if reply.get("reserve") is True else self.busy()
                        )
                    except Exception:
                        busy = True
                    self._send({
                        "method": "codex_busy_state", "checkId": check_id,
                        "codexBusy": busy is not False,
                    })
                    continue
                if reply.get("method") == "codex_restart_release":
                    self._release_restart_window(reply.get("checkId"))
                    continue
                request_id = reply.get("id")
                if type(request_id) is not int:
                    continue
                with self._state:
                    future = self._pending.pop(request_id, None)
                if future is not None:
                    future.set_result(reply)
        except (OSError, ValueError):
            pass
        finally:
            self._disconnect()

    def request(self, method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        with self._state:
            if self._dead:
                raise BridgeUnavailable("bridge_unavailable")
            request_id = next(self._ids)
            future: Future = Future()
            self._pending[request_id] = future
        try:
            self._send({"id": request_id, "method": method, "params": params})
            return future.result(timeout=timeout)
        except (OSError, ValueError, TimeoutError) as exc:
            raise BridgeUnavailable("bridge_unavailable") from exc
        finally:
            with self._state:
                self._pending.pop(request_id, None)

    def close(self) -> None:
        self._disconnect(release_restart=False)
        with self._writer:
            try:
                self.proc.stdin.close()
            except OSError:
                pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self._reader.join()
        self.proc.stdout.close()
        self._release_any_restart_window()


class AgyBridge:
    def __init__(self, busy: Callable[[], bool], *, data_dir: Path | None = None,
                 request_timeout: float = 20.0, reserve_restart: Callable[[str], bool] | None = None,
                 release_restart: Callable[[str], None] | None = None) -> None:
        self._busy = busy
        self._reserve_restart = reserve_restart
        self._release_restart = release_restart
        self._timeout = request_timeout
        self._data = data_dir
        self._lifecycle = threading.Lock()
        self._closed = threading.Event()
        self._owner: ExitStack | None = None
        self._connection: _Connection | None = None
        self._background: threading.Thread | None = None

    def _data_dir(self) -> Path:
        if self._data is not None:
            return self._data.absolute()
        configured = os.environ.get("AGY_REMOTE_SWITCHER_DATA")
        if configured:
            return Path(configured).absolute()
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AGY Remote Switcher"

    def start_background(self) -> None:
        if not switcher_disabled():
            self._background = threading.Thread(target=self._resume, name="agy-resume", daemon=True)
            self._background.start()

    def _resume(self) -> None:
        while not self._closed.is_set():
            try:
                value = json.loads((self._data_dir() / "switcher-config.json").read_text(encoding="utf-8"))
                if isinstance(value, dict) and value.get("enabled") is True:
                    self._connect()
            except (OSError, ValueError, RuntimeError):
                pass
            self._closed.wait(5)

    def _connect(self) -> _Connection:
        if switcher_disabled():
            raise BridgeUnavailable("disabled_by_env")
        with self._lifecycle:
            if self._closed.is_set():
                raise BridgeUnavailable("bridge_unavailable")
            if self._connection and self._connection.alive:
                return self._connection
            self._retire()
            try:
                node = _resolve_node()
                data_dir = self._data_dir()
                self._owner = _claim_owner(data_dir)
                self._connection = _Connection(node, data_dir, self._busy, self._reserve_restart, self._release_restart)
            except OSError as exc:
                self._retire()
                raise BridgeUnavailable("bridge_unavailable") from exc
            return self._connection

    def _retire(self) -> None:
        connection, self._connection = self._connection, None
        try:
            if connection is not None:
                connection.close()
        finally:
            if self._owner is not None:
                self._owner.close()
                self._owner = None

    def _request(self, connection: _Connection, method: str, args: dict[str, Any],
                 timeout: float) -> dict[str, Any]:
        try:
            return connection.request(method, args, timeout)
        except BridgeUnavailable:
            with self._lifecycle:
                if self._connection is connection:
                    self._retire()
            raise

    def call(self, method: str, args: dict[str, Any]) -> tuple[Any, RestartRelease | None]:
        connection = self._connect()
        reply = self._request(connection, method, args, self._timeout)
        if "result" not in reply:
            raise BridgeUnavailable("bridge_unavailable")
        release_id = reply.get("releaseId")
        release = None
        if method == "switch_account" and isinstance(release_id, str) and re.fullmatch(
            r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", release_id
        ):
            release = RestartRelease(connection.generation, release_id)
        return reply["result"], release

    def finish_restart(self, release: RestartRelease, *, go: bool) -> bool:
        with self._lifecycle:
            connection = self._connection
            if self._closed.is_set() or connection is None or connection.generation != release.generation:
                return False
            try:
                reply = connection.request("release_restart" if go else "abort_restart",
                                           {"releaseId": release.release_id}, 2)
            except BridgeUnavailable:
                self._retire()
                return False
            return reply.get("accepted") is True

    def close(self) -> None:
        self._closed.set()
        with self._lifecycle:
            self._retire()
        if self._background is not None:
            self._background.join()
