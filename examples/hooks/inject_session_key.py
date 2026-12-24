"""Inject the Antigravity conversation ID into eligible Codex tool calls."""

import json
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
_SESSION_KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{2,63}")


PASS_THROUGH = {"decision": "allow"}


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


def process_hook_payload(payload: Any) -> dict[str, Any]:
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

    root = payload.get("rootConversationId")
    if (name in ROOT_INHERIT_TOOLS and isinstance(root, str)
            and _SESSION_KEY_PATTERN.fullmatch(root) and not root.lower().startswith("conv-")):
        conversation_id = root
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


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8"), parse_constant=_reject_json_constant)
        result = process_hook_payload(payload)
        output = json.dumps(result, separators=(",", ":"), allow_nan=False)
    except (ValueError, RecursionError):
        output = json.dumps(PASS_THROUGH, separators=(",", ":"))
    sys.stdout.buffer.write((output + "\n").encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
