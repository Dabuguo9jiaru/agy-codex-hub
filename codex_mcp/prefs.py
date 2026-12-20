"""Defaults, validation and atomic storage for Codex MCP user preferences (Schema v4)."""

from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any

from codex_mcp.git_audit import _git_root


DEFAULT_PRIMARY_MODEL = "gpt-6.2-sol"
EXECUTION_BIASES = ("capability_native", "codex_heavy", "agy_heavy")
AUTONOMY_LEVELS = ("autopilot", "checkpoint", "copilot")
ELASTICITY_MODES = ("balanced", "conservative", "aggressive")
_PROFILE_PREF_PATTERN = re.compile(r"^(?:auto|[a-z0-9][a-z0-9_-]{1,47})$")

DEFAULT_PREFS = {
    "schema_version": 4,
    "codex_enabled": False,
    "default_profile": "auto",
    "execution_bias": "capability_native",
    "default_autonomy": "checkpoint",
    "quota_elasticity": {
        "enabled": True,
        "mode": "balanced",
    },
    "mode": "auto",
    "manual_model": DEFAULT_PRIMARY_MODEL,
    "manual_reasoning_effort": "medium",
    "auto_primary_model": DEFAULT_PRIMARY_MODEL,
    "auto_review_model": "",
    "auto_effort_by_stage": {"plan": "medium", "execute": "high", "review": "medium"},
    "block_high_cost_models": True,
    "auto_check_update": False,
    "sidebar_default_view": "all",
    "quota_guard_5h_min_remaining_percent": 5,
    "quota_exhausted_behavior": "auto_handback",
    "handback_wrapup_owner": "antigravity",
    "codex_wrapup_reserve_percent": 3,
    "tibo_monitor_enabled": True,
    "account_rotation_enabled": True,
    "account_proactive_earliest_reset": True,
    "codex_accounts": [],
    "daily_warmup": {
        "enabled": False,
        "times": ["08:00"],
        "account_scope": "all",
        "account_ids": [],
    },
    "orchestration_note": "",
    "reset_credit_policy": {
        "allow_model_auto_use": False,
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
    "default_profile",
    "execution_bias",
    "default_autonomy",
    "quota_elasticity",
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
    "sidebar_default_view",
    "quota_guard_5h_min_remaining_percent",
    "tibo_monitor_enabled",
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
PREFS_UPDATE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "codex_enabled": {"type": "boolean"},
        "default_profile": {"type": "string", "pattern": r"^(?:auto|[a-z0-9][a-z0-9_-]{1,47})$"},
        "execution_bias": {"type": "string", "enum": list(EXECUTION_BIASES)},
        "default_autonomy": {"type": "string", "enum": list(AUTONOMY_LEVELS)},
        "quota_elasticity": _QUOTA_ELASTICITY_SCHEMA,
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
        "sidebar_default_view": {"type": "string", "enum": ["all", "session"]},
        "quota_guard_5h_min_remaining_percent": {"type": "number", "minimum": 0, "maximum": 50},
        "quota_exhausted_behavior": {"type": "string", "enum": ["auto_handback", "wait_for_reset", "ask_user"]},
        "handback_wrapup_owner": {"type": "string", "enum": ["antigravity", "codex"]},
        "codex_wrapup_reserve_percent": {"type": "number", "minimum": 0, "maximum": 20},
        "tibo_monitor_enabled": {"type": "boolean"},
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
                "account_scope": {"type": "string", "enum": ["all", "selected"]},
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
        key: value for key, value in PREFS_UPDATE_SCHEMA["properties"].items()
        if key in SESSION_PREF_FIELDS
    },
}
_LEGACY_STRATEGY_SCHEMA = {"type": "string", "enum": ["balanced", "codex_first"]}
_LEGACY_PROJECT_PREFS_SCHEMA = {
    **_SESSION_PREFS_SCHEMA,
    "properties": {
        **{
            key: value for key, value in _SESSION_PREFS_SCHEMA["properties"].items()
            if key != "codex_enabled"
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
                "default_profile",
                "execution_bias",
                "default_autonomy",
                "quota_elasticity",
                "sidebar_default_view",
                "quota_guard_5h_min_remaining_percent",
                "handback_wrapup_owner",
                "codex_wrapup_reserve_percent",
                "tibo_monitor_enabled",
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


def _merge(current: Any, updates: Any, schema: dict[str, Any], field: str) -> Any:
    kind = schema["type"]
    if type(updates) not in _SCHEMA_TYPES[kind]:
        raise ValueError(f"{field} must be of type {kind}.")
    if kind == "object":
        current = {} if current is None else current
        properties = schema["properties"]
        for req in schema.get("required", ()):
            if req not in updates and req not in current:
                raise ValueError(f"{field}.{req} is required.")
        for key, value in updates.items():
            if key not in properties:
                raise ValueError(f"Unknown preference: {field}.{key}")
            current[key] = _merge(current.get(key), value, properties[key], f"{field}.{key}")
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
    if (
        (type(updates) is float and not math.isfinite(updates))
        or ("minimum" in schema and updates < schema["minimum"])
        or ("maximum" in schema and updates > schema["maximum"])
    ):
        raise ValueError(f"{field} is outside its allowed range.")
    return updates


def _migrate_legacy_strategy(doc: dict[str, Any], field: str) -> None:
    """Translate legacy v1-v3 `delegation_strategy` into Day-1 v4 `execution_bias` on read."""
    if "delegation_strategy" not in doc:
        return
    raw = doc.pop("delegation_strategy")
    if raw not in ("balanced", "codex_first"):
        raise ValueError(f"{field}.delegation_strategy must be one of balanced, codex_first.")
    if "execution_bias" not in doc:
        doc["execution_bias"] = "codex_heavy" if raw == "codex_first" else "capability_native"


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
    owner = prefs.get("handback_wrapup_owner")
    raw_reserve = max(0.0, min(20.0, float(prefs.get("codex_wrapup_reserve_percent", 3))))
    reserve = raw_reserve if (include_wrapup_reserve and owner == "codex") else 0.0
    effective = min(50.0, base + reserve)
    return effective, base, reserve


def normalize_project_key(cwd: str) -> str:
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
def _locked_prefs(path: Path) -> Iterator[None]:
    # Keep the lock stable across replacements of the data file.
    canonical_path = os.path.normcase(str(path.resolve()))
    digest = sha256(os.fsencode(canonical_path)).hexdigest()[:16]
    lock_path = Path(tempfile.gettempdir()) / f"codex-mcp-prefs-{digest}.lock"
    with _PREFS_LOCK:
        with lock_path.open("a+b") as lock:
            if os.name == "nt":
                import msvcrt

                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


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
        if version in {2, 3}:
            _migrate_legacy_strategy(saved, "prefs")
        if "project_overrides" in saved:
            legacy_projects = saved.pop("project_overrides")
            if not isinstance(legacy_projects, dict):
                raise ValueError("prefs.project_overrides must be of type object.")
            for key, patch in legacy_projects.items():
                _merge({}, patch, _LEGACY_PROJECT_PREFS_SCHEMA, f"prefs.project_overrides[{key!r}]")
        if version in {3, 4}:
            session_overrides = saved.pop("session_overrides", {})
            if not isinstance(session_overrides, dict):
                raise ValueError("prefs.session_overrides must be of type object.")
        elif "codex_enabled" in saved:
            raise ValueError("Unknown preference: prefs.codex_enabled")
    prefs = _merge(deepcopy(DEFAULT_PREFS), saved, PREFS_UPDATE_SCHEMA, "prefs")
    prefs["schema_version"] = 4
    prefs["account_proactive_earliest_reset"] = prefs["account_rotation_enabled"]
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
        if version == 3:
            _migrate_legacy_strategy(patch, f"prefs.session_overrides[{key!r}]")
        overrides[key] = _merge(
            {**_session_snapshot(prefs), "quota_exhausted_behavior": DEFAULT_PREFS["quota_exhausted_behavior"]},
            patch, _SESSION_PREFS_SCHEMA, f"prefs.session_overrides[{key!r}]",
        )
    return prefs


def _session_snapshot(prefs: dict[str, Any]) -> dict[str, Any]:
    return deepcopy({key: value for key, value in prefs.items() if key in SESSION_PREF_FIELDS})


def _effective_prefs(prefs: dict[str, Any], session_key: str | None) -> dict[str, Any]:
    overrides = prefs["session_overrides"]
    override = overrides.get(session_key)
    session_prefs = prefs if override is None else override
    return {
        **deepcopy({key: session_prefs[key] for key in SESSION_PREF_FIELDS}),
        **deepcopy({key: prefs[key] for key in ACCOUNT_PREF_FIELDS}),
        "global_codex_enabled": bool(prefs["codex_enabled"]),
        "global_quota_exhausted_behavior": prefs["quota_exhausted_behavior"],
        "prefs_scope": "session" if override is not None else "global",
        "session_key": session_key,
        "has_session_override": override is not None,
        "session_override_count": len(overrides),
    }


def read_prefs(path: Path, *, session_key: str | None = None) -> dict[str, Any]:
    key = validate_session_key(session_key) if session_key is not None else None
    try:
        path.stat()
    except FileNotFoundError:
        return _effective_prefs(DEFAULT_PREFS, key)
    with _locked_prefs(path):
        return _effective_prefs(_load_prefs(path), key)


def _write_prefs_atomic(path: Path, prefs: dict[str, Any]) -> None:
    temp_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=path.name + ".", delete=False
        ) as stream:
            temp_path = Path(stream.name)
            json.dump(prefs, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def adopt_session_override(path: Path, *, source_key: str, target_key: str) -> dict[str, Any]:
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
            migrated = overrides.pop(source_key)
            if target_key not in overrides:
                overrides[target_key] = migrated
            _write_prefs_atomic(path, prefs)
        return _effective_prefs(prefs, target_key)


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
    if reset_session_override and (session_key is None or updates):
        raise ValueError("reset_session_override requires session_key and no preference updates.")
    key = validate_session_key(session_key) if session_key is not None else None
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
            _merge(prefs, updates, PREFS_UPDATE_SCHEMA, "prefs")
            prefs["account_proactive_earliest_reset"] = prefs["account_rotation_enabled"]
        else:
            if not updates:
                return _effective_prefs(prefs, key)
            if key not in overrides:
                if len(overrides) >= _MAX_SESSION_OVERRIDES:
                    raise ValueError(f"session_overrides is limited to {_MAX_SESSION_OVERRIDES} entries.")
                overrides[key] = _session_snapshot(prefs)
            _merge(overrides[key], updates, _SESSION_PREFS_SCHEMA, "prefs")
        prefs["schema_version"] = 4
        _write_prefs_atomic(path, prefs)
        return _effective_prefs(prefs, key)
