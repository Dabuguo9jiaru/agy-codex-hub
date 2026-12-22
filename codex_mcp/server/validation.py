"""Shared parameter validation helpers for MCP tool dispatch."""

from __future__ import annotations

from typing import Any

from codex_mcp.prefs import validate_session_key


def _require_str(args: dict[str, Any], key: str) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f"Parameter '{key}' must be a non-empty string.")
    return val


def _optional_bool(args: dict[str, Any], key: str, default: bool = False) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"Parameter '{key}' must be a boolean.")
    return value


def _optional_str(args: dict[str, Any], key: str) -> str | None:
    return _require_str(args, key) if key in args else None


def _optional_session_key(args: dict[str, Any], key: str = "session_key") -> str | None:
    return validate_session_key(args[key]) if key in args else None


def _optional_timeout(args: dict[str, Any], maximum: float) -> float | None:
    raw = args.get("timeout_sec")
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError("Parameter 'timeout_sec' must be a number.")
    if raw < 10 or raw > maximum:
        raise ValueError(f"Parameter 'timeout_sec' must be between 10 and {int(maximum)}.")
    return float(raw)


def _optional_str_list(args: dict[str, Any], key: str, *, allow_blank: bool = False) -> list[str] | None:
    raw = args.get(key)
    if raw is None:
        return None
    if not isinstance(raw, list) or not all(isinstance(x, str) and (allow_blank or x.strip()) for x in raw):
        raise ValueError(f"Parameter '{key}' must be an array of non-empty strings.")
    return [x.strip() for x in raw]
