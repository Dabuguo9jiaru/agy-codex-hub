from contextlib import nullcontext
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import re
from typing import Any

from ..prefs import REASONING_EFFORTS
from .cli_runner import ExternalActiveTurn
from .contracts import BUILTIN_ENGINE_IDS, EngineCapabilities, EngineSpec, EngineStatus
from .processes import resolve_cli_command
from .providers import (
    default_user_pi_agent_dir,
    discover_codex_custom_providers,
    discover_pi_custom_providers,
    parse_pi_list_models_output,
)
from .store import CustomEngineStore

_BUILTINS = {
    "codex": ("Codex", "codex"),
    "pi": ("Pi Agent", "pi"),
    "claude-code": ("Claude Code", "claude"),
    "gemini-cli": ("Gemini CLI", "gemini"),
    "opencode": ("OpenCode", "opencode"),
}
_PRESETS = {
    "claude-code": ["opus", "sonnet", "haiku", "claude-opus-4-6", "claude-sonnet-4-6", "claude-haiku-4-5"],
    "gemini-cli": ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite"],
}


def _settings_models(eid):
    folder = ".claude" if eid == "claude-code" else ".gemini"
    try:
        settings = json.loads((Path.home() / folder / "settings.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RuntimeError):
        return []
    if not isinstance(settings, dict):
        return []
    model = settings.get("model")
    if eid == "gemini-cli" and isinstance(model, dict):
        model = model.get("name")
    models = [model]
    env = settings.get("env")
    if eid == "claude-code" and isinstance(env, dict):
        models.extend(env.get(key) for key in (
            "ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
        ))
    return _model_ids(m for m in models if isinstance(m, str))


def _model_ids(items):
    ids = (item.get("id") if isinstance(item, dict) else item for item in items)
    return list(dict.fromkeys(m.strip() for m in ids if isinstance(m, str) and m.strip() and "\0" not in m))


def _parse_models(output, opencode):
    if opencode:
        items = [s for s in output.splitlines() if re.fullmatch(r"[^/\s]+/\S+", s.strip())]
    elif output.lstrip().startswith(("[", "{")):
        items = json.loads(output)
        if isinstance(items, dict):
            items = items.get("models", items.get("data"))
        if not isinstance(items, list):
            raise ValueError("Expected a model list from CLI")
    else:
        items = output.splitlines()
    return _model_ids(items)[:120]


def _builtin(eid):
    name, executable = _BUILTINS[eid]
    return EngineSpec(
        eid, name, eid, executable, "codex_pool" if eid in ("codex", "pi") else "independent",
        EngineCapabilities(True, True, True, True, True, True, eid != "gemini-cli", eid == "codex"),
    )


def custom_spec(cfg):
    return EngineSpec(
        cfg["id"], cfg["name"], "custom", cfg["executable"], "independent",
        EngineCapabilities(cfg["output_format"] != "json", bool(cfg["resume_flag"]), cfg["output_format"] == "jsonl",
                           cfg["supports_readonly"], cfg["supports_workspace_write"],
                           bool(cfg["model_flag"]), bool(cfg["effort_flag"])),
        cfg["enabled"], cfg.get("revision", 0), cfg["default_model"] or None, cfg, tuple(cfg["models"]),
    )


class EngineRegistry:
    def __init__(self, store: CustomEngineStore, *, probe_scope=nullcontext):
        self._probe_scope = probe_scope
        self.store = store
        self.builtins = {eid: _builtin(eid) for eid in BUILTIN_ENGINE_IDS}
        self._probes = {}
        self._model_cache = {}

    def _builtin_spec(self, eid, data):
        spec = self.builtins[eid]
        override = data["builtin_overrides"].get(eid)
        if override is None:
            return spec
        return replace(spec, default_model=override["default_model"] or None,
                       models=tuple(override["models"]), revision=override.get("revision", 0))

    def get(self, engine_id: str) -> EngineSpec:
        if engine_id in ("codex", "pi"):
            return self.builtins[engine_id]
        if engine_id in self.builtins:
            return self._builtin_spec(engine_id, self.store.load())
        config = self.store.get(engine_id)
        if config is None:
            raise ValueError(f"Unknown or deleted engine '{engine_id}'. Select another engine or restore it.")
        return custom_spec(config)

    def resolve(self, engine_id: str) -> EngineSpec:
        spec = self.get(engine_id)
        if not spec.enabled:
            raise ValueError(f"Engine '{engine_id}' is disabled. Enable it or select another engine.")
        return spec

    def discover_models(self, spec, *, force=False, cwd=None, command=None, cached_only=False):
        if isinstance(spec, str):
            spec = self.get(spec)
        if spec.id == "codex":
            return discover_codex_custom_providers().get("models", [])
        if spec.id == "pi":
            static_models = discover_pi_custom_providers().get("models", [])
            if not command or not spec.enabled:
                return static_models
            base_key = (tuple(command), ("--list-models",))
            key = (*base_key, str(default_user_pi_agent_dir()))
            cached = self._model_cache.get("pi")
            if not force and cached is not None and (cached[0] == key or (cached_only and cached[0][:2] == base_key)):
                return _model_ids([*static_models, *cached[1]])[:120]
            if cached_only:
                return static_models
            output = bytearray()
            env = {
                k: v for k, v in os.environ.items()
                if k.upper() not in {"OPENAI_API_KEY", "CODEX_API_KEY"}
            }
            if os.environ.get("CODEX_ALLOW_API_KEY", "").strip().lower() in {"1", "true", "yes"}:
                env = dict(os.environ)
            env["PI_CODING_AGENT_DIR"] = str(default_user_pi_agent_dir())
            env["PI_OFFLINE"] = "1"
            with self._probe_scope(ExternalActiveTurn(spec)) as probe:
                probe.execute([*command, "--list-models"], cwd, None, output.extend, 8, 8, env=env)
            live_models = parse_pi_list_models_output(output.decode("utf-8-sig", errors="replace"))
            self._model_cache["pi"] = (key, live_models)
            return _model_ids([*static_models, *live_models])[:120]
        if spec.id in _PRESETS:
            return _settings_models(spec.id)
        args = ["models"] if spec.id == "opencode" else (spec.custom_config or {}).get("models_args")
        if not args or not spec.enabled:
            return []
        command = command or resolve_cli_command(spec.executable)
        base_key = (tuple(command), tuple(args))
        key = (*base_key, str(cwd or ""))
        cached = self._model_cache.get(spec.id)
        if not force and cached is not None:
            if cached[0] == key or (cached_only and not cwd and cached[0][:2] == base_key):
                return cached[1]
        if cached_only:
            return []
        output = bytearray()
        with self._probe_scope(ExternalActiveTurn(spec)) as probe:
            probe.execute(command + args, cwd, None, output.extend, 8, 8)
        models = _parse_models(output.decode("utf-8-sig"), spec.id == "opencode")
        self._model_cache[spec.id] = (key, models)
        return models

    def summary(self, spec, prefs, *, force_probe=False, native=None, cwd=None, discover=False, refresh=False,
                offline=False, store_data=None):
        pool = spec.account_policy == "codex_pool"
        config = spec.custom_config or {}
        status = EngineStatus()
        exe = spec.executable
        if pool and native is not None:
            exe = native.get("codex_exe") or native.get("exe_path") or native.get("cli_js") or exe
            status.installed = bool(native.get("installed"))
            status.ready = bool(native.get("ready"))
            status.version = native.get("version")
            status.warnings = native.get("warnings", [])
            status.error = native.get("error")
            if native.get("cli_js") and native.get("node_exe"):
                status.resolved_command = [native["node_exe"], native["cli_js"]]
            elif status.installed:
                status.resolved_command = [exe]
        elif not offline:
            try:
                status.resolved_command = resolve_cli_command(exe)
                status.installed = True
                status.ready = spec.enabled
            except (OSError, ValueError) as exc:
                status.error = str(exc)
        if not spec.enabled:
            status.error = f"Engine '{spec.id}' is disabled. Enable it before running."
        elif status.installed:
            command = status.resolved_command
            key = (spec.revision, command)
            if force_probe:
                output = bytearray()
                try:
                    if pool and len(command) == 1:
                        command = resolve_cli_command(exe)
                        status.resolved_command = command
                    with self._probe_scope(ExternalActiveTurn(spec)) as probe:
                        stderr = probe.execute(command + config.get("version_args", ["--version"]), cwd, None,
                                               output.extend, 5, 5)
                    status.version = (output.decode("utf-8", "replace") or stderr).strip()[:240] or status.version
                except (OSError, ValueError, RuntimeError) as exc:
                    status.ready = False
                    status.error = str(exc)
                if not pool:
                    self._probes[spec.id] = (key, status)
            elif not pool and spec.id in self._probes and self._probes[spec.id][0] == key:
                status = self._probes[spec.id][1]
        dynamic = spec.id == "opencode" or bool(config.get("models_args"))
        configured = list(spec.models)
        presets = list(_PRESETS.get(spec.id, []))
        if pool:
            if store_data is None:
                store_data = self.store.load()
            pool_models = _model_ids((native or {}).get("models", []))
            configured_custom = _model_ids((store_data.get("custom_provider_models") or {}).get(spec.id, []))
            native_custom = _model_ids((native or {}).get("custom_models", []))
            custom_providers: list[dict[str, Any]] = []
            discovered_custom: list[str] = []
            if spec.id == "codex":
                codex_meta = discover_codex_custom_providers()
                custom_providers = list(codex_meta.get("providers") or [])
                discovered_custom = _model_ids([*codex_meta.get("models", []), *native_custom])
            elif spec.id == "pi":
                pi_meta = discover_pi_custom_providers()
                custom_providers = list(pi_meta.get("providers") or [])
                if not offline and status.installed:
                    try:
                        discovered_custom = self.discover_models(
                            spec, command=status.resolved_command, force=force_probe or refresh,
                            cached_only=not (force_probe or discover or refresh), cwd=cwd,
                        )
                    except (OSError, RuntimeError, ValueError) as exc:
                        discovered_custom = _model_ids([*pi_meta.get("models", []), *native_custom])
                        status = replace(status, warnings=[*status.warnings, f"Pi model discovery failed: {exc}"])
                else:
                    discovered_custom = _model_ids([*pi_meta.get("models", []), *native_custom])
            custom_models = _model_ids([*configured_custom, *discovered_custom])
            discovered = _model_ids([*pool_models, *discovered_custom])
            configured = configured_custom
            efforts = list(REASONING_EFFORTS)
            candidates = _model_ids([*pool_models, *custom_models])
            mode = "auto"
            models = list(candidates)
        else:
            pool_models = []
            custom_models = []
            custom_providers = []
            efforts = []
            if spec.capabilities.reasoning_effort:
                efforts = list(REASONING_EFFORTS[:3 if spec.id == "opencode" else 5])
            discovered = []
            if not offline and (spec.id in _PRESETS or (dynamic and status.installed)):
                try:
                    discovered = self.discover_models(
                        spec, command=status.resolved_command, force=force_probe or refresh,
                        cached_only=not (force_probe or discover or refresh), cwd=cwd,
                    )
                except (OSError, RuntimeError, ValueError) as exc:
                    status = replace(status, warnings=[*status.warnings, f"Model discovery failed: {exc}"])
            if store_data is None:
                store_data = self.store.load()
            selection = store_data.get("model_selections", {}).get(spec.id, {})
            mode = selection.get("mode", "auto")
            if mode == "selected":
                models = _model_ids(selection.get("ids", []))
            else:
                models = _model_ids([*configured, *discovered, *presets])
            candidates = _model_ids([*discovered, *configured, *presets, *models])
        desc = config.get("description", f"{spec.name} · " + ("Codex account pool" if pool else "Independent CLI"))
        return dict(
            id=spec.id, name=spec.name, name_zh=spec.name, description=desc,
            description_zh=config.get("description", f"{spec.name} · " + ("Codex 账户池" if pool else "独立命令行")),
            builtin=spec.kind != "custom", kind=spec.kind, account_policy=spec.account_policy,
            enabled=spec.enabled, executable=exe, **asdict(status),
            auth_hint="Uses Codex account pool" if pool else f"Configure authentication in {spec.name}",
            auth_hint_zh="使用 Codex 账户池" if pool else f"请在 {spec.name} 中配置认证",
            default_model=prefs.get("primary_model") if pool else spec.default_model,
            models=models, pool_models=pool_models, custom_models=custom_models,
            custom_providers=custom_providers,
            model_selection_mode=mode, selected_models=list(models),
            preset_models=presets, candidate_models=candidates,
            configured_models=configured, discovered_models=discovered, supported_efforts=efforts,
            supports_model_discovery=pool or dynamic or spec.id in _PRESETS, capabilities=asdict(spec.capabilities),
            revision=spec.revision, custom_config=spec.custom_config,
        )

    def snapshot(self, prefs, *, force_probe=False, codex_runtime=None, pi_status=None, offline=False, cwd=None):
        data = self.store.load()
        native = {"codex": codex_runtime, "pi": pi_status}
        specs = [self._builtin_spec(eid, data) for eid in self.builtins]
        specs.extend(custom_spec(c) for c in data["custom_engines"])
        return {
            "active_engine": prefs.get("execution_engine", "codex"),
            "engines_revision": data["revision"],
            "engines": [self.summary(s, prefs, force_probe=force_probe, native=native.get(s.id), offline=offline,
                                     store_data=data, cwd=cwd) for s in specs],
        }

    def list_engines(self, prefs, *, force_probe=False, codex_runtime=None, pi_status=None) -> list[dict[str, Any]]:
        return self.snapshot(prefs, force_probe=force_probe, codex_runtime=codex_runtime, pi_status=pi_status)["engines"]
