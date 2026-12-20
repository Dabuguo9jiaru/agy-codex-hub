"""Track the active Antigravity conversation on PreInvocation without model cost."""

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


def _parse_state_file_arg(argv: list[str]) -> Path | None:
    for idx, arg in enumerate(argv):
        if arg == "--state-file" and idx + 1 < len(argv) and argv[idx + 1].strip():
            return Path(argv[idx + 1])
        if arg.startswith("--state-file="):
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
) -> dict[str, Any]:
    """Record genuine foreground user turns and always return strict `{}`."""
    captured_ms = int(time.time() * 1000) if started_at_ms is None else started_at_ms
    conversation_id = sidebar_state.extract_user_invocation_session_key(payload)
    if conversation_id is None:
        return {}
    try:
        target = (
            Path(state_path).expanduser().resolve()
            if state_path is not None
            else sidebar_state.resolve_sidebar_state_path(config_paths=config_paths)
        )
        sidebar_state.record_sidebar_invocation(
            target,
            conversation_id,
            started_at_ms=captured_ms,
            timeout_sec=0.35,
        )
    except (OSError, ValueError, RuntimeError):
        pass
    return {}


def main(argv: list[str] | None = None) -> int:
    started_at_ms = int(time.time() * 1000)
    args = sys.argv[1:] if argv is None else argv
    state_path = _parse_state_file_arg(args)
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
        payload = json.loads(raw, parse_constant=_reject_json_constant)
        process_pre_invocation_payload(payload, state_path=state_path, started_at_ms=started_at_ms)
    except (UnicodeDecodeError, ValueError, RecursionError, OSError):
        pass
    sys.stdout.buffer.write(b"{}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
