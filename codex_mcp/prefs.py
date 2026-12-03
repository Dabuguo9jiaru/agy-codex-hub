"""Defaults, validation and atomic storage for Codex MCP user preferences."""

from copy import deepcopy
import json
import math
import os
from pathlib import Path
import tempfile
import threading
from typing import Any


DEFAULT_PRIMARY_MODEL = "gpt-6.2-sol"
DEFAULT_PREFS = {
    "delegation_strategy": "balanced",
    "mode": "auto",
    "manual_model": DEFAULT_PRIMARY_MODEL,
    "manual_reasoning_effort": "medium",
    "auto_primary_model": DEFAULT_PRIMARY_MODEL,
    "auto_review_model": "",
    "auto_effort_by_tier": {
        "simple_task": "low",
        "medium_task": "medium",
        "complex_task": "medium",
        "medium_review": "low",
        "complex_review": "medium",
    },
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
}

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
        "auto_effort_by_tier": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "simple_task": _EFFORT_SCHEMA,
                "medium_task": _EFFORT_SCHEMA,
                "complex_task": _EFFORT_SCHEMA,
                "medium_review": _EFFORT_SCHEMA,
                "complex_review": _EFFORT_SCHEMA,
            },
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
_PREFS_LOCK = threading.RLock()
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
        properties = schema["properties"]
        for key, value in updates.items():
            if key not in properties:
                raise ValueError(f"Unknown preference: {field}.{key}")
            current[key] = _merge(current[key], value, properties[key], f"{field}.{key}")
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


def read_prefs(path: Path) -> dict[str, Any]:
    with _PREFS_LOCK:
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            saved = {}
    return _merge(deepcopy(DEFAULT_PREFS), saved, PREFS_UPDATE_SCHEMA, "prefs")


def write_prefs(path: Path, updates: dict[str, Any]) -> dict[str, Any]:
    with _PREFS_LOCK:
        prefs = _merge(read_prefs(path), updates, PREFS_UPDATE_SCHEMA, "prefs")
        path.parent.mkdir(parents=True, exist_ok=True)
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
        return prefs
