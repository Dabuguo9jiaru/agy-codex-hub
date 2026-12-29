from contextlib import nullcontext
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets
from typing import Any

from ..fs_utils import atomic_write_json, interprocess_lock
from .contracts import BUILTIN_ENGINE_IDS, ENGINE_ID_RE
from .providers import normalize_custom_provider_model

_LIST_LIMITS = {"args": 32, "readonly_args": 16, "write_args": 16, "models": 120, "models_args": 16,
                "env_names": 32, "version_args": 32}
_DEFAULTS = {
    "description": "", "enabled": True, "supports_readonly": False, "supports_workspace_write": True,
    "prompt_transport": "stdin", "prompt_arg_template": "{prompt}", "output_format": "text",
    "model_flag": "", "default_model": "", "effort_flag": "", "resume_flag": "", "timeout_sec": 600,
}


def _validate_list(key, values):
    limit = _LIST_LIMITS[key]
    if not isinstance(values, list) or len(values) > limit or any(
        not isinstance(v, str) or "\0" in v for v in values
    ):
        raise ValueError(f"{key} must be a list of at most {limit} strings without NUL")


def _validate_overrides(overrides):
    if not isinstance(overrides, dict):
        raise ValueError("builtin_overrides must be an object")
    for eid, entry in overrides.items():
        if eid not in ("claude-code", "gemini-cli", "opencode"):
            raise ValueError(f"Cannot override engine '{eid}': expected an external built-in")
        if not isinstance(entry, dict) or not ({"default_model", "models"} <= entry.keys() <= {"default_model", "models", "revision"}):
            raise ValueError(f"Expected default_model and models for '{eid}'")
        if not isinstance(entry["default_model"], str) or "\0" in entry["default_model"]:
            raise ValueError("default_model must be a string without NUL")
        if "revision" in entry and type(entry["revision"]) is not int:
            raise ValueError("override revision must be an integer")
        _validate_list("models", entry["models"])
    return overrides


def _validate_selections(selections):
    if not isinstance(selections, dict):
        raise ValueError("model_selections must be an object")
    clean = {}
    for eid, entry in selections.items():
        if not isinstance(eid, str) or not ENGINE_ID_RE.fullmatch(eid) or eid in ("codex", "pi"):
            raise ValueError(f"Invalid or Codex pool engine '{eid}' in model_selections")
        if not isinstance(entry, dict) or entry.keys() != {"mode", "ids"} or entry["mode"] not in ("auto", "selected"):
            raise ValueError("Expected model_selection_mode 'auto' or 'selected' and ids")
        ids = entry["ids"]
        _validate_list("models", ids)
        if any(not m.strip() for m in ids):
            raise ValueError("selected_models must contain non-empty strings")
        clean[eid] = {"mode": entry["mode"], "ids": list(dict.fromkeys(m.strip() for m in ids))}
    return clean


def _validate_custom_provider_models(raw):
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("custom_provider_models must be an object")
    clean = {}
    for eid, items in raw.items():
        if eid not in ("codex", "pi"):
            raise ValueError(f"Invalid engine '{eid}' in custom_provider_models")
        _validate_list("models", items)
        normalized = []
        for item in items:
            norm = normalize_custom_provider_model(item)
            if not norm:
                raise ValueError(
                    f"Custom model '{item}' for '{eid}' must use '<provider>/<model>' format "
                    "(excluding openai/openai-codex)."
                )
            normalized.append(norm)
        clean[eid] = list(dict.fromkeys(normalized))
    return clean


def _check_default(default_model, selection):
    if default_model and selection.get("mode") == "selected" and default_model not in selection["ids"]:
        raise ValueError("default_model must be empty or included in selected_models when model_selection_mode is 'selected'.")


def validate_config(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("engine must be an object")
    unknown = raw.keys() - _DEFAULTS.keys() - _LIST_LIMITS.keys() - {"id", "name", "executable", "revision"}
    if unknown:
        raise ValueError(f"Unknown engine fields: {', '.join(sorted(unknown))}")
    cfg = {**_DEFAULTS, **raw}
    for key in ("name", "executable", "description", "model_flag", "default_model", "effort_flag",
                "resume_flag", "prompt_arg_template"):
        value = cfg.get(key)
        if not isinstance(value, str) or "\0" in value:
            raise ValueError(f"{key} must be a string without NUL")
        if key != "prompt_arg_template":
            cfg[key] = value.strip()
    if not 1 <= len(cfg["name"]) <= 60 or len(cfg["description"]) > 240 or not cfg["executable"]:
        raise ValueError("Require name (1..60), description (max 240) and a nonempty executable")
    if "id" not in cfg:
        slug = re.sub("[^a-z0-9_-]+", "-", cfg["name"].lower()).strip("-_")
        cfg["id"] = "custom_" + (slug[:41] or secrets.token_hex(4))
    eid = cfg["id"]
    if not isinstance(eid, str) or len(eid) < 2 or not ENGINE_ID_RE.fullmatch(eid) or eid in BUILTIN_ENGINE_IDS:
        raise ValueError("Invalid or reserved built-in engine id")
    for key in ("enabled", "supports_readonly", "supports_workspace_write"):
        if not isinstance(cfg[key], bool):
            raise ValueError(f"{key} must be boolean")
    for key in _LIST_LIMITS:
        _validate_list(key, cfg.setdefault(key, ["--version"] if key == "version_args" else []))
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name) for name in cfg["env_names"]):
        raise ValueError("env_names accepts environment variable names only")
    if cfg["prompt_transport"] not in ("stdin", "arg") or cfg["output_format"] not in ("text", "json", "jsonl"):
        raise ValueError("Invalid prompt_transport or output_format")
    if cfg["prompt_transport"] == "arg":
        for mode in ("readonly_args", "write_args"):
            if not any("{prompt}" in arg for arg in [cfg["prompt_arg_template"], *cfg["args"], *cfg[mode]]):
                raise ValueError("Argument transport requires a {prompt} placeholder")
    if type(cfg["timeout_sec"]) not in (float, int) or not 10 <= cfg["timeout_sec"] <= 7200:
        raise ValueError("timeout_sec must be 10..7200")
    if type(cfg.get("revision", 0)) is not int:
        raise ValueError("revision must be an integer")
    return cfg


class CustomEngineStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"schema_version": 1, "revision": 0, "custom_engines": [], "builtin_overrides": {},
                    "model_selections": {}}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if data["schema_version"] != 1 or type(data["revision"]) is not int:
            raise ValueError("Invalid engine store schema or revision")
        data["custom_engines"] = [validate_config(c) for c in data["custom_engines"]]
        _validate_overrides(data.setdefault("builtin_overrides", {}))
        data["model_selections"] = _validate_selections(data.get("model_selections", {}))
        if "custom_provider_models" in data:
            data["custom_provider_models"] = _validate_custom_provider_models(data.get("custom_provider_models"))
        return data

    def get(self, engine_id: str) -> dict | None:
        return next((c for c in self.load()["custom_engines"] if c["id"] == engine_id), None)

    def _next(self, expected_revision: int | None) -> dict:
        data = self.load()
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision != data["revision"]):
            raise ValueError(f"ENGINE_REVISION_CONFLICT: expected {expected_revision}, current {data['revision']}")
        data["revision"] += 1
        return data

    def save_builtin_override(self, engine_id, *, default_model="", models=None, expected_revision=None):
        entry = {"default_model": default_model, "models": [] if models is None else models}
        _validate_overrides({engine_id: entry})
        with interprocess_lock(self.path):
            data = self._next(expected_revision)
            _check_default(default_model, data["model_selections"].get(engine_id, {}))
            stored = {**entry, "revision": data["revision"]}
            data["builtin_overrides"][engine_id] = stored
            atomic_write_json(self.path, data)
        return stored

    def save_engine_models(
        self, engine_id: str, *, models: list[str] | None = None, default_model: str | None = None,
        model_selection_mode: str | None = None, selected_models: list[str] | None = None,
        expected_revision: int | None = None,
    ) -> dict:
        if engine_id in ("codex", "pi"):
            if model_selection_mode is not None or selected_models is not None or default_model not in (None, ""):
                raise ValueError(f"Engine '{engine_id}' always uses the live Codex account model pool.")
            if models is None:
                raise ValueError(f"Engine '{engine_id}' requires models list for custom provider models.")
            validated = _validate_custom_provider_models({engine_id: models})[engine_id]
            with interprocess_lock(self.path):
                data = self._next(expected_revision)
                custom_map = dict(data.get("custom_provider_models") or {})
                if validated:
                    custom_map[engine_id] = validated
                else:
                    custom_map.pop(engine_id, None)
                if custom_map:
                    data["custom_provider_models"] = custom_map
                else:
                    data.pop("custom_provider_models", None)
                atomic_write_json(self.path, data)
            return {"engine_id": engine_id, "models": validated, "revision": data["revision"]}
        with interprocess_lock(self.path):
            data = self._next(expected_revision)
            if engine_id in BUILTIN_ENGINE_IDS:
                entry = data["builtin_overrides"].setdefault(engine_id, {"default_model": "", "models": []})
            else:
                entry = next((c for c in data["custom_engines"] if c["id"] == engine_id), None)
                if entry is None:
                    raise ValueError(f"Unknown engine '{engine_id}'")
            if models is not None:
                _validate_list("models", models)
                entry["models"] = models
            if default_model is not None:
                if not isinstance(default_model, str) or "\0" in default_model:
                    raise ValueError("default_model must be a string without NUL")
                entry["default_model"] = default_model.strip()
            entry["revision"] = data["revision"]
            selections = data["model_selections"]
            selection = selections.get(engine_id, {"mode": "auto", "ids": []})
            if model_selection_mode is not None or selected_models is not None:
                mode = "selected" if model_selection_mode is None else model_selection_mode
                ids = selected_models if selected_models is not None else ([] if mode == "auto" else selection["ids"])
                selection = _validate_selections({engine_id: {"mode": mode, "ids": ids}})[engine_id]
                selections[engine_id] = selection
            _check_default(entry["default_model"], selection)
            atomic_write_json(self.path, data)
            return {"revision": data["revision"], "default_model": entry["default_model"],
                    "models": entry["models"], "model_selection": selection}

    def export_bundle(self):
        data = self.load()
        clean_overrides = {
            eid: {"default_model": v["default_model"], "models": list(v["models"])}
            for eid, v in data["builtin_overrides"].items()
        }
        return dict(schema_version=1, exported_at=datetime.now(timezone.utc).isoformat(),
                    custom_engines=data["custom_engines"], builtin_overrides=clean_overrides,
                    model_selections=data["model_selections"])

    def import_engines(self, bundle, *, conflict_policy="skip", dry_run=False, expected_revision=None):
        if not isinstance(bundle, dict) or type(bundle.get("schema_version")) is not int or bundle["schema_version"] != 1:
            raise ValueError("Expected engine bundle schema_version 1")
        if conflict_policy not in ("skip", "overwrite"):
            raise ValueError("conflict_policy must be skip or overwrite")
        raw = bundle.get("custom_engines")
        if not isinstance(raw, list) or len(raw) > 32:
            raise ValueError("custom_engines must be a list of at most 32 engines")
        incoming = {}
        for entry in raw:
            cfg = validate_config(entry)
            if cfg["id"] in incoming:
                raise ValueError(f"Duplicate engine id '{cfg['id']}'")
            incoming[cfg["id"]] = cfg
        overrides = _validate_overrides(bundle.get("builtin_overrides", {}))
        selections = _validate_selections(bundle.get("model_selections", {}))
        with nullcontext() if dry_run else interprocess_lock(self.path):
            data = self.load() if dry_run else self._next(expected_revision)
            current = {c["id"]: c for c in data["custom_engines"]}
            created, overwritten, skipped, updated = [], [], [], []
            for eid, cfg in incoming.items():
                if eid in current and conflict_policy == "skip":
                    skipped.append(eid)
                    continue
                (overwritten if eid in current else created).append(eid)
                current[eid] = dict(cfg, enabled=False, revision=data["revision"])
            for eid, entry in overrides.items():
                if eid in data["builtin_overrides"] and conflict_policy == "skip":
                    skipped.append(eid)
                    continue
                updated.append(eid)
                data["builtin_overrides"][eid] = {
                    "default_model": entry["default_model"],
                    "models": list(entry["models"]),
                    "revision": data["revision"],
                }
            selected = []
            for eid, selection in selections.items():
                if conflict_policy == "skip" and (eid in skipped or eid in data["model_selections"]):
                    if eid not in skipped:
                        skipped.append(eid)
                    continue
                data["model_selections"][eid] = selection
                selected.append(eid)
            for eid in [*created, *overwritten, *updated, *selected]:
                entry = current.get(eid) or data["builtin_overrides"].get(eid, {})
                _check_default(entry.get("default_model"), data["model_selections"].get(eid, {}))
            if dry_run:
                warnings = ["Imported custom engines will be disabled."] if created or overwritten else []
                preview = dict(to_create=created, to_overwrite=overwritten, to_skip=skipped,
                               builtin_overrides=updated, model_selections=selected, warnings=warnings)
                return dict(ok=True, dry_run=True, preview=preview, engines_revision=data["revision"])
            data["custom_engines"] = list(current.values())
            atomic_write_json(self.path, data)
            return dict(ok=True, dry_run=False, created=created, overwritten=overwritten, skipped=skipped,
                        updated_builtins=updated, model_selections=selected, engines_revision=data["revision"])

    def save(self, engine: dict, *, expected_revision: int | None = None, create_only: bool = False) -> dict:
        cfg = validate_config(engine)
        with interprocess_lock(self.path):
            data = self._next(expected_revision)
            items = data["custom_engines"]
            cfg["revision"] = data["revision"]
            for i, item in enumerate(items):
                if item["id"] == cfg["id"]:
                    if create_only or "id" not in engine:
                        raise ValueError(
                            f"ENGINE_ALREADY_EXISTS: Engine '{cfg['id']}' already exists. Choose a unique id or edit the existing engine."
                        )
                    items[i] = cfg
                    break
            else:
                items.append(cfg)
            _check_default(cfg["default_model"], data["model_selections"].get(cfg["id"], {}))
            atomic_write_json(self.path, data)
        return cfg

    def delete(self, engine_id: str, *, expected_revision: int | None = None) -> None:
        if engine_id in BUILTIN_ENGINE_IDS:
            raise ValueError("Cannot delete a built-in engine")
        with interprocess_lock(self.path):
            data = self._next(expected_revision)
            items = data["custom_engines"]
            data["custom_engines"] = [c for c in items if c["id"] != engine_id]
            if len(items) == len(data["custom_engines"]):
                raise ValueError(f"Unknown engine '{engine_id}'")
            data["model_selections"].pop(engine_id, None)
            atomic_write_json(self.path, data)
