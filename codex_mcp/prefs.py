"""Defaults, validation and atomic storage for Codex MCP user preferences."""

from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import tempfile
import threading
from typing import Any

from codex_mcp.git_audit import _git_root


DEFAULT_PRIMARY_MODEL = "gpt-6.2-sol"
DEFAULT_PREFS = {
    "schema_version": 2,
    "delegation_strategy": "balanced",
    "mode": "auto",
    "manual_model": DEFAULT_PRIMARY_MODEL,
    "manual_reasoning_effort": "medium",
    "auto_primary_model": DEFAULT_PRIMARY_MODEL,
    "auto_review_model": "",
    "auto_effort_by_stage": {"plan": "medium", "execute": "high", "review": "medium"},
    "block_high_cost_models": True,
    "auto_check_update": False,
    "orchestration_note": "",
    "reset_credit_policy": {
        "allow_model_auto_use": False,
        "min_5h_remaining_percent": 10,
        "min_weekly_remaining_percent": 20,
        "max_hours_to_weekly_reset": 24,
        "min_reset_credits_reserve": 0,
    },
    "project_overrides": {},
}
PROJECT_PREF_FIELDS = {
    "delegation_strategy", "mode", "manual_model", "manual_reasoning_effort", "auto_primary_model",
    "auto_review_model", "auto_effort_by_stage", "block_high_cost_models", "orchestration_note",
}
ACCOUNT_PREF_FIELDS = {"reset_credit_policy", "auto_check_update"}

_EFFORT_SCHEMA = {"type": "string", "enum": ["low", "medium", "high", "xhigh", "max", "ultra"]}
_PERCENT_SCHEMA = {"type": "number", "minimum": 0, "maximum": 100}
PREFS_UPDATE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "delegation_strategy": {"type": "string", "enum": ["balanced", "codex_first"]},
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
            },
        },
    },
}
_PROJECT_PREFS_SCHEMA = {
    **PREFS_UPDATE_SCHEMA,
    "properties": {
        key: value for key, value in PREFS_UPDATE_SCHEMA["properties"].items()
        if key in PROJECT_PREF_FIELDS
    },
}
_V1_PREFS_SCHEMA = {
    **PREFS_UPDATE_SCHEMA,
    "properties": {
        **{
            key: value for key, value in PREFS_UPDATE_SCHEMA["properties"].items()
            if key != "auto_effort_by_stage"
        },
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
}


def _merge(current: Any, updates: Any, schema: dict[str, Any], field: str) -> Any:
    kind = schema["type"]
    if type(updates) not in _SCHEMA_TYPES[kind]:
        raise ValueError(f"{field} must be of type {kind}.")
    if kind == "object":
        current = {} if current is None else current
        properties = schema["properties"]
        for key, value in updates.items():
            if key not in properties:
                raise ValueError(f"Unknown preference: {field}.{key}")
            current[key] = _merge(current.get(key), value, properties[key], f"{field}.{key}")
        return current
    if "enum" in schema and updates not in schema["enum"]:
        raise ValueError(f"{field} must be one of {', '.join(schema['enum'])}.")
    if (
        (type(updates) is float and not math.isfinite(updates))
        or ("minimum" in schema and updates < schema["minimum"])
        or ("maximum" in schema and updates > schema["maximum"])
    ):
        raise ValueError(f"{field} is outside its allowed range.")
    return updates


def _resolve_project_directory(cwd: str) -> Path:
    if not isinstance(cwd, str) or not cwd.strip() or "\0" in cwd or not Path(cwd).is_absolute():
        raise ValueError("cwd must be a non-empty absolute directory path.")
    directory = Path(cwd).resolve()
    if directory.exists() and not directory.is_dir():
        raise ValueError(f"cwd must be a directory: {cwd}")
    return directory


def normalize_project_key(cwd: str) -> str:
    directory = _resolve_project_directory(cwd)
    root = _git_root(str(directory))
    if root:
        directory = Path(root).resolve()
    key = directory.as_posix()
    return key.lower() if os.name == "nt" else key


@contextmanager
def _locked_prefs(path: Path) -> Iterator[None]:
    # Keep the sidecar stable across replacements of the data file.
    with _PREFS_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_name(path.name + ".lock").open("a+b") as lock:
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
    if type(version) is not int or version not in {1, 2}:
        raise ValueError(f"Unsupported prefs schema_version: {version!r}")
    if "auto_effort_by_tier" in saved and "auto_effort_by_stage" in saved:
        raise ValueError("prefs cannot mix auto_effort_by_tier and auto_effort_by_stage.")

    overrides = {}
    if version == 1:
        saved = _merge({}, saved, _V1_PREFS_SCHEMA, "prefs")
        if "auto_effort_by_tier" in saved:
            tiers = saved.pop("auto_effort_by_tier")
            saved["auto_effort_by_stage"] = {
                "plan": tiers.get("medium_review") or "medium",
                "execute": tiers.get("complex_task") or tiers.get("medium_task") or tiers.get("simple_task") or "high",
                "review": tiers.get("complex_review") or tiers.get("medium_review") or "medium",
            }
    else:
        overrides = saved.pop("project_overrides", {})
        if not isinstance(overrides, dict):
            raise ValueError("prefs.project_overrides must be of type object.")
        overrides = {
            key: _merge({}, patch, _PROJECT_PREFS_SCHEMA, f"prefs.project_overrides[{key!r}]")
            for key, patch in overrides.items()
        }
    prefs = _merge(deepcopy(DEFAULT_PREFS), saved, PREFS_UPDATE_SCHEMA, "prefs")
    prefs["project_overrides"] = overrides
    return prefs


def _effective_prefs(prefs: dict[str, Any], project_key: str | None) -> dict[str, Any]:
    overrides = prefs["project_overrides"]
    effective = _merge(deepcopy(prefs), overrides.get(project_key, {}), _PROJECT_PREFS_SCHEMA, "prefs")
    return {
        **effective,
        "prefs_scope": "project" if project_key is not None else "global",
        "scope_cwd": project_key,
        "has_project_override": project_key in overrides,
        "project_overrides_keys": sorted(overrides),
    }


def read_prefs(path: Path, cwd: str | None = None) -> dict[str, Any]:
    project_key = normalize_project_key(cwd) if cwd is not None else None
    with _locked_prefs(path):
        return _effective_prefs(_load_prefs(path), project_key)


def write_prefs(
    path: Path,
    updates: dict[str, Any],
    scope_cwd: str | None = None,
    reset_project_override: bool = False,
) -> dict[str, Any]:
    if type(reset_project_override) is not bool:
        raise ValueError("reset_project_override must be a boolean.")
    if not isinstance(updates, dict):
        raise ValueError("prefs updates must be of type object.")
    if reset_project_override and (scope_cwd is None or updates):
        raise ValueError("reset_project_override requires scope_cwd and no preference updates.")
    if scope_cwd is not None and ACCOUNT_PREF_FIELDS.intersection(updates):
        raise ValueError("Account preferences can only be updated globally.")
    project_key = normalize_project_key(scope_cwd) if scope_cwd is not None else None

    with _locked_prefs(path):
        prefs = _load_prefs(path)
        overrides = prefs["project_overrides"]
        if reset_project_override:
            overrides.pop(project_key, None)
        elif project_key is None:
            _merge(prefs, updates, PREFS_UPDATE_SCHEMA, "prefs")
        else:
            patch = _merge(overrides.get(project_key, {}), updates, _PROJECT_PREFS_SCHEMA, "prefs")
            if patch.get("auto_effort_by_stage") == {}:
                del patch["auto_effort_by_stage"]
            if patch:
                overrides[project_key] = patch
        temp_path = None
        try:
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
        return _effective_prefs(prefs, project_key)
