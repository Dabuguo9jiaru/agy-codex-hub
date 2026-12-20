/** Canonical public MCP tool names (single source of truth for UI bundles). */

export const MCP_TOOLS = {
  // Global / Hub tools (agy-codex-*, 13)
  OPEN_MONITOR: "agy-codex-open-monitor",
  OPEN_STATUS: "agy-codex-open-status",
  RESOLVE_QUOTA_DECISION: "agy-codex-resolve-quota-decision",
  APP_GET_TELEMETRY: "agy-codex-app-get-telemetry",
  APP_CLEAR_TELEMETRY: "agy-codex-app-clear-telemetry",
  APP_HEALTH: "agy-codex-app-health",
  APP_GET_PREFS: "agy-codex-app-get-prefs",
  APP_SET_PREFS: "agy-codex-app-set-prefs",
  APP_CHECK_UPDATE: "agy-codex-app-check-update",
  APP_APPLY_UPDATE: "agy-codex-app-apply-update",
  APP_ADOPT_SESSION: "agy-codex-app-adopt-session",
  APP_QUOTA_DECISIONS: "agy-codex-app-quota-decisions",
  APP_RESOLVE_QUOTA_DECISION: "agy-codex-app-resolve-quota-decision",

  // Codex-specific tools (codex-*, 20)
  CODEX_LIST_MODELS: "codex-list-models",
  CODEX_ASK: "codex-ask",
  CODEX_RUN_TASK: "codex-run-task",
  CODEX_START_TASK: "codex-start-task",
  CODEX_REVIEW: "codex-review",
  CODEX_GENERATE_IMAGE: "codex-generate-image",
  CODEX_TASK_STATUS: "codex-task-status",
  CODEX_CANCEL_TASK: "codex-cancel-task",
  CODEX_MANAGE_THREADS: "codex-manage-threads",
  CODEX_USE_RESET_CREDIT: "codex-use-reset-credit",
  CODEX_APP_QUOTA: "codex-app-quota",
  CODEX_APP_MODELS: "codex-app-models",
  CODEX_APP_THREADS: "codex-app-threads",
  CODEX_APP_CONSUME_RESET_CREDIT: "codex-app-consume-reset-credit",
  CODEX_APP_TIBO_STATUS: "codex-app-tibo-status",
  CODEX_APP_TIBO_DISMISS: "codex-app-tibo-dismiss",
  CODEX_APP_ACCOUNTS_STATUS: "codex-app-accounts-status",
  CODEX_APP_ACCOUNTS_IMPORT: "codex-app-accounts-import",
  CODEX_APP_ACCOUNTS_SWITCH: "codex-app-accounts-switch",
  CODEX_APP_ACCOUNTS_REMOVE: "codex-app-accounts-remove",

  // Antigravity-specific tools (agy-*, 6)
  AGY_APP_OVERVIEW: "agy-app-overview",
  AGY_APP_REFRESH_QUOTA: "agy-app-refresh-quota",
  AGY_APP_SWITCH_ACCOUNT: "agy-app-switch-account",
  AGY_APP_SET_AUTO_SWITCH: "agy-app-set-auto-switch",
  AGY_APP_REMOVE_ACCOUNT: "agy-app-remove-account",
  AGY_APP_OAUTH_LOGIN: "agy-app-oauth-login",
} as const;

export const INTERNAL_TO_PUBLIC_TOOL: Record<string, string> = {
  codex_open_monitor: MCP_TOOLS.OPEN_MONITOR,
  codex_open_status: MCP_TOOLS.OPEN_STATUS,
  codex_resolve_quota_decision: MCP_TOOLS.RESOLVE_QUOTA_DECISION,
  codex_get_telemetry: MCP_TOOLS.APP_GET_TELEMETRY,
  codex_clear_telemetry: MCP_TOOLS.APP_CLEAR_TELEMETRY,
  codex_app_health: MCP_TOOLS.APP_HEALTH,
  codex_app_get_prefs: MCP_TOOLS.APP_GET_PREFS,
  codex_app_set_prefs: MCP_TOOLS.APP_SET_PREFS,
  codex_app_check_update: MCP_TOOLS.APP_CHECK_UPDATE,
  codex_app_apply_update: MCP_TOOLS.APP_APPLY_UPDATE,
  codex_app_adopt_session: MCP_TOOLS.APP_ADOPT_SESSION,
  codex_app_quota_decisions: MCP_TOOLS.APP_QUOTA_DECISIONS,
  codex_app_resolve_quota_decision: MCP_TOOLS.APP_RESOLVE_QUOTA_DECISION,
  codex_list_models: MCP_TOOLS.CODEX_LIST_MODELS,
  codex_ask: MCP_TOOLS.CODEX_ASK,
  codex_run_task: MCP_TOOLS.CODEX_RUN_TASK,
  codex_start_task: MCP_TOOLS.CODEX_START_TASK,
  codex_review: MCP_TOOLS.CODEX_REVIEW,
  codex_generate_image: MCP_TOOLS.CODEX_GENERATE_IMAGE,
  codex_task_status: MCP_TOOLS.CODEX_TASK_STATUS,
  codex_cancel_task: MCP_TOOLS.CODEX_CANCEL_TASK,
  codex_manage_threads: MCP_TOOLS.CODEX_MANAGE_THREADS,
  codex_use_reset_credit: MCP_TOOLS.CODEX_USE_RESET_CREDIT,
  codex_app_quota: MCP_TOOLS.CODEX_APP_QUOTA,
  codex_app_models: MCP_TOOLS.CODEX_APP_MODELS,
  codex_app_threads: MCP_TOOLS.CODEX_APP_THREADS,
  codex_app_consume_reset_credit: MCP_TOOLS.CODEX_APP_CONSUME_RESET_CREDIT,
  codex_app_tibo_status: MCP_TOOLS.CODEX_APP_TIBO_STATUS,
  codex_app_tibo_dismiss: MCP_TOOLS.CODEX_APP_TIBO_DISMISS,
  codex_app_accounts_status: MCP_TOOLS.CODEX_APP_ACCOUNTS_STATUS,
  codex_app_accounts_import: MCP_TOOLS.CODEX_APP_ACCOUNTS_IMPORT,
  codex_app_accounts_switch: MCP_TOOLS.CODEX_APP_ACCOUNTS_SWITCH,
  codex_app_accounts_remove: MCP_TOOLS.CODEX_APP_ACCOUNTS_REMOVE,
  codex_app_agy_overview: MCP_TOOLS.AGY_APP_OVERVIEW,
  codex_app_agy_refresh_quota: MCP_TOOLS.AGY_APP_REFRESH_QUOTA,
  codex_app_agy_switch_account: MCP_TOOLS.AGY_APP_SWITCH_ACCOUNT,
  codex_app_agy_set_auto_switch: MCP_TOOLS.AGY_APP_SET_AUTO_SWITCH,
  codex_app_agy_remove_account: MCP_TOOLS.AGY_APP_REMOVE_ACCOUNT,
  codex_app_agy_oauth_login: MCP_TOOLS.AGY_APP_OAUTH_LOGIN,
};

export function formatPublicToolName(tool: string | null | undefined): string {
  if (!tool) return "";
  return INTERNAL_TO_PUBLIC_TOOL[tool] || tool;
}

export function isCodexAskTool(tool: string | null | undefined): boolean {
  return tool === "codex_ask" || tool === MCP_TOOLS.CODEX_ASK;
}
