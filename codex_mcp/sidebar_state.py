"""Shared, standard-library-only sidebar state for the MCP server and hooks."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import threading
import time
from typing import Any


_STATE_FILE = "codex-mcp-sidebar-state.json"
_PREFS_FILE = "codex-mcp-dev-prefs.json"
_KNOWN_SERVER_NAMES = frozenset({
    "agy-codex-hub", "agy_codex_hub", "agy-codex-hub_hub", "agy_codex_hub_hub",
    "codex", "codex-dev", "codex-mcp",
})
_UNEXPANDED_VAR = re.compile(r"\$(?:\{[^}]*\}|[A-Za-z_][A-Za-z0-9_]*)|%[A-Za-z_][A-Za-z0-9_]*%")
_PATH_LOCKS: dict[Path, threading.RLock] = {}
_MODEL_SOURCES = frozenset({"MODEL"})
_MODEL_STEP_TYPES = frozenset({"PLANNER_RESPONSE", "GENERIC"})
_USER_SOURCES = frozenset({"USER_EXPLICIT"})
_USER_STEP_TYPES = frozenset({"USER_INPUT"})
_TRANSCRIPT_CHUNK_BYTES = 64 * 1024
_TRANSCRIPT_MAX_SCAN_BYTES = 4 * 1024 * 1024
_DEFAULT_FLUSH_RETRY_DELAYS = (0.02, 0.04)


def permanent_session_key(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    key = value.strip()
    if key.startswith("conv-") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{2,63}", key):
        return None
    return key


def _inspect_transcript_turn_trigger(transcript_path: Path, initial_num_steps: int | None) -> tuple[str, bool]:
    """Classify the triggering step(s) of a PreInvocation turn from the transcript tail.

    Returns ``(status, saw_model)`` where ``status`` is:
    - ``"user"``: a ``USER_INPUT`` / ``USER_EXPLICIT`` step occurred after the last model step.
    - ``"non_user"``: transcript is caught up and only system/checkpoint/error/empty steps
      exist since the last model step (reactive wakeup, timer, subagent, error retry).
    - ``"stale_or_missing"``: transcript is missing, empty, unreadable, or has not flushed
      up to ``initial_num_steps - 1`` yet.
    """
    try:
        with transcript_path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            offset = fh.tell()
            if offset <= 0:
                return "stale_or_missing", False

            carry = b""
            scanned = 0
            saw_user_input = False
            saw_non_model = False
            saw_model = False
            latest_step_index: int | None = None

            while offset > 0 and scanned < _TRANSCRIPT_MAX_SCAN_BYTES:
                read_size = min(_TRANSCRIPT_CHUNK_BYTES, offset, _TRANSCRIPT_MAX_SCAN_BYTES - scanned)
                offset -= read_size
                fh.seek(offset)
                buf = fh.read(read_size) + carry
                scanned += read_size
                parts = buf.split(b"\n")
                if offset > 0:
                    carry = parts[0]
                    lines = parts[1:]
                else:
                    carry = b""
                    lines = parts

                for raw_line in reversed(lines):
                    stripped = raw_line.strip()
                    if not stripped:
                        continue
                    try:
                        step = json.loads(stripped.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError, RecursionError):
                        continue
                    if not isinstance(step, dict):
                        continue

                    step_index = step.get("step_index")
                    has_index = type(step_index) is int and step_index >= 0
                    if initial_num_steps is not None and has_index and step_index >= initial_num_steps:
                        continue
                    if has_index and (latest_step_index is None or step_index > latest_step_index):
                        latest_step_index = step_index

                    src = step.get("source")
                    typ = step.get("type")
                    if src in _MODEL_SOURCES or typ in _MODEL_STEP_TYPES:
                        saw_model = True
                        break
                    saw_non_model = True
                    if typ in _USER_STEP_TYPES or src in _USER_SOURCES:
                        saw_user_input = True
                if saw_model:
                    break
    except OSError:
        return "stale_or_missing", False

    if saw_user_input:
        return "user", saw_model
    if initial_num_steps is not None and initial_num_steps > 0:
        if latest_step_index is None or latest_step_index < initial_num_steps - 1:
            return "stale_or_missing", saw_model
    if not saw_model and offset > 0:
        # Hit scan byte cap before reaching a model boundary or BOF.
        return "stale_or_missing", False
    if saw_non_model or saw_model or latest_step_index is not None:
        return "non_user", saw_model
    return "stale_or_missing", False


def _is_background_automation_turn(conversation_id: str, payload: dict[str, Any]) -> bool:
    """Return True if a PreInvocation turn belongs to a background scheduled automation."""
    for key in ("trigger", "source", "origin", "invocationSource"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip().lower() in {"schedule", "scheduled", "cron", "automation", "timer"}:
            return True
    try:
        from codex_mcp.agy_sessions import is_scheduled_automation_conversation
        return is_scheduled_automation_conversation(conversation_id)
    except Exception:
        return False


def inspect_user_invocation(
    payload: Any,
    *,
    flush_retry_delays: tuple[float, ...] = _DEFAULT_FLUSH_RETRY_DELAYS,
) -> tuple[str, bool] | None:
    """Return (conversation_id, has_prior_model_turn) only for foreground user turns.

    Filters out follow-up model calls (``invocationNum != 0``), subagents, background scheduled
    automations, and background reactive wakeups (timers, background tasks, subagent replies,
    checkpoints, error retries) whose transcript turn boundary contains no ``USER_INPUT`` step.
    """
    if not isinstance(payload, dict):
        return None
    invocation_num = payload.get("invocationNum")
    if type(invocation_num) is not int or invocation_num != 0:
        return None
    conversation_id = permanent_session_key(payload.get("conversationId"))
    if conversation_id is None:
        return None
    root_id = payload.get("rootConversationId")
    if isinstance(root_id, str) and root_id.strip() and root_id.strip().lower() != conversation_id.lower():
        return None

    has_last_user_input = "lastUserInput" in payload
    raw_last_input = payload.get("lastUserInput")
    non_empty_last_input = isinstance(raw_last_input, str) and bool(raw_last_input.strip())

    raw_initial = payload.get("initialNumSteps")
    initial_num_steps = raw_initial if type(raw_initial) is int and raw_initial >= 0 else None
    prior_steps = initial_num_steps is not None and initial_num_steps > 2

    raw_transcript = payload.get("transcriptPath")
    if raw_transcript is None or (isinstance(raw_transcript, str) and not raw_transcript.strip()):
        # Legacy / minimal payloads without transcriptPath: reject only when lastUserInput is explicitly empty.
        if has_last_user_input and not non_empty_last_input:
            return None
        if _is_background_automation_turn(conversation_id, payload):
            return None
        return conversation_id, prior_steps
    if not isinstance(raw_transcript, str):
        return None

    transcript_path = Path(raw_transcript.strip()).expanduser()
    delays: tuple[float, ...] = (0.0, *flush_retry_delays)
    status = "stale_or_missing"
    saw_model = False
    for delay in delays:
        if delay > 0:
            time.sleep(delay)
        status, saw_model = _inspect_transcript_turn_trigger(transcript_path, initial_num_steps)
        if status == "user":
            if _is_background_automation_turn(conversation_id, payload):
                return None
            return conversation_id, saw_model
        if status == "non_user":
            return None

    # Transcript not yet flushed on Turn 0: allow only when there is no prior model turn and non-empty user input.
    if not saw_model and non_empty_last_input and not prior_steps:
        if _is_background_automation_turn(conversation_id, payload):
            return None
        return conversation_id, False
    # Fail closed on subsequent turns so background reactive wakeups cannot hijack the sidebar.
    return None


def extract_user_invocation_session_key(
    payload: Any,
    *,
    flush_retry_delays: tuple[float, ...] = _DEFAULT_FLUSH_RETRY_DELAYS,
) -> str | None:
    turn = inspect_user_invocation(payload, flush_retry_delays=flush_retry_delays)
    return turn[0] if turn else None


def _normalize_event(raw: Any, timestamp: str) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    seq = raw.get("seq")
    key = permanent_session_key(raw.get("session_key"))
    at = raw.get(timestamp)
    if type(seq) is not int or seq <= 0 or key is None:
        return None
    if type(at) not in (int, float) or not 0 < at < math.inf:
        return None
    return {"seq": seq, "session_key": key, timestamp: int(at)}


def normalize_sidebar_activation(raw: Any) -> dict[str, Any] | None:
    event = _normalize_event(raw, "at")
    if event is None or not isinstance(raw.get("codex_enabled"), bool):
        return None
    return {**event, "codex_enabled": raw["codex_enabled"]}


def normalize_sidebar_sync(raw: Any) -> dict[str, Any] | None:
    return _normalize_event(raw, "at")


def normalize_sidebar_invocation(raw: Any) -> dict[str, Any] | None:
    return _normalize_event(raw, "started_at_ms")


def _matches_codex_server(name: str, server: dict[str, Any]) -> bool:
    args = server.get("args")
    return name.lower() in _KNOWN_SERVER_NAMES or isinstance(args, list) and any(
        isinstance(arg, str) and arg.strip().strip("\"'").replace("\\", "/").rsplit("/", 1)[-1].lower() == "run_server.py"
        for arg in args
    )


def _configured_telemetry_path(config: Path) -> Path | None:
    try:
        data = json.loads(config.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return None
    for name, server in servers.items():
        if not isinstance(server, dict) or server.get("disabled") is True or server.get("enabled") is False:
            continue
        env = server.get("env")
        if not isinstance(env, dict) or not _matches_codex_server(name, server):
            continue
        value = env.get("CODEX_TELEMETRY_FILE")
        if not isinstance(value, str) or not value.strip():
            continue
        expanded = os.path.expanduser(os.path.expandvars(value.strip()))
        if not expanded.strip() or _UNEXPANDED_VAR.search(expanded):
            continue
        try:
            return (config.parent / expanded).resolve()
        except (OSError, ValueError, RuntimeError):
            continue
    return None


def resolve_sidebar_state_path(
    explicit_state_file: str | Path | None = None, *, config_paths: Iterable[str | Path] | None = None,
) -> Path:
    explicit = explicit_state_file or os.environ.get("CODEX_SIDEBAR_STATE_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    telemetry = os.environ.get("CODEX_TELEMETRY_FILE", "").strip()
    if telemetry:
        return Path(telemetry).expanduser().resolve().parent / _STATE_FILE
    if config_paths is None:
        config_paths = [Path.home() / ".gemini" / "config" / "mcp_config.json"]
    for config in config_paths:
        configured = _configured_telemetry_path(Path(config).expanduser())
        if configured is not None:
            return configured.parent / _STATE_FILE
    return (Path.home() / ".gemini" / "config" / _STATE_FILE).resolve()


def resolve_prefs_path(
    state_path: Path, *, explicit_state_file: str | Path | None = None,
    explicit_prefs_file: str | Path | None = None,
    config_paths: Iterable[str | Path] | None = None,
) -> Path:
    if explicit_prefs_file:
        return Path(explicit_prefs_file).expanduser().resolve()
    telemetry = os.environ.get("CODEX_TELEMETRY_FILE", "").strip()
    if telemetry:
        return Path(telemetry).expanduser().resolve().parent / _PREFS_FILE
    if explicit_state_file:
        return Path(explicit_state_file).expanduser().resolve().with_name(_PREFS_FILE)
    if config_paths is None:
        config_paths = [Path.home() / ".gemini" / "config" / "mcp_config.json"]
    for config in config_paths:
        configured = _configured_telemetry_path(Path(config).expanduser())
        if configured is not None:
            return configured.parent / _PREFS_FILE
    return (Path.home() / ".gemini" / "config" / _PREFS_FILE).resolve()


@contextmanager
def locked_state_file(path: Path, *, timeout_sec: float = 2.0) -> Iterator[None]:
    from .prefs import _timed_interprocess_lock

    path = path.resolve()
    lock_path = path.with_name(path.name + ".lock")
    local = _PATH_LOCKS.setdefault(path, threading.RLock())
    with _timed_interprocess_lock(lock_path, local, timeout_sec):
        yield


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def read_sidebar_state(path: Path) -> dict[str, Any] | None:
    """Only a missing file represents new state. Never replace an unreadable file."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_json_constant)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        return None
    version = state.get("schema_version") if isinstance(state, dict) else None
    return state if type(version) is int and version == 1 else None


def _write_atomic(path: Path, state: dict[str, Any]) -> None:
    from .fs_utils import atomic_write_json

    atomic_write_json(path, state, indent=2, ensure_ascii=False, allow_nan=False, trailing_newline=True, fsync=True)


def _encode_json_line(value: Any, *, sort_keys: bool = False) -> str:
    return (
        json.dumps(value, sort_keys=sort_keys, ensure_ascii=False)
        .replace("\u0085", "\\u0085")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _compact_accounts_for_fingerprint(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        out.append({
            "id": item.get("id"),
            "enabled": bool(item.get("enabled", True)),
            "priority": item.get("priority"),
            "auto_rotate": bool(item.get("auto_rotate", True)),
        })
    return out


def resolve_profiles_dir(
    prefs_path: Path,
    *,
    explicit_profiles_dir: str | Path | None = None,
) -> Path:
    if explicit_profiles_dir is not None and str(explicit_profiles_dir).strip():
        return Path(explicit_profiles_dir).expanduser().resolve()
    env_dir = os.environ.get("CODEX_PROFILES_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return prefs_path.parent / "profiles"


def _build_agy_model_mismatch_hint(
    payload: dict[str, Any],
    *,
    default_profile: str,
    profile_model_overrides: dict[str, Any] | None,
    prefs_path: Path,
    profiles_dir: str | Path | None = None,
) -> tuple[str, str] | None:
    """Return (dedup_key, user_markdown) when active explicit profile recommends another AGY model family."""
    if not default_profile or default_profile in ("auto", "none"):
        return None
    raw_current = payload.get("modelName")
    if not isinstance(raw_current, str) or not raw_current.strip():
        return None
    from .profiles import classify_agy_model_family, resolve_profile_agy_recommendation

    current_family = classify_agy_model_family(raw_current)
    if current_family is None:
        return None
    rec = resolve_profile_agy_recommendation(
        default_profile,
        profile_model_overrides,
        user_dir=resolve_profiles_dir(prefs_path, explicit_profiles_dir=profiles_dir),
    )
    if rec is None:
        return None
    rec_model = rec["agy_model"]
    rec_family = classify_agy_model_family(rec_model)
    if rec_family is None or rec_family == current_family:
        return None

    cur_display = raw_current.strip()
    prof_label = rec["name_zh"] or rec["name"]
    sub_model = rec.get("subagent_model") or ""
    if sub_model:
        md = (
            f"💡 当前主对话模型为 `{cur_display}`，画像「{prof_label}」推荐 **`{rec_model}`**。"
            f"可保持当前主对话总控（未显式指定模型的子代理将自动切至 `{sub_model}`），或按需切换顶部模型。"
        )
    else:
        md = (
            f"💡 当前主对话模型为 `{cur_display}`，画像「{prof_label}」推荐 **`{rec_model}`**，"
            "可按需在顶部切换模型。"
        )
    return f"{default_profile}|{rec_model}|{current_family}", md


def build_hook_session_sync_payload(
    payload: dict[str, Any], *, conversation_id: str, has_prior_model_turn: bool,
    state_path: Path, prefs_path: Path, profiles_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Emit effective preferences (and zero-token AGY model mismatch hint) when needed."""
    from .prefs import read_prefs

    try:
        if not prefs_path.is_file():
            return {}
        prefs = read_prefs(prefs_path, session_key=conversation_id, timeout_sec=0.35)
        enabled = prefs["codex_enabled"]
        scope = "session" if "codex_enabled" in prefs["session_override_keys"] else "global"
        snapshot: dict[str, Any] = {"codex_enabled": enabled}
        agy_hint: tuple[str, str] | None = None
        if enabled:
            # read_prefs already validates stage names and overlays sparse session policies.
            snapshot.update(
                scope=scope,
                execution_engine=prefs["execution_engine"],
                stage_bindings=prefs["stage_bindings"],
                mode=prefs["mode"],
                auto_primary_model=prefs["auto_primary_model"],
                auto_review_model=prefs["auto_review_model"],
                auto_effort_by_stage=prefs["auto_effort_by_stage"],
                manual_model=prefs["manual_model"],
                manual_reasoning_effort=prefs["manual_reasoning_effort"],
                profile_model_overrides=prefs["profile_model_overrides"],
                block_high_cost_models=prefs["block_high_cost_models"],
                codex_account_id=prefs.get("codex_account_id"),
                codex_accounts=_compact_accounts_for_fingerprint(prefs.get("codex_accounts")),
                handback_wrapup_owner=prefs["handback_wrapup_owner"],
                codex_wrapup_reserve_percent=prefs["codex_wrapup_reserve_percent"],
                quota_guard_5h_min_remaining_percent=prefs["quota_guard_5h_min_remaining_percent"],
                default_profile=prefs["default_profile"],
                collaboration_intensity=prefs["collaboration_intensity"],
                default_autonomy=prefs["default_autonomy"],
                quota_elasticity=prefs["quota_elasticity"],
                quota_exhausted_behavior=prefs["quota_exhausted_behavior"],
                orchestration_note=prefs["orchestration_note"].strip(),
            )
            agy_hint = _build_agy_model_mismatch_hint(
                payload,
                default_profile=prefs["default_profile"],
                profile_model_overrides=prefs["profile_model_overrides"],
                prefs_path=prefs_path,
                profiles_dir=profiles_dir,
            )
        fp = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
        agy_hint_key = agy_hint[0] if agy_hint else None
        agy_hint_md = agy_hint[1] if agy_hint else None
        dedup_path = state_path.with_name("codex-mcp-hook-state.json")
        with locked_state_file(dedup_path, timeout_sec=0.35):
            state = read_sidebar_state(dedup_path)
            if state is None:
                return {}
            raw_entries = state.get("entries")
            if raw_entries is None:
                entries: dict[str, Any] = {}
            elif isinstance(raw_entries, dict):
                entries = dict(raw_entries)
            else:
                return {}
            raw_prev = entries.get(conversation_id)
            previous = raw_prev if isinstance(raw_prev, dict) else {}
            prev_fp = previous.get("fingerprint")
            raw_hint_keys = previous.get("agy_hint_keys")
            prev_hint_keys = (
                [k for k in raw_hint_keys if isinstance(k, str) and k]
                if isinstance(raw_hint_keys, list)
                else []
            )
            needs_prefs_sync = prev_fp != fp
            needs_agy_hint = agy_hint_key is not None and agy_hint_key not in prev_hint_keys
            if not needs_prefs_sync and not needs_agy_hint:
                return {}

            new_entry: dict[str, Any] = {
                "fingerprint": fp,
                "codex_enabled": enabled,
                "at": int(time.time()),
            }
            if needs_agy_hint:
                new_hint_keys = (prev_hint_keys + [agy_hint_key])[-16:]
                new_entry["agy_hint_keys"] = new_hint_keys
            elif prev_hint_keys:
                new_entry["agy_hint_keys"] = prev_hint_keys[-16:]
            entries[conversation_id] = new_entry
            if len(entries) > 200:
                valid_items = [
                    (k, v) for k, v in entries.items()
                    if isinstance(v, dict) and type(v.get("at")) is int
                ]
                entries = dict(sorted(valid_items, key=lambda item: item[1]["at"])[-200:])
            _write_atomic(dedup_path, {"schema_version": 1, "entries": entries})
            emit_prefs = needs_prefs_sync and not (prev_fp is None and not enabled and not has_prior_model_turn)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return {}

    inject_steps: list[dict[str, Any]] = []
    if emit_prefs:
        lines = [
            f"[Codex Session Config | source=hook | session_key={conversation_id} | "
            f"codex_enabled={str(enabled).lower()} | scope={scope}]"
        ]
        if enabled:
            elasticity = snapshot["quota_elasticity"]
            summary_parts = [
                f"engine={snapshot['execution_engine']}",
                f"mode={snapshot['mode']}",
                f"profile={snapshot['default_profile']}",
                f"intensity={snapshot['collaboration_intensity']}",
                f"autonomy={snapshot['default_autonomy']}",
                f"elasticity={str(elasticity['enabled']).lower()}:{elasticity['mode']}",
                f"exhausted={snapshot['quota_exhausted_behavior']}",
            ]
            if snapshot["mode"] == "manual":
                summary_parts.append(
                    f"manual_model_json={_encode_json_line(snapshot['manual_model'] or 'default')} "
                    f"manual_effort={snapshot['manual_reasoning_effort']}"
                )
            lines.append(" ".join(summary_parts))
            if snapshot["stage_bindings"]:
                lines.append("stage_bindings=" + _encode_json_line(snapshot["stage_bindings"], sort_keys=True))
            if snapshot["profile_model_overrides"]:
                lines.append(
                    "profile_model_overrides="
                    + _encode_json_line(snapshot["profile_model_overrides"], sort_keys=True)
                )
            if snapshot["orchestration_note"]:
                lines.append("orchestration_note_json=" + _encode_json_line(snapshot["orchestration_note"]))
        lines.append(
            "If this turn also attaches a manual [Codex Session Config | session_key=conv-...] pill, "
            f'adopt it via agy-codex-open-status(session_key="{conversation_id}", adopt_session_key="<conv-...>") '
            "and honor the returned effective preferences instead."
        )
        inject_steps.append({"systemMessage": {"systemMessage": "\n".join(lines)}})

    if needs_agy_hint and agy_hint_md:
        inject_steps.append({"systemMessage": {"systemMessage": "", "metadata": {"user_markdown": agy_hint_md}}})

    if not inject_steps:
        return {}
    return {"injectSteps": inject_steps}


def _record(
    path: Path, session_key: str, *, timeout_sec: float,
    event_name: str | None = None, codex_enabled: bool | None = None, started_at_ms: int | None = None,
) -> dict[str, Any] | None:
    key = permanent_session_key(session_key)
    if key is None:
        return None
    try:
        with locked_state_file(path, timeout_sec=timeout_sec):
            state = read_sidebar_state(path)
            if state is None:
                return None
            state["schema_version"] = 1
            if event_name != "last_invocation":
                state.update(last_bound_session_key=key, last_bound_at=int(time.time()))
            if event_name is not None:
                previous = state.get(event_name)
                seq = previous.get("seq") if isinstance(previous, dict) else None
                event = {"seq": seq + 1 if type(seq) is int and seq > 0 else 1, "session_key": key}
                if event_name == "last_invocation":
                    event["started_at_ms"] = started_at_ms
                else:
                    event["at"] = state["last_bound_at"]
                    if event_name == "last_activation":
                        event["codex_enabled"] = bool(codex_enabled)
                state[event_name] = event
            _write_atomic(path, state)
            return state
    except (OSError, ValueError, RecursionError):
        # Sidebar persistence is best effort, including lock timeouts.
        return None


def record_last_bound_session(path: Path, session_key: str, *, timeout_sec: float = 2.0) -> bool:
    return _record(path, session_key, timeout_sec=timeout_sec) is not None


def record_sidebar_activation(
    path: Path, session_key: str, codex_enabled: bool, *, timeout_sec: float = 2.0,
) -> dict[str, Any] | None:
    state = _record(path, session_key, timeout_sec=timeout_sec, event_name="last_activation", codex_enabled=codex_enabled)
    return state and state["last_activation"]


def record_sidebar_sync(path: Path, session_key: str, *, timeout_sec: float = 2.0) -> dict[str, Any] | None:
    state = _record(path, session_key, timeout_sec=timeout_sec, event_name="last_sync")
    return state and state["last_sync"]


def record_sidebar_invocation(
    path: Path, session_key: str, *, started_at_ms: int | None = None, timeout_sec: float = 0.35,
) -> dict[str, Any] | None:
    if started_at_ms is None:
        started_at_ms = int(time.time() * 1000)
    if type(started_at_ms) is not int or started_at_ms <= 0:
        return None
    state = _record(path, session_key, timeout_sec=timeout_sec, event_name="last_invocation", started_at_ms=started_at_ms)
    return state and state["last_invocation"]


def get_last_sidebar_activation(path: Path) -> dict[str, Any] | None:
    return normalize_sidebar_activation((read_sidebar_state(path) or {}).get("last_activation"))


def get_last_sidebar_sync(path: Path) -> dict[str, Any] | None:
    return normalize_sidebar_sync((read_sidebar_state(path) or {}).get("last_sync"))


def get_last_sidebar_invocation(path: Path) -> dict[str, Any] | None:
    return normalize_sidebar_invocation((read_sidebar_state(path) or {}).get("last_invocation"))


def get_last_bound_session(path: Path) -> str | None:
    return permanent_session_key((read_sidebar_state(path) or {}).get("last_bound_session_key"))
