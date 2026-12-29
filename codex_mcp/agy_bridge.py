"""In-process supervisor for the native Python AGY account & smart-switching engine."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
import errno
import os
from pathlib import Path
import threading
from typing import Any, Callable
from uuid import uuid4

from .agy.accounts import default_data_dir
from .agy.service import AgyService


def switcher_disabled() -> bool:
    return os.environ.get("CODEX_AGY_SWITCHER", "").strip().lower() == "off"


class BridgeUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class RestartRelease:
    generation: str
    release_id: str


def _claim_owner(data_dir: Path) -> ExitStack:
    data_dir.mkdir(parents=True, exist_ok=True)
    with ExitStack() as locks:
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
        return locks.pop_all()


class AgyBridge:
    """Owner-locked in-process bridge to `AgyService` (zero Node.js / external plugin dependency)."""

    def __init__(
        self,
        busy: Callable[[], bool],
        *,
        data_dir: Path | None = None,
        request_timeout: float = 20.0,
        reserve_restart: Callable[[str], bool] | None = None,
        release_restart: Callable[[str], None] | None = None,
        on_conversation_resumed: Callable[[str, str], Any] | None = None,
        service_factory: Callable[..., AgyService] | None = None,
    ) -> None:
        self._busy = busy
        self._reserve_restart = reserve_restart
        self._release_restart = release_restart
        self._on_conversation_resumed = on_conversation_resumed
        self._timeout = request_timeout
        self._data = data_dir
        self._service_factory = service_factory or AgyService
        self._lifecycle = threading.Lock()
        self._closed = threading.Event()
        self._owner: ExitStack | None = None
        self._service: AgyService | None = None
        self._generation: str = uuid4().hex

    def _data_dir(self) -> Path:
        if self._data is not None:
            return self._data.absolute()
        return default_data_dir()

    def _ensure_service(self) -> AgyService:
        if switcher_disabled():
            raise BridgeUnavailable("disabled_by_env")
        with self._lifecycle:
            if self._closed.is_set():
                raise BridgeUnavailable("bridge_unavailable")
            if self._service is not None:
                return self._service
            data_dir = self._data_dir()
            try:
                self._owner = _claim_owner(data_dir)
                self._generation = uuid4().hex
                service_kwargs: dict[str, Any] = {
                    "data_dir": data_dir,
                    "is_codex_busy": self._busy,
                    "reserve_restart": self._reserve_restart,
                    "release_restart": self._release_restart,
                }
                if self._on_conversation_resumed is not None:
                    service_kwargs["on_conversation_resumed"] = self._on_conversation_resumed
                self._service = self._service_factory(**service_kwargs)
            except BridgeUnavailable:
                self._retire()
                raise
            except Exception as exc:
                self._retire()
                raise BridgeUnavailable("bridge_unavailable") from exc
            return self._service

    def _retire(self) -> None:
        svc, self._service = self._service, None
        try:
            if svc is not None:
                svc.close()
        finally:
            if self._owner is not None:
                self._owner.close()
                self._owner = None

    def start_background(self) -> None:
        if switcher_disabled():
            return
        try:
            service = self._ensure_service()
            service.start_background()
        except BridgeUnavailable:
            pass

    def call(self, method: str, args: dict[str, Any]) -> tuple[Any, RestartRelease | None]:
        service = self._ensure_service()
        try:
            result, release_id = service.call(method, args)
        except Exception as exc:
            raise BridgeUnavailable("bridge_unavailable") from exc
        release = (
            RestartRelease(self._generation, release_id)
            if (method in {"switch_account", "remote_switch"} and release_id)
            else None
        )
        return result, release

    def finish_restart(self, release: RestartRelease, *, go: bool) -> bool:
        with self._lifecycle:
            if self._closed.is_set() or self._service is None or self._generation != release.generation:
                return False
            service = self._service
        return service.finish_restart(release.release_id, go=go)

    def close(self) -> None:
        self._closed.set()
        with self._lifecycle:
            self._retire()
