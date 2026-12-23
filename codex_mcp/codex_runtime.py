"""Managed native Codex CLI discovery, installation and removal."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from .discovery import find_codex_exe
from .pi_runtime import (
    _file_lock,
    _reject_symlink,
    _reject_symlinks_under,
    default_codex_root,
    find_npm_exe,
)
from .proc import run_noninteractive

CODEX_NPM_PACKAGE = "@openai/codex"
CODEX_NPM_REGISTRY = "https://registry.npmjs.org"
CODEX_INSTALL_COMMAND = "npm install -g @openai/codex"


def default_codex_runtime_root(home_dir: Path | None = None) -> Path:
    return default_codex_root(home_dir) / "codex-runtime"


def _find_native_codex_exe(runtime_dir: Path) -> str | None:
    scope = runtime_dir / "node_modules" / "@openai"
    try:
        _reject_symlink(runtime_dir.parent)
        _reject_symlink(runtime_dir)
        _reject_symlinks_under(runtime_dir, scope)
        packages = list(scope.glob("codex*"))
        if not packages:
            return None
        root = runtime_dir.resolve()
    except OSError:
        return None

    windows = sys.platform == "win32"
    name = "codex.exe" if windows else "codex"
    # Prefer vendor binaries across both the main package and platform dependencies.
    candidates: list[Path] = []
    for pkg in packages:
        vendor = pkg / "vendor"
        try:
            _reject_symlinks_under(scope, vendor)
            candidates.extend(target / "codex" / name for target in vendor.glob("*"))
        except OSError:
            continue
    for pkg in packages:
        candidates.extend((pkg / "bin" / name, pkg / name))

    for candidate in candidates:
        try:
            _reject_symlinks_under(runtime_dir, candidate)
            if not candidate.is_file() or root not in candidate.resolve().parents:
                continue
            if not windows:
                if not os.access(candidate, os.X_OK):
                    continue
                with candidate.open("rb") as binary:
                    if binary.read(2) == b"#!":
                        continue
            return str(candidate)
        except OSError:
            continue
    return None


def find_managed_codex_exe(home_dir: Path | None = None) -> str | None:
    try:
        _reject_symlink(default_codex_root(home_dir))
    except OSError:
        return None
    return _find_native_codex_exe(default_codex_runtime_root(home_dir))


def verify_codex_cli_version(exe: str) -> tuple[bool, str]:
    try:
        proc = run_noninteractive([exe, "--version"], timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)[-400:]
    output = (proc.stdout or "").strip()
    if proc.returncode or not output:
        err = (proc.stderr or "").strip() or output
        return False, err[-400:] or f"No version output (exit={proc.returncode})."
    line = output.splitlines()[0]
    version = re.search(r"\b\d+(?:\.\d+)+(?:[-+][\w.-]+)?\b", line)
    if not version:
        return False, f"Unexpected --version output: {line[-200:]}"
    return True, version.group()


def get_codex_install_metadata(exe: str | None, *, home_dir: Path | None = None) -> dict[str, Any]:
    managed_exe = find_managed_codex_exe(home_dir=home_dir)
    npm_exe = find_npm_exe()
    source = "existing" if exe else "none"
    if exe and managed_exe and (
        os.path.normcase(os.path.normpath(exe)) == os.path.normcase(os.path.normpath(managed_exe))
    ):
        source = "managed"
    return {
        "source": source,
        "can_setup": bool(npm_exe),
        "can_remove_managed": bool(managed_exe),
        "install_command": CODEX_INSTALL_COMMAND,
        "npm_available": bool(npm_exe),
    }


def setup_codex_runtime(
    *,
    explicit_exe: str | None = None,
    force_reinstall: bool = False,
    home_dir: Path | None = None,
    timeout_sec: float = 180.0,
    find_codex_fn: Any = None,
) -> dict[str, Any]:
    codex_root = default_codex_root(home_dir)
    runtime_dir = default_codex_runtime_root(home_dir)
    steps: list[dict[str, str]] = []

    def failed(step: str, error: str) -> dict[str, Any]:
        steps.append({"id": step, "status": "failed", "detail": error})
        return {"ok": False, "action": "setup_codex", "steps": steps, "error": error}

    with _file_lock(f"codex-runtime-install:{runtime_dir}"):
        try:
            _reject_symlink(codex_root)
            _reject_symlink(runtime_dir)
        except OSError as exc:
            return failed("install_codex", str(exc))

        try:
            found = (find_codex_fn or find_codex_exe)(explicit_exe)
        except OSError:
            found = None
        if found and not force_reinstall:
            verified, version = verify_codex_cli_version(found)
            if verified:
                steps.append({"id": "detect_existing", "status": "skipped", "detail": found})
                return {
                    "ok": True, "action": "setup_codex", "codex_exe": found,
                    "version": version, "steps": steps, "error": None,
                    "message": "Codex CLI already installed.",
                }
            managed_exe = find_managed_codex_exe(home_dir=home_dir)
            if not managed_exe or Path(found) != Path(managed_exe):
                return failed("verify_cli", f"Existing Codex CLI verification failed: {version}")

        npm_exe = find_npm_exe()
        if not npm_exe:
            return failed("check_npm", "npm executable not found on PATH. "
                          f"Install Node.js/npm or run `{CODEX_INSTALL_COMMAND}` manually.")
        steps.append({"id": "check_npm", "status": "ok", "detail": str(npm_exe)})
        stage_dir = None
        try:
            codex_root.mkdir(parents=True, exist_ok=True)
            stage_dir = Path(tempfile.mkdtemp(prefix=".codex-runtime-stage-", dir=str(codex_root)))
            cmd = [
                str(npm_exe), "install", "--ignore-scripts", "--no-audit", "--no-fund",
                f"--registry={CODEX_NPM_REGISTRY}", "--prefix", str(stage_dir), CODEX_NPM_PACKAGE,
            ]
            proc = run_noninteractive(cmd, timeout=timeout_sec)
            if proc.returncode:
                tail = (proc.stderr or proc.stdout or "").strip()[-400:]
                return failed("install_codex", f"npm install exited {proc.returncode}: {tail}")
            steps.append({"id": "install_codex", "status": "ok", "detail": f"Installed {CODEX_NPM_PACKAGE}"})

            staged_exe = _find_native_codex_exe(stage_dir)
            if not staged_exe:
                return failed("verify_cli", "Native Codex binary not found inside the managed install.")
            verified, version = verify_codex_cli_version(staged_exe)
            if not verified:
                return failed("verify_cli", f"Codex CLI verification failed: {version}")

            backup = None
            if _reject_symlink(runtime_dir):
                backup = runtime_dir.replace(stage_dir.with_suffix(".backup"))
            try:
                stage_dir.replace(runtime_dir)
                managed_exe = find_managed_codex_exe(home_dir=home_dir)
                if not managed_exe:
                    runtime_dir.replace(stage_dir)
                    raise OSError("Native Codex binary not found after promotion.")
            except OSError:
                if backup:
                    backup.replace(runtime_dir)
                raise
            if backup:
                shutil.rmtree(backup, ignore_errors=True)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return failed("install_codex", f"Codex installation failed: {str(exc)[-400:]}")
        finally:
            if stage_dir and stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)

        steps.append({"id": "verify_cli", "status": "ok", "detail": version})
        return {
            "ok": True, "action": "setup_codex", "codex_exe": managed_exe,
            "version": version, "steps": steps, "error": None,
            "message": "Managed Codex CLI installed.",
        }


def remove_managed_codex_runtime(*, home_dir: Path | None = None) -> dict[str, Any]:
    runtime_dir = default_codex_runtime_root(home_dir)
    removed = False
    with _file_lock(f"codex-runtime-install:{runtime_dir}"):
        _reject_symlink(default_codex_root(home_dir))
        if _reject_symlink(runtime_dir) and runtime_dir.is_dir():
            shutil.rmtree(runtime_dir)
            removed = True
    return {
        "ok": True, "action": "remove_managed_codex", "removed": removed, "error": None,
        "message": "Removed managed Codex CLI." if removed else "No managed Codex CLI to remove.",
    }
