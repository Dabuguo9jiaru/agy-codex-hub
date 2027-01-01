"""Defaults, validation and atomic storage for Codex MCP user preferences (Schema v4)."""

from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
import errno
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import Any

from codex_mcp.fs_utils import atomic_write_json, derive_temp_lock_path, interprocess_lock


DEFAULT_PRIMARY_MODEL = "gpt-6.2-sol"
EXECUTION_ENGINES = ("codex", "pi")
BUILTIN_EXECUTION_ENGINES = ("codex", "pi", "claude-code", "gemini-cli", "opencode")
COLLABORATION_INTENSITIES = ("light", "standard", "strict")
AUTONOMY_LEVELS = ("autopilot", "checkpoint", "copilot")
ELASTICITY_MODES = ("balanced", "conservative", "aggressive")
_PROFILE_PREF_PATTERN = re.compile(r"^(?:auto|[a-z0-9][a-z0-9_-]{1,47})$")
_PROFILE_OVERRIDE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,47}$")
_CODEX_ACCOUNT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
SESSION_ONLY_PREF_FIELDS = frozenset({"codex_account_id"})

DEFAULT_PREFS = {
    "schema_version": 4,
    "codex_enabled": False,
    "execution_engine": "codex",
    "stage_bindings": {},
    "default_profile": "auto",
    "collaboration_intensity": "standard",
    "default_autonomy": "checkpoint",
    "quota_elasticity": {
        "enabled": False,
        "mode": "balanced",
    },
    "profile_model_overrides": {},
    "mode": "auto",
    "manual_model": DEFAULT_PRIMARY_MODEL,
    "manual_reasoning_effort": "medium",
    "auto_primary_model": DEFAULT_PRIMARY_MODEL,
    "auto_review_model": "",
    "auto_effort_by_stage": {"plan": "medium", "execute": "high", "review": "medium"},
    "block_high_cost_models": False,
    "auto_check_update": True,
    "dismissed_update_version": "",
    "sidebar_default_view": "all",
    "sidebar_engine_visibility": {"mode": "all", "ids": []},
    "quota_guard_5h_min_remaining_percent": 5,
    "quota_exhausted_behavior": "auto_handback",
    "handback_wrapup_owner": "antigravity",
    "codex_wrapup_reserve_percent": 3,
    "tibo_monitor_enabled": True,
    "slim_codex_runtime": True,
    "account_rotation_enabled": True,
    "account_proactive_earliest_reset": False,
    "codex_accounts": [],
    "daily_warmup": {
        "enabled": False,
        "times": ["08:00"],
        "account_scope": "all",
        "account_ids": [],
        "relay_enabled": True,
        "relay_threshold_percent": 50,
    },
    "orchestration_note": "",
    "reset_credit_policy": {
        "allow_model_auto_use": False,
        "allow_background_auto_use": False,
        "min_5h_remaining_percent": 10,
        "min_weekly_remaining_percent": 20,
        "max_hours_to_weekly_reset": 24,
        "min_reset_credits_reserve": 0,
        "scenarios": [],
    },
    "session_overrides": {},
}
SESSION_PREF_FIELDS = {
    "codex_enabled",
    "execution_engine",
    "stage_bindings",
    "default_profile",
    "collaboration_intensity",
    "default_autonomy",
    "quota_elasticity",
    "profile_model_overrides",
    "mode",
    "manual_model",
    "manual_reasoning_effort",
    "auto_primary_model",
    "auto_review_model",
    "auto_effort_by_stage",
    "block_high_cost_models",
    "orchestration_note",
    "quota_exhausted_behavior",
    "handback_wrapup_owner",
    "codex_wrapup_reserve_percent",
}
ACCOUNT_PREF_FIELDS = {
    "reset_credit_policy",
    "auto_check_update",
    "dismissed_update_version",
    "sidebar_default_view",
    "sidebar_engine_visibility",
    "quota_guard_5h_min_remaining_percent",
    "tibo_monitor_enabled",
    "slim_codex_runtime",
    "account_rotation_enabled",
    "account_proactive_earliest_reset",
    "codex_accounts",
    "daily_warmup",
}
_SESSION_KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{2,63}")
_MAX_SESSION_OVERRIDES = 4096

REASONING_EFFORTS = ("low", "medium", "high", "xhigh", "max", "ultra", "persistent")
_EFFORT_SCHEMA = {"type": "string", "enum": list(REASONING_EFFORTS)}
_PERCENT_SCHEMA = {"type": "number", "minimum": 0, "maximum": 100}
RESET_CREDIT_CONDITION_METRICS = (
    "primary_remaining_percent",
    "secondary_remaining_percent",
    "hours_to_5h_reset",
    "hours_to_weekly_reset",
    "reset_credits_available",
    "ordinary_usage_blocked",
)
RESET_CREDIT_CONDITION_OPS = ("lte", "lt", "gte", "gt", "eq")
_PRIORITY_SCHEMA = {"type": "integer", "minimum": 1, "maximum": 99}
_RESET_CREDIT_CONDITION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["metric", "op", "value"],
    "properties": {
        "metric": {"type": "string", "enum": list(RESET_CREDIT_CONDITION_METRICS)},
        "op": {"type": "string", "enum": list(RESET_CREDIT_CONDITION_OPS)},
        "value": {"type": "number", "minimum": 0, "maximum": 1000},
        "priority": _PRIORITY_SCHEMA,
    },
}
_RESET_CREDIT_SCENARIO_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["conditions"],
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "enabled": {"type": "boolean"},
        "priority": _PRIORITY_SCHEMA,
        "conditions": {
            "type": "array",
            "maxItems": 8,
            "items": _RESET_CREDIT_CONDITION_SCHEMA,
        },
    },
}
_CODEX_ACCOUNT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "label"],
    "properties": {
        "id": {"type": "string"},
        "label": {"type": "string"},
        "codex_home": {"type": "string"},
        "enabled": {"type": "boolean"},
        "auto_switch_enabled": {"type": "boolean"},
        "priority": _PRIORITY_SCHEMA,
    },
}
_QUOTA_ELASTICITY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "enabled": {"type": "boolean"},
        "mode": {"type": "string", "enum": list(ELASTICITY_MODES)},
    },
}
_PROFILE_MODEL_OVERRIDE_ENTRY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "design_agy_model": {"type": "string"},
        "design_codex_model": {"type": "string"},
        "design_codex_effort": {"type": "string", "enum": ["", *REASONING_EFFORTS]},
        "execute_codex_model": {"type": "string"},
        "execute_codex_effort": {"type": "string", "enum": ["", *REASONING_EFFORTS]},
        "review_agy_model": {"type": "string"},
        "review_codex_model": {"type": "string"},
        "review_codex_effort": {"type": "string", "enum": ["", *REASONING_EFFORTS]},
    },
}
_SIDEBAR_ENGINE_VISIBILITY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "mode": {"type": "string", "enum": ["all", "selected"]},
        "ids": {
            "type": "array", "maxItems": 64,
            "items": {"type": "string", "pattern": r"^[a-z0-9][a-z0-9_-]{0,47}$"},
        },
    },
}
_STAGE_BINDING_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "engine_id": {"type": "string", "pattern": r"^(?:[a-z0-9][a-z0-9_-]{0,47})?$"},
        "model": {"type": "string", "maxLength": 160, "pattern": r"^[^\x00]*$"},
        "reasoning_effort": {"type": "string", "enum": ["", *REASONING_EFFORTS]},
    },
}
_STAGE_BINDINGS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        stage: {"anyOf": [_STAGE_BINDING_SCHEMA, {"type": "null"}]}
        for stage in ("plan", "execute", "review")
    },
}
_PROFILE_MODEL_OVERRIDES_SCHEMA = {
    "type": "object",
    "additionalProperties": True,
}
PREFS_UPDATE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "codex_enabled": {"type": "boolean"},
        "execution_engine": {"type": "string", "pattern": r"^[a-z0-9][a-z0-9_-]{0,47}$"},
        "stage_bindings": _STAGE_BINDINGS_SCHEMA,
        "default_profile": {"type": "string", "pattern": r"^(?:auto|none|[a-z0-9][a-z0-9_-]{1,47})$"},
        "collaboration_intensity": {"type": "string", "enum": list(COLLABORATION_INTENSITIES)},
        "default_autonomy": {"type": "string", "enum": list(AUTONOMY_LEVELS)},
        "quota_elasticity": _QUOTA_ELASTICITY_SCHEMA,
        "profile_model_overrides": _PROFILE_MODEL_OVERRIDES_SCHEMA,
        "mode": {"type": "string", "enum": ["auto", "manual"]},
        "manual_model": {"type": "string"},
        "manual_reasoning_effort": _EFFORT_SCHEMA,
        "auto_primary_model": {"type": "string"},
        "auto_review_model": {"type": "string"},
        "auto_effort_by_stage": {
            "type": "object",
            "additionalProperties": False,
            "properties": {stage: _EFFORT_SCHEMA for stage in DEFAULT_PREFS["auto_effort_by_stage"]},
        },
        "block_high_cost_models": {"type": "boolean"},
        "auto_check_update": {"type": "boolean"},
        "dismissed_update_version": {"type": "string", "maxLength": 64},
        "sidebar_default_view": {"type": "string", "enum": ["all", "session"]},
        "sidebar_engine_visibility": _SIDEBAR_ENGINE_VISIBILITY_SCHEMA,
        "quota_guard_5h_min_remaining_percent": {"type": "number", "minimum": 0, "maximum": 50},
        "quota_exhausted_behavior": {"type": "string", "enum": ["auto_handback", "wait_for_reset", "ask_user"]},
        "handback_wrapup_owner": {"type": "string", "enum": ["antigravity", "codex"]},
        "codex_wrapup_reserve_percent": {"type": "number", "minimum": 0, "maximum": 20},
        "tibo_monitor_enabled": {"type": "boolean"},
        "slim_codex_runtime": {"type": "boolean"},
        "account_rotation_enabled": {"type": "boolean"},
        "account_proactive_earliest_reset": {"type": "boolean"},
        "codex_accounts": {
            "type": "array",
            "maxItems": 16,
            "items": _CODEX_ACCOUNT_SCHEMA,
        },
        "daily_warmup": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "enabled": {"type": "boolean"},
                "times": {
                    "type": "array",
                    "maxItems": 6,
                    "items": {"type": "string"},
                },
                "account_scope": {"type": "string", "enum": ["all", "selected", "active_only"]},
                "relay_enabled": {"type": "boolean", "default": True},
                "relay_threshold_percent": {"type": "integer", "minimum": 15, "maximum": 85, "default": 50},
                "account_ids": {
                    "type": "array",
                    "maxItems": 32,
                    "items": {"type": "string"},
                },
            },
        },
        "orchestration_note": {"type": "string"},
        "reset_credit_policy": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "allow_model_auto_use": {"type": "boolean"},
                "allow_background_auto_use": {"type": "boolean"},
                "min_5h_remaining_percent": _PERCENT_SCHEMA,
                "min_weekly_remaining_percent": _PERCENT_SCHEMA,
                "max_hours_to_weekly_reset": {"type": "number", "minimum": 0},
                "min_reset_credits_reserve": {"type": "integer", "minimum": 0},
                "scenarios": {
                    "type": "array",
                    "maxItems": 12,
                    "items": _RESET_CREDIT_SCENARIO_SCHEMA,
                },
            },
        },
    },
}
_SESSION_PREFS_SCHEMA = {
    **PREFS_UPDATE_SCHEMA,
    "properties": {
        **{
            key: value for key, value in PREFS_UPDATE_SCHEMA["properties"].items()
            if key in SESSION_PREF_FIELDS
        },
        "codex_account_id": {"type": ["string", "null"]},
    },
}
_LEGACY_STRATEGY_SCHEMA = {"type": "string", "enum": ["balanced", "codex_first"]}
_LEGACY_PROJECT_PREFS_SCHEMA = {
    **_SESSION_PREFS_SCHEMA,
    "properties": {
        **{
            key: value for key, value in _SESSION_PREFS_SCHEMA["properties"].items()
            if key not in {"codex_enabled", "codex_account_id"}
        },
        "delegation_strategy": _LEGACY_STRATEGY_SCHEMA,
    },
}
_V1_PREFS_SCHEMA = {
    **PREFS_UPDATE_SCHEMA,
    "properties": {
        **{
            key: value for key, value in PREFS_UPDATE_SCHEMA["properties"].items()
            if key not in {
                "auto_effort_by_stage",
                "codex_enabled",
                "execution_engine",
                "stage_bindings",
                "default_profile",
                "collaboration_intensity",
                "default_autonomy",
                "quota_elasticity",
                "profile_model_overrides",
                "sidebar_default_view",
                "sidebar_engine_visibility",
                "dismissed_update_version",
                "quota_guard_5h_min_remaining_percent",
                "handback_wrapup_owner",
                "codex_wrapup_reserve_percent",
                "tibo_monitor_enabled",
                "slim_codex_runtime",
                "account_rotation_enabled",
                "account_proactive_earliest_reset",
                "codex_accounts",
                "daily_warmup",
            }
        },
        "delegation_strategy": _LEGACY_STRATEGY_SCHEMA,
        "auto_effort_by_tier": {
            "type": "object",
            "properties": {
                tier: _EFFORT_SCHEMA
                for tier in ("simple_task", "medium_task", "complex_task", "medium_review", "complex_review")
            },
        },
    },
}
_PREFS_LOCK = threading.Lock()
_SCHEMA_TYPES = {
    "string": (str,),
    "boolean": (bool,),
    "integer": (int,),
    "number": (int, float),
    "object": (dict,),
    "array": (list,),
}


def _merge_profile_model_overrides(current: Any, updates: Any, field: str) -> dict[str, dict[str, str]]:
    if not isinstance(updates, dict):
        raise ValueError(f"{field} must be of type object.")
    merged: dict[str, dict[str, str]] = deepcopy(current) if isinstance(current, dict) else {}
    if len(updates) > 32:
        raise ValueError(f"{field} supports at most 32 profile override entries.")
    for raw_pid, raw_entry in updates.items():
        if not isinstance(raw_pid, str) or not _PROFILE_OVERRIDE_ID_PATTERN.fullmatch(raw_pid.strip()):
            raise ValueError(f"{field} has invalid profile id: {raw_pid!r}.")
        pid = raw_pid.strip()
        if raw_entry is None or (isinstance(raw_entry, dict) and not raw_entry):
            merged.pop(pid, None)
            continue
        if not isinstance(raw_entry, dict):
            raise ValueError(f"{field}.{pid} must be of type object or null.")
        entry = dict(merged.get(pid) or {})
        validated = _merge(entry, raw_entry, _PROFILE_MODEL_OVERRIDE_ENTRY_SCHEMA, f"{field}.{pid}")
        cleaned = {
            k: v.strip()
            for k, v in validated.items()
            if isinstance(v, str) and v.strip()
        }
        if cleaned:
            merged[pid] = cleaned
        else:
            merged.pop(pid, None)
    if len(merged) > 32:
        raise ValueError(f"{field} supports at most 32 profile override entries.")
    return merged


def _merge(current: Any, updates: Any, schema: dict[str, Any], field: str) -> Any:
    if (
        schema is _PROFILE_MODEL_OVERRIDES_SCHEMA
        or field == "profile_model_overrides"
        or field.endswith(".profile_model_overrides")
    ):
        return _merge_profile_model_overrides(current, updates, field)
    kind = schema["type"]
    if type(updates) not in _SCHEMA_TYPES[kind]:
        raise ValueError(f"{field} must be of type {kind}.")
    if kind == "object":
        current = {} if current is None else current
        if schema is _STAGE_BINDINGS_SCHEMA and not updates:
            return {}
        properties = schema["properties"]
        for req in schema.get("required", ()):
            if req not in updates and req not in current:
                raise ValueError(f"{field}.{req} is required.")
        for key, value in updates.items():
            if key not in properties:
                raise ValueError(f"Unknown preference: {field}.{key}")
            if schema is _STAGE_BINDINGS_SCHEMA:
                if value is None:
                    current.pop(key, None)
                else:
                    current[key] = _merge({}, value, _STAGE_BINDING_SCHEMA, f"{field}.{key}")
                continue
            if key == "codex_account_id":
                if value is None:
                    current.pop(key, None)
                    continue
                if not isinstance(value, str):
                    raise ValueError(f"{field}.{key} must be of type string or null.")
                cleaned_acc = value.strip()
                if not cleaned_acc:
                    current.pop(key, None)
                    continue
                if cleaned_acc == "__next__" or not _CODEX_ACCOUNT_ID_PATTERN.fullmatch(cleaned_acc):
                    raise ValueError(f"{field}.{key} has invalid account id: {value!r}.")
                current[key] = cleaned_acc
                continue
            current[key] = _merge(current.get(key), value, properties[key], f"{field}.{key}")
            if schema is _SESSION_PREFS_SCHEMA and key == "stage_bindings" and not current[key]:
                del current[key]
        if schema is _SIDEBAR_ENGINE_VISIBILITY_SCHEMA:
            current.setdefault("mode", "all")
            current["ids"] = list(dict.fromkeys(current.get("ids", [])))
        return current
    if kind == "array":
        max_items = schema.get("maxItems")
        if max_items is not None and len(updates) > max_items:
            raise ValueError(f"{field} cannot contain more than {max_items} items.")
        item_schema = schema["items"]
        return [_merge(None, item, item_schema, f"{field}[{idx}]") for idx, item in enumerate(updates)]
    if "enum" in schema and updates not in schema["enum"]:
        raise ValueError(f"{field} must be one of {', '.join(schema['enum'])}.")
    if "pattern" in schema and not re.fullmatch(schema["pattern"], updates):
        raise ValueError(f"{field} does not match required format.")
    if "maxLength" in schema and len(updates) > schema["maxLength"]:
        raise ValueError(f"{field} exceeds maximum length {schema['maxLength']}.")
    if (
        (type(updates) is float and not math.isfinite(updates))
        or ("minimum" in schema and updates < schema["minimum"])
        or ("maximum" in schema and updates > schema["maximum"])
    ):
        raise ValueError(f"{field} is outside its allowed range.")
    return updates


def _migrate_legacy_strategy(doc: dict[str, Any], field: str, *, allow_delegation_strategy: bool = True) -> None:
    """Translate legacy `delegation_strategy` (v1-v3), `execution_bias`, and retired keys on read."""
    doc.pop("active_custom_mode", None)
    doc.pop("account_auto_resume_after_switch", None)
    if allow_delegation_strategy and "delegation_strategy" in doc:
        raw = doc.pop("delegation_strategy")
        if raw not in ("balanced", "codex_first"):
            raise ValueError(f"{field}.delegation_strategy must be one of balanced, codex_first.")
        if "collaboration_intensity" not in doc and "execution_bias" not in doc:
            doc["collaboration_intensity"] = "strict" if raw == "codex_first" else "standard"
    if "execution_bias" in doc:
        raw_bias = doc.pop("execution_bias")
        bias_to_intensity = {
            "agy_heavy": "light",
            "capability_native": "standard",
            "codex_heavy": "strict",
        }
        if raw_bias not in bias_to_intensity:
            raise ValueError(f"{field}.execution_bias must be one of {', '.join(bias_to_intensity)}.")
        if "collaboration_intensity" not in doc:
            doc["collaboration_intensity"] = bias_to_intensity[raw_bias]


def _resolve_project_directory(cwd: str) -> Path:
    if not isinstance(cwd, str) or not cwd.strip() or "\0" in cwd or not Path(cwd).is_absolute():
        raise ValueError("cwd must be a non-empty absolute directory path.")
    directory = Path(cwd).resolve()
    if directory.exists() and not directory.is_dir():
        raise ValueError(f"cwd must be a directory: {cwd}")
    return directory


def effective_codex_guard_threshold(
    prefs: dict[str, Any], *, include_wrapup_reserve: bool = True,
) -> tuple[float, float, float]:
    """Compute (effective_5h_threshold, base_5h_threshold, active_wrapup_reserve).

    When `handback_wrapup_owner == "antigravity"`, wrap-up requires 0% Codex quota
    reservation. When `handback_wrapup_owner == "codex"`, normal task dispatch stops
    at `base + reserve` so the reserved margin remains available for Codex wrap-up.
    """
    base = max(0.0, min(50.0, float(prefs.get("quota_guard_5h_min_remaining_percent", 5))))
    if base <= 0.0:
        return 0.0, 0.0, 0.0
    owner = prefs.get("handback_wrapup_owner")
    raw_reserve = max(0.0, min(20.0, float(prefs.get("codex_wrapup_reserve_percent", 3))))
    reserve = raw_reserve if (include_wrapup_reserve and owner == "codex") else 0.0
    effective = min(50.0, base + reserve)
    return effective, base, reserve


_git_root = None


def normalize_project_key(cwd: str) -> str:
    global _git_root
    if _git_root is None:
        from codex_mcp.git_audit import _git_root

    directory = _resolve_project_directory(cwd)
    root = _git_root(str(directory))
    if root:
        directory = Path(root).resolve()
    key = directory.as_posix()
    return key.lower() if os.name == "nt" else key


def validate_session_key(session_key: str) -> str:
    if not isinstance(session_key, str):
        raise ValueError("session_key must be a string.")
    key = session_key.strip()
    if not _SESSION_KEY_PATTERN.fullmatch(key):
        raise ValueError("session_key must match ^[A-Za-z0-9][A-Za-z0-9._:-]{2,63}$.")
    return key


@contextmanager
def _timed_interprocess_lock(lock_path: Path, thread_lock: Any, timeout_sec: float) -> Iterator[None]:
    """Share one deadline across thread and process contention for hook reads and writes."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_sec
    if not thread_lock.acquire(timeout=max(0.0, timeout_sec)):
        raise TimeoutError(f"Timed out locking {lock_path}")
    try:
        with lock_path.open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
            else:
                import fcntl
            while True:
                try:
                    if os.name == "nt":
                        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(f"Timed out locking {lock_path}") from exc
                    time.sleep(min(0.01, remaining))
            try:
                yield
            finally:
                if os.name == "nt":
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    finally:
        thread_lock.release()


@contextmanager
def _locked_prefs(path: Path, timeout_sec: float | None = None) -> Iterator[None]:
    # Both paths must use the same stable lock across replacements of the data file.
    prefix = "codex-mcp-prefs"
    if timeout_sec is None:
        lock = interprocess_lock(path, prefix=prefix, thread_lock=_PREFS_LOCK)
    else:
        lock = _timed_interprocess_lock(derive_temp_lock_path(path, prefix=prefix), _PREFS_LOCK, timeout_sec)
    with lock:
        yield


def _load_prefs(path: Path) -> dict[str, Any]:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return deepcopy(DEFAULT_PREFS)

    if not isinstance(saved, dict):
        raise ValueError("prefs must be of type object.")
    version = saved.pop("schema_version", 1)
    if type(version) is not int or version not in {1, 2, 3, 4}:
        raise ValueError(f"Unsupported prefs schema_version: {version!r}")
    if "auto_effort_by_tier" in saved and "auto_effort_by_stage" in saved:
        raise ValueError("prefs cannot mix auto_effort_by_tier and auto_effort_by_stage.")

    legacy_projects = None
    session_overrides = {}
    if version == 1:
        saved = _merge({}, saved, _V1_PREFS_SCHEMA, "prefs")
        _migrate_legacy_strategy(saved, "prefs")
        if "auto_effort_by_tier" in saved:
            tiers = saved.pop("auto_effort_by_tier")
            saved["auto_effort_by_stage"] = {
                "plan": tiers.get("medium_review") or "medium",
                "execute": tiers.get("complex_task") or tiers.get("medium_task") or tiers.get("simple_task") or "high",
                "review": tiers.get("complex_review") or tiers.get("medium_review") or "medium",
            }
    else:
        if version in {2, 3, 4}:
            _migrate_legacy_strategy(saved, "prefs", allow_delegation_strategy=version in {2, 3})
        if "project_overrides" in saved:
            legacy_projects = saved.pop("project_overrides")
            if not isinstance(legacy_projects, dict):
                raise ValueError("prefs.project_overrides must be of type object.")
            for key, patch in legacy_projects.items():
                patch_copy = deepcopy(patch) if isinstance(patch, dict) else patch
                if isinstance(patch_copy, dict):
                    _migrate_legacy_strategy(patch_copy, f"prefs.project_overrides[{key!r}]")
                _merge({}, patch_copy, _LEGACY_PROJECT_PREFS_SCHEMA, f"prefs.project_overrides[{key!r}]")
        if version in {3, 4}:
            session_overrides = saved.pop("session_overrides", {})
            if not isinstance(session_overrides, dict):
                raise ValueError("prefs.session_overrides must be of type object.")
        elif "codex_enabled" in saved:
            raise ValueError("Unknown preference: prefs.codex_enabled")
    prefs = _merge(deepcopy(DEFAULT_PREFS), saved, PREFS_UPDATE_SCHEMA, "prefs")
    prefs["schema_version"] = 4
    if legacy_projects is not None:
        prefs["project_overrides"] = legacy_projects
    overrides = prefs["session_overrides"]
    for raw_key, raw_patch in session_overrides.items():
        key = validate_session_key(raw_key)
        if key in overrides:
            raise ValueError(f"Duplicate session_key in prefs.session_overrides: {key!r}.")
        if not isinstance(raw_patch, dict):
            raise ValueError(f"prefs.session_overrides[{key!r}] must be of type object.")
        patch = deepcopy(raw_patch)
        if version in {3, 4}:
            _migrate_legacy_strategy(
                patch,
                f"prefs.session_overrides[{key!r}]",
                allow_delegation_strategy=version == 3,
            )
        if version == 3:
            patch.setdefault("quota_exhausted_behavior", DEFAULT_PREFS["quota_exhausted_behavior"])
        overrides[key] = _merge({}, patch, _SESSION_PREFS_SCHEMA, f"prefs.session_overrides[{key!r}]")
    return prefs


def _session_snapshot(prefs: dict[str, Any]) -> dict[str, Any]:
    return deepcopy({key: value for key, value in prefs.items() if key in SESSION_PREF_FIELDS})


_LEGACY_SNAPSHOT_CORE_FIELDS = SESSION_PREF_FIELDS - {"profile_model_overrides", "execution_engine", "stage_bindings"}


def _thaw_snapshot(override: dict[str, Any], prefs: dict[str, Any]) -> None:
    if not _LEGACY_SNAPSHOT_CORE_FIELDS.issubset(override):
        return
    for key in list(override):
        if key == "codex_enabled" or key not in SESSION_PREF_FIELDS:
            continue
        value = override[key]
        if key in ("auto_effort_by_stage", "quota_elasticity", "stage_bindings") and isinstance(value, dict):
            base_map = prefs.get(key) if isinstance(prefs.get(key), dict) else {}
            cleaned = {k: v for k, v in value.items() if v != base_map.get(k)}
            if cleaned:
                override[key] = cleaned
            else:
                del override[key]
        elif key == "profile_model_overrides" and isinstance(value, dict):
            base_profiles = prefs.get(key) if isinstance(prefs.get(key), dict) else {}
            cleaned_profiles: dict[str, dict[str, str]] = {}
            for pid, entry in value.items():
                if not isinstance(entry, dict):
                    continue
                base_entry = base_profiles.get(pid) if isinstance(base_profiles.get(pid), dict) else {}
                diff_entry = {fk: fv for fk, fv in entry.items() if fv != base_entry.get(fk)}
                if diff_entry:
                    cleaned_profiles[pid] = diff_entry
            if cleaned_profiles:
                override[key] = cleaned_profiles
            else:
                del override[key]
        elif value == prefs[key]:
            del override[key]


def _overlay_session(base: dict[str, Any], patch: dict[str, Any], *, enforce_limit: bool = False) -> None:
    for key, value in patch.items():
        if key == "profile_model_overrides":
            profiles = base.get(key, {})
            merged_keys = list(value | profiles)
            if enforce_limit and len(merged_keys) > 32:
                raise ValueError("profile_model_overrides supports at most 32 profile override entries.")
            # Reserve slots for explicit session profiles before filling from defaults.
            base[key] = {
                pid: {**profiles.get(pid, {}), **value.get(pid, {})}
                for pid in merged_keys[:32]
            }
        elif key in ("auto_effort_by_stage", "quota_elasticity", "stage_bindings"):
            base.setdefault(key, {}).update(value)
        else:
            base[key] = value


def _effective_prefs(prefs: dict[str, Any], session_key: str | None) -> dict[str, Any]:
    overrides = prefs["session_overrides"]
    override = overrides.get(session_key)
    effective_session = _session_snapshot(prefs)
    if override is not None:
        if (
            "execution_engine" in override
            and override["execution_engine"] != prefs["execution_engine"]
        ):
            effective_session["stage_bindings"] = {
                stg: entry
                for stg, entry in effective_session.get("stage_bindings", {}).items()
                if isinstance(entry, dict) and entry.get("engine_id")
            }
        _overlay_session(effective_session, override)
    return {
        **effective_session,
        **deepcopy({key: prefs[key] for key in ACCOUNT_PREF_FIELDS}),
        "global_codex_enabled": bool(prefs["codex_enabled"]),
        "global_quota_exhausted_behavior": prefs["quota_exhausted_behavior"],
        "prefs_scope": "session" if override is not None else "global",
        "session_key": session_key,
        "has_session_override": override is not None,
        "session_override_keys": sorted(override) if override is not None else [],
        "has_policy_override": override is not None and any(
            k not in {"codex_enabled", "codex_account_id"} for k in override
        ),
        "session_override_count": len(overrides),
    }


def read_prefs(
    path: Path, *, session_key: str | None = None, timeout_sec: float | None = None,
) -> dict[str, Any]:
    key = validate_session_key(session_key) if session_key is not None else None
    try:
        path.stat()
    except FileNotFoundError:
        return _effective_prefs(DEFAULT_PREFS, key)
    with _locked_prefs(path, timeout_sec=timeout_sec):
        return _effective_prefs(_load_prefs(path), key)


def _write_prefs_atomic(path: Path, prefs: dict[str, Any]) -> None:
    atomic_write_json(path, prefs, indent=2, ensure_ascii=False, trailing_newline=True, fsync=True)


def count_pinned_sessions_by_account(path: Path) -> dict[str, int]:
    """Count how many conversations pin each Codex account id without mutating prefs."""
    try:
        path.stat()
    except FileNotFoundError:
        return {}
    counts: dict[str, int] = {}
    with _locked_prefs(path):
        prefs = _load_prefs(path)
        for override in prefs.get("session_overrides", {}).values():
            if isinstance(override, dict):
                acc_id = override.get("codex_account_id")
                if isinstance(acc_id, str) and acc_id.strip():
                    counts[acc_id.strip()] = counts.get(acc_id.strip(), 0) + 1
    return counts


def adopt_session_override(
    path: Path, *, source_key: str, target_key: str, merge_into_existing: bool = True,
) -> dict[str, Any]:
    """Migrate a temporary `conv-*` sidebar override onto a permanent conversation key."""
    source_key = validate_session_key(source_key)
    target_key = validate_session_key(target_key)
    if not source_key.startswith("conv-"):
        raise ValueError("adopt_session_key must be a temporary 'conv-' sidebar key.")
    if source_key == target_key:
        return read_prefs(path, session_key=target_key)

    with _locked_prefs(path):
        prefs = _load_prefs(path)
        overrides = prefs["session_overrides"]
        if source_key in overrides:
            migrated = deepcopy(overrides[source_key])
            _thaw_snapshot(migrated, prefs)
            if target_key not in overrides:
                overrides.pop(source_key)
                overrides[target_key] = migrated
            elif merge_into_existing:
                merged_target = deepcopy(overrides[target_key])
                src_acc = migrated.get("codex_account_id")
                dst_acc = merged_target.get("codex_account_id")
                if src_acc and dst_acc and src_acc != dst_acc:
                    raise ValueError(
                        f"CODEX_ACCOUNT_BINDING_CONFLICT: Permanent session {target_key!r} is already pinned to "
                        f"{dst_acc!r}, conflicting with temporary session binding {src_acc!r}."
                    )
                if source_key.startswith("conv-auto-") and "codex_enabled" in merged_target:
                    migrated.pop("codex_enabled", None)
                _overlay_session(merged_target, migrated, enforce_limit=True)
                overrides.pop(source_key)
                overrides[target_key] = merged_target
            else:
                overrides.pop(source_key)
            _write_prefs_atomic(path, prefs)
        return _effective_prefs(prefs, target_key)


def clone_session_override(path: Path, *, source_key: str, target_key: str) -> bool:
    """Clone a permanent conversation's session override to a newly resumed conversation.

    Never mutates the source override and never overwrites an existing target override.
    Returns True if a clone was persisted, False otherwise.
    """
    source_key = validate_session_key(source_key)
    target_key = validate_session_key(target_key)
    if source_key == target_key:
        return False
    try:
        path.stat()
    except FileNotFoundError:
        return False

    with _locked_prefs(path):
        prefs = _load_prefs(path)
        overrides = prefs["session_overrides"]
        if source_key not in overrides or target_key in overrides:
            return False
        if len(overrides) >= _MAX_SESSION_OVERRIDES:
            # Never delete or evict unrelated user session overrides; safely skip cloning.
            return False
        cloned = deepcopy(overrides[source_key])
        _thaw_snapshot(cloned, prefs)
        overrides[target_key] = cloned
        prefs["schema_version"] = 4
        _write_prefs_atomic(path, prefs)
        return True


def write_prefs(
    path: Path,
    updates: dict[str, Any],
    *,
    session_key: str | None = None,
    reset_session_override: bool = False,
) -> dict[str, Any]:
    if type(reset_session_override) is not bool:
        raise ValueError("reset_session_override must be a boolean.")
    if not isinstance(updates, dict):
        raise ValueError("prefs updates must be of type object.")
    if "account_auto_resume_after_switch" in updates:
        raise ValueError(
            "Preference 'account_auto_resume_after_switch' has been removed: "
            "seamless mid-task failover and continuation are now governed solely by 'account_rotation_enabled'."
        )
    if reset_session_override and (session_key is None or updates):
        raise ValueError("reset_session_override requires session_key and no preference updates.")
    key = validate_session_key(session_key) if session_key is not None else None
    if key is None and SESSION_ONLY_PREF_FIELDS.intersection(updates):
        raise ValueError("codex_account_id can only be set per conversation (session_key is required).")
    if key is not None and ACCOUNT_PREF_FIELDS.intersection(updates):
        raise ValueError("Account preferences can only be updated globally.")

    with _locked_prefs(path):
        prefs = _load_prefs(path)
        overrides = prefs["session_overrides"]
        if reset_session_override:
            if key not in overrides:
                return _effective_prefs(prefs, key)
            del overrides[key]
        elif key is None:
            prev_global = deepcopy(prefs)
            _merge(prefs, updates, PREFS_UPDATE_SCHEMA, "prefs")
            if prefs["execution_engine"] != prev_global["execution_engine"]:
                explicit_stages = set((updates.get("stage_bindings") or {}).keys()) if isinstance(updates.get("stage_bindings"), dict) else set()
                prefs["stage_bindings"] = {
                    stg: entry
                    for stg, entry in prefs.get("stage_bindings", {}).items()
                    if stg in explicit_stages or (isinstance(entry, dict) and entry.get("engine_id"))
                }
            for override in overrides.values():
                _thaw_snapshot(override, prev_global)
        else:
            if not updates:
                return _effective_prefs(prefs, key)
            if "codex_account_id" in updates:
                raw_acc = updates["codex_account_id"]
                if raw_acc is not None and not isinstance(raw_acc, str):
                    raise ValueError("prefs.codex_account_id must be of type string or null.")
                cleaned_acc = raw_acc.strip() if isinstance(raw_acc, str) else ""
                if cleaned_acc:
                    if cleaned_acc == "__next__" or not _CODEX_ACCOUNT_ID_PATTERN.fullmatch(cleaned_acc):
                        raise ValueError(f"prefs.codex_account_id has invalid account id: {raw_acc!r}.")
                    configured_accounts = prefs.get("codex_accounts") or []
                    if configured_accounts:
                        acc_match = next(
                            (a for a in configured_accounts if isinstance(a, dict) and a.get("id") == cleaned_acc),
                            None,
                        )
                        if acc_match is None:
                            raise ValueError(f"Unknown Codex account id: {cleaned_acc!r}")
                        if acc_match.get("enabled", True) is False:
                            label = acc_match.get("label") or cleaned_acc
                            raise ValueError(f"Codex account '{label}' is disabled. Enable it before pinning.")
                    elif cleaned_acc != "default":
                        raise ValueError(f"Unknown Codex account id: {cleaned_acc!r}")
            if key not in overrides:
                if len(overrides) >= _MAX_SESSION_OVERRIDES:
                    raise ValueError(f"session_overrides is limited to {_MAX_SESSION_OVERRIDES} entries.")
                overrides[key] = {}
            override = _merge(overrides[key], updates, _SESSION_PREFS_SCHEMA, "prefs")
            if "profile_model_overrides" in updates and not override["profile_model_overrides"]:
                del override["profile_model_overrides"]
            if not override:
                del overrides[key]
        prefs["schema_version"] = 4
        _write_prefs_atomic(path, prefs)
        return _effective_prefs(prefs, key)
