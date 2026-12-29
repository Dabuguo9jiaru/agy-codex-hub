from dataclasses import dataclass

from .cli_runner import check_capability
from .contracts import EngineSpec
from .providers import is_custom_provider_model, split_provider_model


@dataclass(frozen=True)
class ResolvedStageBinding:
    stage: str
    engine_id: str
    engine_revision: int
    account_policy: str
    model: str | None
    reasoning_effort: str | None
    model_locked: bool
    spec: EngineSpec
    model_provider: str | None = None


def resolve_stage_binding(registry, prefs, stage, *, explicit_engine=None, explicit_model=None,
                          explicit_effort=None, sandbox=None) -> ResolvedStageBinding:
    if stage not in ("plan", "execute", "review"):
        raise ValueError(f"Unknown stage '{stage}'")
    entry = prefs.get("stage_bindings", {}).get(stage) or {}
    engine = entry.get("engine_id") or prefs.get("execution_engine", "codex")
    spec = registry.resolve(explicit_engine or engine)
    if sandbox is not None:
        check_capability(spec, sandbox)
    if spec.id != engine:
        entry = {}
    locked = entry.get("model") or None
    effort = entry.get("reasoning_effort") or None
    if spec.account_policy == "independent":
        if locked and not spec.capabilities.model_selection:
            raise ValueError(f"Engine '{spec.id}' does not support model selection (missing model_flag).")
        model = (explicit_model or "").strip() or locked or spec.default_model
        if not spec.capabilities.model_selection:
            model = None
        if model:
            selection = registry.store.load().get("model_selections", {}).get(spec.id)
            if isinstance(selection, dict) and selection.get("mode") == "selected":
                allowed_ids = selection.get("ids") or []
                if model not in allowed_ids:
                    raise ValueError(
                        f"Model '{model}' is not in the recognized model catalog for engine '{spec.id}'. "
                        "Re-enable it in the Agents tab or select another model."
                    )
        effort = (explicit_effort or effort) if spec.capabilities.reasoning_effort else None
        return ResolvedStageBinding(stage, spec.id, spec.revision, spec.account_policy, model, effort, bool(locked), spec)

    if prefs.get("mode") == "manual":
        model = locked or prefs.get("primary_model") or prefs["manual_model"]
        effort = effort or prefs["manual_reasoning_effort"]
    else:
        # Unspecified pool options are filled by profile and quota policy.
        model = locked or explicit_model
        effort = effort or explicit_effort
    # A named pool engine and model are supplied together by smoke tests and saved jobs.
    if explicit_engine and spec.account_policy == "codex_pool":
        model = explicit_model or model
        effort = explicit_effort or effort

    model_provider: str | None = None
    effective_policy = spec.account_policy
    if spec.id in ("codex", "pi") and is_custom_provider_model(model):
        prov, bare = split_provider_model(model)
        if prov and bare:
            model = f"{prov}/{bare}"
            model_provider = prov
            effective_policy = "independent"
            if not effort:
                effort = (prefs.get("auto_effort_by_stage") or {}).get(stage) or "high"
    return ResolvedStageBinding(
        stage, spec.id, spec.revision, effective_policy, model, effort, bool(locked), spec,
        model_provider=model_provider,
    )
