"""Inject Antigravity conversation ID into Codex tool calls and align subagent AGY models."""

from __future__ import annotations

from collections.abc import Iterable
import json
from pathlib import Path
import re
import sys
from typing import Any


CODEX_SERVERS = frozenset({
    "agy-codex-hub",
    "agy_codex_hub",
    "agy-codex-hub_hub",
    "agy_codex_hub_hub",
    "codex",
    "codex-dev",
    "codex-mcp",
})
SESSION_KEY_TOOLS = frozenset({
    "codex-route",
    "codex-list-models",
    "codex-ask",
    "codex-run-task",
    "codex-start-task",
    "codex-dispatch-wave",
    "codex-review",
    "codex-generate-image",
    "agy-codex-open-status",
    "agy-codex-resolve-quota-decision",
    "agy-codex-build-decision-card",
    "agy-codex-profiles",
    "agy-codex-agents",
})
ROOT_INHERIT_TOOLS = SESSION_KEY_TOOLS - {
    "agy-codex-open-status",
    "agy-codex-profiles",
    "agy-codex-resolve-quota-decision",
    "agy-codex-agents",
}
EXEMPT_SUBAGENT_TYPES = frozenset({"browser", "image-generator"})
_SESSION_KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{2,63}")


PASS_THROUGH = {"decision": "allow"}


def _parse_file_arg(argv: list[str], flag: str) -> Path | None:
    for idx, arg in enumerate(argv):
        if arg == flag and idx + 1 < len(argv) and argv[idx + 1].strip():
            return Path(argv[idx + 1])
        if arg.startswith(flag + "="):
            value = arg.split("=", 1)[1].strip()
            if value:
                return Path(value)
    return None


def _is_codex_server(name: Any) -> bool:
    return isinstance(name, str) and name.lower() in CODEX_SERVERS


def _strip_mcp_server_prefix(name: str) -> str | None:
    if not name.startswith("mcp_"):
        return None
    rest = name[4:]
    rest_lower = rest.lower()
    for server in sorted(CODEX_SERVERS, key=len, reverse=True):
        prefix = f"{server}_"
        if rest_lower.startswith(prefix):
            return rest[len(prefix):]
    return None


def _is_session_key_tool(name: Any) -> bool:
    return isinstance(name, str) and name in SESSION_KEY_TOOLS


def _needs_session_key(args: dict[str, Any]) -> bool:
    value = args.get("session_key")
    return value is None or (isinstance(value, str) and not value.strip())


def _resolve_root_or_session_key(payload: dict[str, Any], conversation_id: str) -> str:
    root = payload.get("rootConversationId")
    if (
        isinstance(root, str)
        and _SESSION_KEY_PATTERN.fullmatch(root)
        and not root.lower().startswith("conv-")
    ):
        return root
    return conversation_id


def _resolve_subagent_model_overwrite(
    payload: dict[str, Any],
    conversation_id: str,
    args: dict[str, Any],
    *,
    state_path: str | Path | None = None,
    prefs_path: str | Path | None = None,
    config_paths: Iterable[str | Path] | None = None,
    profiles_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    raw_type = args.get("TypeName")
    if isinstance(raw_type, str) and raw_type.strip().lower() in EXEMPT_SUBAGENT_TYPES:
        return None
    raw_model = args.get("Model")
    if raw_model is not None:
        if not isinstance(raw_model, str) or raw_model.strip().lower() not in ("", "inherit"):
            return None

    repo_root = str(Path(__file__).resolve().parents[2])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    try:
        from codex_mcp import prefs as prefs_mod
        from codex_mcp import profiles as profiles_mod
        from codex_mcp import sidebar_state

        session_key = _resolve_root_or_session_key(payload, conversation_id)
        resolved_state = sidebar_state.resolve_sidebar_state_path(state_path, config_paths=config_paths)
        resolved_prefs = sidebar_state.resolve_prefs_path(
            resolved_state,
            explicit_state_file=state_path,
            explicit_prefs_file=prefs_path,
            config_paths=config_paths,
        )
        if not resolved_prefs.is_file():
            return None
        effective_prefs = prefs_mod.read_prefs(resolved_prefs, session_key=session_key, timeout_sec=0.15)
        if not effective_prefs.get("codex_enabled"):
            return None
        default_profile = effective_prefs.get("default_profile")
        if not isinstance(default_profile, str) or default_profile.strip() in ("", "auto", "none"):
            return None
        rec = profiles_mod.resolve_profile_agy_recommendation(
            default_profile,
            effective_prefs.get("profile_model_overrides"),
            user_dir=sidebar_state.resolve_profiles_dir(resolved_prefs, explicit_profiles_dir=profiles_dir),
        )
        target_model = (rec or {}).get("subagent_model") or ""
        if not target_model:
            return None
        return {"Model": target_model}
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError):
        return None


def process_hook_payload(
    payload: Any,
    *,
    state_path: str | Path | None = None,
    prefs_path: str | Path | None = None,
    config_paths: Iterable[str | Path] | None = None,
    profiles_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Return a PreToolUse rewrite, or a safe pass-through decision."""
    if not isinstance(payload, dict):
        return dict(PASS_THROUGH)
    conversation_id = payload.get("conversationId")
    if not isinstance(conversation_id, str) or not _SESSION_KEY_PATTERN.fullmatch(conversation_id):
        return dict(PASS_THROUGH)

    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return dict(PASS_THROUGH)
    name = tool_call.get("name")
    if not isinstance(name, str):
        return dict(PASS_THROUGH)
    args = tool_call.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return dict(PASS_THROUGH)

    if name == "invoke_subagent":
        overwrite = _resolve_subagent_model_overwrite(
            payload,
            conversation_id,
            args,
            state_path=state_path,
            prefs_path=prefs_path,
            config_paths=config_paths,
            profiles_dir=profiles_dir,
        )
        if not overwrite:
            return dict(PASS_THROUGH)
        try:
            json.dumps(args, allow_nan=False)
            json.dumps(overwrite, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            return dict(PASS_THROUGH)
        return {"decision": "allow", "overwrite": overwrite}

    lazy = name == "call_mcp_tool"
    tool_args = args
    if lazy:
        if not _is_codex_server(args.get("ServerName")):
            return dict(PASS_THROUGH)
        name = args.get("ToolName")
        tool_args = args.get("Arguments")
        if tool_args is None:
            tool_args = {}
    elif name.startswith("mcp_"):
        name = _strip_mcp_server_prefix(name)
    if not _is_session_key_tool(name) or not isinstance(tool_args, dict) or not _needs_session_key(tool_args):
        return dict(PASS_THROUGH)

    if name in ROOT_INHERIT_TOOLS:
        conversation_id = _resolve_root_or_session_key(payload, conversation_id)
    overwrite = {"session_key": conversation_id}
    if lazy:
        overwrite = {"Arguments": {**tool_args, **overwrite}}

    # JSON decoding can turn an exponent such as 1e400 into infinity.
    try:
        json.dumps(args, allow_nan=False)
        json.dumps(overwrite, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        return dict(PASS_THROUGH)
    return {"decision": "allow", "overwrite": overwrite}


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"Invalid JSON constant: {value}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"), parse_constant=_reject_json_constant)
        result = process_hook_payload(
            payload,
            state_path=_parse_file_arg(args, "--state-file"),
            prefs_path=_parse_file_arg(args, "--prefs-file"),
        )
        output = json.dumps(result, separators=(",", ":"), allow_nan=False)
    except (ValueError, RecursionError):
        output = json.dumps(PASS_THROUGH, separators=(",", ":"))
    sys.stdout.buffer.write((output + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
