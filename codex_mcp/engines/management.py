import os
import time

from .registry import custom_spec
from .store import validate_config


class EngineManagementService:
    def __init__(self, client):
        self.client = client
        self.registry = client.engine_registry

    def handle(
        self, action, *, prefs, session_key, engine_id, engine, expected_revision,
        run_smoke_prompt, cwd, force_probe, create_only=False,
        test_model=None, refresh=False, models=None, default_model=None,
        model_selection_mode: str | None = None, selected_models: list[str] | None = None,
        bundle=None, conflict_policy="skip", dry_run=False,
    ):
        client = self.client
        store = self.registry.store
        if engine_id is not None and not isinstance(engine_id, str):
            raise ValueError("engine_id must be a string")
        extra = {}
        if action == "engine_export":
            extra["bundle"] = store.export_bundle()
        elif action == "engine_import":
            extra = store.import_engines(bundle, conflict_policy=conflict_policy, dry_run=dry_run,
                                         expected_revision=expected_revision)
            if not dry_run:
                extra["engines"] = self.registry.snapshot(prefs, offline=True)["engines"]
        elif action == "engine_models":
            engine_id = engine_id or prefs["execution_engine"]
            if any(v is not None for v in (models, default_model, model_selection_mode, selected_models)):
                expected = store.load()["revision"] if expected_revision is None else expected_revision
                store.save_engine_models(engine_id, models=models, default_model=default_model,
                                         model_selection_mode=model_selection_mode, selected_models=selected_models,
                                         expected_revision=expected)
                status = client.manage_pi_agent(action="status", session_key=session_key, cwd=cwd)
                extra = {k: status[k] for k in ("engines", "active_engine", "engines_revision")}
                summary = next(e for e in extra["engines"] if e["id"] == engine_id)
            else:
                data = store.load()
                spec = self.registry.get(engine_id)
                native = None
                if spec.account_policy == "codex_pool":
                    status = client.manage_pi_agent(action="status", session_key=session_key)
                    runtime = status["codex_runtime"] if engine_id == "codex" else status
                    pool_live_models = []
                    try:
                        live = client.list_models(session_key=session_key, _ignore_disabled=True)
                        pool_live_models = live.get("models") or []
                    except Exception:
                        pool_live_models = []
                    extra_custom = (
                        client.discover_codex_provider_models(refresh=bool(refresh))
                        if engine_id == "codex" and hasattr(client, "discover_codex_provider_models")
                        else []
                    )
                    native = {**runtime, "models": pool_live_models, "custom_models": extra_custom}
                summary = self.registry.summary(spec, prefs, native=native, discover=True, refresh=refresh, cwd=cwd,
                                                store_data=data)
                extra["engines_revision"] = data["revision"]
            extra["engine"] = summary
            extra.update({k: summary[k] for k in ("models", "pool_models", "custom_models", "custom_providers",
                                                  "discovered_models", "configured_models", "preset_models",
                                                  "candidate_models", "model_selection_mode", "selected_models",
                                                  "default_model", "supported_efforts")})
        elif action == "engine_save":
            saved = store.save(engine, expected_revision=expected_revision, create_only=bool(create_only))
            engine_id = saved["id"]
            extra["engine"] = self.registry.summary(custom_spec(saved), prefs)
        elif action == "engine_delete":
            if not engine_id:
                raise ValueError("engine_id is required")
            with client._lifecycle_lock:
                with client._state_lock:
                    active = any(t.engine_id == engine_id for t in client._external_active_turns.values())
                if active or client.job_manager.engine_running(engine_id):
                    raise ValueError(f"Engine '{engine_id}' has running jobs. Cancel or finish them before deletion.")
                store.delete(engine_id, expected_revision=expected_revision)
                extra["deleted_id"] = engine_id
        elif action in ("engine_select", "engine_reset"):
            if action == "engine_reset":
                engine_id = "codex"
            if not engine_id:
                raise ValueError("engine_id is required")
            self.registry.resolve(engine_id)
            prefs = client.set_prefs({"execution_engine": engine_id}, session_key=session_key)
            extra["execution_engine"] = engine_id
        elif action in ("engine_probe", "engine_test"):
            started = time.monotonic()
            revision_before = store.load()["revision"]
            spec = (custom_spec(validate_config(engine)) if engine is not None else
                    self.registry.get(engine_id or prefs["execution_engine"]))
            engine_id = spec.id
            clean_test_model = test_model.strip() if isinstance(test_model, str) else ""
            if action == "engine_test" and clean_test_model and not spec.capabilities.model_selection:
                raise ValueError(f"Engine '{spec.id}' does not support model selection (missing model_flag).")
            if spec.account_policy == "codex_pool":
                status = client.manage_pi_agent(action="status", session_key=session_key)
                native = status["codex_runtime"] if engine_id == "codex" else status
                summary = self.registry.summary(spec, prefs, force_probe=True, native=native, cwd=cwd)
            else:
                summary = self.registry.summary(spec, prefs, force_probe=True, cwd=cwd)
            extra.update(engine=summary, ok=summary["ready"], error=summary["error"], mode="probe",
                         version=summary["version"], executable=summary["executable"],
                         engines_revision=revision_before)
            if action == "engine_test" and run_smoke_prompt and summary["ready"]:
                args = dict(prompt="Reply only OK.", cwd=cwd or os.getcwd(), session_key=session_key,
                            timeout_sec=30, model=clean_test_model or None)
                if spec.account_policy == "codex_pool":
                    extra["result"] = client.ask(**args, _execution_engine=engine_id)
                else:
                    extra["result"] = client._execute_external_turn(spec, sandbox="read-only", persist=False, **args)
                tested_model = (clean_test_model or summary["default_model"]) if spec.capabilities.model_selection else None
                extra.update(mode="smoke_prompt", output_preview=extra["result"]["text"][:240],
                             tested_model=tested_model, confirmed_model=extra["result"].get("model"))
            extra["duration_ms"] = int((time.monotonic() - started) * 1000)
        elif action != "engine_list":
            raise ValueError(f"Unknown engine action: {action}")
        if action in ("engine_list", "engine_save", "engine_delete"):
            status = client.manage_pi_agent(action="status", session_key=session_key, force_probe=force_probe)
            extra.update({k: status[k] for k in ("engines", "active_engine", "engines_revision")})
        revision = extra["engines_revision"] if "engines_revision" in extra else store.load()["revision"]
        return {"ok": True, "action": action, "engine_id": engine_id, "active_engine": prefs["execution_engine"],
                "engines_revision": revision, "revision": revision, **extra}
