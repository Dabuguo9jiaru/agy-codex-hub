"""Public MCP names and the stable IDs used by jobs, telemetry and quota decisions."""

from __future__ import annotations

from dataclasses import dataclass
import re
from types import MappingProxyType


@dataclass(frozen=True, slots=True)
class ToolSpec:
    internal_id: str
    public_name: str
    app_only: bool = False
    inject_session: bool = False
    fast_lane: bool = False
    handoff: bool = False
    core_doctor: bool = False
    agy_method: str | None = None


TOOL_SPECS = (
    # Hub
    ToolSpec("codex_open_monitor", "agy-codex-open-monitor"),
    ToolSpec("codex_open_status", "agy-codex-open-status", inject_session=True, fast_lane=True, core_doctor=True),
    ToolSpec("codex_resolve_quota_decision", "agy-codex-resolve-quota-decision", inject_session=True, fast_lane=True),
    ToolSpec("codex_build_decision_card", "agy-codex-build-decision-card", inject_session=True, fast_lane=True),
    ToolSpec("codex_profiles", "agy-codex-profiles", inject_session=True, fast_lane=True),
    ToolSpec("codex_agents", "agy-codex-agents", inject_session=True, fast_lane=True),
    ToolSpec("codex_app_launch_skill", "agy-codex-app-launch-skill", app_only=True, fast_lane=True),
    ToolSpec("codex_get_telemetry", "agy-codex-app-get-telemetry", app_only=True, fast_lane=True),
    ToolSpec("codex_clear_telemetry", "agy-codex-app-clear-telemetry", app_only=True, fast_lane=True),
    ToolSpec("codex_app_health", "agy-codex-app-health", app_only=True),
    ToolSpec("codex_app_get_prefs", "agy-codex-app-get-prefs", app_only=True, fast_lane=True),
    ToolSpec("codex_app_set_prefs", "agy-codex-app-set-prefs", app_only=True, fast_lane=True),
    ToolSpec("codex_app_playbook", "agy-codex-app-playbook", app_only=True, fast_lane=True),
    ToolSpec("codex_app_check_update", "agy-codex-app-check-update", app_only=True),
    ToolSpec("codex_app_apply_update", "agy-codex-app-apply-update", app_only=True),
    ToolSpec("codex_app_adopt_session", "agy-codex-app-adopt-session", app_only=True, fast_lane=True),
    ToolSpec("codex_app_quota_decisions", "agy-codex-app-quota-decisions", app_only=True, fast_lane=True),
    ToolSpec("codex_app_resolve_quota_decision", "agy-codex-app-resolve-quota-decision", app_only=True, fast_lane=True),
    # Codex
    ToolSpec("codex_route", "codex-route", inject_session=True, fast_lane=True, core_doctor=True),
    ToolSpec("codex_list_models", "codex-list-models", inject_session=True, core_doctor=True),
    ToolSpec("codex_ask", "codex-ask", inject_session=True, handoff=True, core_doctor=True),
    ToolSpec("codex_run_task", "codex-run-task", inject_session=True, handoff=True, core_doctor=True),
    ToolSpec("codex_start_task", "codex-start-task", inject_session=True, core_doctor=True),
    ToolSpec("codex_dispatch_wave", "codex-dispatch-wave", inject_session=True, core_doctor=True),
    ToolSpec("codex_wave_status", "codex-wave-status", core_doctor=True),
    ToolSpec("codex_review", "codex-review", inject_session=True, handoff=True, core_doctor=True),
    ToolSpec("codex_generate_image", "codex-generate-image", inject_session=True, handoff=True),
    ToolSpec("codex_task_status", "codex-task-status", core_doctor=True),
    ToolSpec("codex_cancel_task", "codex-cancel-task", fast_lane=True),
    ToolSpec("codex_manage_threads", "codex-manage-threads"),
    ToolSpec("codex_use_reset_credit", "codex-use-reset-credit"),
    ToolSpec("codex_app_quota", "codex-app-quota", app_only=True),
    ToolSpec("codex_app_models", "codex-app-models", app_only=True),
    ToolSpec("codex_app_threads", "codex-app-threads", app_only=True),
    ToolSpec("codex_app_consume_reset_credit", "codex-app-consume-reset-credit", app_only=True),
    ToolSpec("codex_app_tibo_status", "codex-app-tibo-status", app_only=True),
    ToolSpec("codex_app_tibo_dismiss", "codex-app-tibo-dismiss", app_only=True),
    ToolSpec("codex_app_accounts_status", "codex-app-accounts-status", app_only=True, fast_lane=True),
    ToolSpec("codex_app_accounts_import", "codex-app-accounts-import", app_only=True),
    ToolSpec("codex_app_accounts_switch", "codex-app-accounts-switch", app_only=True),
    ToolSpec("codex_app_accounts_remove", "codex-app-accounts-remove", app_only=True),
    ToolSpec("codex_app_global_rules", "codex-app-global-rules", app_only=True, fast_lane=True),
    ToolSpec("codex_app_pi_agent", "codex-app-pi-agent", app_only=True),
    ToolSpec("codex_app_warmup", "codex-app-warmup", app_only=True),
    # Antigravity Bridge RPC methods are independent of the MCP names.
    ToolSpec("codex_app_agy_overview", "agy-app-overview", app_only=True, agy_method="get_overview"),
    ToolSpec("codex_app_agy_refresh_quota", "agy-app-refresh-quota", app_only=True, agy_method="refresh_quota"),
    ToolSpec("codex_app_agy_switch_account", "agy-app-switch-account", app_only=True, agy_method="switch_account"),
    ToolSpec("codex_app_agy_set_auto_switch", "agy-app-set-auto-switch", app_only=True, agy_method="set_auto_switch"),
    ToolSpec("codex_app_agy_remove_account", "agy-app-remove-account", app_only=True, agy_method="remove_account"),
    ToolSpec("codex_app_agy_oauth_login", "agy-app-oauth-login", app_only=True, agy_method="oauth_login"),
    ToolSpec("codex_app_agy_warmup", "agy-app-warmup", app_only=True, agy_method="warmup"),
    ToolSpec("codex_agy_remote_status", "agy-remote-status", app_only=False, fast_lane=True, agy_method="remote_status"),
    ToolSpec("codex_agy_remote_switch", "agy-remote-switch", app_only=False, agy_method="remote_switch"),
)


def _validate_specs() -> None:
    if len(TOOL_SPECS) != 53:
        raise ValueError("Expected exactly 53 MCP tools")
    for field in ("internal_id", "public_name"):
        if len({getattr(spec, field) for spec in TOOL_SPECS}) != len(TOOL_SPECS):
            raise ValueError(f"Duplicate MCP tool {field}")
    for spec in TOOL_SPECS:
        if not re.fullmatch(r"(?:agy-codex|codex|agy)-[a-z0-9-]+", spec.public_name):
            raise ValueError(f"Invalid public MCP tool name: {spec.public_name!r}")


_validate_specs()
PUBLIC_TO_INTERNAL = MappingProxyType({s.public_name: s.internal_id for s in TOOL_SPECS})
INTERNAL_TO_PUBLIC = MappingProxyType({s.internal_id: s.public_name for s in TOOL_SPECS})
SESSION_KEY_PUBLIC_TOOLS = frozenset(s.public_name for s in TOOL_SPECS if s.inject_session)
CORE_DOCTOR_PUBLIC_TOOLS = frozenset(s.public_name for s in TOOL_SPECS if s.core_doctor)
FAST_INTERNAL_TOOLS = frozenset(s.internal_id for s in TOOL_SPECS if s.fast_lane)
HANDOFF_INTERNAL_TOOLS = frozenset(s.internal_id for s in TOOL_SPECS if s.handoff)
AGY_INTERNAL_TOOLS = frozenset(s.internal_id for s in TOOL_SPECS if s.agy_method)


def resolve_public_tool_name(name: object) -> str | None:
    """Only public names can select an execution lane."""
    return PUBLIC_TO_INTERNAL.get(name) if isinstance(name, str) else None


def public_name_for(internal_id: str) -> str:
    return INTERNAL_TO_PUBLIC[internal_id]


def is_legacy_tool_name(name: object) -> bool:
    return isinstance(name, str) and name in INTERNAL_TO_PUBLIC


class LegacyToolNameError(LookupError):
    """A known internal ID was used as an MCP name."""


def require_public_tool_name(name: str) -> str:
    """Resolve a call or explain how to migrate a stale client."""
    internal_id = resolve_public_tool_name(name)
    if internal_id is not None:
        return internal_id
    if is_legacy_tool_name(name):
        raise LegacyToolNameError(
            f"Tool '{name}' was renamed to '{public_name_for(name)}'. Please update your configuration and reload."
        )
    raise LookupError(f"Unknown tool: {name}")
