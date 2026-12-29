"""Track foreground PreInvocation turns and sync changed Codex session preferences."""

from __future__ import annotations

from collections.abc import Iterable
import json
from pathlib import Path
import sys
import time
from typing import Any


_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from codex_mcp import sidebar_state  # noqa: E402


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"Invalid JSON constant: {value}")


def _parse_file_arg(argv: list[str], flag: str) -> Path | None:
    for idx, arg in enumerate(argv):
        if arg == flag and idx + 1 < len(argv) and argv[idx + 1].strip():
            return Path(argv[idx + 1])
        if arg.startswith(flag + "="):
            value = arg.split("=", 1)[1].strip()
            if value:
                return Path(value)
    return None


def process_pre_invocation_payload(
    payload: Any,
    *,
    state_path: str | Path | None = None,
    started_at_ms: int | None = None,
    config_paths: Iterable[str | Path] | None = None,
    prefs_path: str | Path | None = None,
    profiles_dir: str | Path | None = None,
) -> dict[str, Any]:
    captured_ms = int(time.time() * 1000) if started_at_ms is None else started_at_ms
    turn = sidebar_state.inspect_user_invocation(payload)
    if turn is None:
        return {}
    conversation_id, has_prior_model_turn = turn
    try:
        target = sidebar_state.resolve_sidebar_state_path(state_path, config_paths=config_paths)
        sidebar_state.record_sidebar_invocation(
            target,
            conversation_id,
            started_at_ms=captured_ms,
            timeout_sec=0.35,
        )
        return sidebar_state.build_hook_session_sync_payload(
            payload, conversation_id=conversation_id, has_prior_model_turn=has_prior_model_turn,
            state_path=target, prefs_path=sidebar_state.resolve_prefs_path(
                target, explicit_state_file=state_path, explicit_prefs_file=prefs_path, config_paths=config_paths,
            ),
            profiles_dir=profiles_dir,
        )
    except (OSError, ValueError, RuntimeError):
        return {}


def main(argv: list[str] | None = None) -> int:
    started_at_ms = int(time.time() * 1000)
    args = sys.argv[1:] if argv is None else argv
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
        payload = json.loads(raw, parse_constant=_reject_json_constant)
        result = process_pre_invocation_payload(
            payload, state_path=_parse_file_arg(args, "--state-file"), started_at_ms=started_at_ms,
            prefs_path=_parse_file_arg(args, "--prefs-file"),
        )
        output = (json.dumps(result, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    except Exception:
        output = b"{}\n"
    sys.stdout.buffer.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
