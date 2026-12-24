"""Read-only diagnostics for local Antigravity configuration."""

from __future__ import annotations

from collections.abc import Iterable
import json
import os
from pathlib import Path
import re
from typing import Any

from .sidebar_state import _matches_codex_server
from .tool_registry import CORE_DOCTOR_PUBLIC_TOOLS, is_legacy_tool_name, public_name_for


_CORE_TOOLS = sorted(CORE_DOCTOR_PUBLIC_TOOLS)
_HOOK_SCRIPT = "inject_session_key.py"
# Keep Windows backslashes intact and accept whitespace escaped in a POSIX argument.
_COMMAND_ARG = re.compile(r'''"([^"]*)"|'([^']*)'|((?:\\[ \t]|[^\s"';&|<>])+)''')


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _filename(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _is_codex_server(name: str, server: dict[str, Any]) -> bool:
    if _matches_codex_server(name, server):
        return True
    for key in ("enabledTools", "disabledTools"):
        tools = server.get(key)
        if isinstance(tools, list) and any(
            tool in _CORE_TOOLS or is_legacy_tool_name(tool) for tool in tools if isinstance(tool, str)
        ):
            return True
    return False


def _server_warnings(path: Path) -> Iterable[str]:
    servers = _read_json_object(path).get("mcpServers")
    if not isinstance(servers, dict):
        return
    for name, server in servers.items():
        if not isinstance(server, dict) or not _is_codex_server(name, server):
            continue
        location = f"{path}: MCP server {name!r}"
        if server.get("disabled") is True or server.get("enabled") is False:
            yield f"{location} is disabled. Clear any disabled=true and enabled=false settings."
        for key in ("enabledTools", "disabledTools"):
            tools = server.get(key)
            if isinstance(tools, list):
                for tool in tools:
                    if is_legacy_tool_name(tool):
                        yield f"{location} uses renamed tool {tool!r} in {key}. Replace it with {public_name_for(tool)!r}."
        disabled_tools = server.get("disabledTools")
        if isinstance(disabled_tools, list):
            blocked = [tool for tool in _CORE_TOOLS if tool in disabled_tools]
            if blocked:
                yield f"{location} blocks core tools in disabledTools. Remove: {', '.join(blocked)}."
        enabled_tools = server.get("enabledTools")
        if isinstance(enabled_tools, list):
            missing = [tool for tool in _CORE_TOOLS if tool not in enabled_tools]
            if missing:
                yield f"{location} omits core tools from enabledTools. Add: {', '.join(missing)}."


_UNEXPANDED_VAR = re.compile(r"\$(?:\{[A-Za-z_][A-Za-z0-9_]*\}|[A-Za-z_][A-Za-z0-9_]*)|%[A-Za-z_][A-Za-z0-9_]*%")


def _hook_scripts(command: str, filename: str = _HOOK_SCRIPT) -> Iterable[Path]:
    for double_quoted, single_quoted, unquoted in _COMMAND_ARG.findall(command):
        arg = double_quoted or single_quoted or re.sub(r"\\([ \t])", r"\1", unquoted)
        if _filename(arg) != filename:
            continue
        yield Path(os.path.expanduser(os.path.expandvars(arg)))


def _hook_warnings(path: Path, cwd: Path | None) -> Iterable[str]:
    matchers = []
    for group in _read_json_object(path).values():
        if not isinstance(group, dict) or group.get("enabled") is False:
            continue
        for event, filename in (("PreToolUse", _HOOK_SCRIPT), ("PreInvocation", "track_conversation.py")):
            entries = group.get(event)
            if not isinstance(entries, list):
                continue
            if event == "PreToolUse":
                hooks = (
                    (entry, hook) for entry in entries
                    if isinstance(entry, dict) and isinstance(entry.get("hooks"), list)
                    for hook in entry["hooks"]
                )
            else:
                hooks = ((entry, entry) for entry in entries)
            for entry, hook in hooks:
                command = hook.get("command") if isinstance(hook, dict) else None
                if not isinstance(command, str):
                    continue
                for script in _hook_scripts(command, filename):
                    if event == "PreToolUse" and entry.get("enabled") is not False and hook.get("enabled") is not False:
                        matchers.append(entry.get("matcher"))
                    if _UNEXPANDED_VAR.search(str(script)) or (not script.is_absolute() and cwd is None):
                        continue
                    if cwd is not None:
                        script = cwd / script
                    try:
                        exists = script.is_file()
                    except (OSError, ValueError):
                        continue
                    if not exists:
                        yield (
                            f"{path}: {event} references a missing {filename}. "
                            "Correct the script path in the hook command or restore the script."
                        )

    for matcher in matchers:
        if not isinstance(matcher, str) or matcher.strip() in ("", "*"):
            return
        try:
            if re.fullmatch(matcher, "mcp_agy-codex-hub_hub_codex-ask"):
                return
        except (re.error, OverflowError, RecursionError):
            continue
    if matchers:
        yield f"{path}: Add agy-codex-hub_hub to the PreToolUse matcher for {_HOOK_SCRIPT}."


def collect_config_warnings(
    *,
    config_paths: Iterable[str | Path] | None = None,
    hooks_path: str | Path | None = None,
    cwd: str | Path | None = None,
) -> list[str]:
    """Report config issues using only server filters, hook script paths and matchers."""
    try:
        workdir = Path(cwd) if cwd else Path.cwd()
    except OSError:
        workdir = None

    user_config = None
    if config_paths is None or hooks_path is None:
        try:
            user_config = Path.home() / ".gemini" / "config"
        except (OSError, RuntimeError):
            pass
    if config_paths is None:
        config_paths = []
        if user_config is not None:
            config_paths.append(user_config / "mcp_config.json")
        if workdir is not None:
            config_paths.append(workdir / ".agents" / "mcp_config.json")
    if hooks_path is None and user_config is not None:
        hooks_path = user_config / "hooks.json"

    warnings = []
    for path in dict.fromkeys(map(Path, config_paths)):
        warnings.extend(_server_warnings(path))
    if hooks_path is not None:
        warnings.extend(_hook_warnings(Path(hooks_path), workdir))
    return warnings
