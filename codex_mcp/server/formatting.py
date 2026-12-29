"""Structured content size bounding and compact MCP tool output formatting."""

from __future__ import annotations

import json
from typing import Any, Callable

from codex_mcp.prefs import EXECUTION_ENGINES
from codex_mcp.tool_registry import HANDOFF_INTERNAL_TOOLS as HANDOFF_TOOLS
from codex_mcp.tool_registry import INTERNAL_TO_PUBLIC, public_name_for


MAX_STRUCTURED_BYTES = 512 * 1024
AGY_QUOTA_ALERT_TOOLS = HANDOFF_TOOLS | {"codex_start_task", "codex_dispatch_wave"}


def _bound_structured_content(
    data: dict[str, Any], *, max_bytes: int | None = None,
) -> dict[str, Any]:
    cap_bytes = MAX_STRUCTURED_BYTES if max_bytes is None else max_bytes

    def size(value: Any) -> int:
        return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    progress_caps = {"steps": 40, "plan": 24}
    if size(data) <= cap_bytes:
        for key, cap in progress_caps.items():
            items = data.get(key)
            if isinstance(items, list) and len(items) > cap:
                data = {**data, key: items[-cap:] if key == "steps" else items[:cap]}
        return data

    controls = {
        "job_id", "status", "tool", "result", "quota_disposition", "agy_quota_disposition",
        "decision", "decision_id", "revision", "state", "resumed_job_id", "action_required",
    }
    marker = "structured_content_truncated"
    suffix = "\n...[truncated for UI]"
    nested_list_caps = {"changed_files": 40, **progress_caps}

    def trim(value: Any, limit: int, key: str = "") -> Any:
        if isinstance(value, dict):
            return {k: trim(v, limit, k) for k, v in value.items()}
        if isinstance(value, list):
            cap_items = nested_list_caps.get(key)
            sliced = value
            if cap_items is not None and len(value) > cap_items:
                sliced = value[-cap_items:] if key == "steps" else value[:cap_items]
            return [trim(item, limit) for item in sliced]
        if isinstance(value, str):
            if not limit and key in controls:
                return value
            cap = min(limit, 2000) if key == "diff_stat" else limit
            if len(value) > cap:
                return value[:cap - len(suffix)] + suffix if cap else ""
        return value

    bounded = trim(data, 4000)
    bounded[marker] = True
    excess = size(bounded) - cap_bytes
    if excess <= 0:
        return bounded

    lists: list[tuple[int, list[Any], bool]] = []

    def collect_lists(value: Any, key: str = "") -> None:
        if isinstance(value, list) and value:
            lists.append((size(value), value, key == "steps"))
        elif isinstance(value, dict):
            for name, child in value.items():
                collect_lists(child, name)

    collect_lists(bounded)
    for cost, items, keep_tail in sorted(lists, key=lambda pair: pair[0], reverse=True):
        budget = cost - excess
        if budget < 2:
            items.clear()
            excess -= cost - 2
            continue
        lo, hi = 0, len(items)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if size(items[-mid:] if keep_tail else items[:mid]) <= budget:
                lo = mid
            else:
                hi = mid - 1
        if keep_tail:
            del items[:len(items) - lo]
        else:
            del items[lo:]
        return bounded

    for limit in (512, 0):
        bounded = trim(bounded, limit)
        if size(bounded) <= cap_bytes:
            return bounded

    def compact(record: dict[str, Any], *, controls_only: bool) -> dict[str, Any]:
        out = {}
        for key, value in record.items():
            if controls_only and key not in controls:
                continue
            if isinstance(value, dict):
                value = compact(value, controls_only=controls_only) if key in controls else {}
            out[key] = value
        return out

    bounded = compact(bounded, controls_only=False)
    if size(bounded) <= cap_bytes:
        return bounded
    core = compact(bounded, controls_only=True)
    core[marker] = True
    if size(core) > cap_bytes:
        for key in sorted(core, key=lambda k: size(core[k]), reverse=True):
            if isinstance(core[key], dict):
                core[key] = {}
                if size(core) <= cap_bytes:
                    break
    return core


def _quota_choice_directive(disposition: dict[str, Any]) -> str:
    action = disposition.get("action_required")
    if action == "handback_local":
        wrapup = disposition.get("wrapup")
        if not isinstance(wrapup, dict):
            return ""
        owner = wrapup.get("owner") or "antigravity"
        summary = " ".join(str(wrapup.get("summary") or "").split())
        summary_note = f" Wrap-up summary ({owner}): {summary}" if summary else ""
        return (
            f"\nTask handed back to Antigravity.{summary_note} "
            "First inspect git status/diff and confirm wrap-up of Codex's completed work before continuing remaining tasks locally."
        )
    if action == "wait_for_reset":
        wait_sec = disposition.get("resume_wait_sec")
        resets_iso = disposition.get("resets_at_iso") or "unknown"
        standby_note = (
            f" via standby account '{disposition['reset_account_label']}'"
            if disposition.get("reset_is_standby") and disposition.get("reset_account_label")
            else ""
        )
        return (
            f"\nAuto-wait policy active (resets_at={resets_iso}{standby_note}, resume_wait_sec={wait_sec}, includes +60s quota refresh buffer). "
            f"Call schedule(DurationSeconds={wait_sec}, Prompt=<self-contained resume brief>) and end your turn with no further tool calls "
            "so Reactive Wakeup automatically continues the task after quota resets without requiring the user to reply."
        )
    if action != "ask_user_choice":
        return ""
    source = str(disposition.get("source") or "codex").upper()
    choices = json.dumps(disposition["available_choices"], ensure_ascii=False, separators=(",", ":"))
    standby_note = (
        f" Earliest pool reset is {disposition.get('resets_at_iso') or 'unknown'} via standby account '{disposition['reset_account_label']}' (use this earliest reset time in the prompt/timer)."
        if disposition.get("reset_is_standby") and disposition.get("reset_account_label")
        else ""
    )
    manual_note = (
        " If the user selects manual_resume, sync via agy-codex-resolve-quota-decision(action='manual_resume'), "
        "do NOT call schedule or hand back locally, and end your turn to wait for the user's manual reply to continue."
        if "manual_resume" in disposition["available_choices"]
        else ""
    )
    return (
        f"\nCall ask_question (source={source}) with the listed available_choices {choices} "
        f"instead of silently falling back or retrying.{standby_note}{manual_note}"
    )


def _format_quota_disposition(disposition: dict[str, Any]) -> str:
    header = (
        f"[Quota Disposition | Source: {disposition.get('source', 'codex')} | "
        f"Action: {disposition.get('action_required')} | Policy: {disposition.get('policy')}]"
    )
    payload = json.dumps(disposition, ensure_ascii=False, separators=(",", ":"))
    return f"{header}\n{payload}{_quota_choice_directive(disposition)}"


def _quota_window_label(window_minutes: Any, fallback: str) -> str:
    if type(window_minutes) is int and window_minutes > 0:
        if window_minutes == 10080:
            return "Weekly"
        if window_minutes >= 1440 and window_minutes % 1440 == 0:
            return f"{window_minutes // 1440}d"
        if window_minutes >= 60 and window_minutes % 60 == 0:
            return f"{window_minutes // 60}h"
        return f"{window_minutes}m"
    return fallback


def _fmt_task_status(data: dict[str, Any], quota: Any, agy_quota: Any) -> str:
    job_tool = data.get("tool") or "unknown"
    header = (
        f"[Codex Job | Tool: {INTERNAL_TO_PUBLIC.get(job_tool, job_tool)} | Job: {data['job_id']} | "
        f"Status: {data['status']} | Progress: {data.get('progress_note') or 'pending'}]"
    )
    if quota:
        header = header[:-1] + f" | QuotaAction: {quota['action_required']} | Policy: {quota['policy']}]"
    if agy_quota:
        header = header[:-1] + f" | AGY Quota Alert: {agy_quota['status']} (action={agy_quota['action_required']})]"
    return header


def _fmt_list_models(data: dict[str, Any], _quota: Any, agy_quota: Any) -> str:
    header = (
        f"[Codex Default Model: {data.get('configured_default_model') or 'unknown'} | "
        f"Default Reasoning: {data.get('configured_default_reasoning_effort') or 'unknown'} | "
        f"Binary: {data.get('codex_exe')}]"
    )
    if agy_quota:
        header = header[:-1] + f" | AGY Quota: {agy_quota['status']} (action={agy_quota['action_required']})]"
    return header


def _fmt_quota(data: dict[str, Any], _quota: Any, _agy_quota: Any) -> str:
    parts: list[str] = []
    primary = data.get("primary")
    secondary = data.get("secondary")
    if isinstance(primary, dict) and primary.get("remaining_percent") is not None:
        parts.append(f"{_quota_window_label(primary.get('window_minutes'), '5h')} Remaining: {primary.get('remaining_percent')}%")
    if isinstance(secondary, dict) and secondary.get("remaining_percent") is not None:
        parts.append(f"{_quota_window_label(secondary.get('window_minutes'), 'Weekly')} Remaining: {secondary.get('remaining_percent')}%")
    return f"[Codex Quota | {' | '.join(parts)}]" if parts else "[Codex Quota | Unavailable]"


def _fmt_profiles(data: dict[str, Any], _quota: Any, _agy_quota: Any) -> str:
    act = data.get("action") or "list"
    prof_obj = data.get("profile") if isinstance(data.get("profile"), dict) else None
    if prof_obj:
        return f"[Domain Profiles:{act} | {prof_obj.get('name_zh') or prof_obj.get('name')} ({prof_obj.get('id')})]"
    return f"[Domain Profiles:{act} | Builtin: {data.get('builtin_count', 0)} | Custom: {data.get('custom_count', 0)}]"


def _fmt_review(data: dict[str, Any], _quota: Any, _agy_quota: Any) -> str:
    verdict = str(data.get("verdict") or "unknown").upper()
    header = (
        f"[Codex Review: {verdict} | Round: {data.get('review_round', 1)}/{data.get('max_rounds', 2)} | "
        f"Blockers: {len(data.get('blockers') or [])} | Suggestions: {len(data.get('suggestions') or [])} | "
        f"Model: {data.get('model') or 'unknown'} | Reasoning: {data.get('reasoning_effort') or 'unknown'} | "
        f"Thread: {data.get('thread_id') or 'pending'}]"
    )
    qw = data.get("quota_warning")
    if isinstance(qw, dict) and qw.get("used_percent") is not None:
        header = header[:-1] + f" | 5h Quota Warning: {qw['used_percent']}% used]"
    return header


def _fmt_default_execution(data: dict[str, Any]) -> str:
    extras: list[str] = []
    violations = data.get("scope_violations") or []
    if violations:
        extras.append(f"Scope Violations: {len(violations)}")
    qw = data.get("quota_warning")
    if isinstance(qw, dict) and qw.get("used_percent") is not None:
        extras.append(f"5h Quota Warning: {qw['used_percent']}% used")
    suffix = f" | {' | '.join(extras)}" if extras else ""
    return (
        f"[Codex Model: {data.get('model') or 'unknown'} | Reasoning: {data.get('reasoning_effort') or 'unknown'} | "
        f"Sandbox: {data.get('sandbox') or 'unknown'} | Thread: {data.get('thread_id') or 'pending'}{suffix}]"
    )


_HEADER_FORMATTERS: dict[str, Callable[[dict[str, Any], Any, Any], str]] = {
    "codex_task_status": _fmt_task_status,
    "codex_list_models": _fmt_list_models,
    "codex_app_models": _fmt_list_models,
    "codex_manage_threads": lambda d, _q, _a: f"[Codex Threads Action: {d.get('action')}]",
    "codex_app_threads": lambda d, _q, _a: f"[Codex Threads Action: {d.get('action')}]",
    "codex_clear_telemetry": lambda _d, _q, _a: "[Codex Telemetry Cleared]",
    "codex_app_quota": _fmt_quota,
    "codex_use_reset_credit": lambda d, _q, _a: f"[Codex Reset Credit: {d.get('outcome') or ('eligible' if d.get('eligible') else 'ineligible')}]",
    "codex_app_consume_reset_credit": lambda d, _q, _a: f"[Codex Reset Credit: {d.get('outcome') or ('eligible' if d.get('eligible') else 'ineligible')}]",
    "codex_app_tibo_status": lambda d, _q, _a: f"[Tibo Reset Monitor: {'ALERT' if d.get('has_alert') else 'CLEAR'} | Handle: @{d.get('handle') or 'thsottiaux'}]",
    "codex_app_tibo_dismiss": lambda d, _q, _a: f"[Tibo Reset Monitor: {'ALERT' if d.get('has_alert') else 'CLEAR'} | Handle: @{d.get('handle') or 'thsottiaux'}]",
    "codex_app_accounts_status": lambda d, _q, _a: (
        f"[Codex Accounts | Active: {(d.get('pool') if isinstance(d.get('pool'), dict) else d).get('active_account_id') or 'default'} | "
        f"Healthy: {(d.get('pool') if isinstance(d.get('pool'), dict) else d).get('healthy_accounts', 0)}/{(d.get('pool') if isinstance(d.get('pool'), dict) else d).get('total_accounts', 1)}]"
    ),
    "codex_app_global_rules": lambda d, _q, _a: (
        f"[Codex Global Rules | {d['action']} ({d['scope']}) | Status: {d['summary_status']} | "
        f"Changed: {d['counts']['changed']}/{d['counts']['total']}]"
    ),
    "codex_app_pi_agent": lambda d, _q, _a: (
        f"[{d['action']} | Revision: {d['engines_revision']} | Preview: {d.get('dry_run', False)}]"
        if d.get("action") in ("engine_import", "engine_export") else
        f"[Engine: {d['engine_id']} | Models: {len(d['models'])}]"
        if d.get("action") == "engine_models" else
        f"[{d['action']} | Engine: {d.get('engine_id') or d.get('active_engine')} | OK: {d['ok']}]"
        if d.get("action", "").startswith("engine_") else
        f"[Codex CLI | Action: {d['action']} | OK: {d['ok']} | Source: {d['codex_runtime']['source']}]"
        if d.get("action") in ("setup_codex", "remove_managed_codex") else
        f"[Pi Agent | Action: {d.get('action') or 'status'} | Ready: {bool((d.get('status') if isinstance(d.get('status'), dict) else d).get('ready'))} | "
        f"Version: {(d.get('status') if isinstance(d.get('status'), dict) else d).get('version') or 'none'} | "
        f"Engine: {(d.get('status') if isinstance(d.get('status'), dict) else d).get('execution_engine') or 'codex'}]"
    ),
    "codex_app_warmup": lambda d, _q, _a: (
        f"[Codex Daily Warmup: {'ON' if ((d.get('warmup') if isinstance(d.get('warmup'), dict) else d).get('config') or {}).get('enabled') else 'OFF'} | "
        f"Slots: {','.join(((d.get('warmup') if isinstance(d.get('warmup'), dict) else d).get('config') or {}).get('times') or []) or '08:00'}]"
    ),
    "codex_app_get_prefs": lambda d, _q, _a: f"[Codex Preferences | Mode: {d.get('effective_mode')} | Model: {d.get('primary_model')}]",
    "codex_app_set_prefs": lambda d, _q, _a: f"[Codex Preferences | Mode: {d.get('effective_mode')} | Model: {d.get('primary_model')}]",
    "codex_app_adopt_session": lambda d, _q, _a: f"[Codex Preferences | Mode: {d.get('effective_mode')} | Model: {d.get('primary_model')}]",
    "codex_app_quota_decisions": lambda d, _q, _a: (
        f"[Quota Decisions | Active: {d.get('active_count', 0)} | "
        f"CodexHealthy: {d.get('codex_healthy')} | AGY: {d.get('agy_status') or 'unknown'}]"
    ),
    "codex_app_resolve_quota_decision": lambda d, _q, _a: (
        f"[Quota Decision Resolve | Outcome: {d.get('outcome')} | "
        f"ID: {(d.get('decision') or {}).get('decision_id') or 'none'} | State: {(d.get('decision') or {}).get('state') or 'unknown'}]"
    ),
    "codex_resolve_quota_decision": lambda d, _q, _a: (
        f"[Quota Decision Resolve | Outcome: {d.get('outcome')} | "
        f"ID: {(d.get('decision') or {}).get('decision_id') or 'none'} | State: {(d.get('decision') or {}).get('state') or 'unknown'}]"
    ),
    "codex_route": lambda d, _q, _a: (
        f"[Codex Route v3 | Profile: {(d.get('profile') or {}).get('id') or 'auto'} | "
        f"Pattern: {d.get('collaboration_pattern') or 'solo_fast'} | Risk: {d.get('risk_level') or 'low'} | "
        f"Owner: {d.get('owner') or 'antigravity'} | "
        f"Efforts: {((d.get('effort_budget') or {}).get('efforts') or {}).get('plan', '?')}/"
        f"{((d.get('effort_budget') or {}).get('efforts') or {}).get('execute', '?')}/"
        f"{((d.get('effort_budget') or {}).get('efforts') or {}).get('review', '?')} | "
        f"QuotaZone: {(d.get('effort_budget') or {}).get('quota_zone') or 'unknown'}]"
    ),
    "codex_dispatch_wave": lambda d, _q, _a: (
        f"[Codex Wave | ID: {d.get('wave_id')} | Status: {d.get('status')} | "
        f"Layer: {int(d.get('current_layer', 0)) + 1}/{d.get('layer_count', 1)} | "
        f"Done: {(d.get('aggregated') or {}).get('completed_count', 0)}/{(d.get('aggregated') or {}).get('total_count', 0)} | "
        f"Failed: {(d.get('aggregated') or {}).get('failed_count', 0)}]"
    ),
    "codex_wave_status": lambda d, _q, _a: (
        f"[Codex Wave | ID: {d.get('wave_id')} | Status: {d.get('status')} | "
        f"Layer: {int(d.get('current_layer', 0)) + 1}/{d.get('layer_count', 1)} | "
        f"Done: {(d.get('aggregated') or {}).get('completed_count', 0)}/{(d.get('aggregated') or {}).get('total_count', 0)} | "
        f"Failed: {(d.get('aggregated') or {}).get('failed_count', 0)}]"
    ),
    "codex_build_decision_card": lambda d, _q, _a: (
        f"[Decision Diff Card | Profile: {d.get('profile_id')} | "
        f"Consensus: {d.get('consensus_count', 0)} | Forks: {d.get('fork_count', 0)} | "
        f"Irreversible: {d.get('irreversible_fork_count', 0)}]"
    ),
    "codex_app_launch_skill": lambda d, _q, _a: (
        f"[Launch Skill | Launched: {bool(d.get('launched'))} | "
        f"Conversation: {d.get('conversation_id') or 'clipboard_fallback'}]"
    ),
    "codex_profiles": _fmt_profiles,
    "codex_app_playbook": lambda d, _q, _a: (
        f"[Closed-Loop Playbook | Reviews: {(d.get('quality_summary') or {}).get('total_reviews', 0)} | "
        f"FirstPass: {(d.get('quality_summary') or {}).get('first_pass_rate')}%]"
    ),
    "codex_review": _fmt_review,
}
for _acc_tool in ("codex_app_accounts_import", "codex_app_accounts_switch", "codex_app_accounts_remove"):
    _HEADER_FORMATTERS[_acc_tool] = _HEADER_FORMATTERS["codex_app_accounts_status"]


def _format_tool_output(tool_name: str, data: dict[str, Any]) -> str:
    quota = data.get("quota_disposition")
    agy_quota = data.get("agy_quota_disposition")

    if tool_name == "codex_agents":
        engine = data.get("engine")
        if engine:
            detail = f"{engine['id']} | Models: {len(engine['models'])} | Candidates: {len(engine['candidate_models'])}"
        else:
            ids = ', '.join(e['id'] for e in data.get('engines', []))
            detail = f"Active: {data.get('active_engine')} | Engines: {ids}"
        return f"[Codex Agents:{data.get('action')} | {detail} | Revision: {data.get('engines_revision')}]"

    if tool_name == "codex_open_status":
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        prefs = data.get("prefs") or {}
        session_key = data.get("session_key") or "unbound"
        enabled = prefs.get("codex_enabled")
        enabled_str = str(enabled).lower() if isinstance(enabled, bool) else "unknown"
        mode = prefs.get("effective_mode") or prefs.get("mode") or "unknown"
        guard = (data.get("quota") or {}).get("quota_guard") or {}
        default_engine = prefs.get("execution_engine") or "codex"
        stage_bindings = prefs.get("stage_bindings") or {}
        uses_codex_pool = any(
            ((stage_bindings.get(stg) or {}).get("engine_id") or default_engine) in EXECUTION_ENGINES
            for stg in ("plan", "execute", "review")
        )
        guard_suffix = ""
        if uses_codex_pool:
            if guard.get("paused"):
                guard_suffix = f" | QuotaGuard: PAUSED(5h<={guard.get('threshold_percent', 5)}%, resets_at={guard.get('resets_at_iso') or guard.get('resets_at')})"
            elif data.get("codex_quota_unavailable"):
                guard_suffix += " | CodexQuota: UNAVAILABLE"
        if agy_quota:
            guard_suffix += (
                f" | AGYQuota: {agy_quota['status']}(action={agy_quota['action_required']}, "
                f"resets_at={agy_quota['resets_at_iso'] or 'unknown'})"
            )
        header = (
            f"[AGY-Codex Status | Session: {session_key} | Enabled: {enabled_str} | Mode: {mode} | "
            f"Active: {len(active)} | Today: {stats.get('today_calls', 0)} | "
            f"Total: {stats.get('total_calls', 0)} | Tokens: {stats.get('total_tokens', 0)}{guard_suffix}]"
        )
        dispositions = (guard.get("disposition") if uses_codex_pool else None, agy_quota)
        return "\n".join([header, *(_format_quota_disposition(item) for item in dispositions if item)])

    if tool_name == "codex_open_monitor":
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        return (
            f"[AGY-Codex Hub | Active: {len(active)} | "
            f"Today: {stats.get('today_calls', 0)} | Total: {stats.get('total_calls', 0)} | "
            f"Tokens: {stats.get('total_tokens', 0)}]"
        )

    if tool_name == "codex_get_telemetry":
        if data.get("unchanged"):
            return f"[AGY-Codex Hub | Unchanged | rev={data.get('revision') or ''}]"
        stats = data.get("stats") or {}
        active = data.get("active_calls") or []
        header = (
            f"[AGY-Codex Hub | Active: {len(active)} | "
            f"Today: {stats.get('today_calls', 0)} | Total: {stats.get('total_calls', 0)} | "
            f"Tokens: {stats.get('total_tokens', 0)}]"
        )
    elif tool_name == "codex_app_health":
        if data.get("ui_bundle"):
            return (
                f"[Codex UI Bundle: {data.get('ui_bundle')} | "
                f"hash={data.get('build_hash') or ''} | "
                f"chunk {data.get('chunk_index', 0) + 1}/{data.get('total_chunks', 1)}]"
            )
        status = "OK" if data.get("ok") else "DEGRADED"
        header = f"[Codex Health: {status} | Protocol: {data.get('protocol') or 'official'} | Auth: {data.get('auth_mode') or 'unknown'}]"
    elif data.get("handed_off") and tool_name in HANDOFF_TOOLS:
        header = (
            f"[Codex Handoff | Tool: {public_name_for(tool_name)} | Job: {data['job_id']} | Status: running | "
            f"Model: {data.get('model') or 'pending'} | Thread: {data.get('thread_id') or 'pending'}]"
        )
    elif (formatter := _HEADER_FORMATTERS.get(tool_name)) is not None:
        header = formatter(data, quota, agy_quota)
    else:
        header = _fmt_default_execution(data)

    if agy_quota and tool_name in AGY_QUOTA_ALERT_TOOLS:
        header = header[:-1] + f" | AGY Quota Alert: {agy_quota['status']} (action={agy_quota['action_required']})]"
    compact = {k: v for k, v in data.items() if k not in ("steps", "plan") or not isinstance(v, list)}
    if isinstance(compact.get("tool"), str):
        compact["tool"] = INTERNAL_TO_PUBLIC.get(compact["tool"], compact["tool"])
    directives = [
        text for item in (quota, agy_quota)
        if isinstance(item, dict) and (text := _quota_choice_directive(item))
    ]
    return f"{header}\n{json.dumps(compact, ensure_ascii=False, separators=(',', ':'))}{''.join(directives)}"
