"""Cross-platform OpenAI Codex binary discovery and local defaults reader."""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
from typing import Any

from .proc import run_noninteractive


_WINDOWS_APPX_RE = re.compile(
    r"([A-Za-z]:[\\/]+Program Files[\\/]+WindowsApps[\\/]+OpenAI\.Codex_[^\\/\"']+)",
    re.IGNORECASE,
)
_VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")


def _parse_version_tuple(text: str) -> tuple[int, ...]:
    match = _VERSION_RE.search(text)
    if not match:
        return (0,)
    return tuple(int(part) for part in match.group(1).split("."))


def _query_appx_install_location() -> str | None:
    try:
        proc = run_noninteractive(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); "
                "(Get-AppxPackage OpenAI.Codex).InstallLocation",
            ],
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    location = proc.stdout.strip()
    return location or None


def _extract_windowsapps_root_from_config(config_path: Path) -> str | None:
    if not config_path.is_file():
        return None
    try:
        raw = config_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    match = _WINDOWS_APPX_RE.search(raw)
    if not match:
        return None
    normalized_root = re.sub(r"[\\/]+", r"\\", match.group(1))
    return os.path.normpath(normalized_root)


def _default_codex_home() -> Path:
    home = os.environ.get("CODEX_HOME", "").strip()
    if home:
        return Path(home)
    primary = Path.home() / ".codex"
    if sys.platform == "win32" and not (primary / "config.toml").is_file():
        hd = os.environ.get("HOMEDRIVE", "").strip()
        hp = os.environ.get("HOMEPATH", "").strip()
        if hd and hp:
            fallback = Path(f"{hd}{hp}") / ".codex"
            if fallback != primary and (
                (fallback / "config.toml").is_file() or (fallback / "auth.json").is_file()
            ):
                return fallback
    return primary


def find_codex_exe(
    explicit_path: str | None = None,
    *,
    config_path: Path | None = None,
    appx_location_fn: Any = _query_appx_install_location,
) -> str:
    """Resolve the best available local official OpenAI Codex binary."""
    candidates: list[str] = []

    if explicit_path:
        candidates.append(explicit_path)

    env_bin = os.environ.get("CODEX_BIN", "").strip()
    if env_bin:
        candidates.append(env_bin)

    if sys.platform == "win32":
        cfg_file = config_path or _default_codex_home() / "config.toml"
        cfg_root = _extract_windowsapps_root_from_config(cfg_file)
        if cfg_root:
            candidates.append(str(Path(cfg_root) / "app" / "resources" / "codex.exe"))

        appx_root = appx_location_fn()
        if appx_root:
            candidates.append(str(Path(appx_root) / "app" / "resources" / "codex.exe"))

        glob_hits = glob.glob(r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe")
        candidates.extend(sorted(glob_hits, key=_parse_version_tuple, reverse=True))
        candidates.append(str(cfg_file.parent / ".sandbox-bin" / "codex.exe"))

    which_bin = shutil.which("codex")
    if which_bin:
        candidates.append(which_bin)
    if sys.platform == "darwin":
        candidates.extend((
            "/Applications/Codex.app/Contents/Resources/codex",
            "/opt/homebrew/bin/codex",
            "/usr/local/bin/codex",
        ))
    elif sys.platform.startswith("linux"):
        candidates.extend((str(Path.home() / ".local" / "bin" / "codex"), "/usr/local/bin/codex"))

    from .codex_runtime import _find_native_codex_exe, find_managed_codex_exe

    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            if sys.platform == "win32" and Path(candidate).suffix.lower() in (".cmd", ".bat", ".ps1"):
                native = _find_native_codex_exe(Path(candidate).parent)
                if native:
                    return native
                continue
            return os.path.normpath(candidate)

    managed = find_managed_codex_exe()
    if managed:
        return managed
    raise FileNotFoundError(
        "Unable to locate Codex. Set CODEX_BIN or install OpenAI Codex."
    )


def read_codex_defaults(codex_home: Path | None = None) -> dict[str, Any]:
    """Read default model, reasoning effort, and cached model metadata from the selected Codex home."""
    base = codex_home or _default_codex_home()
    config_path = base / "config.toml"
    cache_path = base / "models_cache.json"

    defaults: dict[str, Any] = {
        "default_model": None,
        "default_reasoning_effort": None,
        "service_tier": None,
        "cached_models": {},
        "mcp_server_names": [],
    }

    if config_path.is_file():
        try:
            parsed = tomllib.loads(config_path.read_text(encoding="utf-8"))
            defaults["default_model"] = parsed.get("model")
            defaults["default_reasoning_effort"] = parsed.get("model_reasoning_effort")
            defaults["service_tier"] = parsed.get("service_tier")
            mcp_servers = parsed.get("mcp_servers")
            if isinstance(mcp_servers, dict):
                defaults["mcp_server_names"] = sorted(
                    k.strip() for k in mcp_servers.keys() if isinstance(k, str) and k.strip()
                )
        except (OSError, tomllib.TOMLDecodeError):
            pass

    if cache_path.is_file():
        try:
            cache_data = json.loads(cache_path.read_text(encoding="utf-8"))
            for item in cache_data.get("models", []):
                slug = item.get("slug")
                if not slug:
                    continue
                defaults["cached_models"][slug] = {
                    "slug": slug,
                    "display_name": item.get("display_name") or slug,
                    "description": item.get("description") or "",
                    "default_reasoning_level": item.get("default_reasoning_level"),
                    "supported_reasoning_levels": [
                        lvl.get("effort")
                        for lvl in (item.get("supported_reasoning_levels") or [])
                        if lvl.get("effort")
                    ],
                    "visibility": item.get("visibility", "list"),
                    "priority": item["priority"] if type(item.get("priority")) is int else 999,
                }
        except (OSError, ValueError):
            pass

    return defaults
