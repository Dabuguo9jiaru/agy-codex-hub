"""Run one-shot subprocesses without inheriting interactive stdin."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


NON_INTERACTIVE_GIT_ENV = {
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
    "GIT_ASKPASS": "",
    "SSH_ASKPASS": "",
    "SSH_ASKPASS_REQUIRE": "never",
}


def run_noninteractive(
    cmd: list[str],
    *,
    cwd: str | Path | None = None,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Capture UTF-8 output from a command with stdin closed to input."""
    if extra_env is not None:
        env = dict(env if env is not None else os.environ)
        env.update(extra_env)

    windows_options: dict[str, int] = {}
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if creationflags:
            windows_options["creationflags"] = creationflags

    return subprocess.run(
        cmd,
        cwd=cwd,
        timeout=timeout,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        **windows_options,
    )


def run_noninteractive_bytes(
    cmd: list[str],
    *,
    input_bytes: bytes = b"",
    cwd: str | Path | None = None,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a one-shot binary stdin/stdout subprocess without inheriting interactive stdin."""
    windows_options: dict[str, int] = {}
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if creationflags:
            windows_options["creationflags"] = creationflags

    return subprocess.run(
        cmd,
        input=input_bytes,
        cwd=cwd,
        timeout=timeout,
        env=env,
        capture_output=True,
        check=False,
        **windows_options,
    )
